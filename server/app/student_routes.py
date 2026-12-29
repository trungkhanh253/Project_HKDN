
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import wraps
from uuid import uuid4
import re
import secrets
import sqlalchemy as sa
from flask import Blueprint, g, jsonify, request
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError
from app.routes import _get_authenticated_admin
from app import db

from app.auth import (
    decode_jwt_token,
    extract_bearer_token,
    hash_password,
    valid_student_session,
    verify_password,
)

from app.models import (
    Admin,
    AuditEvent,
    CheckinHistory,
    Enrollment,
    Student,
    StudentAccount,
    Subject,
)

from app.routes import error_response
from app.services.email_service import (
    send_student_account_email,
    EmailNotConfiguredError,
)


student_bp = Blueprint(
    "student_self",
    __name__,
)


@student_bp.after_request
def prevent_student_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def require_super_admin(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        admin, error = _get_authenticated_admin()

        if error is not None:
            return error

        if admin.role != "SUPER_ADMIN":
            return error_response(
                "FORBIDDEN",
                "Chỉ Super Admin được quản lý tài khoản sinh viên.",
                403,
            )

        g.current_admin = admin

        return view(*args, **kwargs)

    return wrapped


def _locked_account_target(student_id, *, auto_subject_id=None):
    admin_id = g.current_admin.admin_id

    db.session.execute(
        sa.text("SELECT pg_advisory_xact_lock(78112601)")
    )

    admin = (
        Admin.query
        .filter_by(admin_id=admin_id)
        .populate_existing()
        .with_for_update()
        .first()
    )

    allowed = (
        admin is not None
        and admin.deleted_at is None
        and admin.role == "SUPER_ADMIN"
    )

    if (
        not allowed
        and admin is not None
        and admin.deleted_at is None
        and auto_subject_id is not None
    ):
        subject = Subject.query.filter_by(
            subject_id=auto_subject_id,
            instructor_id=admin.admin_id,
            deleted_at=None,
        ).with_for_update().first()

        allowed = (
            subject is not None
            and _enrolled(auto_subject_id)
            .filter(Student.student_id == student_id)
            .first() is not None
        )

    if not allowed:
        db.session.rollback()

        return None, None, error_response(
            "FORBIDDEN",
            "Tài khoản không còn quyền thực hiện thao tác.",
            403,
        )

    student = (
        Student.query
        .filter_by(student_id=student_id)
        .populate_existing()
        .with_for_update()
        .first()
    )

    if student is None or student.deleted_at is not None:
        db.session.rollback()

        return None, None, error_response(
            "NOT_FOUND",
            "Không tìm thấy sinh viên đang hoạt động.",
            404,
        )

    account = (
        StudentAccount.query
        .filter_by(student_id=student_id)
        .populate_existing()
        .with_for_update(of=StudentAccount)
        .first()
    )

    return student, account, None



def _account_projection(student_id, account):
    if account is None:
        status = "NONE"
    elif account.deleted_at is None:
        status = "ACTIVE"
    else:
        status = "DISABLED"

    return {
        "student_id": student_id,
        "email": account.email if account else None,
        "status": status,
    }


def _login_email(value):
    if isinstance(value, str):
        email = value.strip().lower()
        if len(email) <= 255 and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            return email
    return None


def _account_password_data(create):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return None, error_response(
            "INVALID_JSON",
            "Body phải là JSON object.",
            400,
        )

    expected = (
        {"email", "password"}
        if create
        else {"password"}
    )

    password = data.get("password")

    if (
        set(data) != expected
        or not isinstance(password, str)
        or password != password.strip()
        or not 6 <= len(password) <= 128
    ):
        return None, error_response(
            "VALIDATION_ERROR",
            "Mật khẩu phải từ 6 đến 128 ký tự, không có khoảng trắng ở đầu hoặc cuối."
            " Không được gửi trường khác.",
            422,
        )

    if create:
        email = _login_email(data.get("email"))
        if not email:
            return None, error_response(
                "VALIDATION_ERROR",
                "Email đăng nhập không hợp lệ.",
                422,
            )

        data = {
            **data,
            "email": email,
        }

    return data, None



def require_student(view):
    @wraps(view)
    def wrapped(*args, **kwargs):

        token = extract_bearer_token()

        if not token:
            return error_response(
                "MISSING_TOKEN",
                "Thiếu access token.",
                401,
            )

        try:
            payload = decode_jwt_token(
                token,
                expected_type="access",
            )

        except ValueError:
            return error_response(
                "INVALID_TOKEN",
                "Token không hợp lệ.",
                401,
            )

        except RedisError:
            return error_response(
                "AUTH_SERVICE_UNAVAILABLE",
                "Dịch vụ xác thực tạm thời không khả dụng.",
                503,
            )

        if (
            payload.get("principal_type") != "student"
            or payload.get("role") != "STUDENT"
        ):
            return error_response(
                "FORBIDDEN",
                "Yêu cầu tài khoản Student.",
                403,
            )

        account = db.session.get(
            StudentAccount,
            payload.get("sub"),
        )

        if not valid_student_session(
            payload, account
        ):
            return error_response(
                "INVALID_TOKEN",
                "Phiên đã hết hiệu lực. Vui lòng đăng nhập lại.",
                401,
            )

        g.current_student_account = account
        g.student_token_payload = payload

        return view(*args, **kwargs)

    return wrapped


def _page(query, project):
    try:
        limit = int(request.args.get("limit", "50"))
        offset = int(request.args.get("offset", "0"))
        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError()
    except ValueError:
        return error_response(
            "VALIDATION_ERROR",
            "Tham số phân trang limit (1–100) hoặc offset (>= 0) không hợp lệ.",
            422,
        )

    total = query.count()

    items = [
        project(row)
        for row in query.offset(offset).limit(limit).all()
    ]

    return jsonify({
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    })


@student_bp.get("/student/me")
@require_student
def student_profile():

    account = g.current_student_account
    student = account.student

    return jsonify({
        "student": {
            "student_id": student.student_id,
            "full_name": student.full_name,
            "email": student.email,
            "phone": student.phone,
            "class_name": student.class_name,
            "login_email": account.email,
            "iris_status": "UNAVAILABLE",
            "must_change_password": bool(account.must_change_password),
        }
    }), 200


@student_bp.get("/students/<student_id>/account")
@require_super_admin
def student_account_status(student_id):
    student, account, error = _locked_account_target(
        student_id
    )

    if error is not None:
        return error

    response = _account_projection(
        student.student_id,
        account,
    )

    db.session.rollback()

    return jsonify({
        "account": response
    }), 200



@student_bp.post("/students/<student_id>/account")
@require_super_admin
def provision_student_account(student_id):
    data, error = _account_password_data(True)

    if error is not None:
        return error

    result, error = _provision_account(student_id, data=data)
    if error is not None:
        return error
    return jsonify(account=result), 201


def _reserved_emails(emails):
    # Include disabled accounts and all identifiers accepted by admin login.
    identifiers = (
        sa.func.lower(Admin.email), Admin.admin_id, Admin.admin_code,
        sa.func.lower(StudentAccount.email),
    )
    return set(db.session.scalars(sa.union(*(
        sa.select(column).where(column.in_(emails)) for column in identifiers
    ))))


def _enrolled(subject_id):
    return (
        db.session.query(Student.student_id, Student.full_name, Student.email)
        .join(Enrollment, Enrollment.student_id == Student.student_id)
        .join(Subject, Subject.subject_id == Enrollment.subject_id)
        .filter(
            Subject.subject_id == subject_id,
            Subject.deleted_at.is_(None),
            Student.deleted_at.is_(None),
            Enrollment.deleted_at.is_(None),
            Enrollment.enrollment_status == "Enrolled",
        )
    )


def _provision_account(
    student_id,
    *,
    data=None,
    subject_id=None,
    auto_subject_id=None,
):
    """One transaction per student. Only bulk callers receive a generated password."""
    bulk = subject_id is not None

    def skip(reason):
        db.session.rollback()
        if bulk:
            return {"student_id": student_id, "reason": reason}, None
        return None, error_response(
            "ACCOUNT_CONFLICT",
            "Sinh viên hoặc email đã có tài khoản. "
            "Không thay đổi tài khoản hiện có.",
            409,
        )

    student, account, error = _locked_account_target(
        student_id,
        auto_subject_id=auto_subject_id,
    )
    if error is not None:
        if bulk:
            return skip("FORBIDDEN" if error[1] == 403 else "NOT_ENROLLED")
        return None, error

    if bulk:
        roster = _enrolled(subject_id)
        if not roster.filter(Student.student_id == student_id).with_for_update(of=Enrollment).first():
            return skip("NOT_ENROLLED")

    if account is not None:
        return skip("ACCOUNT_EXISTS")

    email = _login_email(student.email) if bulk else data["email"]
    if not email:
        return skip("NO_EMAIL")
    if bulk:
        # Compare against the entire class even for a single selected student.
        others = roster.filter(Student.student_id != student_id).with_entities(Student.email)
        if any(_login_email(row.email) == email for row in others):
            return skip("EMAIL_TAKEN")
    if _reserved_emails([email]):
        return skip("EMAIL_TAKEN")

    if bulk:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
        password = "".join(secrets.choice(alphabet) for _ in range(10))
    else:
        password = data["password"]

    full_name = student.full_name
    account = StudentAccount(
        student_id=student_id,
        email=email,
        password=hash_password(password),
        must_change_password=True,
    )

    db.session.add(account)

    db.session.add(
        AuditEvent(
            request_id=str(uuid4()),
            actor_type="ADMIN",
            actor_id=g.current_admin.admin_id,
            action="STUDENT_ACCOUNT_CREATE",
            target_type="STUDENT",
            target_id=student.student_id,
            result="SUCCESS",
        )
    )

    result = (
        dict(student_id=student_id, full_name=student.full_name,
             email=email, temporary_password=password)
        if bulk else _account_projection(student_id, account)
    )
    
    try:
        db.session.commit()
    except IntegrityError:
        return skip("EMAIL_TAKEN")

    # Gửi thông tin tài khoản sau khi lưu thành công.
    try:
        send_student_account_email(
            email,
            full_name,
            password,
        )
    except EmailNotConfiguredError:
        result["email_status"] = "failed"
        if auto_subject_id is not None or data and data.get("automatic"):
            result["email_status"] = "not_configured"

    except Exception:
        result["email_status"] = "failed"

    else:
        result["email_status"] = "sent"

    return result, None



@student_bp.get("/subjects/<subject_id>/student-accounts")
@require_super_admin
def class_account_status(subject_id):
    if not Subject.query.filter_by(subject_id=subject_id, deleted_at=None).first():
        return error_response("NOT_FOUND", "Không tìm thấy môn học.", 404)

    rows = (
        _enrolled(subject_id)
        .outerjoin(StudentAccount, StudentAccount.student_id == Student.student_id)
        .add_columns(StudentAccount.account_id)
        .order_by(Student.student_id).all()
    )
    counts = Counter(_login_email(row.email) for row in rows)
    reserved = _reserved_emails(set(counts) - {None})
    missing = []
    for row in rows:
        if row.account_id is not None:
            continue
        email = _login_email(row.email)
        problem = None
        if not email:
            problem = "NO_EMAIL"
        elif counts[email] > 1 or email in reserved:
            problem = "EMAIL_TAKEN"
        missing.append(dict(student_id=row.student_id, full_name=row.full_name,
                            email=row.email, problem=problem))
    return jsonify(total=len(rows), with_account=len(rows) - len(missing), missing=missing)


@student_bp.post("/subjects/<subject_id>/student-accounts")
@require_super_admin
def provision_class_accounts(subject_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("INVALID_JSON", "Body phải là JSON object.", 400)
    if not Subject.query.filter_by(subject_id=subject_id, deleted_at=None).first():
        return error_response("NOT_FOUND", "Không tìm thấy môn học.", 404)

    if "student_ids" in data:
        ids = data["student_ids"]
    else:
        rows = _enrolled(subject_id).order_by(Student.student_id).limit(201)
        ids = [row.student_id for row in rows]
    if (
        set(data) - {"student_ids"} or not isinstance(ids, list) or len(ids) > 200
        or any(not isinstance(s, str) or not s.strip() or len(s) > 255 for s in ids)
        or len(set(ids)) != len(ids)
    ):
        return error_response("VALIDATION_ERROR", "Cần tối đa 200 mã sinh viên khác nhau.", 422)

    created, skipped = [], []
    for student_id in ids:
        try:
            result, _ = _provision_account(student_id, subject_id=subject_id)
        except Exception:
            # Never include exception details or credentials in logs or responses.
            db.session.rollback()
            result = {"student_id": student_id, "reason": "PROVISION_FAILED"}
        if "reason" in result:
            skipped.append(result)
        else:
            created.append(result)
    return jsonify(created=created, skipped=skipped), 201


@student_bp.post(
    "/students/<student_id>/account/reset-password"
)
@require_super_admin
def reset_student_account_password(student_id):
    data, error = _account_password_data(False)

    if error is not None:
        return error

    student, account, error = _locked_account_target(
        student_id
    )

    if error is not None:
        return error

    if account is None or account.deleted_at is not None:
        db.session.rollback()

        return error_response(
            "NOT_FOUND",
            "Không có tài khoản sinh viên đang hoạt động.",
            404,
        )

    account.password = hash_password(
        data["password"]
    )

    account.must_change_password = True
    account.reset_token = None
    account.expire_at = None

    db.session.add(
        AuditEvent(
            request_id=str(uuid4()),
            actor_type="ADMIN",
            actor_id=g.current_admin.admin_id,
            action="STUDENT_PASSWORD_RESET",
            target_type="STUDENT",
            target_id=student.student_id,
            result="SUCCESS",
        )
    )

    db.session.commit()

    return jsonify({
        "account": _account_projection(
            student.student_id,
            account,
        )
    }), 200


@student_bp.patch("/students/<student_id>/account")
@require_super_admin
def set_student_account_status(student_id):
    """Khóa (DISABLED) hoặc mở lại (ACTIVE) tài khoản; không đổi email và mật khẩu."""
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Body phải là JSON object.",
            400,
        )

    if set(data) != {"status"} or data["status"] not in ("ACTIVE", "DISABLED"):
        return error_response(
            "VALIDATION_ERROR",
            "status chỉ nhận ACTIVE hoặc DISABLED.",
            422,
        )

    student, account, error = _locked_account_target(student_id)

    if error is not None:
        return error

    if account is None:
        db.session.rollback()

        return error_response(
            "NOT_FOUND",
            "Sinh viên chưa có tài khoản.",
            404,
        )

    disable = data["status"] == "DISABLED"

    # Gửi lại cùng trạng thái thì không ghi thêm gì.
    if disable != (account.deleted_at is not None):
        account.reset_token = str(uuid4())
        account.deleted_at = (
            datetime.now(timezone.utc).replace(tzinfo=None)
            if disable
            else None
        )

        db.session.add(
            AuditEvent(
                request_id=str(uuid4()),
                actor_type="ADMIN",
                actor_id=g.current_admin.admin_id,
                action=(
                    "STUDENT_ACCOUNT_DISABLE"
                    if disable
                    else "STUDENT_ACCOUNT_ENABLE"
                ),
                target_type="STUDENT",
                target_id=student.student_id,
                result="SUCCESS",
            )
        )

    response = _account_projection(student.student_id, account)
    db.session.commit()

    return jsonify({"account": response}), 200


@student_bp.post("/student/me/change-password")
@require_student
def change_student_password():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Body phải là JSON object.",
            400,
        )

    old_password = data.get("old_password")
    new_password = data.get("new_password")

    if (
        set(data) != {"old_password", "new_password"}
        or not isinstance(old_password, str)
        or not isinstance(new_password, str)
        or new_password != new_password.strip()
        or not 6 <= len(new_password) <= 128
    ):
        return error_response(
            "VALIDATION_ERROR",
            "Mật khẩu mới phải từ 6 đến 128 ký tự, không có khoảng trắng ở đầu hoặc cuối."
            " Không được gửi trường khác.",
            422,
        )

    account = (
        StudentAccount.query
        .filter_by(account_id=g.current_student_account.account_id)
        .populate_existing()
        .with_for_update(of=StudentAccount)
        .first()
    )

    if not valid_student_session(g.student_token_payload, account):
        db.session.rollback()

        return error_response(
            "INVALID_TOKEN",
            "Phiên đã hết hiệu lực. Vui lòng đăng nhập lại.",
            401,
        )

    if not verify_password(old_password, account.password):
        db.session.rollback()

        return error_response(
            "INVALID_OLD_PASSWORD",
            "Mật khẩu hiện tại không đúng.",
            400,
        )

    if old_password == new_password:
        db.session.rollback()

        return error_response(
            "SAME_PASSWORD",
            "Mật khẩu mới phải khác mật khẩu hiện tại.",
            422,
        )

    # Dấu xác thực trong token tính từ mật khẩu, nên đổi xong mọi phiên cũ đều hết hiệu lực.
    account.password = hash_password(new_password)
    account.must_change_password = False
    account.reset_token = None
    account.expire_at = None

    db.session.add(
        AuditEvent(
            request_id=str(uuid4()),
            actor_type="STUDENT",
            actor_id=account.account_id,
            action="STUDENT_PASSWORD_CHANGE",
            target_type="STUDENT",
            target_id=account.student_id,
            result="SUCCESS",
        )
    )

    db.session.commit()

    return jsonify({
        "message": "Đổi mật khẩu thành công. Vui lòng đăng nhập lại."
    }), 200


