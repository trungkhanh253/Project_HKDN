"""Android projections and supervised attendance operations, outside legacy sync."""
from datetime import date, datetime, timedelta
from uuid import uuid4

import sqlalchemy as sa
from flask import Blueprint, g, jsonify, request
from sqlalchemy.dialects.postgresql import insert

from app import db
from app.collaboration_routes import _open, _receipt, _roster, _save_receipt, _student, _uuid, number, student_endpoint
from app.models import (AttendanceSession, Enrollment, SessionResult, SessionResultEvent,
                        SessionRoster, Student, Subject)
from app.session_policy import validate_correction
from app.session_routes import SessionError, _audit, _body, _course, _session, session_endpoint

mobile = Blueprint("mobile_attendance", __name__)


@mobile.after_request
def private_response(response):
    response.headers["Cache-Control"] = "no-store"
    return response


class JoinDate(db.Model):
    __tablename__ = "mobile_join_dates"
    enrollment_uuid = db.Column(db.String(255), primary_key=True)
    joined_on = db.Column(db.Date)
    version = db.Column(db.Integer, nullable=False)


class TourCompletion(db.Model):
    __tablename__ = "mobile_tour_completion"
    role = db.Column(db.String(16), primary_key=True)
    account = db.Column(db.String(255), primary_key=True)


class SpotCheck(db.Model):
    __tablename__ = "mobile_spot_checks"
    __table_args__ = (
        db.ForeignKeyConstraint(["session_id", "student_id"],
                                ["session_roster.session_id", "session_roster.student_id"],
                                ondelete="CASCADE"),
        db.CheckConstraint("result IN ('PENDING','PRESENT','MISSING')", name="ck_mobile_spot_result"),
    )
    session_id = db.Column(db.String(36), primary_key=True)
    student_id = db.Column(db.String(255), primary_key=True)
    result = db.Column(db.String(10), nullable=False)
    version = db.Column(db.Integer, nullable=False)
    actor_id = db.Column(db.String(255), nullable=False)

    def serialize(self):
        return dict(student_id=self.student_id, result=self.result, version=self.version)


@mobile.get("/dashboard/session-summary")
@session_endpoint
def dashboard_session_summary():
    """Current course scope, with first-opening membership as the denominator."""
    from sqlalchemy import case, func, select, true
    from app.session_reports import STATUSES

    if request.args:
        raise ValueError("Dashboard không nhận bộ lọc từ client.")
    actor = g.current_admin
    global_scope = actor.role == "SUPER_ADMIN"
    scoped = select(AttendanceSession.session_id, AttendanceSession.state,
                    AttendanceSession.opened_at).join(
                        Subject, Subject.subject_id == AttendanceSession.subject_id).where(
                            Subject.deleted_at.is_(None))
    if not global_scope:
        scoped = scoped.where(Subject.instructor_id == actor.admin_id)
    scoped = scoped.cte("scoped_sessions")
    # Both aggregates share one SQL statement/snapshot. Reopening adds no rows.
    lifecycle = select(func.count().label("total_sessions"),
                       func.count(scoped.c.opened_at).label("opened_sessions"),
                       *[func.coalesce(func.sum(case((scoped.c.state == value, 1), else_=0)), 0)
                         .label(value) for value in ("DRAFT", "OPEN", "CLOSED")]).select_from(scoped).subquery()
    status = func.coalesce(SessionResult.status, "UNRECORDED")
    results = select(func.count().label("eligible_entries"),
                     *[func.coalesce(func.sum(case((status == value, 1), else_=0)), 0)
                       .label(value) for value in STATUSES]).select_from(SessionRoster).join(
                           scoped, scoped.c.session_id == SessionRoster.session_id).outerjoin(
                               SessionResult, (SessionResult.session_id == SessionRoster.session_id)
                               & (SessionResult.student_id == SessionRoster.student_id)).where(
                                   scoped.c.opened_at.isnot(None)).subquery()
    row = db.session.execute(select(*lifecycle.c, *results.c).select_from(
        lifecycle.join(results, true()))).mappings().one()
    counts = {value: int(row[value]) for value in STATUSES}
    eligible = int(row["eligible_entries"])
    present = counts["ON_TIME"] + counts["LATE"]
    response = jsonify({"scope": "GLOBAL" if global_scope else "OWNED",
                        "actor_id": actor.admin_id,
                        "total_sessions": int(row["total_sessions"]),
                        "opened_sessions": int(row["opened_sessions"]),
                        "states": {value: int(row[value]) for value in ("DRAFT", "OPEN", "CLOSED")},
                        "denominator": "FIRST_OPEN_ROSTER_ALL_STATUSES",
                        "eligible_entries": eligible, "counts": counts,
                        "present_entries": present,
                        "present_percent": round(100 * present / eligible, 2) if eligible else None})
    response.headers["Cache-Control"] = "no-store"
    return response


