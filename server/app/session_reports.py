"""Counts from first-opening rosters, shared by JSON and CSV projections."""
from datetime import date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import case, func

from app import db
from app.models import AttendanceSession, SessionRoster, SessionResult, Subject

STATUSES = ("ON_TIME", "LATE", "ABSENT", "EXCUSED", "UNRECORDED")


def parse_report_dates(args, pagination=False):
    """Inclusive UTC calendar dates of scheduled start, shared by both exports."""
    allowed = {"date_from", "date_to", "student_id", "session_id"} | ({"page", "page_size"} if pagination else set())
    if set(args) - allowed or any(len(args.getlist(key)) != 1 for key in args):
        raise ValueError("Unsupported or repeated report parameter.")
    dates = {}
    for key in ("date_from", "date_to"):
        if key in args:
            try:
                value = date.fromisoformat(args[key])
                if value.isoformat() != args[key]:
                    raise ValueError()
                dates[key] = value
            except ValueError:
                raise ValueError("Report dates must use YYYY-MM-DD.") from None
    if dates.get("date_from", date.min) > dates.get("date_to", date.max):
        raise ValueError("Report start date must not follow end date.")
    if "student_id" in args:
        value = args["student_id"]
        if not value.strip() or len(value) > 255 or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Invalid report student identifier.")
        dates["student_id"] = value
    if "session_id" in args:
        try:
            value = str(UUID(args["session_id"]))
            if value != args["session_id"]:
                raise ValueError()
        except ValueError:
            raise ValueError("Report session identifier must be a canonical UUID.") from None
        dates["session_id"] = value
    return dates


def filter_report_sessions(query, subject_id, dates=None):
    query = query.filter(AttendanceSession.opened_at.isnot(None))
    if subject_id is not None:
        query = query.filter(AttendanceSession.subject_id == subject_id)
    dates = dates or {}
    if "session_id" in dates:
        query = query.filter(AttendanceSession.session_id == dates["session_id"])
    if "date_from" in dates:
        query = query.filter(AttendanceSession.starts_at >= datetime.combine(dates["date_from"], time.min))
    if "date_to" in dates:
        # Avoid overflow at date.max while retaining an inclusive final day.
        end = dates["date_to"]
        if end < date.max:
            query = query.filter(AttendanceSession.starts_at < datetime.combine(end + timedelta(days=1), time.min))
    return query


def report_query(subject_id=None, dates=None):
    status = func.coalesce(SessionResult.status, "UNRECORDED")
    query = db.session.query(
        SessionRoster.student_id,
        func.count().label("eligible_sessions"),
        *[func.sum(case((status == value, 1), else_=0)).label(value) for value in STATUSES],
    ).join(AttendanceSession, AttendanceSession.session_id == SessionRoster.session_id).outerjoin(
        SessionResult, (SessionResult.session_id == SessionRoster.session_id)
        & (SessionResult.student_id == SessionRoster.student_id)).group_by(SessionRoster.student_id)
    query = filter_report_sessions(query, subject_id, dates)
    if dates and "student_id" in dates:
        query = query.filter(SessionRoster.student_id == dates["student_id"])
    return query


def report_row(row):
    counts = {value: int(getattr(row, value)) for value in STATUSES}
    eligible = int(row.eligible_sessions)
    return {"student_id": row.student_id, "eligible_sessions": eligible, "counts": counts,
            "present_sessions": counts["ON_TIME"] + counts["LATE"],
            "present_percent": round(100 * (counts["ON_TIME"] + counts["LATE"]) / eligible, 2)
            if eligible else None}


def opened_count(subject_id, dates=None):
    return filter_report_sessions(AttendanceSession.query, subject_id, dates).count()


def teacher_report_query(teacher_id, dates):
    """Current assignment, not a claim about the teacher at first opening."""
    return report_query(None, dates).join(
        Subject, Subject.subject_id == AttendanceSession.subject_id).filter(
            Subject.deleted_at.is_(None), Subject.instructor_id == teacher_id)


def teacher_opened_count(teacher_id, dates):
    return filter_report_sessions(AttendanceSession.query, None, dates).join(
        Subject, Subject.subject_id == AttendanceSession.subject_id).filter(
            Subject.deleted_at.is_(None), Subject.instructor_id == teacher_id).count()


def csv_cell(value):
    """Treat identifiers as data even when opened in spreadsheet software."""
    text = str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")) else text
