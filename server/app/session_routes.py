"""Shared authorization and session lookup for the remaining mobile endpoints."""
from functools import wraps
from uuid import uuid4

from flask import g, request

from app import db
from app.models import Admin, AttendanceSession, AuditEvent, Subject
from app.routes import error_response, _get_authenticated_admin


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