def _require_table(model):
    if not sa.inspect(db.session.connection()).has_table(model.__tablename__):
        raise SessionError("MIGRATION_PENDING", "Máy chủ đang cập nhật dữ liệu.", 503)


def _tour(role, account):
    _require_table(TourCompletion)
    if request.method == "PUT":
        if _body({"completed"})["completed"] is not True:
            raise ValueError("completed must be true")
        db.session.execute(insert(TourCompletion).values(role=role, account=account)
                           .on_conflict_do_nothing())
        db.session.commit()
        return jsonify(completed=True)
    return jsonify(completed=db.session.get(TourCompletion, (role, account)) is not None)


@mobile.route("/auth/me/onboarding", methods=["GET", "PUT"])
@session_endpoint
def staff_tour():
    return _tour(g.current_admin.role, g.current_admin.uuid)


@mobile.route("/student/me/onboarding", methods=["GET", "PUT"])
@student_endpoint
def student_tour():
    return _tour("STUDENT", g.current_student_account.account_id)


def _version(row, expected):
    if number(expected) != (row.version if row else 0):
        raise SessionError("VERSION_CONFLICT", "Dữ liệu đã thay đổi. Hãy tải lại.", 409)


@mobile.route("/subjects/<subject_id>/students/<student_id>/join-date", methods=["GET", "PUT"])
@session_endpoint
def enrollment_date(subject_id, student_id):
    subject, actor = _course(subject_id)
    _student(subject_id, student_id)
    _require_table(JoinDate)
    enrollment = db.session.get(Enrollment, (student_id, subject_id))
    row = db.session.get(JoinDate, enrollment.uuid)
    if request.method == "PUT":
        data = _body({"joined_on", "expected_version", "enrollment_uuid"})
        if enrollment.uuid != data["enrollment_uuid"]:
            raise SessionError("ENROLLMENT_CHANGED", "Lượt ghi danh đã thay đổi.", 409)
        _version(row, data["expected_version"])
        value = data["joined_on"]
        if value is not None:
            if not isinstance(value, str) or len(value) != 10 or date.fromisoformat(value).isoformat() != value:
                raise ValueError("Use YYYY-MM-DD or null.")
            value = date.fromisoformat(value)
            if value > (datetime.utcnow() + timedelta(hours=7)).date():
                raise ValueError("Ngày ghi danh không được sau hôm nay.")
        if not row:
            row = JoinDate(enrollment_uuid=enrollment.uuid, version=0)
            db.session.add(row)
        row.joined_on = value
        row.version += 1
        from app.class_slots import ClassSlots
        if sa.inspect(db.session.connection()).has_table(ClassSlots.__tablename__):
            calendar = db.session.get(ClassSlots, subject.uuid)
            if calendar is None:
                calendar = ClassSlots(course=subject.uuid, version=0,
                    data=dict(sessions=[], ignored=[], excused={}, joined={}))
                db.session.add(calendar)
            joined = dict(calendar.data["joined"])
            if value:
                joined[student_id] = value.strftime("%Y%m%d")
            else:
                joined.pop(student_id, None)
            calendar.data = {**calendar.data, "joined": joined}
            calendar.version += 1
        _audit(actor, "JOIN_DATE_SET", "ENROLLMENT", enrollment.uuid)
        db.session.commit()
    return jsonify(student_id=student_id, subject_id=subject.subject_id, enrollment_uuid=enrollment.uuid,
                   joined_on=row.joined_on.isoformat() if row and row.joined_on else None,
                   version=row.version if row else 0)