@student_bp.get("/student/me/attendance-summary")
@require_student
def student_attendance_summary():
    """Chuyên cần từng môn của chính sinh viên, tính như thống kê của giảng viên."""
    from app.checkins import (
        _get_scheduled_session_dates,
        _parse_attendance_date,
    )
    from app.services.group2_attendance_service import _attendance_counts

    student_id = g.current_student_account.student_id

    subjects = (
        Subject.query
        .join(
            Enrollment,
            Enrollment.subject_id == Subject.subject_id,
        )
        .filter(
            Enrollment.student_id == student_id,
            Enrollment.deleted_at.is_(None),
            Enrollment.enrollment_status == "Enrolled",
            Subject.deleted_at.is_(None),
        )
        .order_by(Subject.subject_id)
        .all()
    )

    present = {}

    for subject_id, checkin_date in (
        db.session.query(
            CheckinHistory.subject_id,
            CheckinHistory.checkin_date,
        )
        .filter(
            CheckinHistory.student_id == student_id,
            CheckinHistory.deleted_at.is_(None),
        )
        .all()
    ):
        try:
            present.setdefault(subject_id, set()).add(
                _parse_attendance_date(checkin_date)
            )
        except ValueError:
            continue

    items = []
    now = datetime.now(timezone(timedelta(hours=7)))

    for subject in subjects:
        item = {
            "subject_id": subject.subject_id,
            "subject_name": subject.subject_name,
            "total_sessions": None,
            "present_count": None,
            "absent_count": None,
            "attendance_rate": None,
        }

        from app.class_slots import calendar_data, totals, join_dates
        data = calendar_data(subject)
        # A join date alone does not replace the weekly schedule.
        if not any(data.get(k) for k in ("sessions", "ignored", "excused")):
            data = {}
        try:
            if data or request.headers.get("X-Attendance-Basis") == "recorded":
                # Android uses recorded sessions, including extra shifts without a weekly schedule.
                calendar = data or dict(sessions=[], ignored=[], joined={}, excused={})
                total, attended, absent = totals(subject, calendar)(student_id)
                classified = attended + absent
                item["excused_count"] = total - classified
                item["absence_rate"] = round(absent / total, 4) if total else None
            else:
                sessions = _get_scheduled_session_dates(subject, now=now, include_ongoing=True)
                completed = _get_scheduled_session_dates(subject, now=now)
                joined = join_dates(subject).get(student_id)
                if joined:
                    sessions = {d for d in sessions if d >= joined}
                    completed = {d for d in completed if d >= joined}
                total = len(completed)
                attended, absent, classified = _attendance_counts(
                    present.get(subject.subject_id, set()), sessions, completed,
                )
        except (ValueError, TypeError, AttributeError):
            items.append(item)
            continue

        item.update(
            total_sessions=total,
            present_count=attended,
            absent_count=absent,
            attendance_rate=round(attended / classified, 4) if classified else None,
        )
        items.append(item)

    return jsonify({"student_id": student_id, "items": items}), 200


