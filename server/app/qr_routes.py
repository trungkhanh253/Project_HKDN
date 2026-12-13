import hashlib
import json

from flask import current_app

from app.models import AuditEvent, StudentAccount
from app.auth import valid_student_session

from app.attendance_context import assess, evidence

from app.services.face_matching_service import (
    FaceMatchingService,
)
import time

from uuid import UUID, uuid4

from flask import g, request

from sqlalchemy.exc import IntegrityError

from app.models import (
    Student,
    Subject,
    Enrollment,
    AttendanceSession,
    SessionRoster,
    SessionResult,
)

from app.qr_models import (
    StudentQrExchange,
    StudentQrCommit,
)

from app.student_routes import require_student
from app.qr_service import verify_qr_ticket
from datetime import datetime

from flask import Blueprint, jsonify

from app import db
from app.attendance_context import CONTRACT, MODES
from app.qr_models import ClassroomContext

from app.qr_service import (
    create_qr_ticket,
    QR_TICKET_TTL_SECONDS,
)

from app.session_routes import (
    session_endpoint,
    SessionError,
    _course,
    _session,
)

from app.session_policy import checkin_window


qr_bp = Blueprint(
    "attendance_qr",
    __name__,
)


@qr_bp.get("/attendance/qr/capabilities")
def qr_capabilities():
    return jsonify({
        "qr_supported": True,
        "online_required": True,
        "context_contract": CONTRACT,
        "context_modes": sorted(MODES),
        "prepare_required": True,
    }), 200


@qr_bp.post(
    "/subjects/<subject_id>/sessions/<session_id>/qr/tickets"
)
@session_endpoint
def issue_qr_ticket(subject_id, session_id):

    subject, actor = _course(subject_id)

    session = _session(subject_id, session_id)

    if session.state != "OPEN":
        raise SessionError(
            "SESSION_NOT_OPEN",
            "Session is not open.",
            409,
        )

    window = checkin_window(
        datetime.utcnow(),
        session.starts_at,
        session.ends_at,
    )

    if window not in {"ON_TIME", "LATE"}:
        raise SessionError(
            "CHECKIN_WINDOW_CLOSED",
            "Check-in is not available at this time.",
            409,
        )

    policy = db.session.get(
        ClassroomContext,
        "SESSION:" + session_id,
    )

    if policy is None:
        policy = db.session.get(
            ClassroomContext,
            "SUBJECT:" + subject_id,
        )

    if policy is None:
        raise SessionError(
            "CONTEXT_POLICY_REQUIRED",
            "Classroom context policy is not configured.",
            409,
        )

    ticket, payload = create_qr_ticket(
        subject_id=subject_id,
        session_id=session_id,
        session_version=session.version,
        instructor_id=subject.instructor_id,
        policy_key=policy.scope_key,
        policy_version=policy.version,
    )

    return jsonify({
        "ticket": ticket,
        "ticket_id": payload["ticket_id"],
        "subject_id": subject_id,
        "session_id": session_id,
        "expires_at_ms": payload["expires_at_ms"],
        "ttl_seconds": QR_TICKET_TTL_SECONDS,
    }), 201


QR_EXCHANGE_TTL_SECONDS = 120


def _qr_error(code, message, status):
    db.session.rollback()

    return jsonify({
        "error": {
            "code": code,
            "message": message,
        }
    }), status


def _exchange_response(exchange, status=201):
    return jsonify({
        "exchange_id": exchange.exchange_id,
        "client_event_id": exchange.client_event_id,
        "subject_id": exchange.subject_id,
        "session_id": exchange.session_id,
        "expires_at_ms": exchange.expires_at_ms,
    }), status