BASE = "/subjects/<subject_id>/sessions/<session_id>"


@mobile.put(BASE + "/results/<student_id>")
@session_endpoint
def correct_result(subject_id, session_id, student_id):
    data = _body({"event_id", "status", "reason", "expected_version", "expected_session_version"})
    event = _uuid(data["event_id"])
    reason = validate_correction(data)
    _, actor = _course(subject_id)
    session = _session(subject_id, session_id)
    scope = dict(data, student_id=student_id)
    cached = _receipt(event, actor, "MANUAL_RESULT", session_id, scope)
    if cached is not None:
        return jsonify(cached)
    _open(session, data["expected_session_version"])
    _student(subject_id, student_id)
    _roster(session_id, student_id)
    row = db.session.get(SessionResult, (session_id, student_id))
    _version(row, data["expected_version"])
    if not row:
        row = SessionResult(session_id=session_id, student_id=student_id, version=0)
        db.session.add(row)
    before, method = row.status, row.method
    row.status, row.method = data["status"], "MANUAL"
    row.version += 1
    db.session.flush()
    db.session.add(SessionResultEvent(
        event_id=str(uuid4()), session_id=session_id, student_id=student_id,
        actor_id=actor.admin_id, reason=reason, before_status=before, before_method=method,
        after_status=row.status, after_method=row.method, version=row.version))
    result = row.to_dict()
    _audit(actor, "MANUAL_RESULT", "SESSION", session_id)
    _save_receipt(event, actor, "MANUAL_RESULT", session_id, scope, result)
    db.session.commit()
    return jsonify(result)


def _eligible(subject_id, session_id):
    return (db.session.query(SessionResult.student_id)
            .join(Student, Student.student_id == SessionResult.student_id)
            .join(Enrollment, Enrollment.student_id == Student.student_id)
            .filter(SessionResult.session_id == session_id,
                    SessionResult.status.in_(("ON_TIME", "LATE")),
                    Enrollment.subject_id == subject_id, Enrollment.enrollment_status == "Enrolled",
                    Enrollment.deleted_at.is_(None), Student.deleted_at.is_(None)))


@mobile.route(BASE + "/spot-checks", methods=["GET", "POST"])
@session_endpoint
def spot_checks(subject_id, session_id):
    _, actor = _course(subject_id)
    session = _session(subject_id, session_id)
    _require_table(SpotCheck)
    checks = SpotCheck.query.filter_by(session_id=session_id)
    eligible = _eligible(subject_id, session_id)
    if request.method == "GET":
        rows = checks.filter(SpotCheck.student_id.in_(eligible)).order_by(SpotCheck.student_id)
        return jsonify(items=[row.serialize() for row in rows])
    data = _body({"event_id", "count", "expected_session_version"})
    if type(data["count"]) is not int or not 1 <= data["count"] <= 10:
        raise ValueError("count must be 1–10")
    event = _uuid(data["event_id"])
    cached = _receipt(event, actor, "SPOT_DRAW", session_id, data)
    if cached is not None:
        return jsonify(cached)
    _open(session, data["expected_session_version"])
    pool = eligible.filter(~SessionResult.student_id.in_(checks.with_entities(SpotCheck.student_id)))
    rows = [SpotCheck(session_id=session_id, student_id=sid, result="PENDING", version=1,
                      actor_id=actor.admin_id)
            for sid, in pool.order_by(sa.func.random()).limit(data["count"])]
    db.session.add_all(rows)
    result = dict(items=[row.serialize() for row in rows])
    _save_receipt(event, actor, "SPOT_DRAW", session_id, data, result)
    _audit(actor, "SPOT_DRAW", "SESSION", session_id)
    db.session.commit()
    return jsonify(result)


