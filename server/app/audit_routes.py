"""Read existing AuditEvent history and audit selected legacy mutations.

Existing session, account, backup and collaboration auditing is left intact.
Legacy repositories commit their own transactions, so this supplementary audit
is best-effort and uses a separate transaction (never commits the view's work).
"""
from datetime import datetime, timedelta
from uuid import uuid4

from flask import Blueprint, current_app, g, jsonify, request

from app import db
from app.auth import require_auth
from app.models import AuditEvent
from app.routes import _parse_pagination, error_response

audit_bp = Blueprint("audit_events", __name__)

# Explicit whitelist: do not log arbitrary paths, request bodies or responses.
OPERATIONS = {
    "create_student": ("STUDENT_CREATE", "STUDENT", "student_id", "student"),
    "update_student": ("STUDENT_UPDATE", "STUDENT", "student_id", "student"),
    "delete_student": ("STUDENT_DELETE", "STUDENT", "student_id", "student"),
    "create_subject": ("SUBJECT_CREATE", "SUBJECT", "subject_id", "subject"),
    "update_subject": ("SUBJECT_UPDATE", "SUBJECT", "subject_id", "subject"),
    "delete_subject": ("SUBJECT_DELETE", "SUBJECT", "subject_id", "subject"),
    "enroll_student_to_subject": ("ENROLLMENT_CREATE", "ENROLLMENT", None, None),
    "unenroll_student_from_subject": ("ENROLLMENT_DELETE", "ENROLLMENT", None, None),
    "record_attendance": ("ATTENDANCE_RECORD", "CHECKIN", "checkin_id", "checkin"),
    "record_attendance_face": ("ATTENDANCE_FACE", "CHECKIN", "checkin_id", "checkin"),
    "identify_attendance_face": ("ATTENDANCE_IDENTIFY", "CHECKIN", "checkin_id", "checkin"),
    "auth_register": ("ADMIN_CREATE", "ADMIN", "admin_id", "admin"),
    "delete_checkin": ("CHECKIN_DELETE", "CHECKIN", "checkin_id", None),
}


def _identifier(value):
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        value = str(value).strip()
        if value and len(value) <= 255 and not any(ord(c) < 32 for c in value):
            return value
    return None


def _object(value):
    return value if isinstance(value, dict) else {}


def _target(name, response, successful):
    _, target_type, key, nested = OPERATIONS[name]
    path = request.view_args or {}
    # Failed requests have no committed object. Only known identifier fields
    # are used; never persist error messages, photos, passwords or tokens.
    body = _object(response.get_json(silent=True)) if successful and response.is_json else {}
    source = (_object(request.get_json(silent=True)) if request.is_json
              else request.form if request.mimetype in ("multipart/form-data", "application/x-www-form-urlencoded") else {})
    if target_type == "ENROLLMENT":
        subject = _identifier(path.get("subject_id"))
        student = _identifier(path.get("student_id") or body.get("student_id") or source.get("student_id"))
        pair = _identifier(f"{subject}/{student}") if subject and student else None
        return ("ENROLLMENT", pair) if pair else ("SUBJECT", subject or "UNKNOWN")
    object_id = _identifier(path.get(key) or _object(body.get(nested)).get(key) or body.get(key))
    if object_id:
        return target_type, object_id
    if target_type == "CHECKIN":
        # A failed recognition may only know the course, not the student.
        return "SUBJECT", _identifier(source.get("subject_id")) or "UNKNOWN"
    if name != "auth_register":
        object_id = _identifier(source.get(key))
    return target_type, object_id or "UNKNOWN"


def record_legacy_audit(response):
    """Supplement only the listed legacy endpoints; keep original responses."""
    blueprint = request.blueprint
    name = (request.endpoint or "").rsplit(".", 1)[-1]
    if (blueprint not in ("api_v1", "api_root", "checkins", "checkins_root")
            or name not in OPERATIONS):
        return response
    try:
        actor_id = getattr(g, "audit_actor_id", None)
        if not actor_id:
            actor_id = getattr(getattr(g, "current_admin", None), "admin_id", None)
        if not actor_id:  # Do not attribute anonymous/invalid tokens to an account.
            return response
        successful = 200 <= response.status_code < 300
        target_type, target_id = _target(name, response, successful)
        # A separate transaction must not commit/rollback uncommitted legacy changes.
        with db.engine.begin() as connection:
            connection.execute(AuditEvent.__table__.insert().values(
                event_id=str(uuid4()), request_id=str(uuid4()),
                actor_type="ADMIN", actor_id=actor_id,
                action=OPERATIONS[name][0], target_type=target_type,
                target_id=target_id, result="SUCCESS" if successful else "FAILURE",
                occurred_at=datetime.utcnow(),
            ))
    except Exception:
        # Older unmigrated instances or a DB outage must not turn a previously
        # committed mutation into an HTTP failure; do not log request data.
        current_app.logger.warning("Legacy audit write failed", exc_info=False)
    return response


@audit_bp.get("/audit-events")
@require_auth
def list_audit_events():
    if g.current_admin.role != "SUPER_ADMIN":
        return error_response("FORBIDDEN", "Chỉ SUPER_ADMIN được xem nhật ký toàn hệ thống.", 403)

    limit, offset, error = _parse_pagination(reject_over_max=True)
    if error is not None:
        return error
    query = AuditEvent.query
    for key, max_length in (("actor_type", 16), ("actor_id", 255), ("action", 64),
                            ("target_type", 32), ("target_id", 255), ("result", 16)):
        value = request.args.get(key)
        if value is not None:
            value = value.strip()
            if not value or len(value) > max_length:
                return error_response("VALIDATION_ERROR", f"{key} không hợp lệ.", 422)
            if key in ("actor_type", "result"):
                value = value.upper()
                if value not in (("ADMIN", "STUDENT", "SYSTEM") if key == "actor_type"
                                 else ("SUCCESS", "FAILURE")):
                    return error_response("VALIDATION_ERROR", f"{key} không hợp lệ.", 422)
            query = query.filter(getattr(AuditEvent, key) == value)

    # UTC calendar days, inclusive of date_to (exclusive next midnight in SQL).
    try:
        bounds = []
        for key in ("date_from", "date_to"):
            raw = request.args.get(key)
            day = datetime.strptime(raw, "%Y-%m-%d") if raw is not None else None
            if day is not None and day.strftime("%Y-%m-%d") != raw:
                raise ValueError
            bounds.append(day)
        start, end = bounds
        if start and end and start > end:
            raise ValueError
        if start:
            query = query.filter(AuditEvent.occurred_at >= start)
        if end:
            query = query.filter(AuditEvent.occurred_at < end + timedelta(days=1))
    except (ValueError, OverflowError):
        return error_response("VALIDATION_ERROR", "Khoảng ngày phải theo YYYY-MM-DD và hợp lệ.", 422)

    total = query.count()
    rows = query.order_by(AuditEvent.occurred_at.desc(), AuditEvent.event_id.desc()).offset(offset).limit(limit).all()
    items = [{
        "event_id": row.event_id, "request_id": row.request_id,
        "actor_type": row.actor_type, "actor_id": row.actor_id,
        "action": row.action, "target_type": row.target_type,
        "target_id": row.target_id, "result": row.result,
        "occurred_at": row.occurred_at.isoformat(timespec="microseconds") + "Z",
    } for row in rows]
    response = jsonify(items=items, total=total, count=len(items), limit=limit, offset=offset)
    response.headers["Cache-Control"] = "no-store"
    return response
