import re
from datetime import datetime, timedelta
from functools import wraps
from uuid import UUID, uuid4

import hashlib
import json
import sqlalchemy as sa

from flask import Blueprint, g, jsonify, request

from app import db

from app.models import (
    Student,
    StudentAccount,
    Subject,
    Enrollment,
    SessionRoster,
    SessionResult,
    SessionResultEvent,
    AuditEvent,
)

from app.collaboration_models import (
    CollaborationReceipt,
    RemoteException,
    RemoteExceptionDecision,
    LocalAttendanceImport,
)

from app.session_routes import (
    SessionError,
    _course,
    _session,
    _body,
    _audit,
    session_endpoint,
)

from app.session_policy import (
    parse_instant,
    checkin_window,
)

from app.student_routes import require_student
from app.routes import error_response

collaboration_bp = Blueprint(
    "collaboration",
    __name__,
)

PROFILE_FIELDS = {
    "full_name",
    "email",
    "phone",
}

def _valid_contact(email, phone):
    email_valid = (
        not email
        or re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            email,
        ) is not None
    )

    phone_valid = (
        not phone
        or re.fullmatch(
            r"[0-9+().\s-]{1,50}",
            phone,
        ) is not None
    )

    return email_valid and phone_valid

def _uuid(value):
    try:
        if not isinstance(value, str) or len(value) != 36:
            raise ValueError

        return str(UUID(value))

    except (ValueError, TypeError, AttributeError):
        raise ValueError(
            "Invalid operation identifier"
        ) from None


def _response(value, status=200):
    response = jsonify(value)
    response.headers["Cache-Control"] = "no-store"

    return response, status


def _lock_event(event):
    db.session.execute(
        sa.text(
            "SELECT pg_advisory_xact_lock("
            "hashtextextended(:key,0))"
        ),
        {"key": "qr:" + event},
    )


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode()
    ).hexdigest()


def number(value):
    if (
        type(value) is not int
        or not 0 <= value <= 9223372036854775807
    ):
        raise ValueError("Invalid version.")

    return value


@collaboration_bp.get("/sync/revision-capabilities")
@session_endpoint
def revision_capabilities():
    inspector = sa.inspect(db.engine)

    required_tables = (
        "collaboration_receipts",
        "remote_attendance_exceptions",
        "remote_exception_decisions",
        "local_attendance_imports",
    )

    ready = all(
        inspector.has_table(name)
        for name in required_tables
    )

    return _response({
        "contract": "IRIAEGIS_SYNC_REVISION_V1",
        "enabled": ready,
        "tables": ["students"],
    })



def _student(subject, student):
    row = (
        Student.query
        .filter_by(
            student_id=student,
            deleted_at=None,
        )
        .populate_existing()
        .with_for_update()
        .first()
    )

    membership = (
        Enrollment.query
        .filter_by(
            subject_id=subject,
            student_id=student,
            deleted_at=None,
            enrollment_status="Enrolled",
        )
        .populate_existing()
        .with_for_update()
        .first()
    )

    if row is None or membership is None:
        raise SessionError(
            "NOT_ENROLLED",
            "Student is no longer enrolled.",
            409,
        )

    return row



def _roster(session, student):
    if db.session.get(
        SessionRoster,
        (session, student),
    ) is None:
        raise SessionError(
            "NOT_IN_ROSTER",
            "Student is not in the first-open roster.",
            409,
        )


def _open(session, expected):
    expected_version = number(expected)

    if (
        session.state != "OPEN"
        or session.version != expected_version
    ):
        raise SessionError(
            "SESSION_CONFLICT",
            "Reload the open session.",
            409,
        )


def _receipt(event, actor, operation, target, data):
    _lock_event(event)

    row = db.session.get(
        CollaborationReceipt,
        event,
    )

    if row:
        if (
            row.actor_id != actor.admin_id
            or row.operation != operation
            or row.target_id != target
            or row.body_sha256 != digest(data)
        ):
            raise SessionError(
                "EVENT_CONFLICT",
                "Operation ID reused with different content.",
                409,
            )

        return row.response

    return None


def _save_receipt(
    event,
    actor,
    operation,
    target,
    data,
    response,
):
    db.session.add(
        CollaborationReceipt(
            event_id=event,
            actor_id=actor.admin_id,
            operation=operation,
            target_id=target,
            body_sha256=digest(data),
            response=response,
        )
    )