@student_bp.patch("/student/me")
@require_student
def update_student_contact():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Body phải là JSON object.",
            400,
        )

    if not data or set(data) - {"email", "phone"}:
        return error_response(
            "VALIDATION_ERROR",
            "Chỉ được sửa email liên hệ và số điện thoại.",
            422,
        )

    contact = {}

    for field, maximum in (
        ("email", 255),
        ("phone", 50),
    ):
        if field not in data:
            continue

        value = data[field]

        if value is not None and not isinstance(value, str):
            return error_response(
                "VALIDATION_ERROR",
                "Thông tin liên hệ phải là chuỗi hoặc null.",
                422,
            )

        value = value.strip() if value is not None else None

        if value and (
            len(value) > maximum
            or any(ord(c) < 32 for c in value)
            or (
                field == "email"
                and re.fullmatch(
                    r"[^@\s]+@[^@\s]+\.[^@\s]+",
                    value,
                ) is None
            )
        ):
            return error_response(
                "VALIDATION_ERROR",
                "Thông tin liên hệ không hợp lệ.",
                422,
            )

        contact[field] = value or None

    original = g.current_student_account

    student = (
        Student.query
        .filter_by(student_id=original.student_id)
        .populate_existing()
        .with_for_update()
        .first()
    )

    account = (
        StudentAccount.query
        .filter_by(account_id=original.account_id)
        .populate_existing()
        .with_for_update(of=StudentAccount)
        .first()
    )

    if (
        student is None
        or account is None
        or account.student_id != student.student_id
        or not valid_student_session(
            g.student_token_payload,
            account,
        )
    ):
        db.session.rollback()

        return error_response(
            "INVALID_TOKEN",
            "Phiên đã hết hiệu lực. Vui lòng đăng nhập lại.",
            401,
        )

    for field, value in contact.items():
        setattr(student, field, value)

    db.session.add(
        AuditEvent(
            request_id=str(uuid4()),
            actor_type="STUDENT",
            actor_id=account.account_id,
            action="STUDENT_CONTACT_UPDATE",
            target_type="STUDENT",
            target_id=student.student_id,
            result="SUCCESS",
        )
    )

    db.session.commit()

    return student_profile()