@qr_bp.post("/student/me/qr-check-ins/prepare")
@require_student
def prepare_qr_checkin():

    data = request.get_json(silent=True)

    if (
        not isinstance(data, dict)
        or set(data) != {"ticket", "client_event_id"}
    ):
        return _qr_error(
            "VALIDATION_ERROR",
            "Invalid request body.",
            422,
        )

    try:
        client_event_id = str(
            UUID(data["client_event_id"])
        )
    except (ValueError, TypeError, AttributeError):
        return _qr_error(
            "VALIDATION_ERROR",
            "Invalid client event ID.",
            422,
        )

    try:
        ticket = verify_qr_ticket(data["ticket"])
    except ValueError:
        return _qr_error(
            "INVALID_QR_TICKET",
            "QR ticket is invalid or expired.",
            422,
        )

    account = g.current_student_account
    student_id = account.student_id

    # 1. Kiểm tra môn học và giảng viên
    subject = Subject.query.filter_by(
        subject_id=ticket["subject_id"],
        deleted_at=None,
    ).with_for_update().first()

    if subject is None:
        return _qr_error(
            "SUBJECT_NOT_FOUND",
            "Subject not found.",
            404,
        )

    if subject.instructor_id != ticket["instructor_id"]:
        return _qr_error(
            "QR_TICKET_STALE",
            "Subject instructor has changed.",
            409,
        )

    # 2. Kiểm tra Session
    session = AttendanceSession.query.filter_by(
        session_id=ticket["session_id"],
        subject_id=subject.subject_id,
    ).with_for_update().first()

    if session is None:
        return _qr_error(
            "SESSION_NOT_FOUND",
            "Session not found.",
            404,
        )

    if (
        session.state != "OPEN"
        or session.version != ticket["session_version"]
    ):
        return _qr_error(
            "SESSION_CONFLICT",
            "Session is closed or has changed.",
            409,
        )

    window = checkin_window(
        datetime.utcnow(),
        session.starts_at,
        session.ends_at,
    )

    if window not in {"ON_TIME", "LATE"}:
        return _qr_error(
            "CHECKIN_WINDOW_CLOSED",
            "Check-in window is closed.",
            409,
        )

    # 3. Kiểm tra Context Policy hiện hành
    policy = db.session.get(
        ClassroomContext,
        "SESSION:" + session.session_id,
    )

    if policy is None:
        policy = db.session.get(
            ClassroomContext,
            "SUBJECT:" + subject.subject_id,
        )

    if (
        policy is None
        or policy.scope_key != ticket["policy_key"]
        or policy.version != ticket["policy_version"]
    ):
        return _qr_error(
            "POLICY_CONFLICT",
            "Context policy has changed.",
            409,
        )

    # 4. Kiểm tra sinh viên
    student = Student.query.filter_by(
        student_id=student_id,
        deleted_at=None,
    ).with_for_update().first()

    if student is None:
        return _qr_error(
            "STUDENT_NOT_FOUND",
            "Student not found.",
            404,
        )

    # 5. Kiểm tra Enrollment
    enrollment = Enrollment.query.filter_by(
        student_id=student_id,
        subject_id=subject.subject_id,
        enrollment_status="Enrolled",
        deleted_at=None,
    ).with_for_update().first()

    if enrollment is None:
        return _qr_error(
            "NOT_ENROLLED",
            "Student is not enrolled.",
            403,
        )

    # 6. Kiểm tra Session Roster
    roster = db.session.get(
        SessionRoster,
        (session.session_id, student_id),
    )

    if roster is None:
        return _qr_error(
            "NOT_IN_ROSTER",
            "Student is not in session roster.",
            403,
        )

    # 7. Kiểm tra kết quả điểm danh
    result = db.session.get(
        SessionResult,
        (session.session_id, student_id),
    )

    committed = StudentQrCommit.query.filter_by(
        session_id=session.session_id,
        student_id=student_id,
    ).first()

    if result is not None or committed is not None:
        return _qr_error(
            "ATTENDANCE_ALREADY_RECORDED",
            "Attendance already recorded.",
            409,
        )

    # 8. Kiểm tra Client Event ID
    now_ms = int(time.time() * 1000)

    if now_ms >= ticket["expires_at_ms"]:
        return _qr_error(
            "INVALID_QR_TICKET",
            "QR ticket has expired.",
            422,
        )

    existing = StudentQrExchange.query.filter_by(
        client_event_id=client_event_id,
    ).first()

    if existing is not None:

        if (
            existing.account_id != account.account_id
            or existing.student_id != student_id
            or existing.subject_id != subject.subject_id
            or existing.session_id != session.session_id
            or existing.session_version != session.version
            or existing.instructor_id != subject.instructor_id
            or existing.policy_key != policy.scope_key
            or existing.policy_version != policy.version
        ):
            return _qr_error(
                "CLIENT_EVENT_CONFLICT",
                "Client event ID is already in use.",
                409,
            )

        if existing.expires_at_ms <= now_ms:
            return _qr_error(
                "QR_EXCHANGE_EXPIRED",
                "QR exchange has expired.",
                409,
            )

        return _exchange_response(existing, 200)

    # 9. Tạo QR Exchange
    exchange = StudentQrExchange(
        exchange_id=str(uuid4()),
        client_event_id=client_event_id,
        account_id=account.account_id,
        student_id=student_id,
        subject_id=subject.subject_id,
        session_id=session.session_id,
        session_version=session.version,
        instructor_id=subject.instructor_id,
        policy_key=policy.scope_key,
        policy_version=policy.version,
        expires_at_ms=(
            now_ms + QR_EXCHANGE_TTL_SECONDS * 1000
        ),
    )

    db.session.add(exchange)

    try:
        db.session.commit()

    except IntegrityError:
        return _qr_error(
            "CLIENT_EVENT_CONFLICT",
            "Unable to create QR exchange.",
            409,
        )

    return _exchange_response(exchange)