def revision(row):
    return {
        "student_id": row.student_id,
        "uuid": row.uuid,
        "seq": int(row.seq),
        "fields": {
            field: getattr(row, field)
            for field in sorted(PROFILE_FIELDS)
        },
    }


@collaboration_bp.get(
    "/subjects/<subject_id>/students/<student_id>/revision"
)
@session_endpoint
def student_revision(subject_id, student_id):
    _course(subject_id)

    row = _student(
        subject_id,
        student_id,
    )

    return _response(revision(row))



@collaboration_bp.put(
    "/subjects/<subject_id>/students/<student_id>/revision"
)
@session_endpoint
def merge_student(subject_id, student_id):
    data = _body({
        "event_id",
        "expected_seq",
        "fields",
    })

    event = _uuid(data["event_id"])
    expected_seq = number(data["expected_seq"])

    _, actor = _course(subject_id)

    row = _student(
        subject_id,
        student_id,
    )

    fields = data["fields"]

    if (
        not isinstance(fields, dict)
        or not fields
        or set(fields) - PROFILE_FIELDS
    ):
        raise ValueError(
            "Only editable profile fields may be merged."
        )

    if any(
        value is not None
        and (
            not isinstance(value, str)
            or len(value) > 255
            or any(ord(c) < 32 for c in value)
        )
        for value in fields.values()
    ):
        raise ValueError(
            "Invalid profile field."
        )

    if "full_name" in fields and (
        not fields["full_name"]
        or not fields["full_name"].strip()
    ):
        raise ValueError(
            "Name is required."
        )

    if (
        fields.get("phone") is not None
        and len(fields["phone"]) > 50
    ):
        raise ValueError(
            "Phone is too long."
        )

    # Chống xử lý trùng request.
    prior = _receipt(
        event,
        actor,
        "STUDENT_MERGE",
        student_id,
        data,
    )

    if prior is not None:
        return _response(prior)

    # Kiểm tra phiên bản hiện tại.
    if int(row.seq) != expected_seq:
        return _response({
            "error": {
                "code": "VERSION_CONFLICT",
                "message": "Student changed; review again.",
            },
            "current": revision(row),
        }, 409)

    # Kiểm tra thông tin liên hệ.
    if not _valid_contact(
        fields.get("email", row.email) or "",
        fields.get("phone", row.phone) or "",
    ):
        raise ValueError(
            "Invalid contact."
        )

    # Cập nhật các trường được phép.
    for field, value in fields.items():
        setattr(row, field, value)

    row.updated_at = datetime.utcnow()

    row.seq = db.session.execute(
        sa.select(
            sa.func.nextval("global_sync_seq")
        )
    ).scalar_one()

    db.session.flush()

    # Lấy seq thực tế sau khi PostgreSQL
    # thực thi trigger cập nhật metadata.
    db.session.refresh(row)

    response = revision(row)

    _save_receipt(
        event,
        actor,
        "STUDENT_MERGE",
        student_id,
        data,
        response,
    )

    _audit(
        actor,
        "STUDENT_CONFLICT_RESOLVE",
        "STUDENT",
        student_id,
    )

    db.session.commit()

    return _response(response)



