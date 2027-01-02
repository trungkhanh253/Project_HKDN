"""Shared roster checks and replay protection for mobile actions."""
import hashlib
import json
from functools import wraps
from uuid import UUID

import sqlalchemy as sa

from app import db
from app.collaboration_models import CollaborationReceipt
from app.models import Enrollment, SessionRoster, Student
from app.routes import error_response
from app.session_routes import SessionError
from app.student_routes import require_student


def _uuid(value):
    try:
        if not isinstance(value, str) or len(value) != 36:
            raise ValueError

        return str(UUID(value))

    except (ValueError, TypeError, AttributeError):
        raise ValueError(
            "Invalid operation identifier"
        ) from None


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


def student_endpoint(view):
    @wraps(view)
    @require_student
    def wrapped(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except (ValueError, SessionError) as exc:
            db.session.rollback()
            return error_response(
                exc.code if isinstance(exc, SessionError) else "VALIDATION_ERROR",
                exc.message if isinstance(exc, SessionError) else str(exc),
                exc.status if isinstance(exc, SessionError) else 422,
            )

    return wrapped