@mobile.put(BASE + "/spot-checks/<student_id>")
@session_endpoint
def mark_check(subject_id, session_id, student_id):
    data = _body({"result", "expected_version", "expected_session_version"})
    if data["result"] not in ("PRESENT", "MISSING"):
        raise ValueError("Invalid spot check result.")
    _, actor = _course(subject_id)
    _open(_session(subject_id, session_id), data["expected_session_version"])
    _student(subject_id, student_id)
    _require_table(SpotCheck)
    row = db.session.get(SpotCheck, (session_id, student_id))
    if not row or not _eligible(subject_id, session_id).filter(SessionResult.student_id == student_id).first():
        raise SessionError("NOT_ELIGIBLE", "Sinh viên không còn trong lượt kiểm tra.", 409)
    _version(row, data["expected_version"])
    row.result = data["result"]
    row.actor_id = actor.admin_id
    row.version += 1
    _audit(actor, "SPOT_MARK", "SESSION", session_id)
    db.session.commit()
    return jsonify(row.serialize())


@mobile.route("/subjects/<subject_id>/attendance-calendar", methods=["GET", "POST"])
@session_endpoint
def save_attendance_calendar(subject_id):
    from app.class_slots import ClassSlots, validate, with_join_dates
    subject, actor = _course(subject_id)
    _require_table(ClassSlots)
    # _course holds the subject row lock through commit, including first creation.
    row = db.session.get(ClassSlots, subject.uuid)
    current = with_join_dates(subject, row.data if row else
                              dict(sessions=[], ignored=[], joined={}, excused={}))
    if request.method == "GET":
        return jsonify(course=subject.uuid, version=row.version if row else 0, data=current)
    body = _body({"course", "version", "data"})
    if body["course"] != subject.uuid:
        raise SessionError("COURSE_CHANGED", "Môn học đã thay đổi.", 409)
    version = body["version"]
    if type(version) is not int or version < 0:
        raise ValueError("Phiên bản lịch phải là số nguyên không âm.")
    data = body["data"]
    validate(data)
    if row and current == data and version <= row.version:
        return jsonify(version=row.version)
    if version != (row.version if row else 0):
        raise SessionError("STALE_CALENDAR", "Lịch trên máy chủ đã thay đổi.", 409)
    changed = {sid for sid in current["joined"].keys() | data["joined"].keys()
               if current["joined"].get(sid) != data["joined"].get(sid)}
    if changed:
        _require_table(JoinDate)
        members = Enrollment.query.filter(Enrollment.subject_id == subject_id,
            Enrollment.student_id.in_(changed), Enrollment.deleted_at.is_(None),
            Enrollment.enrollment_status == "Enrolled").all()
        if len(members) != len(changed):
            raise SessionError("ENROLLMENT_CHANGED", "Danh sách lớp đã thay đổi.", 409)
        for member in members:
            key = data["joined"].get(member.student_id)
            day = datetime.strptime(key, "%Y%m%d").date() if key else None
            if day and day > (datetime.utcnow() + timedelta(hours=7)).date():
                raise ValueError("Ngày ghi danh không được sau hôm nay.")
            entry = db.session.get(JoinDate, member.uuid)
            if not entry:
                entry = JoinDate(enrollment_uuid=member.uuid, version=0)
                db.session.add(entry)
            entry.joined_on = day
            entry.version += 1
    if not row:
        row = ClassSlots(course=subject.uuid, version=0)
        db.session.add(row)
    row.data = data
    row.version += 1
    _audit(actor, "ATTENDANCE_CALENDAR", "SUBJECT", subject_id)
    db.session.commit()
    return jsonify(version=row.version)