@student_bp.get("/student/me/courses")
@require_student
def student_courses():
    query = (
        db.session.query(Subject, Admin.full_name)
        .join(
            Enrollment,
            Enrollment.subject_id == Subject.subject_id,
        )
        .outerjoin(
            Admin,
            Admin.admin_id == Subject.instructor_id,
        )
        .filter(
            Enrollment.student_id
            == g.current_student_account.student_id,

            Enrollment.deleted_at.is_(None),

            Enrollment.enrollment_status == "Enrolled",

            Subject.deleted_at.is_(None),
        )
        .order_by(Subject.subject_id)
    )

    return _page(
        query,
        lambda row: {
            "subject_id": row[0].subject_id,
            "subject_name": row[0].subject_name,
            "time_slot": row[0].time_slot,
            "subject_status": row[0].subject_status,
            "semester_start_date": row[0].semester_start_date,
            "semester_end_date": row[0].semester_end_date,
            "credits": row[0].credits,
            "description": row[0].description,
            "instructor_name": row[1],
        },
    )


@student_bp.get("/student/me/history")
@require_student
def student_history():
    query = (
        db.session.query(CheckinHistory, Subject.subject_name)
        .outerjoin(
            Subject,
            Subject.subject_id == CheckinHistory.subject_id,
        )
        .filter(
            CheckinHistory.student_id
            == g.current_student_account.student_id,

            CheckinHistory.deleted_at.is_(None),
        )
    )

    subject_id = request.args.get("subject_id")

    if subject_id:
        query = query.filter(
            CheckinHistory.subject_id == subject_id
        )

    date = CheckinHistory.checkin_date
    date_key = sa.case(
        (
            sa.func.substr(date, 3, 1) == "/",
            sa.func.concat(
                sa.func.substr(date, 7, 4), "-",
                sa.func.substr(date, 4, 2), "-",
                sa.func.substr(date, 1, 2),
            ),
        ),
        else_=date,
    )
    query = query.order_by(
        date_key.desc().nulls_last(),
        CheckinHistory.checkin_time.desc().nulls_last(),
        CheckinHistory.checkin_id.desc(),
    )

    return _page(
        query,
        lambda row: {
            "checkin_id": row[0].checkin_id,
            "subject_id": row[0].subject_id,
            "subject_name": row[1],
            "checkin_date": row[0].checkin_date,
            "checkin_time": row[0].checkin_time,
        },
    )