@collaboration_bp.post(
    "/subjects/<subject_id>/sessions/<session_id>/local-imports"
)
@session_endpoint
def import_local(subject_id, session_id):
    data = _body({
        "event_id",
        "expected_session_version",
        "records",
    })

    event = _uuid(data["event_id"])

    _, actor = _course(subject_id)

    session = _session(
        subject_id,
        session_id,
    )

    records = data["records"]

    if (
        not isinstance(records, list)
        or not 1 <= len(records) <= 50
    ):
        raise ValueError(
            "Import 1-50 bound attendance records."
        )

    # Kiểm tra request đã được xử lý chưa.
    prior = _receipt(
        event,
        actor,
        "LOCAL_IMPORT",
        session_id,
        data,
    )

    if prior is not None:
        return _response(prior)

    # Kiểm tra trạng thái và version của phiên.
    _open(
        session,
        data["expected_session_version"],
    )

    prepared = []
    students = set()
    sources = set()

    required_fields = {
        "source_event_id",
        "student_id",
        "source_actor",
        "source_kind",
        "captured_at",
    }

    # Validate cấu trúc trước khi sắp xếp.
    for record in records:
        if (
            not isinstance(record, dict)
            or set(record) != required_fields
        ):
            raise ValueError(
                "Invalid Local import record."
            )

        _uuid(record["source_event_id"])

    # Sắp xếp để thống nhất thứ tự khóa source.
    for record in sorted(
        records,
        key=lambda r: r["source_event_id"],
    ):
        source = _uuid(
            record["source_event_id"]
        )

        if record["source_event_id"] != source:
            raise ValueError(
                "Source identifier must use canonical lowercase UUID."
            )

        student = record["student_id"]

        if (
            not isinstance(student, str)
            or not 1 <= len(student) <= 255
        ):
            raise ValueError(
                "Invalid student."
            )

        if student in students or source in sources:
            raise ValueError(
                "Duplicate source or student in batch."
            )

        students.add(student)
        sources.add(source)

        # Chỉ giảng viên thực hiện điểm danh
        # Local mới được import kết quả.
        if (
            record["source_actor"] != actor.email
            or record["source_kind"]
            not in ("GROUP_FACE", "KIOSK_FACE")
        ):
            raise SessionError(
                "SOURCE_FORBIDDEN",
                "Only the original supervising teacher may import.",
                403,
            )

        # Kiểm tra sinh viên và roster.
        _student(subject_id, student)
        _roster(session_id, student)

        captured = parse_instant(
            record["captured_at"]
        )

        # Chấp nhận sai lệch đồng hồ tối đa 30 giây.
        if captured > (
            datetime.utcnow()
            + timedelta(seconds=30)
        ):
            raise ValueError(
                "Capture time is in the future."
            )

        # Server tự xác định trạng thái điểm danh.
        status = checkin_window(
            captured,
            session.starts_at,
            session.ends_at,
        )

        if (
            status not in {"ON_TIME", "LATE"}
            or session.opened_at is None
            or captured < session.opened_at
        ):
            raise SessionError(
                "SOURCE_OUTSIDE_SESSION",
                "Local capture does not belong to this session window.",
                409,
            )

        # Chống sử dụng lại source_event_id.
        _lock_event("source:" + source)

        saved = db.session.get(
            LocalAttendanceImport,
            source,
        )

        if saved:
            if (
                saved.session_id != session_id
                or saved.student_id != student
                or saved.actor_id != actor.admin_id
                or saved.body_sha256 != digest(record)
            ):
                raise SessionError(
                    "SOURCE_CONFLICT",
                    "Local source already bound elsewhere.",
                    409,
                )

            prepared.append(
                (record, captured, status, True)
            )

            continue

        # Không cho phép ghi đè kết quả hiện có.
        existing = db.session.get(
            SessionResult,
            (session_id, student),
        )

        if existing is not None:
            raise SessionError(
                "RESULT_CONFLICT",
                "Existing result requires a reasoned correction.",
                409,
            )

        prepared.append(
            (record, captured, status, False)
        )

    # Chỉ ghi dữ liệu sau khi toàn bộ batch hợp lệ.
    for record, captured, status, exists in prepared:

        if exists:
            continue

        student = record["student_id"]

        row = SessionResult(
            session_id=session_id,
            student_id=student,
            status=status,
            method="FACE",
            version=1,
        )

        db.session.add(row)
        db.session.flush()

        result_event = str(uuid4())

        db.session.add(
            SessionResultEvent(
                event_id=result_event,
                session_id=session_id,
                student_id=student,
                actor_id=actor.admin_id,
                reason=(
                    "Reviewed Local supervised Face import; source="
                    + record["source_event_id"]
                ),
                before_status=None,
                before_method=None,
                after_status=status,
                after_method="FACE",
                version=1,
            )
        )

        db.session.add(
            LocalAttendanceImport(
                source_event_id=record["source_event_id"],
                session_id=session_id,
                student_id=student,
                actor_id=actor.admin_id,
                source_actor=record["source_actor"],
                source_kind=record["source_kind"],
                captured_at=captured,
                body_sha256=digest(record),
            )
        )

        _audit(
            actor,
            "LOCAL_FACE_IMPORT",
            "SESSION_RESULT_EVENT",
            result_event,
        )

    response = {
        "event_id": event,
        "session_id": session_id,
        "source_event_ids": sorted(sources),
    }

    _save_receipt(
        event,
        actor,
        "LOCAL_IMPORT",
        session_id,
        data,
        response,
    )

    db.session.commit()

    return _response(response, 201)
