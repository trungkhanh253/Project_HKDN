
from datetime import datetime, timedelta
from functools import wraps
from uuid import UUID, uuid4

import sqlalchemy as sa

from flask import Blueprint, g, jsonify, request

from app import db

from app.models import (
    Admin,
    AuditEvent,
    AttendanceSession,
    Enrollment,
    SessionRoster,
    SessionStateEvent,
    SessionResult,
    SessionResultEvent,
    Student,
    Subject,
)
from app.qr_models import ClassroomContext
from app import attendance_context as context_rules

from app.routes import (
    error_response,
    _get_authenticated_admin,
)

from app.session_policy import (
    parse_instant,
    transition,
    validate_interval,
    validate_correction,
    checkin_window,
)


session_bp = Blueprint(
    "attendance_sessions",
    __name__,
)



def _audit(actor, action, target_type, target_id):
    db.session.add(
        AuditEvent(
            request_id=str(uuid4()),
            actor_type="ADMIN",
            actor_id=actor.admin_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            result="SUCCESS",
        )
    )


class SessionError(Exception):
    def __init__(self, code, message, status):
        self.code = code
        self.message = message
        self.status = status


def session_endpoint(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        admin, error = _get_authenticated_admin()

        if error is not None:
            return error

        g.current_admin = admin

        try:
            return view(*args, **kwargs)

        except SessionError as exc:
            db.session.rollback()

            return error_response(
                exc.code,
                exc.message,
                exc.status,
            )

        except ValueError as exc:
            db.session.rollback()

            return error_response(
                "VALIDATION_ERROR",
                str(exc),
                422,
            )

    return wrapped


def _course(subject_id):
    admin_id = g.current_admin.admin_id
    original_role = g.current_admin.role

    actor = (
        Admin.query
        .filter_by(admin_id=admin_id)
        .populate_existing()
        .with_for_update()
        .first()
    )

    if (
        actor is None
        or actor.deleted_at is not None
        or not actor.is_active
        or actor.role != original_role
        or actor.role not in ("ADMIN", "SUPER_ADMIN")
    ):
        raise SessionError(
            "INVALID_TOKEN",
            "Phiên đã hết hiệu lực.",
            401,
        )

    subject = (
        Subject.query
        .filter_by(subject_id=subject_id)
        .populate_existing()
        .with_for_update()
        .first()
    )

    if subject is None or subject.deleted_at is not None:
        raise SessionError(
            "NOT_FOUND",
            "Không tìm thấy môn học.",
            404,
        )

    if (
        actor.role != "SUPER_ADMIN"
        and subject.instructor_id != actor.admin_id
    ):
        raise SessionError(
            "FORBIDDEN",
            "Chỉ giảng viên phụ trách hoặc Super Admin được quản lý buổi.",
            403,
        )

    return subject, actor


def _body(fields):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        raise SessionError(
            "INVALID_JSON",
            "Body phải là JSON object.",
            400,
        )

    if set(data) != set(fields):
        raise ValueError(
            "Thiếu trường bắt buộc hoặc có trường không được phép."
        )

    return data


def _session(subject_id, session_id):
    row = (
        AttendanceSession.query
        .filter_by(
            session_id=session_id,
            subject_id=subject_id,
        )
        .populate_existing()
        .with_for_update()
        .first()
    )

    if row is None:
        raise SessionError(
            "NOT_FOUND",
            "Không tìm thấy buổi học.",
            404,
        )

    return row


def _semester_date(value):
    if not value:
        return None

    for pattern in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(
                value, pattern
            ).date()

        except (ValueError, TypeError):
            pass

    raise ValueError(
        "Ngày học kỳ không hợp lệ; cập nhật môn trước khi mở buổi."
    )


@session_bp.post("/subjects/<subject_id>/sessions")
@session_endpoint
def create_session(subject_id):
    data = _body({
        "session_id",
        "title",
        "starts_at",
        "ends_at",
    })

    try:
        session_id = str(UUID(data["session_id"]))

    except (ValueError, TypeError, AttributeError):
        raise ValueError(
            "Mã buổi phải là UUID."
        ) from None

    title = data["title"]

    if (
        not isinstance(title, str)
        or not 1 <= len(title.strip()) <= 200
        or any(ord(c) < 32 for c in title)
    ):
        raise ValueError(
            "Tên buổi phải có 1–200 ký tự."
        )

    start = parse_instant(data["starts_at"])
    end = parse_instant(data["ends_at"])

    validate_interval(start, end)

    _, actor = _course(subject_id)

    db.session.execute(
        sa.text(
            "SELECT pg_advisory_xact_lock("
            "hashtextextended(:key,0))"
        ),
        {"key": "session:" + session_id},
    )

    existing = db.session.get(
        AttendanceSession,
        session_id,
    )

    if existing is not None:
        if (
            existing.subject_id != subject_id
            or existing.title != title.strip()
            or existing.starts_at != start
            or existing.ends_at != end
        ):
            raise SessionError(
                "SESSION_CONFLICT",
                "Mã buổi đã dùng cho nội dung khác.",
                409,
            )

        return jsonify({
            "session": existing.to_dict()
        }), 200

    row = AttendanceSession(
        session_id=session_id,
        subject_id=subject_id,
        title=title.strip(),
        starts_at=start,
        ends_at=end,
        created_by=actor.admin_id,
    )

    db.session.add(row)

    _audit(
        actor,
        "SESSION_CREATE",
        "SESSION",
        session_id,
    )

    db.session.commit()

    return jsonify({
        "session": row.to_dict()
    }), 201



@session_bp.get("/subjects/<subject_id>/sessions")
@session_endpoint
def list_sessions(subject_id):
    _course(subject_id)

    try:
        page = int(
            request.args.get("page", "1")
        )

        size = int(
            request.args.get("page_size", "20")
        )

    except ValueError:
        raise ValueError(
            "Phân trang không hợp lệ."
        ) from None

    if page < 1 or not 1 <= size <= 100:
        raise ValueError(
            "Phân trang không hợp lệ."
        )

    query = AttendanceSession.query.filter_by(
        subject_id=subject_id
    )

    count = query.count()

    rows = (
        query.order_by(
            AttendanceSession.starts_at.desc(),
            AttendanceSession.session_id,
        )
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )

    return jsonify({
        "sessions": [
            row.to_dict() for row in rows
        ],
        "total": count,
        "page": page,
        "page_size": size,
    })



@session_bp.post(
    "/subjects/<subject_id>/sessions/<session_id>/state"
)
@session_endpoint
def set_session_state(subject_id, session_id):
    data = _body({
        "state",
        "expected_version",
    })

    if (
        not isinstance(data["state"], str)
        or type(data["expected_version"]) is not int
        or data["expected_version"] < 0
    ):
        raise ValueError(
            "Trạng thái hoặc phiên bản không hợp lệ."
        )

    subject, actor = _course(subject_id)

    row = _session(
        subject_id,
        session_id,
    )

    try:
        changed = transition(
            row.state,
            data["state"],
            row.version,
            data["expected_version"],
        )

    except RuntimeError as exc:
        raise SessionError(
            "SESSION_CONFLICT",
            str(exc),
            409,
        ) from None

    if not changed:
        return jsonify({
            "session": row.to_dict()
        }), 200

    now = datetime.utcnow()

    # Chỉ chốt danh sách sinh viên ở lần mở đầu tiên.
    if row.opened_at is None:

        if now < row.starts_at:
            raise SessionError(
                "SESSION_IN_FUTURE",
                "Chưa đến giờ mở buổi.",
                409,
            )

        local_date = (
            row.starts_at + timedelta(hours=7)
        ).date()

        semester_start = _semester_date(
            subject.semester_start_date
        )

        semester_end = _semester_date(
            subject.semester_end_date
        )

        if (
            (semester_start and local_date < semester_start)
            or (semester_end and local_date > semester_end)
        ):
            raise SessionError(
                "OUTSIDE_SEMESTER",
                "Buổi nằm ngoài học kỳ của môn.",
                409,
            )

        from app.mobile_routes import JoinDate

        students_query = Student.query.join(Enrollment, Enrollment.student_id == Student.student_id)
        # Existing deployments may start serving before the additive migration finishes.
        if sa.inspect(db.session.connection()).has_table(JoinDate.__tablename__):
            students_query = students_query.outerjoin(
                JoinDate, JoinDate.enrollment_uuid == Enrollment.uuid
            ).filter(sa.or_(JoinDate.joined_on.is_(None), JoinDate.joined_on <= local_date))
        students = (
            students_query.filter(
                Enrollment.subject_id == subject_id,
                Enrollment.deleted_at.is_(None),
                Enrollment.enrollment_status == "Enrolled",
                Student.deleted_at.is_(None),
            )
            .order_by(Student.student_id)
            .populate_existing()
            .with_for_update(of=Student)
            .all()
        )

        Enrollment.query.filter_by(
            subject_id=subject_id
        ).order_by(
            Enrollment.student_id
        ).populate_existing().with_for_update().all()

        if not students:
            raise SessionError("EMPTY_ROSTER", "Không có sinh viên đủ điều kiện trong ca này.", 409)

        db.session.add_all([
            SessionRoster(
                session_id=row.session_id,
                student_id=student.student_id,
                student_name=student.full_name,
            )
            for student in students
        ])

        row.opened_at = now

    previous = row.state

    row.state = data["state"]
    row.version += 1

    row.closed_at = (
        now if row.state == "CLOSED"
        else None
    )

    event_id = str(uuid4())

    db.session.add(
        SessionStateEvent(
            event_id=event_id,
            session_id=row.session_id,
            actor_id=actor.admin_id,
            from_state=previous,
            to_state=row.state,
            version=row.version,
        )
    )

    action = (
        "SESSION_REOPEN"
        if previous == "CLOSED"
        else "SESSION_" + row.state
    )

    _audit(
        actor,
        action,
        "SESSION_STATE_EVENT",
        event_id,
    )

    db.session.commit()

    return jsonify({
        "session": row.to_dict()
    }), 200



@session_bp.get(
    "/subjects/<subject_id>/sessions/<session_id>/roster"
)
@session_endpoint
def session_roster(subject_id, session_id):
    _course(subject_id)

    row = _session(
        subject_id,
        session_id,
    )

    rows = (
        SessionRoster.query
        .filter_by(session_id=session_id)
        .order_by(SessionRoster.student_id)
        .all()
    )

    return jsonify({
        "session": row.to_dict(),
        "roster": [
            {
                "student_id": item.student_id,
                "full_name": item.student_name,
            }
            for item in rows
        ],
    })



@session_bp.get(
    "/subjects/<subject_id>/sessions/<session_id>/results"
)
@session_endpoint
def session_results(subject_id, session_id):
    _course(subject_id)

    session = _session(
        subject_id,
        session_id,
    )

    rows = (
        db.session.query(
            SessionRoster,
            SessionResult,
        )
        .outerjoin(
            SessionResult,
            (
                SessionResult.session_id
                == SessionRoster.session_id
            )
            & (
                SessionResult.student_id
                == SessionRoster.student_id
            ),
        )
        .filter(
            SessionRoster.session_id == session_id
        )
        .order_by(SessionRoster.student_id)
        .all()
    )

    counts = {
        status: 0
        for status in (
            "ON_TIME",
            "LATE",
            "ABSENT",
            "EXCUSED",
            "UNRECORDED",
        )
    }

    results = []

    for roster, result in rows:
        status = (
            result.status
            if result
            else "UNRECORDED"
        )

        counts[status] += 1

        results.append({
            "student_id": roster.student_id,
            "full_name": roster.student_name,
            "status": status,
            "result": (
                result.to_dict()
                if result
                else None
            ),
        })

    return jsonify({
        "session": session.to_dict(),
        "results": results,
        "summary": {
            "roster_count": len(rows),
            "counts": counts,
        },
    })


def _policy_payload(row):
    return {**row.policy, "version": row.version}


@session_bp.route("/subjects/<subject_id>/context-policy", methods=["GET", "PUT"])
@session_bp.route("/subjects/<subject_id>/sessions/<session_id>/context-policy", methods=["GET", "PUT"])
@session_endpoint
def configure_context(subject_id, session_id=None):
    _, actor = _course(subject_id)
    if session_id is not None:
        _session(subject_id, session_id)
    key = ("SESSION:" + session_id) if session_id else ("SUBJECT:" + subject_id)
    row = db.session.get(ClassroomContext, key)
    if request.method == "GET":
        if row is None:
            return jsonify({"configured": False, "version": 0, "policy": None}), 200
        return jsonify({"configured": True, "version": row.version, "policy": _policy_payload(row)}), 200
    data = _body({"expected_version", "policy"})
    if type(data["expected_version"]) is not int or data["expected_version"] < 0:
        raise ValueError("Invalid policy version")
    clean = context_rules.policy(data["policy"])
    if data["expected_version"] != (row.version if row else 0):
        raise SessionError("POLICY_CONFLICT", "Policy changed; reload before saving.", 409)
    if row is None:
        row = ClassroomContext(
            scope_key=key,
            subject_id=subject_id,
            session_id=session_id,
            version=1,
            policy=clean,
        )
        db.session.add(row)
    else:
        row.policy = clean
        row.version += 1
    _audit(actor, "CLASSROOM_CONTEXT_UPDATE", "CLASSROOM_CONTEXT", key)
    db.session.commit()
    return jsonify({"configured": True, "version": row.version, "policy": _policy_payload(row)}), 200
