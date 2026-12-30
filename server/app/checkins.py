import re
from datetime import datetime, date, time, timedelta, timezone
from functools import wraps
from types import SimpleNamespace

from flask import Blueprint, g, jsonify, request
from sqlalchemy import String, Text, and_, func

from app import db
from app.auth import decode_jwt_token, extract_bearer_token
from app.models import CheckinHistory, Enrollment, Student, Subject

bp = Blueprint("checkins", __name__)

MAX_LIMIT = 500
SORT_FIELDS = {
    "checkin_date": CheckinHistory.checkin_date,
    "checkin_time": CheckinHistory.checkin_time,
    "updated_at": CheckinHistory.updated_at,
}

_DATE_COL_IS_TEXT = isinstance(CheckinHistory.__table__.c.checkin_date.type, (String, Text))



def api_error(status, code, message, details=None):
    """Cùng định dạng với error_response() trong routes.py: {"error": {"code", "message"}}."""
    body = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return jsonify(body), status


def jwt_required():
    """Xác thực giống /auth/me: đọc Bearer token, giải mã access token, lưu admin vào g."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            token = extract_bearer_token()
            if not token:
                return api_error(401, "MISSING_TOKEN",
                                 "Thiếu token xác thực trong header Authorization (Bearer <token>).")
            try:
                payload = decode_jwt_token(token, expected_type="access")
            except ValueError as exc:
                return api_error(401, "INVALID_TOKEN", str(exc))

            if (payload.get("principal_type") not in (None, "admin")
                or payload.get("role") not in ("ADMIN", "SUPER_ADMIN")
            ):
                return api_error(
                    403,
                    "FORBIDDEN",
                    "Yêu cầu tài khoản quản trị viên.",
                )
            admin_id = payload.get("sub") or payload.get("admin_id")
            if not admin_id:
                return api_error(401, "INVALID_TOKEN", "Token không chứa mã admin.")
            from app.models import Admin
            admin = Admin.query.filter_by(admin_id=admin_id, deleted_at=None).first()
            if admin is None:
                return api_error(401, "UNAUTHORIZED", "Tài khoản không tồn tại hoặc đã bị xóa.")
            if not admin.is_active:
                return api_error(401, "ACCOUNT_DISABLED", "Tài khoản quản trị viên đã bị vô hiệu hóa.")
            if admin.role != payload.get("role") or admin.role not in ("ADMIN", "SUPER_ADMIN"):
                return api_error(401, "INVALID_TOKEN", "Quyền tài khoản đã thay đổi.")
            g.current_admin = admin
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def current_admin():
    return g.current_admin



def _now():
    """Thời gian UTC, không có múi giờ: khớp db.DateTime + datetime.utcnow của SyncMetadataMixin."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _fmt(value):
    """JSON: date-time ISO-8601 UTC, ngày YYYY-MM-DD, giờ HH:MM:SS."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, time):
        return value.strftime("%H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _checkin_json(c, student_name):
    return {
        "checkin_id": c.checkin_id,
        "student_id": c.student_id,
        "subject_id": c.subject_id,
        "student_name": student_name,
        "checkin_time": _fmt(c.checkin_time),
        "checkin_date": _fmt(c.checkin_date),
        "uuid": str(c.uuid) if c.uuid is not None else None,
        "updated_at": _fmt(c.updated_at),
        "deleted_at": _fmt(c.deleted_at),
        "seq": c.seq,
    }


def _int_arg(name, default, lo, hi=None):
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"Tham số '{name}' phải là số nguyên.")
    value = max(value, lo)
    return min(value, hi) if hi is not None else value


def _date_arg(name):
    """Đọc YYYY-MM-DD; trả về đúng kiểu của cột checkin_date (chuỗi ISO hoặc date)."""
    raw = request.args.get(name)
    if not raw:
        return None
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"Tham số '{name}' phải có dạng YYYY-MM-DD.")
    return parsed.isoformat() if _DATE_COL_IS_TEXT else parsed


def _date_range():
    d_from, d_to = _date_arg("date_from"), _date_arg("date_to")
    if d_from is not None and d_to is not None and d_from > d_to:
        raise ValueError("'date_from' không được lớn hơn 'date_to'.")
    return d_from, d_to


def _sort_arg():
    raw = request.args.get("sort") or "-checkin_date"
    descending = raw.startswith("-")
    name = raw.lstrip("-")
    if name not in SORT_FIELDS:
        raise ValueError("Tham số 'sort' hợp lệ: checkin_date, checkin_time, updated_at.")
    return name, descending


def _allowed_subject_ids(admin):
    """None = không giới hạn (SUPER_ADMIN). Ngược lại: tập mã môn mà giảng viên này phụ trách.
    Nếu nhóm đã có hàm dùng chung ở task 'Phân quyền', gọi hàm đó thay cho hàm này."""
    if admin.role == "SUPER_ADMIN":
        return None
    rows = (
        db.session.query(Subject.subject_id)
        .filter(Subject.instructor_id == admin.admin_id, Subject.deleted_at.is_(None))
        .all()
    )
    return {r[0] for r in rows}



@bp.get("/checkins")
@jwt_required()
def list_checkins():
    admin = current_admin()
    try:
        limit = _int_arg("limit", 50, 1, MAX_LIMIT)
        offset = _int_arg("offset", 0, 0)
        d_from, d_to = _date_range()
        sort_name, descending = _sort_arg()
    except ValueError as exc:
        return api_error(422, "VALIDATION_ERROR", str(exc))

    subject_id = request.args.get("subject_id") or None
    student_id = request.args.get("student_id") or None

    allowed = _allowed_subject_ids(admin)
    if allowed is not None and subject_id and subject_id not in allowed:
        return api_error(403, "FORBIDDEN", "Bạn không có quyền xem điểm danh của môn này.")

    query = (
        db.session.query(CheckinHistory, Student.full_name)
        .outerjoin(Student, Student.student_id == CheckinHistory.student_id)
        .filter(CheckinHistory.deleted_at.is_(None))
    )
    if allowed is not None:
        if not allowed:  # giảng viên chưa có môn nào
            return jsonify({"items": [], "total": 0, "limit": limit, "offset": offset})
        query = query.filter(CheckinHistory.subject_id.in_(allowed))
    if subject_id:
        query = query.filter(CheckinHistory.subject_id == subject_id)
    if student_id:
        query = query.filter(CheckinHistory.student_id == student_id)
    if d_from is not None:
        query = query.filter(CheckinHistory.checkin_date >= d_from)
    if d_to is not None:
        query = query.filter(CheckinHistory.checkin_date <= d_to)

    total = query.with_entities(func.count(CheckinHistory.checkin_id)).scalar() or 0

    direction = (lambda col: col.desc()) if descending else (lambda col: col.asc())
    order = [direction(SORT_FIELDS[sort_name])]
    if sort_name == "checkin_date":
        order.append(direction(CheckinHistory.checkin_time))
    order.append(direction(CheckinHistory.checkin_id))  # khóa phụ để phân trang ổn định

    rows = query.order_by(*order).limit(limit).offset(offset).all()
    return jsonify({
        "items": [_checkin_json(c, name) for c, name in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    })



@bp.delete("/checkins/<int:checkin_id>")
@jwt_required()
def delete_checkin(checkin_id):
    admin = current_admin()
    checkin = (
        db.session.query(CheckinHistory)
        .filter(CheckinHistory.checkin_id == checkin_id, CheckinHistory.deleted_at.is_(None))
        .first()
    )
    if checkin is None:
        return api_error(404, "NOT_FOUND", "Không tìm thấy lượt điểm danh.")

    allowed = _allowed_subject_ids(admin)
    if allowed is not None and checkin.subject_id not in allowed:
        return api_error(403, "FORBIDDEN", "Bạn không có quyền xóa điểm danh của môn này.")

    # Xóa mềm. Cập nhật cả updated_at: nếu không, app Android đẩy lại bản cũ (cùng updated_at)

    now = _now()
    checkin.deleted_at = now
    checkin.updated_at = now
    db.session.commit()
    return "", 204


def _parse_attendance_date(value):
    if value is None:
        raise ValueError("Ngày không được để trống.")

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    text = str(value).strip()

    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Ngày không hợp lệ: {text}")

def _get_scheduled_session_dates(
    subject,
    date_from=None,
    date_to=None,
    now=None,
    include_ongoing=False,
):
    vn_timezone = timezone(timedelta(hours=7))

    if now is None:
        now = datetime.now(vn_timezone)

    semester_start = _parse_attendance_date(
        subject.semester_start_date
    )

    semester_end = _parse_attendance_date(
        subject.semester_end_date
    )

    if semester_start > semester_end:
        raise ValueError(
            "Ngày bắt đầu học kỳ lớn hơn ngày kết thúc."
        )

    from app.services.group2_attendance_service import schedule
    weekdays, start_time, end_time = schedule(subject.time_slot)

    start_date = semester_start

    end_date = min(
        semester_end,
        now.date(),
    )

    if date_from is not None:
        start_date = max(
            start_date,
            _parse_attendance_date(date_from),
        )

    if date_to is not None:
        end_date = min(
            end_date,
            _parse_attendance_date(date_to),
        )

    if start_date > end_date:
        return set()

    session_dates = set()
    for weekday in weekdays:
        current_date = start_date + timedelta(days=(weekday - start_date.weekday()) % 7)
        while current_date <= end_date:
            session_end = datetime.combine(current_date, end_time, tzinfo=vn_timezone)
            if end_time < start_time:
                session_end += timedelta(days=1)
            if include_ongoing or session_end <= now:
                session_dates.add(current_date)
            current_date += timedelta(days=7)

    return session_dates

@bp.get("/subjects/<subject_id>/attendance-summary")
@jwt_required()
def attendance_summary(subject_id):
    admin = current_admin()
    try:
        d_from, d_to = _date_range()
    except ValueError as exc:
        return api_error(422, "VALIDATION_ERROR", str(exc))

    subject = (
        db.session.query(Subject)
        .filter(Subject.subject_id == subject_id, Subject.deleted_at.is_(None))
        .first()
    )
    if subject is None:
        return api_error(404, "NOT_FOUND", "Không tìm thấy môn học.")
    allowed = _allowed_subject_ids(admin)
    if allowed is not None and subject_id not in allowed:
        return api_error(403, "FORBIDDEN", "Bạn không có quyền xem thống kê của môn này.")

    
    # 1. Xác định các buổi học đã kết thúc và các buổi hợp lệ (kể cả buổi hôm nay chưa kết thúc).
    now = datetime.now(timezone(timedelta(hours=7)))
    from app.class_slots import calendar_data, totals, join_dates
    data = calendar_data(subject)
    # A join date alone does not replace the weekly schedule.
    if not any(data.get(k) for k in ("sessions", "ignored", "excused")):
        data = {}
    if not data and request.headers.get("X-Attendance-Basis") == "recorded":
        data = dict(sessions=[], ignored=[], joined={}, excused={})
    try:
        projection = totals(subject, data, d_from, d_to) if data else None
        joins = {} if projection else join_dates(subject)
        if projection:
            finished_dates = valid_session_dates = set()
        else:
            finished_dates = _get_scheduled_session_dates(
                subject,
                date_from=d_from,
                date_to=d_to,
                now=now,
            )
            valid_session_dates = _get_scheduled_session_dates(
                subject,
                date_from=d_from,
                date_to=d_to,
                now=now,
                include_ongoing=True,
            )
    except ValueError as exc:
        return api_error(
            422,
            "VALIDATION_ERROR",
            str(exc),
        )

    total_sessions = len(finished_dates)

    # 2. Lấy danh sách sinh viên đang ghi danh.
    students = (
        db.session.query(
            Student.student_id,
            Student.full_name,
        )
        .join(
            Enrollment,
            Enrollment.student_id == Student.student_id,
        )
        .filter(
            Enrollment.subject_id == subject_id,
            Enrollment.deleted_at.is_(None),
            Enrollment.enrollment_status == "Enrolled",
            Student.deleted_at.is_(None),
        )
        .distinct()
        .order_by(Student.student_id)
        .all()
    )

    # 3. Lấy lịch sử điểm danh của môn.
    checkins = (
        db.session.query(
            CheckinHistory.student_id,
            CheckinHistory.checkin_date,
        )
        .filter(
            CheckinHistory.subject_id == subject_id,
            CheckinHistory.deleted_at.is_(None),
        )
        .all()
    )

    # 4. Gom các ngày điểm danh hợp lệ theo sinh viên.
    present_dates = {}

    for student_id, checkin_date in checkins:
        try:
            attendance_date = _parse_attendance_date(
                checkin_date
            )
        except ValueError:
            continue

        if attendance_date not in valid_session_dates:
            continue

        present_dates.setdefault(
            student_id, set()
        ).add(attendance_date)

    # 5. Tính thống kê.
    items = []

    if projection:
        total_sessions = projection(None)[0]
    for student_id, full_name in students:
        student_present_dates = present_dates.get(
            student_id, set()
        )
        joined = joins.get(student_id)
        eligible = finished_dates
        if joined:
            eligible = {d for d in eligible if d >= joined}
            student_present_dates = {d for d in student_present_dates if d >= joined}
        present_count = len(student_present_dates)
        absent_count = len(eligible - student_present_dates)
        if projection:
            total, present_count, absent_count = projection(student_id)
        denom = present_count + absent_count
        attendance_rate = (
            round(present_count / denom, 4)
            if denom
            else (None if projection else 0.0)
        )

        items.append({
            **(dict(total_sessions=total, excused_count=total-denom,
                    absence_rate=round(absent_count / total, 4) if total else None) if projection else {}),
            "student_id": student_id,
            "full_name": full_name,
            "present_count": present_count,
            "absent_count": absent_count,
            "attendance_rate": attendance_rate,
        })

    return jsonify({
        "subject_id": subject_id,
        "total_sessions": total_sessions,
        "items": items,
    })
