"""Thống kê điểm danh từ danh sách lớp chốt lần mở đầu (phục vụ GET /api/v1/student/me/sessions)."""
from sqlalchemy import case, func

from app import db
from app.models import AttendanceSession, SessionResult, SessionRoster

STATUSES = ("ON_TIME", "LATE", "ABSENT", "EXCUSED", "UNRECORDED")


def report_query(subject_id=None):
    status = func.coalesce(SessionResult.status, "UNRECORDED")
    query = (
        db.session.query(
            SessionRoster.student_id,
            func.count().label("eligible_sessions"),
            *[func.sum(case((status == value, 1), else_=0)).label(value) for value in STATUSES],
        )
        .join(AttendanceSession, AttendanceSession.session_id == SessionRoster.session_id)
        .outerjoin(
            SessionResult,
            (SessionResult.session_id == SessionRoster.session_id)
            & (SessionResult.student_id == SessionRoster.student_id),
        )
        .filter(AttendanceSession.opened_at.isnot(None))
        .group_by(SessionRoster.student_id)
    )
    if subject_id is not None:
        query = query.filter(AttendanceSession.subject_id == subject_id)
    return query


def report_row(row):
    counts = {value: int(getattr(row, value)) for value in STATUSES}
    eligible = int(row.eligible_sessions)
    present = counts["ON_TIME"] + counts["LATE"]
    return {
        "student_id": row.student_id,
        "eligible_sessions": eligible,
        "counts": counts,
        "present_sessions": present,
        "present_percent": round(100 * present / eligible, 2) if eligible else None,
    }