@student_bp.get("/student/me/sessions")
@require_student
def student_sessions():
    """Own frozen roster, including historical sessions."""

    from app.models import (
        AttendanceSession,
        SessionRoster,
        SessionResult,
    )

    from app.session_reports import (
        report_query,
        report_row,
        STATUSES,
    )

    if set(request.args) - {"offset", "limit"}:
        return error_response(
            "VALIDATION_ERROR",
            "Unsupported session filter.",
            422,
        )

    try:
        offset = int(
            request.args.get("offset", "0")
        )

        limit = int(
            request.args.get("limit", "50")
        )

        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError()

    except ValueError:
        return error_response(
            "VALIDATION_ERROR",
            "Invalid session pagination.",
            422,
        )

    student_id = (
        g.current_student_account.student_id
    )

    query = (
        db.session.query(
            AttendanceSession,
            Subject.subject_name,
            SessionResult,
        )
        .join(
            SessionRoster,
            SessionRoster.session_id
            == AttendanceSession.session_id,
        )
        .join(
            Subject,
            Subject.subject_id
            == AttendanceSession.subject_id,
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
            SessionRoster.student_id == student_id,
            AttendanceSession.opened_at.isnot(None),
        )
    )

    total = query.count()

    rows = (
        query.order_by(
            AttendanceSession.starts_at.desc(),
            AttendanceSession.session_id,
        )
        .offset(offset)
        .limit(limit)
        .all()
    )

    own = (
        report_query()
        .filter(
            SessionRoster.student_id == student_id
        )
        .first()
    )

    summary = report_row(own) if own else {
        "student_id": student_id,
        "eligible_sessions": 0,
        "counts": {
            key: 0 for key in STATUSES
        },
        "present_sessions": 0,
        "present_percent": None,
    }

    return jsonify({
        "student_id": student_id,

        "items": [
            {
                "session_id": session.session_id,
                "subject_id": session.subject_id,
                "subject_name": name,
                "title": session.title,
                "starts_at": session.to_dict()["starts_at"],
                "ends_at": session.to_dict()["ends_at"],
                "state": session.state,
                "status": (
                    result.status
                    if result
                    else "UNRECORDED"
                ),
                "method": (
                    result.method
                    if result
                    else None
                ),
            }
            for session, name, result in rows
        ],

        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(rows) < total,
        "summary": summary,
        "denominator": "FIRST_OPEN_ROSTER_ALL_STATUSES",
    }), 200