def _commit_response(commit, status=201):
    return jsonify({
        "exchange_id": commit.exchange_id,
        "client_event_id": commit.client_event_id,
        "session_id": commit.session_id,
        "student_id": commit.student_id,
        "status": commit.status,
        "method": "FACE",
        "committed": True,
    }), status


@qr_bp.post("/student/me/qr-check-ins")
@require_student
def commit_qr_checkin():

    # 1. Validate request
    if (
        set(request.form) != {
            "exchange_id",
            "client_event_id",
            "context",
        }
        or set(request.files) != {"photo"}
        or any(
            len(request.form.getlist(key)) != 1
            for key in request.form
        )
        or len(request.files.getlist("photo")) != 1
    ):
        return _qr_error(
            "VALIDATION_ERROR",
            "Invalid QR commit request.",
            422,
        )

    try:
        exchange_id = str(
            UUID(request.form["exchange_id"])
        )

        client_event_id = str(
            UUID(request.form["client_event_id"])
        )

        context = evidence(
            json.loads(request.form["context"])
        )

        context_bytes = json.dumps(
            context,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")

    except (ValueError, TypeError, AttributeError):
        return _qr_error(
            "VALIDATION_ERROR",
            "Invalid exchange, event ID or context.",
            422,
        )

    # 2. Validate photo
    photo = request.files["photo"]

    max_photo_size = 5 * 1024 * 1024

    image_bytes = photo.read(max_photo_size + 1)

    if len(image_bytes) > max_photo_size:
        return _qr_error(
            "IMAGE_TOO_LARGE",
            "Photo exceeds 5 MB.",
            413,
        )

    if len(image_bytes) < 100:
        return _qr_error(
            "INVALID_IMAGE",
            "Invalid or empty photo.",
            422,
        )

    photo_hash = hashlib.sha256(
        image_bytes
    ).hexdigest()

    context_hash = hashlib.sha256(
        context_bytes
    ).hexdigest()

    # 3. Verify exchange ownership
    account = g.current_student_account
    account_id = account.account_id
    student_id = account.student_id

    exchange = db.session.get(
        StudentQrExchange,
        exchange_id,
    )

    if (
        exchange is None
        or exchange.account_id != account_id
        or exchange.student_id != student_id
    ):
        return _qr_error(
            "QR_EXCHANGE_NOT_FOUND",
            "QR exchange not found.",
            404,
        )

    if exchange.client_event_id != client_event_id:
        return _qr_error(
            "CLIENT_EVENT_CONFLICT",
            "Client event ID does not match.",
            409,
        )

    # 4. Lock Subject and Session
    subject = Subject.query.filter_by(
        subject_id=exchange.subject_id,
        deleted_at=None,
    ).populate_existing().with_for_update().first()

    if subject is None:
        return _qr_error(
            "SUBJECT_NOT_FOUND",
            "Subject not found.",
            404,
        )

    session = AttendanceSession.query.filter_by(
        session_id=exchange.session_id,
        subject_id=subject.subject_id,
    ).populate_existing().with_for_update().first()

    if session is None:
        return _qr_error(
            "SESSION_NOT_FOUND",
            "Session not found.",
            404,
        )

    exchange = StudentQrExchange.query.filter_by(
        exchange_id=exchange_id,
    ).populate_existing().with_for_update().first()

    # 5. Revalidate Student and Account
    student = Student.query.filter_by(
        student_id=student_id,
        deleted_at=None,
    ).populate_existing().with_for_update().first()

    if student is None:
        return _qr_error(
            "STUDENT_NOT_FOUND",
            "Student not found.",
            404,
        )

    account = StudentAccount.query.filter_by(
        account_id=account_id,
        student_id=student_id,
        deleted_at=None,
    ).populate_existing().with_for_update(
        of=StudentAccount
    ).first()

    if (
        account is None
        or not valid_student_session(
            g.student_token_payload,
            account,
        )
    ):
        return _qr_error(
            "INVALID_TOKEN",
            "Student session is no longer valid.",
            401,
        )

    # 6. Idempotency
    existing = db.session.get(
        StudentQrCommit,
        exchange_id,
    )

    if existing is not None:

        if (
            existing.client_event_id == client_event_id
            and existing.photo_sha256 == photo_hash
            and existing.context_sha256 == context_hash
        ):
            return _commit_response(existing, 200)

        return _qr_error(
            "CLIENT_EVENT_CONFLICT",
            "Commit payload has changed.",
            409,
        )

    # 7. Verify expiration
    now_ms = int(time.time() * 1000)

    if now_ms >= exchange.expires_at_ms:
        return _qr_error(
            "QR_EXCHANGE_EXPIRED",
            "QR exchange has expired.",
            409,
        )

    # 8. Verify Session and Instructor
    if (
        session.state != "OPEN"
        or session.version != exchange.session_version
        or subject.instructor_id != exchange.instructor_id
    ):
        return _qr_error(
            "SESSION_CONFLICT",
            "Session or instructor has changed.",
            409,
        )

    window = checkin_window(
        datetime.utcnow(),
        session.starts_at,
        session.ends_at,
    )

    if window not in {"ON_TIME", "LATE"}:
        return _qr_error(
            "CHECKIN_WINDOW_CLOSED",
            "Check-in window is closed.",
            409,
        )

    # 9. Verify Enrollment and Roster
    enrollment = Enrollment.query.filter_by(
        student_id=student_id,
        subject_id=subject.subject_id,
        enrollment_status="Enrolled",
        deleted_at=None,
    ).populate_existing().with_for_update().first()

    if enrollment is None:
        return _qr_error(
            "NOT_ENROLLED",
            "Student is not enrolled.",
            403,
        )

    roster = db.session.get(
        SessionRoster,
        (session.session_id, student_id),
    )

    if roster is None:
        return _qr_error(
            "NOT_IN_ROSTER",
            "Student is not in session roster.",
            403,
        )

    # 10. Prevent duplicate attendance
    result = db.session.get(
        SessionResult,
        (session.session_id, student_id),
    )

    committed = StudentQrCommit.query.filter_by(
        session_id=session.session_id,
        student_id=student_id,
    ).first()

    if result is not None or committed is not None:
        return _qr_error(
            "ATTENDANCE_ALREADY_RECORDED",
            "Attendance already recorded.",
            409,
        )

    # 11. Verify Context Policy
    policy = db.session.get(
        ClassroomContext,
        "SESSION:" + session.session_id,
    )

    if policy is None:
        policy = db.session.get(
            ClassroomContext,
            "SUBJECT:" + subject.subject_id,
        )

    if (
        policy is None
        or policy.scope_key != exchange.policy_key
        or policy.version != exchange.policy_version
    ):
        return _qr_error(
            "POLICY_CONFLICT",
            "Context policy has changed.",
            409,
        )

    try:
        context_result = assess(
            policy.policy,
            context,
        )

    except ValueError:
        return _qr_error(
            "INVALID_CONTEXT",
            "Invalid context evidence.",
            422,
        )

    if context_result != "PASS":
        return _qr_error(
            context_result,
            "Classroom context verification failed.",
            422,
        )

    # 12. Verify Face
    try:
        outcome = (
            FaceMatchingService.verify_face_with_model(
                student,
                image_bytes,
            )
        )

    except Exception:
        current_app.logger.exception(
            "QR face verification failed"
        )

        return _qr_error(
            "FACE_SERVICE_ERROR",
            "Face verification could not be completed.",
            503,
        )

    if not outcome.matched:
        return _qr_error(
            outcome.status,
            outcome.message,
            outcome.http_status,
        )

    # 13. Recheck expiration after Face Service
    now = datetime.utcnow()

    if int(time.time() * 1000) >= exchange.expires_at_ms:
        return _qr_error(
            "QR_EXCHANGE_EXPIRED",
            "QR exchange has expired.",
            409,
        )

    window = checkin_window(
        now,
        session.starts_at,
        session.ends_at,
    )

    if window not in {"ON_TIME", "LATE"}:
        return _qr_error(
            "CHECKIN_WINDOW_CLOSED",
            "Check-in window is closed.",
            409,
        )

    # 14. Create SessionResult
    result = SessionResult(
        session_id=session.session_id,
        student_id=student_id,
        status=window,
        method="FACE",
        version=1,
        updated_at=now,
    )

    # 15. Create QR Commit
    commit = StudentQrCommit(
        exchange_id=exchange_id,
        client_event_id=client_event_id,
        session_id=session.session_id,
        student_id=student_id,
        status=window,
        photo_sha256=photo_hash,
        context_sha256=context_hash,
        occurred_at=now,
    )

    # 16. Create Audit Event
    audit = AuditEvent(
        request_id=client_event_id,
        actor_type="STUDENT",
        actor_id=account_id,
        action="STUDENT_QR_CHECKIN",
        target_type="QR_COMMIT",
        target_id=exchange_id,
        result="SUCCESS",
    )

    # 17. Atomic transaction
    try:
        db.session.add(result)
        db.session.add(commit)
        db.session.add(audit)

        db.session.commit()

    except IntegrityError:
        return _qr_error(
            "RESULT_CONFLICT",
            "Attendance already exists or conflicts.",
            409,
        )

    return _commit_response(commit, 201)
