
from functools import wraps
from uuid import uuid4
import re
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


student_bp = Blueprint(
    "student_self",
    __name__,
)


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


def _locked_account_target(student_id):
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

    if (
        admin is None
        or admin.deleted_at is not None
        or admin.role != "SUPER_ADMIN"
    ):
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
        or not 6 <= len(password) <= 128
    ):
        return None, error_response(
            "VALIDATION_ERROR",
            "Mật khẩu phải từ 6 đến 128 ký tự và không được gửi trường khác.",
            422,
        )

    if create:
        email = data.get("email")

        if (
            not isinstance(email, str)
            or len(email.strip()) > 255
            or re.fullmatch(
                r"[^@\s]+@[^@\s]+\.[^@\s]+",
                email.strip(),
            ) is None
        ):
            return None, error_response(
                "VALIDATION_ERROR",
                "Email đăng nhập không hợp lệ.",
                422,
            )

        data = {
            **data,
            "email": email.strip().lower(),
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

    student, account, error = _locked_account_target(
        student_id
    )

    if error is not None:
        return error

    existing_admin = Admin.query.filter(
        sa.or_(
            sa.func.lower(Admin.email) == data["email"],
            Admin.admin_id == data["email"],
            Admin.admin_code == data["email"],
        )
    ).first()

    existing_student_account = (
        StudentAccount.query
        .filter(sa.func.lower(StudentAccount.email) == data["email"])
        .first()
    )

    if (
        account is not None
        or existing_admin is not None
        or existing_student_account is not None
    ):
        db.session.rollback()

        return error_response(
            "ACCOUNT_CONFLICT",
            "Sinh viên hoặc email đã có tài khoản. "
            "Không thay đổi tài khoản hiện có.",
            409,
        )

    account = StudentAccount(
        student_id=student.student_id,
        email=data["email"],
        password=hash_password(data["password"]),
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

    try:
        db.session.commit()

    except IntegrityError:
        db.session.rollback()

        return error_response(
            "ACCOUNT_CONFLICT",
            "Sinh viên hoặc email đã có tài khoản.",
            409,
        )

    return jsonify({
        "account": _account_projection(
            student_id,
            account,
        )
    }), 201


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
        Subject.query
        .join(
            Enrollment,
            Enrollment.subject_id == Subject.subject_id,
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
        lambda subject: {
            "subject_id": subject.subject_id,
            "subject_name": subject.subject_name,
            "time_slot": subject.time_slot,
            "subject_status": subject.subject_status,
            "semester_start_date": subject.semester_start_date,
            "semester_end_date": subject.semester_end_date,
            "credits": subject.credits,
            "description": subject.description,
        },
    )


@student_bp.get("/student/me/history")
@require_student
def student_history():
    query = CheckinHistory.query.filter(
        CheckinHistory.student_id
        == g.current_student_account.student_id,

        CheckinHistory.deleted_at.is_(None),
    )

    subject_id = request.args.get("subject_id")

    if subject_id:
        query = query.filter(
            CheckinHistory.subject_id == subject_id
        )

    query = query.order_by(
        CheckinHistory.checkin_id.desc()
    )

    return _page(
        query,
        lambda row: {
            "checkin_id": row.checkin_id,
            "subject_id": row.subject_id,
            "checkin_date": row.checkin_date,
            "checkin_time": row.checkin_time,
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
