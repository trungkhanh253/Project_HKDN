"""Shared teacher-entered sessions, exemptions and attendance boundaries."""
from datetime import datetime
import sqlalchemy as sa
from app import db


class ClassSlots(db.Model):
    __tablename__ = "mobile_class_slots"
    course = db.Column(db.String(255), primary_key=True)
    data = db.Column(db.JSON, nullable=False)
    version = db.Column(db.Integer, nullable=False)


def calendar_data(subject):
    if not subject or not getattr(subject, "uuid", None):
        return {}
    if not sa.inspect(db.session.connection()).has_table(ClassSlots.__tablename__):
        return {}
    row = db.session.get(ClassSlots, subject.uuid)
    return row.data if row else {}


def overnight_limit(subject, day):
    """Last next-day minute belonging to this scheduled class (VN time)."""
    from app.services.group2_attendance_service import schedule
    from datetime import timedelta
    try:
        days, start, end = schedule(getattr(subject, "time_slot", None))
    except ValueError:
        return ""
    if day.weekday() in days and end < start:
        return (datetime.combine(day, end) + timedelta(minutes=15)).strftime("%H:%M")
    return ""


def _order(clock, limit):
    minute = (clock or "")[:5]
    return ("1" if minute and minute <= limit else "0") + minute


def bounds(data, day, clock, limit=""):
    starts = [s[9:] for s in data.get("sessions", []) if s.startswith(day + " ")]
    rank = lambda value: _order(value, limit)
    now = rank(clock)
    return (max((s for s in starts if rank(s) <= now), key=rank, default=""),
            min((s for s in starts if rank(s) > now), key=rank, default=""))


def scoped(query, data, day, clock, subject=None):
    from app.models import CheckinHistory
    limit = overnight_limit(subject, day)
    first, last = bounds(data, day.strftime("%Y%m%d"), clock, limit)
    minute = sa.func.substr(sa.func.coalesce(CheckinHistory.checkin_time, ""), 1, 5)
    rank = sa.case((sa.and_(minute != "", minute <= limit), "1"), else_="0") + minute
    if first:
        query = query.filter(rank >= _order(first, limit))
    if last:
        query = query.filter(rank < _order(last, limit))
    return query


def slot(data, day, clock, subject=None):
    key = day.strftime("%Y%m%d")
    first, _ = bounds(data, key, clock, overnight_limit(subject, day))
    return key + (" " + first if first else "")


def adjusted(data, student, observed, present, lower="", upper="99999999"):
    sessions = (set(data["sessions"]) | observed) - set(data["ignored"])
    start = max(lower, data["joined"].get(student, ""))
    sessions = {s for s in sessions if start <= s[:8] <= upper}
    excused = set(data["excused"].get(student, []))
    return len(sessions), len(sessions & present), len(sessions - present - excused)


def validate(data):
    if not isinstance(data, dict) or set(data) != {"sessions", "ignored", "excused", "joined"}:
        raise ValueError("Lịch không hợp lệ")
    def dates(values):
        if not isinstance(values, list) or len(values) > 1000:
            raise ValueError("Danh sách ca không hợp lệ")
        for key in values:
            if not isinstance(key, str) or len(key) not in (8, 14):
                raise ValueError("Ca không hợp lệ")
            fmt = "%Y%m%d" if len(key) == 8 else "%Y%m%d %H:%M"
            if datetime.strptime(key, fmt).strftime(fmt) != key:
                raise ValueError("Ngày không hợp lệ")
    dates(data["sessions"])
    dates(data["ignored"])
    if not isinstance(data["excused"], dict) or not isinstance(data["joined"], dict):
        raise ValueError("Danh sách sinh viên không hợp lệ")
    for values in data["excused"].values():
        dates(values)
    for key in data["joined"].values():
        dates([key])
        if len(key) != 8:
            raise ValueError("Ngày ghi danh không hợp lệ")


def totals(subject, data, lower=None, upper=None):
    from app.models import CheckinHistory
    from app.checkins import _parse_attendance_date
    data = with_join_dates(subject, data)
    observed, by_student = set(), {}
    records = db.session.query(CheckinHistory.student_id, CheckinHistory.checkin_date,
                               CheckinHistory.checkin_time).filter_by(subject_id=subject.subject_id, deleted_at=None)
    for student, date, clock in records:
        try:
            key = slot(data, _parse_attendance_date(date), clock, subject)
        except (TypeError, ValueError):
            continue
        observed.add(key)
        by_student.setdefault(student, set()).add(key)
    begin, end = "", "99999999"
    if subject.semester_start_date and subject.semester_end_date:
        begin = _parse_attendance_date(subject.semester_start_date).strftime("%Y%m%d")
        end = _parse_attendance_date(subject.semester_end_date).strftime("%Y%m%d")
    if lower:
        begin = max(begin, _parse_attendance_date(lower).strftime("%Y%m%d"))
    if upper:
        end = min(end, _parse_attendance_date(upper).strftime("%Y%m%d"))
    return lambda sid: adjusted(data, sid, observed, by_student.get(sid, set()), begin, end)


def join_dates(subject):
    """Read dates for the current enrollment, including pre-calendar API writes."""
    from app.mobile_routes import JoinDate
    from app.models import Enrollment
    if not sa.inspect(db.session.connection()).has_table(JoinDate.__tablename__):
        return {}
    return dict(db.session.query(Enrollment.student_id, JoinDate.joined_on)
                .join(JoinDate, JoinDate.enrollment_uuid == Enrollment.uuid)
                .filter(Enrollment.subject_id == subject.subject_id, Enrollment.deleted_at.is_(None)).all())


def with_join_dates(subject, data):
    joined = dict(data.get("joined", {}))
    for sid, day in join_dates(subject).items():
        if day:
            joined[sid] = day.strftime("%Y%m%d")
        else:
            joined.pop(sid, None)
    return {**data, "joined": joined}
