import os
import redis
from rq import Queue
from rq.job import Job
from rq.exceptions import NoSuchJobError
from sqlalchemy.exc import IntegrityError, DataError
from flask import Blueprint, Response, jsonify, request, g
from app.models import Admin, Subject, Student
from app.permissions import can_access_subject, filter_accessible
from app.services.password_reset_service import create_password_reset_token
from app.services.email_service import send_password_reset_email
from app.services.password_reset_service import reset_password
from flask import current_app
from redis.exceptions import RedisError
from app.permissions import filter_accessible, can_access_subject
from app.services.token_revocation_service import (
    clear_login_failed_attempts,
    get_login_lockout_config,
    get_login_lockout_remaining,
    is_token_revoked,
    record_failed_login_attempt,
    revoke_token,
)
import hashlib
from app.services.email_service import (
    send_account_notification_email,
    EmailNotConfiguredError,
)

from app import db
from app.models import (
    Admin,
    AuditEvent,
    Subject,
    Student,
    Enrollment,
    CheckinHistory,
    EmailRecipient,
    StudentAccount,
)

from app.auth import (
    ACCESS_TOKEN_EXPIRES,
    FACE_VERIFY_TOKEN_EXPIRES,
    create_jwt_token,
    decode_jwt_token,
    extract_bearer_token,
    is_require_admin_face_enrolled,
    verify_password,
    require_auth,
    hash_password,
    create_student_token,
    valid_student_session,
)
from app.repositories.student_repository import StudentRepository
from app.repositories.subject_repository import (
    SubjectRepository,
    validate_enrollment_status,
    validate_semester_dates,
)
from app.repositories.sync_repository import SyncRepository
from app.repositories.checkin_repository import CheckinRepository
from app.repositories.admin_repository import AdminRepository
from app.tasks import process_csv_import, send_attendance_report_task
from app.permissions import PermissionDenied
from datetime import datetime, timezone, timedelta, date
import re
import uuid

from app.auth import hash_password_sha256
from app.services.face_matching_service import (
    FaceMatchingService,
    FaceServiceUnavailableError,
    FaceNotDetectedError,
)
from app.validators import (
    validate_student_email,
    validate_student_fields,
    validate_student_phone,
    validate_subject_credits,
    validate_subject_description,
    validate_subject_time_slot,
)

from app.services.student_registration_service import (
    StudentRegistrationService,
    StudentRegistrationError,
    FaceAlreadyRegisteredError,
)

from app.services.student_photo_service import (
    PhotoValidationError,
    StudentPhotoService,
)

from app.services.face_service_client import (
    FaceServiceError,
    FaceServiceAuthError,
    FaceServiceModelMismatchError,
    FaceServiceUnavailableError,
    FaceServiceTimeoutError,
    FaceQualityError,
    InvalidImageFormatError,
    InvalidModelError,
    NoFaceDetectedError,
    MultipleFacesDetectedError
)

api_bp = Blueprint("api_v1", __name__)


def error_response(code: str, message: str, status_code: int = 400, details: dict = None):
    body = {
        "error": {
            "code": code,
            "message": message,
        }
    }
    if details is not None:
        body["error"]["details"] = details
    return jsonify(body), status_code


def _parse_pagination(
    default_limit: int = 100,
    max_limit: int = 500,
    reject_over_max: bool = False,
):
    raw_limit = request.args.get("limit")
    raw_offset = request.args.get("offset")

    limit = default_limit
    offset = 0

    if raw_limit is not None and raw_limit != "":
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            return None, None, error_response(
                "VALIDATION_ERROR",
                "Tham số 'limit' phải là số nguyên hợp lệ.",
                422,
            )
        if limit <= 0:
            return None, None, error_response(
                "VALIDATION_ERROR",
                "Tham số 'limit' phải là số nguyên dương lớn hơn 0.",
                422,
            )
        if limit > max_limit:
            if reject_over_max:
                return None, None, error_response(
                    "VALIDATION_ERROR",
                    f"Tham số 'limit' không được vượt quá {max_limit}.",
                    422,
                )
            limit = max_limit

    if raw_offset is not None and raw_offset != "":
        try:
            offset = int(raw_offset)
        except (TypeError, ValueError):
            return None, None, error_response(
                "VALIDATION_ERROR",
                "Tham số 'offset' phải là số nguyên hợp lệ.",
                422,
            )
        if offset < 0:
            return None, None, error_response(
                "VALIDATION_ERROR",
                "Tham số 'offset' phải là số nguyên lớn hơn hoặc bằng 0.",
                422,
            )

    return limit, offset, None


def _get_redis_conn():
    redis_url = os.getenv("REDIS_URL", "redis://redis:6379/0")
    return redis.from_url(redis_url)


@api_bp.route("/email/account-notification", methods=["POST"])
def account_notification():
    admin, err = _get_authenticated_admin()

    if err:
        return err

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Body phải là JSON hợp lệ.",
            400,
        )

    event = data.get("event")
    recipient = data.get("recipient")

    allowed_events = (
        "account_created",
        "account_updated",
        "account_deleted",
        "profile_updated",
    )

    # Kiem tra event
    if event not in allowed_events:
        return error_response(
            "VALIDATION_ERROR",
            "Loại thông báo không hợp lệ.",
            422,
        )

    # Kiem tra email
    if not isinstance(recipient, str):
        return error_response(
            "VALIDATION_ERROR",
            "Email người nhận không hợp lệ.",
            422,
        )

    recipient = recipient.strip().lower()

    if (
        len(recipient) > 255
        or not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            recipient,
        )
    ):
        return error_response(
            "VALIDATION_ERROR",
            "Email người nhận không hợp lệ.",
            422,
        )

    # Kiem tra phan quyen
    if event == "profile_updated":
        if admin.email.strip().lower() != recipient:
            return error_response(
                "FORBIDDEN",
                "Chỉ được gửi thông báo cho chính mình.",
                403,
            )

        target_admin = admin

    else:
        if admin.role != "SUPER_ADMIN":
            return error_response(
                "FORBIDDEN",
                "Chỉ Super Admin được gửi thông báo này.",
                403,
            )

        query = Admin.query.filter(
            db.func.lower(Admin.email) == recipient
        )

        if event == "account_deleted":
            query = query.filter(
                Admin.deleted_at.isnot(None)
            )
        else:
            query = query.filter(
                Admin.deleted_at.is_(None)
            )

        target_admin = query.first()

        if target_admin is None:
            return error_response(
                "ACCOUNT_NOT_SYNCED",
                "Không tìm thấy tài khoản phù hợp.",
                409,
            )

    # Tao khoa chong gui trung
    fingerprint = hashlib.sha256(
        (
            f"{event}:"
            f"{target_admin.admin_id}:"
            f"{recipient}:"
            f"{target_admin.seq}"
        ).encode("utf-8")
    ).hexdigest()

    dedup_key = f"account_notification:{fingerprint}"
    lock_token = str(uuid.uuid4())

    # Kiem tra Redis va dat khoa
    try:
        redis_conn = _get_redis_conn()

        # Rate limiting: 10 requests / 60 seconds / admin
        rate_limit_key = (
            f"account_notification:rate_limit:{admin.admin_id}"
        )

        request_count = redis_conn.eval(
            """
            local count = redis.call('INCR', KEYS[1])

            if count == 1 then
                redis.call('EXPIRE', KEYS[1], ARGV[1])
            end

            return count
            """,
            1,
            rate_limit_key,
            60,
        )

        if request_count > 10:
            return error_response(
                "RATE_LIMIT_EXCEEDED",
                "Bạn đã gửi quá nhiều yêu cầu. "
                "Vui lòng thử lại sau.",
                429,
            )

        # Khoa chong gui trung trong 5 phut
        acquired = redis_conn.set(
            dedup_key,
            lock_token,
            nx=True,
            ex=300,
        )

        if not acquired:
            return jsonify({
                "sent": False,
                "duplicate": True,
                "message": (
                    "Thông báo đã được xử lý "
                    "hoặc đang được gửi."
                ),
            }), 200

    except RedisError:
        return error_response(
            "NOTIFICATION_SERVICE_UNAVAILABLE",
            "Dịch vụ thông báo tạm thời không khả dụng.",
            503,
        )

    # Gui email
    try:
        send_account_notification_email(
            recipient_email=target_admin.email,
            full_name=target_admin.full_name,
            event=event,
        )

    except EmailNotConfiguredError:
        # Chua gui SMTP, co the cho phep thu lai
        try:
            redis_conn.eval(
                """
                if redis.call('get', KEYS[1]) == ARGV[1]
                then
                    return redis.call('del', KEYS[1])
                end
                return 0
                """,
                1,
                dedup_key,
                lock_token,
            )
        except RedisError:
            pass

        return error_response(
            "EMAIL_NOT_CONFIGURED",
            "Dịch vụ email chưa được cấu hình.",
            503,
        )

    except Exception as exc:
        # Giu khoa de tranh gui trung neu SMTP
        # da nhan thu nhung mat ket noi.
        current_app.logger.warning(
            "Account notification failed: %s",
            type(exc).__name__,
        )

        return error_response(
            "EMAIL_SEND_FAILED",
            "Không thể gửi email thông báo.",
            503,
        )

    return jsonify({
        "sent": True,
        "duplicate": False,
        "message": "Gửi email thông báo thành công.",
    }), 200

@api_bp.route("/health", methods=["GET"])
def health_check():
    return jsonify({"status": "healthy"}), 200

def _student_email_exists(email):
    return StudentAccount.query.filter(db.func.lower(StudentAccount.email) == email).first() is not None


@api_bp.route("/auth/register", methods=["POST"])
@require_auth
def auth_register():
    # Chỉ SUPER_ADMIN được đăng ký tài khoản
    if g.current_admin.role != "SUPER_ADMIN":
        return error_response(
            "FORBIDDEN",
            "Chỉ SUPER_ADMIN mới được tạo tài khoản.",
            403,
        )

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Body phải là JSON hợp lệ.",
            400,
        )

    fields = (
        "email",
        "password",
        "confirm_password",
        "full_name",
        "admin_code",
    )

    for field in fields:
        if not isinstance(data.get(field), str) or not data[field].strip():
            return error_response(
                "VALIDATION_ERROR",
                f"Trường '{field}' không được để trống.",
                422,
            )

    email = data["email"].strip().lower()
    password = data["password"]
    confirm_password = data["confirm_password"]
    full_name = data["full_name"].strip()
    admin_code = data["admin_code"].strip()

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return error_response(
            "INVALID_EMAIL",
            "Email không hợp lệ.",
            422,
        )

    if len(password) < 6:
        return error_response(
            "INVALID_PASSWORD",
            "Mật khẩu phải có ít nhất 6 ký tự.",
            422,
        )

    if password != confirm_password:
        return error_response(
            "PASSWORD_MISMATCH",
            "Mật khẩu xác nhận không khớp.",
            422,
        )

    db.session.execute(db.text("SELECT pg_advisory_xact_lock(78112601)"))
    if Admin.query.filter_by(email=email).first() or _student_email_exists(email) or _student_email_exists(admin_code):
        return error_response(
            "EMAIL_EXISTS",
            "Email đã tồn tại.",
            409,
        )

    if Admin.query.filter_by(admin_code=admin_code).first():
        return error_response(
            "ADMIN_CODE_EXISTS",
            "Mã giảng viên đã tồn tại.",
            409,
        )

    admin = Admin(
        admin_id="ADM_" + uuid.uuid4().hex[:12].upper(),
        uuid=str(uuid.uuid4()),
        email=email,
        password=hash_password_sha256(password),
        full_name=full_name,
        admin_code=admin_code,
        date_of_birth=data.get("date_of_birth"),
        phone=data.get("phone"),
        gender=data.get("gender"),
        role="ADMIN",
    )

    try:
        db.session.add(admin)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response(
            "REGISTER_CONFLICT",
            "Email hoặc mã giảng viên đã tồn tại.",
            409,
        )

    return jsonify({
        "message": "Đăng ký tài khoản thành công.",
        "admin": {
            "admin_id": admin.admin_id,
            "email": admin.email,
            "full_name": admin.full_name,
            "admin_code": admin.admin_code,
            "role": admin.role,
        },
    }), 201

@api_bp.route("/auth/change-password", methods=["POST"])
@require_auth
def auth_change_password():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Body phải là JSON hợp lệ.",
            400,
        )

    old_password = data.get("old_password")
    new_password = data.get("new_password")
    confirm_password = data.get("confirm_password")

    if not all(
        isinstance(value, str) and value
        for value in (
            old_password,
            new_password,
            confirm_password,
        )
    ):
        return error_response(
            "VALIDATION_ERROR",
            "Vui lòng nhập đầy đủ mật khẩu cũ, mật khẩu mới và xác nhận mật khẩu.",
            422,
        )

    if not verify_password(old_password, g.current_admin.password):
        return error_response(
            "INVALID_OLD_PASSWORD",
            "Mật khẩu cũ không chính xác.",
            400,
        )

    if len(new_password) < 6:
        return error_response(
            "INVALID_PASSWORD",
            "Mật khẩu mới phải có ít nhất 6 ký tự.",
            422,
        )

    if new_password != confirm_password:
        return error_response(
            "PASSWORD_MISMATCH",
            "Mật khẩu xác nhận không khớp.",
            422,
        )

    if verify_password(new_password, g.current_admin.password):
        return error_response(
            "SAME_PASSWORD",
            "Mật khẩu mới phải khác mật khẩu cũ.",
            422,
        )

    g.current_admin.password = hash_password_sha256(new_password)
    g.current_admin.is_first_login = 0
    
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return error_response(
            "UPDATE_FAILED",
            "Không thể cập nhật mật khẩu.",
            500,
        )

    return jsonify({
        "message": "Đổi mật khẩu thành công. Vui lòng đăng nhập lại."
    }), 200


@api_bp.route("/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Body request phải là JSON hợp lệ.",
            400,
        )

    identifier = (
        data.get("email")
        or data.get("username")
        or data.get("admin_id")
        or ""
    )

    password = data.get("password") or ""

    if not isinstance(identifier, str) or not isinstance(password, str):
        return error_response(
            "VALIDATION_ERROR",
            "Email và password phải là chuỗi.",
            422,
        )

    identifier = identifier.strip()

    if not identifier or not password:
        return error_response(
            "VALIDATION_ERROR",
            "Vui lòng cung cấp đầy đủ email và password.",
            422,
        )

    # Kiểm tra khóa tạm do nhập sai mật khẩu quá số lần cho phép (BUG-SEC-03).
    max_login_attempts, _ = get_login_lockout_config()
    retry_after = get_login_lockout_remaining(identifier)
    if retry_after > 0:
        resp, status_code = error_response(
            "TOO_MANY_LOGIN_ATTEMPTS",
            f"Bạn đã nhập sai mật khẩu quá {max_login_attempts} lần. Vui lòng thử lại sau {retry_after} giây.",
            429,
            details={
                "max_attempts": max_login_attempts,
                "retry_after_seconds": retry_after,
            },
        )
        resp.headers["Retry-After"] = str(retry_after)
        return resp, status_code

    def _invalid_credentials_response():
        attempts, locked, lock_retry = record_failed_login_attempt(identifier)
        if locked:
            resp, status_code = error_response(
                "TOO_MANY_LOGIN_ATTEMPTS",
                f"Bạn đã nhập sai mật khẩu quá {max_login_attempts} lần. Tài khoản tạm khóa trong {lock_retry} giây.",
                429,
                details={
                    "attempts": attempts,
                    "max_attempts": max_login_attempts,
                    "retry_after_seconds": lock_retry,
                },
            )
            resp.headers["Retry-After"] = str(lock_retry)
            return resp, status_code
        return error_response(
            "INVALID_CREDENTIALS",
            "Email hoặc mật khẩu không chính xác.",
            401,
        )

    # 1. Tìm tài khoản Admin trước.
    admin = (
        Admin.query.filter(
            (Admin.email == identifier)
            | (Admin.admin_id == identifier)
            | (Admin.admin_code == identifier),
            Admin.deleted_at.is_(None),
        ).first()
    )

    # 2. Nếu tồn tại Admin, xử lý đăng nhập Admin.
    if admin is not None:
        if not verify_password(password, admin.password):
            return _invalid_credentials_response()

        clear_login_failed_attempts(identifier)

        if not admin.is_active:
            return error_response(
                "ACCOUNT_DISABLED",
                "Tài khoản quản trị viên đã bị vô hiệu hóa.",
                403,
            )

        if admin.role not in ("ADMIN", "SUPER_ADMIN"):
            return error_response(
                "FORBIDDEN",
                "Vai trò không được hỗ trợ.",
                403,
            )

        has_face = admin.face_embedding_512 is not None
        admin_summary = {
            "admin_id": admin.admin_id,
            "uuid": admin.uuid,
            "email": admin.email,
            "full_name": admin.full_name,
            "role": admin.role,
            "is_first_login": admin.is_first_login,
            "has_face_embedding": has_face,
        }

        if admin.role == "ADMIN":
            if has_face:
                face_verify_token = create_jwt_token(
                    admin_id=admin.admin_id,
                    email=admin.email,
                    role=admin.role,
                    token_type="face_verify",
                    expires_in=FACE_VERIFY_TOKEN_EXPIRES,
                )
                return jsonify({
                    "requires_face_verification": True,
                    "face_verify_token": face_verify_token,
                    "token_type": "Bearer",
                    "expires_in": FACE_VERIFY_TOKEN_EXPIRES,
                    "message": "Mật khẩu hợp lệ. Vui lòng xác thực khuôn mặt để nhận token đăng nhập.",
                    "admin": admin_summary,
                }), 200

            if is_require_admin_face_enrolled():
                return error_response(
                    "FACE_NOT_REGISTERED",
                    "Tài khoản giảng viên chưa được đăng ký dữ liệu khuôn mặt. Vui lòng liên hệ Quản trị viên để đăng ký khuôn mặt trước khi đăng nhập.",
                    403,
                )

        access_token = create_jwt_token(
            admin_id=admin.admin_id,
            email=admin.email,
            role=admin.role,
            token_type="access",
        )

        refresh_token = create_jwt_token(
            admin_id=admin.admin_id,
            email=admin.email,
            role=admin.role,
            token_type="refresh",
        )

        return jsonify({
            "requires_face_verification": False,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "Bearer",
            "expires_in": ACCESS_TOKEN_EXPIRES,
            "admin": admin_summary,
        }), 200

    # 3. Nếu không có Admin, tìm tài khoản Student (không phân biệt hoa/thường email).
    account = (
        StudentAccount.query
        .join(
            Student,
            Student.student_id == StudentAccount.student_id,
        )
        .filter(
            db.func.lower(StudentAccount.email) == identifier.lower(),
            StudentAccount.deleted_at.is_(None),
            Student.deleted_at.is_(None),
        )
        .first()
    )

    if account is None or not verify_password(
        password, account.password
    ):
        return _invalid_credentials_response()

    clear_login_failed_attempts(identifier)

    # 4. Nâng cấp hash cũ của Student nếu cần.
    if not account.password.startswith("pbkdf2_sha256$"):
        account.password = hash_password(password)
        db.session.commit()

    # 5. Tạo JWT cho Student.
    access_token = create_student_token(account)

    refresh_token = create_student_token(
        account,
        token_type="refresh",
    )

    return jsonify({
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_EXPIRES,
        "student": account.to_dict(),
    }), 200


@api_bp.route("/auth/logout", methods=["POST"])
def auth_logout():
    access_token = extract_bearer_token()

    if not access_token:
        return error_response(
            "MISSING_TOKEN",
            "Thiếu Access Token trong Authorization header.",
            401,
        )

    data = request.get_json(silent=True)
    refresh_token = data.get("refresh_token") if isinstance(data, dict) else None

    if not isinstance(refresh_token, str) or not refresh_token.strip():
        return error_response(
            "MISSING_REFRESH_TOKEN",
            "Vui lòng cung cấp Refresh Token.",
            400,
        )

    try:
        access_payload = decode_jwt_token(
            access_token,
            expected_type="access",
        )

        refresh_payload = decode_jwt_token(
            refresh_token,
            expected_type="refresh",
        )

        if (access_payload["sub"] != refresh_payload["sub"]
            or (access_payload.get("principal_type") or "admin")
            != (refresh_payload.get("principal_type") or "admin")
            or access_payload.get("role")
            != refresh_payload.get("role")
        ):
            return error_response(
                "TOKEN_MISMATCH",
                "Access Token và Refresh Token không thuộc cùng tài khoản.",
                401,
            )

        # Thu hồi cả Access Token và Refresh Token
        revoke_token(access_token, access_payload)
        revoke_token(refresh_token, refresh_payload)

    except ValueError:
        return error_response(
            "INVALID_TOKEN",
            "Token không hợp lệ, đã hết hạn hoặc đã bị thu hồi.",
            401,
        )

    except RedisError:
        return error_response(
            "AUTH_SERVICE_UNAVAILABLE",
            "Không thể xác nhận trạng thái phiên đăng nhập. Vui lòng thử lại.",
            503,
        )

    return jsonify({
        "message": "Đăng xuất thành công."
    }), 200


@api_bp.route("/auth/refresh", methods=["POST"])
def auth_refresh():
    token = extract_bearer_token()
    if not token:
        body = request.get_json(silent=True)
        if isinstance(body, dict):
            token = body.get("refresh_token")

    if not token:
        return error_response(
            "MISSING_TOKEN",
            "Thiếu token xác thực trong header Authorization (Bearer <token>).",
            401,
        )

    try:
        payload = decode_jwt_token(
            token,
            expected_type="refresh"
        )

    except ValueError as exc:
        return error_response(
            "INVALID_TOKEN",
            str(exc),
            401
        )

    except RedisError:
        return error_response(
            "AUTH_SERVICE_UNAVAILABLE",
            "Dịch vụ xác thực tạm thời không khả dụng.",
            503
        )

    
    if payload.get("principal_type") == "student":
        account = db.session.get(
            StudentAccount,
            payload.get("sub"),
        )

        if not valid_student_session(payload, account):
            return error_response(
                "INVALID_TOKEN",
                "Phiên đã hết hiệu lực. Vui lòng đăng nhập lại.",
                401,
            )

        new_access_token = create_student_token(account)
    else:
        if (
            payload.get("principal_type") not in (None, "admin")
            or payload.get("role") not in ("ADMIN", "SUPER_ADMIN")
        ):
            return error_response(
                "INVALID_TOKEN",
                "Loại tài khoản không hợp lệ.",
                401,
            )

        admin = Admin.query.filter_by(
            admin_id=payload.get("sub"),
            deleted_at=None,
        ).first()

        if admin is not None and not admin.is_active:
            return error_response(
                "ACCOUNT_DISABLED",
                "Tài khoản quản trị viên đã bị vô hiệu hóa.",
                401,
            )

        if (
            admin is None
            or admin.role not in ("ADMIN", "SUPER_ADMIN")
            or admin.role != payload.get("role")
        ):
            return error_response(
                "INVALID_TOKEN",
                "Tài khoản không còn hoạt động hoặc quyền đã thay đổi.",
                401,
            )

        new_access_token = create_jwt_token(
            admin_id=admin.admin_id,
            email=admin.email,
            role=admin.role,
            token_type="access",
        )


    return (
        jsonify(
            {
                "access_token": new_access_token,
                "token_type": "Bearer",
                "expires_in": ACCESS_TOKEN_EXPIRES,
            }
        ),
        200,
    )


@api_bp.route("/auth/me", methods=["GET"])
def auth_me():
    token = extract_bearer_token()
    if not token:
        return error_response(
            "MISSING_TOKEN",
            "Thiếu token xác thực trong header Authorization (Bearer <token>).",
            401,
        )
    try:
        payload = decode_jwt_token(
            token,
            expected_type="access"
        )

    except ValueError as exc:
        return error_response(
            "INVALID_TOKEN",
            str(exc),
            401
        )

    except RedisError:
        return error_response(
            "AUTH_SERVICE_UNAVAILABLE",
            "Dịch vụ xác thực tạm thời không khả dụng.",
            503
        )

    
    principal_id = payload.get("sub")

    if payload.get("principal_type") == "student":
        account = db.session.get(
            StudentAccount,
            principal_id,
        )

        if not valid_student_session(payload, account):
            return error_response(
                "INVALID_TOKEN",
                "Phiên đã hết hiệu lực. Vui lòng đăng nhập lại.",
                401,
            )

        return jsonify({
            "student": account.to_dict()
        }), 200

    if (
        payload.get("principal_type") not in (None, "admin")
        or payload.get("role") not in ("ADMIN", "SUPER_ADMIN")
    ):
        return error_response(
            "FORBIDDEN",
            "Loại tài khoản không được hỗ trợ.",
            403,
        )

    admin = Admin.query.filter_by(
        admin_id=principal_id,
        deleted_at=None,
    ).first()

    if not admin:
        return error_response(
            "ADMIN_NOT_FOUND",
            "Không tìm thấy tài khoản quản trị viên.",
            404,
        )

    if not admin.is_active:
        return error_response(
            "ACCOUNT_DISABLED",
            "Tài khoản quản trị viên đã bị vô hiệu hóa.",
            401,
        )

    if admin.role != payload.get("role"):
        return error_response(
            "INVALID_TOKEN",
            "Quyền tài khoản đã thay đổi.",
            401,
        )

    return jsonify({
        "admin": admin.to_dict(include_password=False)
    }), 200




def _get_authenticated_admin():
    token = extract_bearer_token()

    if not token:
        return None, error_response(
            "MISSING_TOKEN",
            "Thiếu token xác thực.",
            401,
        )

    try:
        payload = decode_jwt_token(
            token,
            expected_type="access",
        )

    except ValueError as exc:
        return None, error_response(
            "INVALID_TOKEN",
            str(exc),
            401,
        )

    except RedisError:
        return None, error_response(
            "AUTH_SERVICE_UNAVAILABLE",
            "Dịch vụ xác thực tạm thời không khả dụng.",
            503,
        )

    if (
        payload.get("principal_type") not in (None, "admin")
        or payload.get("role") not in ("ADMIN", "SUPER_ADMIN")
    ):
        return None, error_response(
            "FORBIDDEN",
            "Yêu cầu tài khoản quản trị viên.",
            403,
        )

    admin_id = payload.get("sub")

    admin = Admin.query.filter_by(
        admin_id=admin_id,
        deleted_at=None,
    ).first()

    if not admin:
        return None, error_response(
            "ADMIN_NOT_FOUND",
            "Không tìm thấy tài khoản quản trị viên.",
            404,
        )

    if not admin.is_active:
        return None, error_response(
            "ACCOUNT_DISABLED",
            "Tài khoản quản trị viên đã bị vô hiệu hóa.",
            401,
        )

    if admin.role != payload.get("role"):
        return None, error_response(
            "INVALID_TOKEN",
            "Quyền tài khoản đã thay đổi.",
            401,
        )

    # Audit legacy routes only after successful authentication.
    g.audit_actor_id = admin.admin_id
    return admin, None



# ==========================================
# GĐ 8 & GĐ 3: API SINH VIÊN (CRUD & Phân quyền)
# ==========================================

@api_bp.route("/students", methods=["GET"])
@require_auth
def list_students():
    limit, offset, err = _parse_pagination()
    if err is not None:
        return err
    q = request.args.get("q")
    class_name = request.args.get("class_name")
    sort = request.args.get("sort")

    query = Student.query.filter(Student.deleted_at.is_(None))
    query = filter_accessible(query, Student)

    has_photo = request.args.get("has_photo")
    if has_photo is not None:
        if has_photo.lower() not in ("true", "false"):
            return error_response("VALIDATION_ERROR", "has_photo phải là true hoặc false.", 422)
        # Same definition as Student.to_public_dict; evaluate before count/pagination.
        photo = db.func.coalesce(Student.photo_path, "")
        for whitespace in ("\t", "\r", "\n"):
            photo = db.func.replace(photo, whitespace, "")
        present = db.func.length(db.func.trim(photo)) > 0
        query = query.filter(present if has_photo.lower() == "true" else ~present)

    if class_name and class_name.strip():
        query = query.filter(Student.class_name.ilike(f"%{class_name.strip()}%"))

    if q:
        kw = f"%{q.strip()}%"
        query = query.filter(
            (Student.student_id.ilike(kw))
            | (Student.full_name.ilike(kw))
            | (Student.email.ilike(kw))
            | (Student.phone.ilike(kw))
            | (Student.class_name.ilike(kw))
        )

    if sort:
        parts = sort.split(":")
        col_name = parts[0]
        direction = parts[1].lower() if len(parts) > 1 else "asc"
        col = getattr(Student, col_name, None)
        if col is not None:
            query = query.order_by(col.desc() if direction == "desc" else col.asc())
        else:
            query = query.order_by(Student.student_id.asc())
    else:
        query = query.order_by(Student.student_id.asc())

    total = query.count()
    students = query.limit(limit).offset(offset).all()
    items_data = [s.to_public_dict() if hasattr(s, "to_public_dict") else s.to_dict() for s in students]

    return jsonify({
        "items": items_data,
        "total": total,
        "limit": limit,
        "offset": offset,
        "count": len(items_data),
        "students": items_data,
    }), 200


def _student_for_view(student_id):
    student = StudentRepository.get_by_id(student_id)
    if not student:
        return None, error_response(
            "STUDENT_NOT_FOUND",
            f"Không tìm thấy sinh viên với mã '{student_id}'.",
            404,
        )

    admin = g.current_admin
    if admin.role != "SUPER_ADMIN":
        enrollment = (
            db.session.query(Enrollment)
            .join(Subject, Enrollment.subject_id == Subject.subject_id)
            .filter(
                Enrollment.student_id == student_id,
                Enrollment.deleted_at.is_(None),
                Subject.instructor_id == admin.admin_id,
                Subject.deleted_at.is_(None),
            )
            .first()
        )
        if enrollment is None:
            return None, error_response(
                "FORBIDDEN",
                "Giảng viên chỉ được xem sinh viên thuộc lớp học phần mình phụ trách.",
                403,
            )

    return student, None


@api_bp.route("/students/<string:student_id>", methods=["GET"])
@require_auth
def get_student_detail(student_id: str):
    student, err = _student_for_view(student_id)
    if err is not None:
        return err

    return jsonify({"student": student.to_public_dict()}), 200

@api_bp.get("/students/<string:student_id>/photo")
@require_auth
def get_student_photo(student_id: str):
    student, err = _student_for_view(student_id)
    if err is not None:
        return err

    try:
        content = StudentPhotoService.read_photo(student.photo_path)
    except (FileNotFoundError, PhotoValidationError):
        return error_response(
            "PHOTO_NOT_FOUND",
            "Không tìm thấy ảnh sinh viên.",
            404,
        )

    if content.startswith(b"\xff\xd8\xff"):
        mimetype = "image/jpeg"
    elif content.startswith(b"\x89PNG\r\n\x1a\n"):
        mimetype = "image/png"
    else:
        return error_response(
            "PHOTO_NOT_FOUND",
            "Ảnh sinh viên không hợp lệ.",
            404,
        )

    return Response(
        content,
        mimetype=mimetype,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _face_already_registered_response(exc, admin):
    db.session.rollback()

    duplicate_id = exc.student_id
    # Kiểm tra quyền trước khi tiết lộ mã sinh viên bị trùng.
    if duplicate_id and admin.role != "SUPER_ADMIN":
        accessible = (
            db.session.query(Enrollment)
            .join(Subject, Enrollment.subject_id == Subject.subject_id)
            .filter(
                Enrollment.student_id == duplicate_id,
                Enrollment.deleted_at.is_(None),
                Subject.instructor_id == admin.admin_id,
                Subject.deleted_at.is_(None),
            )
            .first()
        )
        if accessible is None:
            duplicate_id = None

    return error_response(
        "FACE_ALREADY_REGISTERED",
        str(exc),
        409,
        details={"student_id": duplicate_id},
    )


@api_bp.route("/students", methods=["POST"])
def create_student():
    admin, err = _get_authenticated_admin()

    if err:
        return err

    # Ho tro JSON va multipart/form-data
    is_multipart = request.mimetype == "multipart/form-data"

    if is_multipart:
        data = request.form.to_dict()
        photo = request.files.get("photo")
    else:
        data = request.get_json(silent=True)
        photo = None

    if not isinstance(data, dict):
        return error_response(
            "INVALID_REQUEST",
            "Dữ liệu request không hợp lệ.",
            400
        )

    # Kiem tra thong tin sinh vien
    try:
        validated = StudentRegistrationService.validate_student_data(
            data
        )
    except StudentRegistrationError as exc:
        return error_response(
            "VALIDATION_ERROR",
            str(exc),
            422
        )

    student_id = validated["student_id"]
    subject_id = validated.get("subject_id")

    validation_err = validate_student_fields(
        full_name=validated.get("full_name"),
        phone=validated.get("phone"),
        email=validated.get("email"),
        class_name=validated.get("class_name"),
        require_full_name=True,
    )
    if validation_err:
        return error_response("VALIDATION_ERROR", validation_err, 422)

    # Giang vien phai dang ky sinh vien vao mon minh phu trach
    if admin.role != "SUPER_ADMIN" and not subject_id:
        return error_response(
            "SUBJECT_REQUIRED",
            "Giảng viên phải cung cấp subject_id.",
            422
        )

    # Kiem tra mon hoc va phan quyen
    if subject_id:
        subj = Subject.query.filter_by(
            subject_id=subject_id,
            deleted_at=None
        ).first()

        if not subj:
            return error_response(
                "SUBJECT_NOT_FOUND",
                f"Không tìm thấy môn học '{subject_id}'.",
                404
            )

        if (
            admin.role != "SUPER_ADMIN"
            and subj.instructor_id != admin.admin_id
        ):
            return error_response(
                "FORBIDDEN",
                "Giảng viên chỉ được thao tác trên môn học mình phụ trách.",
                403
            )

    # Kiem tra trung ma sinh vien
    if StudentRepository.get_by_id(student_id):
        return error_response(
            "STUDENT_CONFLICT",
            f"Sinh viên '{student_id}' đã tồn tại.",
            409
        )

    # Kiem tra trung email truoc khi tao sinh vien
    from app.student_routes import (
        _login_email,
        _reserved_emails,
    )

    email = _login_email(validated.get("email"))

    if email:
        reserved = _reserved_emails({email})

        existing_student = Student.query.filter(
            db.func.lower(db.func.trim(Student.email)) == email,
            Student.deleted_at.is_(None),
        ).first()

        if email in reserved or existing_student is not None:
            return error_response(
                "EMAIL_TAKEN",
                "Email đã được sử dụng trong hệ thống.",
                409
            )

    try:
        if is_multipart:
            # Luong dang ky sinh vien co anh
            student = StudentRegistrationService.register_student(
                data,
                photo
            )
        else:
            # Giu luong JSON cu, khong cho client tu gan
            # duong dan anh hoac vector 512
            legacy_data = dict(data)

            legacy_data.pop("photo_path", None)
            legacy_data.pop("face_embedding_512", None)
            legacy_data.pop("photo_sha256", None)
            legacy_data.update(validated)

            student = StudentRepository.create_student(
                legacy_data,
                subject_id=subject_id
            )

    except FaceAlreadyRegisteredError as exc:
        return _face_already_registered_response(exc, admin)

    except PhotoValidationError as exc:
        db.session.rollback()
        return error_response(
            "INVALID_PHOTO",
            str(exc),
            400
        )

    except (
    InvalidImageFormatError,
    NoFaceDetectedError,
    MultipleFacesDetectedError,
    FaceQualityError,
    ) as exc:
        db.session.rollback()
        return error_response(
            "INVALID_FACE_IMAGE",
            str(exc),
            422
        )

    except FaceServiceTimeoutError:
        db.session.rollback()
        return error_response(
            "FACE_SERVICE_TIMEOUT",
            "Face Service xử lý quá thời gian.",
            504
        )

    except FaceServiceAuthError:
        db.session.rollback()
        current_app.logger.error("Face Service tu choi API key.")
        return error_response(
            "FACE_SERVICE_AUTH_ERROR",
            "Server không xác thực được với Face Service (kiểm tra API key).",
            502
        )

    except (FaceServiceModelMismatchError, InvalidModelError):
        db.session.rollback()
        current_app.logger.error("Face Service tra sai/khong ho tro model.")
        return error_response(
            "FACE_SERVICE_MODEL_MISMATCH",
            "Face Service trả về mô hình không khớp (cần model mbf 512).",
            502
        )

    except FaceServiceUnavailableError:
        db.session.rollback()
        return error_response(
            "FACE_SERVICE_UNAVAILABLE",
            "Face Service chưa sẵn sàng.",
            503
        )
    except FaceServiceError:
        db.session.rollback()

        current_app.logger.exception(
            "Face Service failed during student registration"
        )

        return error_response(
            "FACE_SERVICE_ERROR",
            "Face Service không thể xử lý ảnh sinh viên.",
            502
        )

    except StudentRegistrationError as exc:
        db.session.rollback()
        return error_response(
            "REGISTRATION_ERROR",
            str(exc),
            422
        )

    except ValueError as exc:
        db.session.rollback()
        return error_response(
            "VALIDATION_ERROR",
            str(exc),
            422
        )

    except Exception:
        db.session.rollback()

        current_app.logger.exception(
            "Student registration failed"
        )

        return error_response(
            "INTERNAL_ERROR",
            "Không thể đăng ký sinh viên.",
            500
        )

        # Tự động cấp tài khoản sau khi tạo hồ sơ thành công.
    from app.student_routes import _provision_account
    import secrets

    student_data = student.to_public_dict()
    email = _login_email(student.email)

    invitation_status = "failed"

    if not email:
        invitation_status = "no_email"
    else:
        alphabet = (
            "ABCDEFGHJKLMNPQRSTUVWXYZ"
            "abcdefghijkmnpqrstuvwxyz"
            "23456789"
        )

        password = "".join(
            secrets.choice(alphabet)
            for _ in range(12)
        )

        g.current_admin = admin

        try:
            result, error = _provision_account(
                student_id,
                data={
                    "email": email,
                    "password": password,
                    "automatic": True,
                },
                auto_subject_id=subject_id,
            )

            if error is not None:
                if error[1] == 409:
                    invitation_status = "conflict"
                else:
                    invitation_status = "failed"

            elif result.get("email_status") == "sent":
                invitation_status = "sent"

            elif result.get("email_status") == "not_configured":
                invitation_status = "not_configured"

            else:
                invitation_status = "mail_failed"

        except Exception:
            db.session.rollback()
            invitation_status = "failed"

            current_app.logger.error(
                "Automatic student account provisioning failed."
            )

    return jsonify({
            "status": "created",
            "message": "Tạo sinh viên thành công.",
            "student_id": student_data.get("student_id"),
            "student": student_data,
            "invitation_status": invitation_status,
        }), 201


@api_bp.route("/students/<string:student_id>", methods=["PUT"])
def update_student(student_id: str):
    admin, err = _get_authenticated_admin()

    if err:
        return err

    # Kiểm tra sinh viên tồn tại
    student = StudentRepository.get_by_id(student_id)

    if not student:
        return error_response(
            "STUDENT_NOT_FOUND",
            f"Không tìm thấy sinh viên với mã '{student_id}'.",
            404
        )

    # Kiểm tra quyền của giảng viên
    if admin.role != "SUPER_ADMIN":
        enrolled_in_my_subjects = (
            db.session.query(Enrollment)
            .join(
                Subject,
                Enrollment.subject_id == Subject.subject_id
            )
            .filter(
                Enrollment.student_id == student_id,
                Enrollment.deleted_at.is_(None),
                Subject.instructor_id == admin.admin_id,
                Subject.deleted_at.is_(None),
            )
            .first()
        )

        if not enrolled_in_my_subjects:
            return error_response(
                "FORBIDDEN",
                "Giảng viên chỉ được chỉnh sửa sinh viên thuộc lớp học phần mình phụ trách.",
                403
            )

    try:
        # Cập nhật sinh viên bằng multipart/form-data
        if request.mimetype == "multipart/form-data":

            photo = request.files.get("photo")
            form_data = request.form.to_dict()

            allowed_fields = {
                "full_name",
                "email",
                "phone",
                "class_name",
            }

            unknown_fields = set(form_data) - allowed_fields

            if unknown_fields:
                return error_response(
                    "INVALID_REQUEST",
                    "Trường không được hỗ trợ: "
                    + ", ".join(sorted(unknown_fields)),
                    400
                )

            data = {
                field: (form_data[field].strip() or None) if field == "class_name" else form_data[field].strip()
                for field in allowed_fields
                if field in form_data
            }

            # Kiểm tra thông tin sinh viên
            validation_err = validate_student_fields(
                full_name=data.get("full_name"),
                phone=data.get("phone"),
                email=data.get("email"),
                class_name=data.get("class_name"),
                require_full_name=("full_name" in data),
            )

            if validation_err:
                return error_response(
                    "VALIDATION_ERROR",
                    validation_err,
                    422
                )

            if photo is not None:
                # Cập nhật cả ảnh và thông tin
                updated = (
                    StudentRegistrationService.update_student_photo(
                        student_id,
                        photo,
                        student_data=data,
                    )
                )

            elif data:
                # Chỉ cập nhật thông tin
                updated = StudentRepository.update_student(
                    student_id,
                    data
                )

            else:
                return error_response(
                    "INVALID_REQUEST",
                    "Không có dữ liệu cần cập nhật.",
                    400
                )

        # Giữ chức năng cập nhật thông tin bằng JSON
        else:
            data = request.get_json(silent=True)

            if not isinstance(data, dict):
                return error_response(
                    "INVALID_JSON",
                    "Body request phải là JSON object.",
                    400
                )

            # Không cho phép sửa trực tiếp ảnh và vector
            protected_fields = {
                "photo_path",
                "face_embedding",
                "face_embedding_512",
                "photo_sha256",
            }
            if protected_fields.intersection(data):
                return error_response(
                    "INVALID_REQUEST",
                    "Vui lòng sử dụng API cập nhật ảnh để thay đổi dữ liệu nhận diện.",
                    400
                )

            validation_err = validate_student_fields(
                full_name=data.get("full_name") if "full_name" in data else None,
                phone=data.get("phone") if "phone" in data else None,
                email=data.get("email") if "email" in data else None,
                class_name=data.get("class_name") if "class_name" in data else None,
                require_full_name=("full_name" in data),
            )
            if validation_err:
                return error_response("VALIDATION_ERROR", validation_err, 422)

            if "class_name" in data and isinstance(data["class_name"], str):
                data["class_name"] = data["class_name"].strip() or None

            updated = StudentRepository.update_student(
                student_id,
                data
            )

        if updated is None:
            return error_response(
                "STUDENT_NOT_FOUND",
                "Không tìm thấy sinh viên.",
                404
            )

    except PhotoValidationError as exc:
        db.session.rollback()
        return error_response(
            "INVALID_PHOTO",
            str(exc),
            400
        )

    except (
        InvalidImageFormatError,
        NoFaceDetectedError,
        MultipleFacesDetectedError,
        FaceQualityError,
    ) as exc:
        db.session.rollback()
        return error_response(
            "INVALID_FACE_IMAGE",
            str(exc) or "Ảnh không đáp ứng yêu cầu nhận diện khuôn mặt.",
            422
        )

    except FaceServiceTimeoutError:
        db.session.rollback()
        return error_response(
            "FACE_SERVICE_TIMEOUT",
            "Face Service xử lý quá thời gian.",
            504
        )

    except FaceServiceAuthError:
        db.session.rollback()
        current_app.logger.error("Face Service tu choi API key.")
        return error_response(
            "FACE_SERVICE_AUTH_ERROR",
            "Server không xác thực được với Face Service (kiểm tra API key).",
            502
        )

    except (FaceServiceModelMismatchError, InvalidModelError):
        db.session.rollback()
        current_app.logger.error("Face Service tra sai/khong ho tro model.")
        return error_response(
            "FACE_SERVICE_MODEL_MISMATCH",
            "Face Service trả về mô hình không khớp (cần model mbf 512).",
            502
        )

    except FaceServiceUnavailableError:
        db.session.rollback()
        return error_response(
            "FACE_SERVICE_UNAVAILABLE",
            "Face Service chưa sẵn sàng.",
            503
        )

    except FaceServiceError:
        db.session.rollback()

        current_app.logger.exception(
            "Face Service failed during student update"
        )

        return error_response(
            "FACE_SERVICE_ERROR",
            "Face Service không thể xử lý ảnh sinh viên.",
            502
        )
    
    except FaceAlreadyRegisteredError as exc:
        return _face_already_registered_response(exc, admin)
    
    except (StudentRegistrationError, ValueError) as exc:
        db.session.rollback()
        return error_response(
            "VALIDATION_ERROR",
            str(exc),
            422
        )

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Student update failed")
        return error_response(
            "INTERNAL_ERROR",
            "Không thể cập nhật sinh viên.",
            500
        )

    return jsonify({
        "status": "updated",
        "message": "Cập nhật sinh viên thành công.",
        "student": updated.to_public_dict()
    }), 200


@api_bp.route("/students/<string:student_id>", methods=["DELETE"])
def delete_student(student_id: str):
    admin, err = _get_authenticated_admin()
    if err:
        return err

    student = StudentRepository.get_by_id(student_id)
    if not student:
        return error_response("STUDENT_NOT_FOUND", f"Không tìm thấy sinh viên với mã '{student_id}'.", 404)

    if admin.role != "SUPER_ADMIN":
        enrolled_in_my_subjects = (
            db.session.query(Enrollment)
            .join(Subject, Enrollment.subject_id == Subject.subject_id)
            .filter(
                Enrollment.student_id == student_id,
                Enrollment.deleted_at.is_(None),
                Subject.instructor_id == admin.admin_id,
                Subject.deleted_at.is_(None),
            )
            .first()
        )
        if not enrolled_in_my_subjects:
            return error_response("FORBIDDEN", "Giảng viên chỉ được xóa sinh viên thuộc lớp học phần mình phụ trách.", 403)

    StudentRepository.soft_delete_student(student_id)
    return jsonify({
        "status": "deleted",
        "message": f"Đã xóa mềm sinh viên '{student_id}'.",
        "student_id": student_id,
    }), 200


# ==========================================
# GĐ 3: API ĐIỂM DANH (POST & GET /attendance)
# ==========================================

def _handle_attendance_record(is_face_mode: bool = False):
    admin, err = _get_authenticated_admin()
    if err:
        return err

    # 1. Hỗ trợ cả application/json và multipart/form-data
    image_file = None
    if request.is_json:
        data = request.get_json(silent=True) or {}
    else:
        # Form-data (chứa text fields và file ảnh)
        data = request.form.to_dict()
        image_file = request.files.get("image") or request.files.get("photo") or request.files.get("file")

    if not isinstance(data, dict):
        return error_response("INVALID_REQUEST", "Dữ liệu yêu cầu không hợp lệ.", 400)

    # Nếu gọi qua route /attendance/face hoặc có đính kèm ảnh thì kích hoạt chế độ xác thực khuôn mặt
    is_face_checkin = is_face_mode or (image_file is not None)

    student_id = (data.get("student_id") or "").strip()
    subject_id = (data.get("subject_id") or "").strip()
    checkin_time = (data.get("checkin_time") or "").strip()
    checkin_date = (data.get("checkin_date") or "").strip()
    uuid_str = (data.get("uuid") or "").strip() or None

    # Tự động điền ngày giờ nếu client điểm danh bằng ảnh không truyền
    VN_TIMEZONE = timezone(timedelta(hours=7))

    now_vn = datetime.now(VN_TIMEZONE)
    if is_face_checkin:
        if not checkin_time:
            checkin_time = now_vn.strftime("%H:%M:%S")
        if not checkin_date:
            checkin_date = now_vn.strftime("%Y-%m-%d")
        if not uuid_str:
            uuid_str = str(uuid.uuid4())

    if not student_id or not subject_id or not checkin_time or not checkin_date:
        return error_response(
            "VALIDATION_ERROR",
            "Các trường student_id, subject_id, checkin_time và checkin_date là bắt buộc.",
            422,
        )

    # Nếu là chế độ điểm danh bằng ảnh, bắt buộc phải có file ảnh
    if is_face_checkin and not image_file:
        return error_response(
            "MISSING_IMAGE",
            "Vui lòng đính kèm tệp ảnh khuôn mặt để điểm danh (trường 'image' hoặc 'photo').",
            422,
        )

    student = Student.query.filter_by(student_id=student_id, deleted_at=None).first()
    if not student:
        return error_response("STUDENT_NOT_FOUND", f"Không tìm thấy sinh viên với mã '{student_id}'.", 404)

    subject = Subject.query.filter_by(subject_id=subject_id, deleted_at=None).first()
    if not subject:
        return error_response("SUBJECT_NOT_FOUND", f"Không tìm thấy môn học với mã '{subject_id}'.", 404)

    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return error_response("FORBIDDEN", "Môn học này không thuộc quyền phụ trách của giảng viên.", 403)

    enr = Enrollment.query.filter_by(
        student_id=student_id,
        subject_id=subject_id,
        deleted_at=None,
        enrollment_status="Enrolled",
    ).first()
    if not enr:
        return error_response(
            "STUDENT_NOT_ENROLLED",
            f"Sinh viên '{student_id}' chưa ở trạng thái Enrolled trong môn học '{subject_id}'.",
            422,
        )

    # Nếu có điểm danh bằng ảnh, thực hiện xác thực khuôn mặt (Task 13, 14)
    verify_outcome = None
    if is_face_checkin:
        try:
            verify_outcome = FaceMatchingService.verify_face_with_model(student, image_file)
            if not verify_outcome.matched:
                # Không lưu điểm danh nếu xác thực thất bại
                return error_response(
                    verify_outcome.status,
                    verify_outcome.message,
                    verify_outcome.http_status,
                    details={
                        "score": round(float(verify_outcome.score), 4),
                        "threshold": round(float(verify_outcome.threshold), 4),
                        "model": verify_outcome.model,
                        "threshold_provisional": verify_outcome.threshold_provisional,
                    },
                )
        except FaceServiceUnavailableError as exc:
            # Lỗi service bên ngoài -> không lưu điểm danh
            return error_response("FACE_SERVICE_ERROR", str(exc), 503)
        except FaceQualityError as exc:
            return error_response("FACE_QUALITY_FAILED", str(exc), 422,
                                  details={"reason": exc.reason_code or "QUALITY_REJECTED"})
        except MultipleFacesDetectedError as exc:
            return error_response("MULTIPLE_FACES", str(exc), 422)
        except InvalidImageFormatError as exc:
            return error_response("INVALID_IMAGE", str(exc), 422)
        except FaceNotDetectedError as exc:
            # Ảnh không có khuôn mặt -> không lưu điểm danh
            return error_response("FACE_NOT_DETECTED", str(exc), 422)
        except Exception as exc:
            return error_response("VERIFICATION_ERROR", f"Lỗi trong quá trình xác thực khuôn mặt: {str(exc)}", 500)

    # Chỉ ghi điểm danh khi tất cả kiểm tra và xác thực đều hợp lệ
    checkin, is_created = CheckinRepository.record_checkin(
        student_id=student_id,
        subject_id=subject_id,
        checkin_time=checkin_time,
        checkin_date=checkin_date,
        uuid_str=uuid_str,
    )

    
    status_code = 201 if is_created else 200

    if not is_created:
        message = "Bản ghi điểm danh đã tồn tại."
    elif is_face_checkin:
        message = "Ghi nhận điểm danh bằng khuôn mặt thành công."
    else:
        message = "Ghi nhận điểm danh thành công."

    res_data = {
        "status": "created" if is_created else "already_exists",
        "created": is_created,
        "message": message,
        "checkin": checkin.to_dict(),
    }

    if verify_outcome is not None:
        res_data["score"] = round(float(verify_outcome.score), 4)
        res_data["threshold"] = round(float(verify_outcome.threshold), 4)
        res_data["model"] = verify_outcome.model
        res_data["threshold_provisional"] = verify_outcome.threshold_provisional

    return jsonify(res_data), status_code


@api_bp.route("/attendance", methods=["POST"])
def record_attendance():
    return _handle_attendance_record(is_face_mode=False)


@api_bp.route("/attendance/face", methods=["POST"])
def record_attendance_face():
    return _handle_attendance_record(is_face_mode=True)


@api_bp.route("/attendance/face/identify", methods=["POST"])
def identify_attendance_face():
    """Nhận diện 1:N và ghi nhận điểm danh, không yêu cầu mã sinh viên."""
    admin, err = _get_authenticated_admin()
    if err:
        return err

    subject_id = (request.form.get("subject_id") or "").strip()
    image_file = request.files.get("image") or request.files.get("photo") or request.files.get("file")
    if not subject_id:
        return error_response("VALIDATION_ERROR", "Trường subject_id là bắt buộc.", 422)
    if not image_file:
        return error_response("MISSING_IMAGE", "Vui lòng đính kèm ảnh khuôn mặt (image).", 422)

    subject = Subject.query.filter_by(subject_id=subject_id, deleted_at=None).first()
    if not subject:
        return error_response("SUBJECT_NOT_FOUND", "Không tìm thấy môn học.", 404)
    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return error_response("FORBIDDEN", "Môn học không thuộc quyền phụ trách của giảng viên.", 403)

    try:
        match = FaceMatchingService.identify_face_from_image(subject_id, image_file, admin)
        if not match.matched:
            return error_response(match.status, match.message, match.http_status)
        student = Student.query.filter_by(student_id=match.student_id, deleted_at=None).first()
        if not student:
            return error_response("STUDENT_NOT_FOUND", "Không tìm thấy sinh viên.", 404)

        now = datetime.now(timezone(timedelta(hours=7)))
        checkin, created = CheckinRepository.record_identified_checkin(
            student_id=student.student_id, subject_id=subject_id,
            checkin_time=now.strftime("%H:%M:%S"), checkin_date=now.strftime("%Y-%m-%d"),
        )
        if checkin is None:
            return error_response("STUDENT_NOT_ENROLLED", "Sinh viên chưa ghi danh môn học.", 422)

        return jsonify({
            "status": "created" if created else "already_exists",
            "created": created,
            "already_checked_in": not created,
            "message": "Điểm danh thành công." if created else "Sinh viên đã điểm danh môn này trong ngày.",
            "student_id": student.student_id,
            "full_name": student.full_name,
            "subject_id": subject_id,
            "checkin_time": checkin.checkin_time,
            "checkin_date": checkin.checkin_date,
            "checkin": checkin.to_dict(),
            "score": round(float(match.similarity), 4),
            "threshold": round(float(match.threshold), 4),
            "model": match.model,
        }), 201 if created else 200

    except FaceQualityError as exc:
        return error_response("FACE_QUALITY_FAILED", str(exc), 422,
                              details={"reason": exc.reason_code or "QUALITY_REJECTED"})
    except FaceNotDetectedError as exc:
        return error_response("FACE_NOT_DETECTED", str(exc), 422)
    except MultipleFacesDetectedError as exc:
        return error_response("MULTIPLE_FACES", str(exc), 422)
    except InvalidImageFormatError as exc:
        return error_response("INVALID_IMAGE", str(exc), 422)
    except FaceServiceUnavailableError as exc:
        return error_response("FACE_SERVICE_ERROR", str(exc), 503)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Automatic face attendance failed")
        return error_response("VERIFICATION_ERROR", "Không thể ghi nhận điểm danh tự động.", 500)


@api_bp.route("/attendance", methods=["GET"])
@require_auth
def list_attendance():
    limit, offset, err = _parse_pagination()
    if err is not None:
        return err
    subject_id = request.args.get("subject_id")
    checkin_date = request.args.get("date") or request.args.get("checkin_date")
    student_id = request.args.get("student_id")

    limit = max(
        1,
        min(request.args.get("limit", 100, type=int), 500)
    )
    offset = max(
        0,
        request.args.get("offset", 0, type=int)
    )

    # ADMIN không được truy cập môn học của người khác
    if subject_id and not can_access_subject(subject_id):
        return error_response(
            "FORBIDDEN",
            "Bạn không có quyền truy cập dữ liệu điểm danh của môn học này.",
            403,
        )

    items, total = CheckinRepository.get_history(
        subject_id=subject_id,
        checkin_date=checkin_date,
        student_id=student_id,
        limit=limit,
        offset=offset,
    )

    items_data = [c.to_dict() for c in items]

    return jsonify({
        "items": items_data,
        "total": total,
        "limit": limit,
        "offset": offset,
        "count": len(items_data),
        "attendance": items_data,
    }), 200


# ==========================================
# GĐ 8: CHUẨN HÓA API SUBJECTS & ADMINS
# ==========================================

@api_bp.route("/subjects", methods=["GET"])
@require_auth
def list_subjects():
    limit, offset, err = _parse_pagination()
    if err is not None:
        return err
    q = request.args.get("q")
    sort = request.args.get("sort")
    instructor_id = request.args.get("instructor_id")

    query = Subject.query.filter(Subject.deleted_at.is_(None))
    query = filter_accessible(query, Subject)

    if instructor_id:
        query = query.filter(Subject.instructor_id == instructor_id)

    if q:
        kw = f"%{q.strip()}%"
        query = query.filter(
            (Subject.subject_id.ilike(kw))
            | (Subject.subject_name.ilike(kw))
            | (Subject.description.ilike(kw))
        )

    if sort:
        parts = sort.split(":")
        col_name = parts[0]
        direction = parts[1].lower() if len(parts) > 1 else "asc"
        col = getattr(Subject, col_name, None)
        if col is not None:
            query = query.order_by(col.desc() if direction == "desc" else col.asc())
        else:
            query = query.order_by(Subject.subject_id.asc())
    else:
        query = query.order_by(Subject.subject_id.asc())

    
    total = query.count()
    subjects = query.limit(limit).offset(offset).all()

    counts = SubjectRepository.student_counts(
        [s.subject_id for s in subjects]
    )

    items_data = [
        dict(
            s.to_dict(),
            student_count=counts.get(s.subject_id, 0)
        )
        for s in subjects
    ]


    return jsonify({
        "items": items_data,
        "total": total,
        "limit": limit,
        "offset": offset,
        "count": len(items_data),
        "subjects": items_data,
    }), 200


@api_bp.route("/subjects/<string:subject_id>", methods=["GET"])
@require_auth
def get_subject_detail(subject_id: str):
    admin, err = _get_authenticated_admin()
    if err:
        return err

    subject = SubjectRepository.get_by_id(subject_id)
    if not subject:
        return error_response("SUBJECT_NOT_FOUND", f"Không tìm thấy môn học với mã '{subject_id}'.", 404)

    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return error_response("FORBIDDEN", "Bạn không có quyền xem thông tin môn học này.", 403)

    
    counts = SubjectRepository.student_counts([subject_id])

    return jsonify({
        "subject": dict(
            subject.to_dict(),
            student_count=counts.get(subject_id, 0)
        )
    }), 200



def _validate_subject_assignment(data):
    if "instructor_id" in data:
        instructor_id = data["instructor_id"]

        if not isinstance(instructor_id, str) or not instructor_id.strip():
            return error_response(
                "VALIDATION_ERROR", "Mã giảng viên không tồn tại.", 422
            )

        instructor_id = instructor_id.strip()
        if AdminRepository.get_by_id(instructor_id) is None:
            return error_response(
                "VALIDATION_ERROR", "Mã giảng viên không tồn tại.", 422
            )

        data["instructor_id"] = instructor_id

    if "subject_status" in data:
        allowed_statuses = ("ASSIGNED", "UNASSIGNED", "ACTIVE")
        if data["subject_status"] not in allowed_statuses:
            return error_response(
                "VALIDATION_ERROR",
                "Trạng thái môn học phải là ASSIGNED, UNASSIGNED hoặc ACTIVE.",
                422,
            )

    if "time_slot" in data:
        ok_slot, err_slot = validate_subject_time_slot(data.get("time_slot"))
        if not ok_slot:
            return error_response("VALIDATION_ERROR", err_slot, 422)

    return None

@api_bp.route("/subjects", methods=["POST"])
@require_auth
def create_subject():
    admin, err = _get_authenticated_admin()
    if err:
        return err

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("INVALID_JSON", "Body request phải là JSON object.", 400)

    subject_id = (data.get("subject_id") or "").strip()
    subject_name = (data.get("subject_name") or "").strip()

    if not subject_id or not subject_name:
        return error_response("VALIDATION_ERROR", "Trường subject_id và subject_name là bắt buộc.", 422)

    try:
        norm_start, norm_end = validate_semester_dates(
            data.get("semester_start_date"),
            data.get("semester_end_date"),
            start_provided=True,
            end_provided=True,
        )
    except ValueError as exc:
        return error_response("VALIDATION_ERROR", str(exc), 422)

    ok_credits, norm_credits, err_credits = validate_subject_credits(data.get("credits"))
    if not ok_credits:
        return error_response("VALIDATION_ERROR", err_credits, 422)

    ok_desc, norm_desc, err_desc = validate_subject_description(data.get("description"))
    if not ok_desc:
        return error_response("VALIDATION_ERROR", err_desc, 422)

    data["subject_id"] = subject_id
    data["subject_name"] = subject_name
    data["semester_start_date"] = norm_start
    data["semester_end_date"] = norm_end
    data["credits"] = norm_credits
    data["description"] = norm_desc
    validation_error = _validate_subject_assignment(data)
    if validation_error is not None:
        return validation_error

    # Phân quyền: nếu là giảng viên (ADMIN), tự động gán instructor_id là chính mình
    if admin.role != "SUPER_ADMIN":
        data["instructor_id"] = admin.admin_id
    else:
        if not data.get("instructor_id"):
            data["instructor_id"] = admin.admin_id

    data["created_by"] = admin.admin_id

    try:
        existing = SubjectRepository.get_by_id(subject_id, include_deleted=True)
        if existing:
            if existing.deleted_at is None:
                return error_response(
                    "SUBJECT_CONFLICT",
                    f"Môn học với mã '{subject_id}' đã tồn tại.",
                    409,
                )

            existing.deleted_at = None
            existing.subject_name = subject_name
            existing.time_slot = data.get("time_slot")
            existing.instructor_id = data["instructor_id"]
            existing.subject_status = data.get("subject_status", "ASSIGNED")
            existing.semester_start_date = norm_start
            existing.semester_end_date = norm_end
            existing.credits = norm_credits
            existing.description = norm_desc
            existing.updated_at = SubjectRepository.get_current_time()
            db.session.commit()
            return jsonify(existing.to_dict()), 201

        new_subj = SubjectRepository.create(data)
        return jsonify(new_subj.to_dict()), 201

    except (IntegrityError, DataError) as exc:
        db.session.rollback()
        original = getattr(exc, "orig", None)
        constraint = getattr(getattr(original, "diag", None), "constraint_name", "") or ""

        if getattr(original, "pgcode", None) == "23503" and "instructor" in constraint:
            return error_response(
                "VALIDATION_ERROR", "Mã giảng viên không tồn tại.", 422
            )
        if getattr(original, "pgcode", None) == "23505":
            return error_response("SUBJECT_CONFLICT", "Dữ liệu môn học đã tồn tại.", 409)

        return error_response("VALIDATION_ERROR", "Dữ liệu môn học không hợp lệ.", 422)

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to create subject")
        return error_response("CREATE_SUBJECT_FAILED", "Không thể tạo môn học.", 500)

@api_bp.route("/subjects/<string:subject_id>", methods=["PUT"])
@require_auth
def update_subject(subject_id: str):
    admin, err = _get_authenticated_admin()
    if err:
        return err

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("INVALID_JSON", "Body request phải là JSON object.", 400)

    subject = SubjectRepository.get_by_id(subject_id)
    if not subject:
        return error_response("SUBJECT_NOT_FOUND", f"Không tìm thấy môn học với mã '{subject_id}'.", 404)

    # Phân quyền: Giảng viên chỉ được sửa môn của chính mình
    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return error_response("FORBIDDEN", "Bạn không có quyền chỉnh sửa môn học này.", 403)

    validation_error = _validate_subject_assignment(data)
    if validation_error is not None:
        return validation_error

    if admin.role != "SUPER_ADMIN" and "instructor_id" in data:
        data["instructor_id"] = admin.admin_id
    if admin.role != "SUPER_ADMIN" and "instructor_id" in data:
        data["instructor_id"] = admin.admin_id

    start_provided = "semester_start_date" in data
    end_provided = "semester_end_date" in data
    if start_provided or end_provided:
        try:
            norm_start, norm_end = validate_semester_dates(
                data.get("semester_start_date"),
                data.get("semester_end_date"),
                existing_start=subject.semester_start_date,
                existing_end=subject.semester_end_date,
                start_provided=start_provided,
                end_provided=end_provided,
            )
        except ValueError as exc:
            return error_response("VALIDATION_ERROR", str(exc), 422)
        if start_provided:
            data["semester_start_date"] = norm_start
        if end_provided:
            data["semester_end_date"] = norm_end

    if "credits" in data:
        ok_credits, norm_credits, err_credits = validate_subject_credits(data.get("credits"))
        if not ok_credits:
            return error_response("VALIDATION_ERROR", err_credits, 422)
        data["credits"] = norm_credits

    if "description" in data:
        ok_desc, norm_desc, err_desc = validate_subject_description(data.get("description"))
        if not ok_desc:
            return error_response("VALIDATION_ERROR", err_desc, 422)
        data["description"] = norm_desc

    try:
        updated = SubjectRepository.update(subject_id, data)
    except (IntegrityError, DataError):
        db.session.rollback()
        return error_response(
            "VALIDATION_ERROR", "Dữ liệu môn học không hợp lệ.", 422
        )

    return jsonify(updated.to_dict()), 200


@api_bp.route("/subjects/<string:subject_id>", methods=["DELETE"])
@require_auth
def delete_subject(subject_id: str):
    admin, err = _get_authenticated_admin()
    if err:
        return err

    subject = SubjectRepository.get_by_id(subject_id)
    if not subject:
        return error_response("SUBJECT_NOT_FOUND", f"Không tìm thấy môn học với mã '{subject_id}'.", 404)

    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return error_response("FORBIDDEN", "Bạn không có quyền xóa môn học này.", 403)

    SubjectRepository.soft_delete(subject_id)
    return "", 204


@api_bp.route("/subjects/<string:subject_id>/students", methods=["GET"])
@require_auth
def get_subject_students(subject_id: str):
    admin, err = _get_authenticated_admin()
    if err:
        return err

    subject = SubjectRepository.get_by_id(subject_id)
    if not subject:
        return error_response("SUBJECT_NOT_FOUND", f"Không tìm thấy môn học với mã '{subject_id}'.", 404)

    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return error_response("FORBIDDEN", "Bạn không có quyền xem danh sách sinh viên của môn học này.", 403)

    limit = max(1, min(request.args.get("limit", 50, type=int), 500))
    offset = max(0, request.args.get("offset", 0, type=int))
    q = request.args.get("q")

    items, total = SubjectRepository.get_enrolled_students(subject_id, limit=limit, offset=offset, q=q)
    return jsonify({
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }), 200


@api_bp.route("/subjects/<string:subject_id>/students", methods=["POST"])
@require_auth
def enroll_student_to_subject(subject_id: str):
    admin, err = _get_authenticated_admin()
    if err:
        return err

    subject = SubjectRepository.get_by_id(subject_id)
    if not subject:
        return error_response("SUBJECT_NOT_FOUND", f"Không tìm thấy môn học với mã '{subject_id}'.", 404)

    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return error_response("FORBIDDEN", "Bạn không có quyền ghi danh sinh viên vào môn học này.", 403)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("INVALID_JSON", "Body request phải là JSON object.", 400)

    student_id = (data.get("student_id") or "").strip()
    if not student_id:
        return error_response("VALIDATION_ERROR", "Trường student_id là bắt buộc.", 422)

    raw_enrollment_status = data.get("enrollment_status", "Enrolled")
    try:
        enrollment_status = validate_enrollment_status(raw_enrollment_status)
    except ValueError as exc:
        return error_response("VALIDATION_ERROR", str(exc), 422)

    if enrollment_status == "ACTIVE":
        enrollment_status = "Enrolled"

    try:
        enr, already_exists = SubjectRepository.enroll_student(subject_id, student_id, enrollment_status)
        if already_exists:
            return error_response("ENROLLMENT_CONFLICT", f"Sinh viên '{student_id}' đã được ghi danh vào môn học này.", 409)
        return jsonify(enr.to_dict()), 201
    except KeyError as ke:
        return error_response("NOT_FOUND", str(ke), 404)
    except Exception as exc:
        db.session.rollback()
        return error_response("ENROLL_FAILED", f"Lỗi ghi danh: {str(exc)}", 400)


@api_bp.route("/subjects/<string:subject_id>/students/<string:student_id>", methods=["DELETE"])
@require_auth
def unenroll_student_from_subject(subject_id: str, student_id: str):
    admin, err = _get_authenticated_admin()
    if err:
        return err

    subject = SubjectRepository.get_by_id(subject_id)
    if not subject:
        return error_response("SUBJECT_NOT_FOUND", f"Không tìm thấy môn học với mã '{subject_id}'.", 404)

    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return error_response("FORBIDDEN", "Bạn không có quyền hủy ghi danh sinh viên của môn học này.", 403)

    success = SubjectRepository.unenroll_student(subject_id, student_id)
    if not success:
        return error_response("ENROLLMENT_NOT_FOUND", f"Sinh viên '{student_id}' chưa ghi danh hoặc đã bị hủy khỏi môn học này.", 404)

    return "", 204


@api_bp.route("/admins", methods=["GET"])
@require_auth
def list_admins():
    limit, offset, err = _parse_pagination()
    if err is not None:
        return err
    q = request.args.get("q")
    sort = request.args.get("sort")

    query = Admin.query.filter(Admin.deleted_at.is_(None))
    query = filter_accessible(query, Admin)

    role = request.args.get("role")
    if role is not None:
        if role not in ("ADMIN", "SUPER_ADMIN"):
            return error_response(
                "VALIDATION_ERROR", "Role phải là ADMIN hoặc SUPER_ADMIN.", 422
            )
        query = query.filter(Admin.role == role)

    if q:
        kw = f"%{q.strip()}%"
        query = query.filter(
            (Admin.admin_id.ilike(kw))
            | (Admin.full_name.ilike(kw))
            | (Admin.email.ilike(kw))
            | (Admin.phone.ilike(kw))
        )

    if sort:
        parts = sort.split(":")
        col_name = parts[0]
        direction = parts[1].lower() if len(parts) > 1 else "asc"
        col = getattr(Admin, col_name, None)
        if col is not None:
            query = query.order_by(col.desc() if direction == "desc" else col.asc())
        else:
            query = query.order_by(Admin.admin_id.asc())
    else:
        query = query.order_by(Admin.admin_id.asc())

    total = query.count()
    admins = query.limit(limit).offset(offset).all()
    items_data = [a.to_dict(include_password=False) for a in admins]

    return jsonify({
        "items": items_data,
        "total": total,
        "limit": limit,
        "offset": offset,
        "count": len(items_data),
        "admins": items_data,
    }), 200


@api_bp.route("/admins/<string:admin_id>", methods=["GET"])
@require_auth
def get_admin_detail(admin_id: str):
    current_admin, err = _get_authenticated_admin()
    if err:
        return err

    if current_admin.role != "SUPER_ADMIN" and admin_id != current_admin.admin_id:
        return error_response("FORBIDDEN", "Bạn không có quyền xem thông tin tài khoản quản trị khác.", 403)

    target_admin = AdminRepository.get_by_id(admin_id)
    if not target_admin:
        return error_response("ADMIN_NOT_FOUND", f"Không tìm thấy tài khoản quản trị viên '{admin_id}'.", 404)
    return jsonify({"admin": target_admin.to_dict(include_password=False)}), 200


@api_bp.route("/admins/<string:admin_id>", methods=["PUT"])
@require_auth
def update_admin(admin_id: str):
    """Cập nhật thông tin tài khoản quản trị viên / giảng viên."""
    current_admin, err = _get_authenticated_admin()
    if err:
        return err

    if current_admin.role != "SUPER_ADMIN" and admin_id != current_admin.admin_id:
        return error_response(
            "FORBIDDEN",
            "Bạn không có quyền chỉnh sửa tài khoản quản trị viên khác.",
            403,
        )

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("INVALID_JSON", "Body request phải là JSON object.", 400)

    if not data:
        return error_response("INVALID_REQUEST", "Không có dữ liệu cần cập nhật.", 400)

    protected_fields = {
        "admin_id",
        "photo_path",
        "face_embedding",
        "face_embedding_512",
        "face_embedding_512_model",
        "photo_sha256",
        "uuid",
        "seq",
        "deleted_at",
        "updated_at",
        "auth_version",
    }
    if protected_fields.intersection(data):
        return error_response(
            "INVALID_REQUEST",
            "Không được phép cập nhật trực tiếp các trường hệ thống hoặc dữ liệu khuôn mặt qua API này.",
            400,
        )

    allowed_fields = {
        "full_name",
        "email",
        "phone",
        "date_of_birth",
        "gender",
        "description",
        "admin_code",
        "role",
        "is_active",
        "password",
    }
    unknown_fields = set(data) - allowed_fields
    if unknown_fields:
        return error_response(
            "INVALID_REQUEST",
            "Trường không được hỗ trợ: " + ", ".join(sorted(unknown_fields)),
            400,
        )

    # Giảng viên thường không được tự đổi role hoặc trạng thái is_active
    if current_admin.role != "SUPER_ADMIN" and ({"role", "is_active"} & set(data)):
        return error_response(
            "FORBIDDEN",
            "Chỉ Super Admin được thay đổi vai trò (role) hoặc trạng thái hoạt động (is_active).",
            403,
        )

    target_admin = AdminRepository.get_by_id(admin_id)
    if not target_admin:
        return error_response(
            "ADMIN_NOT_FOUND",
            f"Không tìm thấy tài khoản quản trị viên '{admin_id}'.",
            404,
        )

    update_payload = {}

    if "email" in data or "admin_code" in data:
        db.session.execute(db.text("SELECT pg_advisory_xact_lock(78112601)"))

    if "full_name" in data:
        raw_name = data["full_name"]
        if not isinstance(raw_name, str) or not raw_name.strip() or len(raw_name.strip()) > 255:
            return error_response(
                "VALIDATION_ERROR",
                "Họ tên (full_name) phải là chuỗi không rỗng (tối đa 255 ký tự).",
                422,
            )
        update_payload["full_name"] = raw_name.strip()

    if "admin_code" in data:
        code = data["admin_code"]
        if isinstance(code, str) and code.strip() != target_admin.admin_code and _student_email_exists(code.strip().lower()):
            return error_response("EMAIL_CONFLICT", "Mã quản trị trùng email sinh viên.", 409)

    if "email" in data:
        raw_email = data["email"]
        if not isinstance(raw_email, str) or not raw_email.strip():
            return error_response("VALIDATION_ERROR", "Email không được để trống.", 422)
        norm_email = raw_email.strip().lower()
        ok_email, err_email = validate_student_email(norm_email)
        if not ok_email:
            return error_response("VALIDATION_ERROR", err_email, 422)
        if norm_email != target_admin.email.strip().lower():
            existing_email = AdminRepository.get_by_email(norm_email, include_deleted=True)
            if existing_email is not None and existing_email.admin_id != target_admin.admin_id:
                return error_response(
                    "EMAIL_CONFLICT",
                    f"Email '{norm_email}' đã được sử dụng bởi tài khoản quản trị khác.",
                    409,
                )
            if _student_email_exists(norm_email):
                return error_response(
                    "EMAIL_CONFLICT",
                    f"Email '{norm_email}' đang được tài khoản sinh viên sử dụng.",
                    409,
                )
        update_payload["email"] = norm_email

    if "phone" in data:
        raw_phone = data["phone"]
        if raw_phone is not None and not isinstance(raw_phone, str):
            return error_response("VALIDATION_ERROR", "Số điện thoại phải là chuỗi hoặc null.", 422)
        ok_phone, err_phone = validate_student_phone(raw_phone)
        if not ok_phone:
            return error_response("VALIDATION_ERROR", err_phone, 422)
        update_payload["phone"] = raw_phone.strip() if isinstance(raw_phone, str) and raw_phone.strip() else None

    for str_field, max_len in (
        ("date_of_birth", 50),
        ("gender", 50),
        ("admin_code", 100),
        ("description", 2000),
    ):
        if str_field in data:
            val = data[str_field]
            if val is not None:
                if not isinstance(val, str) or len(val.strip()) > max_len:
                    return error_response(
                        "VALIDATION_ERROR",
                        f"Trường '{str_field}' phải là chuỗi (tối đa {max_len} ký tự) hoặc null.",
                        422,
                    )
                val = val.strip() or None
            update_payload[str_field] = val

    if "role" in data:
        raw_role = data["role"]
        if not isinstance(raw_role, str) or raw_role.strip().upper() not in ("ADMIN", "SUPER_ADMIN"):
            return error_response(
                "VALIDATION_ERROR",
                "Vai trò (role) chỉ chấp nhận 'ADMIN' hoặc 'SUPER_ADMIN'.",
                422,
            )
        new_role = raw_role.strip().upper()
        if (
            target_admin.role == "SUPER_ADMIN"
            and new_role != "SUPER_ADMIN"
            and AdminRepository.count_active_super_admins(exclude_admin_id=target_admin.admin_id) == 0
        ):
            return error_response(
                "LAST_SUPER_ADMIN",
                "Không thể hạ quyền tài khoản SUPER_ADMIN hoạt động cuối cùng của hệ thống.",
                409,
            )
        update_payload["role"] = new_role

    if "is_active" in data:
        raw_active = data["is_active"]
        if not isinstance(raw_active, bool):
            return error_response(
                "VALIDATION_ERROR",
                "Trường 'is_active' phải là kiểu boolean (true/false).",
                422,
            )
        if (
            not raw_active
            and target_admin.role == "SUPER_ADMIN"
            and AdminRepository.count_active_super_admins(exclude_admin_id=target_admin.admin_id) == 0
        ):
            return error_response(
                "LAST_SUPER_ADMIN",
                "Không thể vô hiệu hóa tài khoản SUPER_ADMIN hoạt động cuối cùng của hệ thống.",
                409,
            )
        update_payload["is_active"] = raw_active

    if "password" in data:
        raw_pw = data["password"]
        if not isinstance(raw_pw, str) or not (6 <= len(raw_pw) <= 128):
            return error_response(
                "VALIDATION_ERROR",
                "Mật khẩu mới phải là chuỗi có độ dài từ 6 đến 128 ký tự.",
                422,
            )
        update_payload["password"] = hash_password(raw_pw)

    try:
        updated = AdminRepository.update_admin(target_admin.admin_id, update_payload)
        db.session.add(
            AuditEvent(
                request_id=str(uuid.uuid4()),
                actor_type="ADMIN",
                actor_id=current_admin.admin_id,
                action="ADMIN_UPDATE",
                target_type="ADMIN",
                target_id=target_admin.admin_id,
                result="SUCCESS",
            )
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("EMAIL_CONFLICT", "Thông tin quản trị viên bị trùng lặp.", 409)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Update admin failed")
        return error_response("INTERNAL_ERROR", "Không thể cập nhật tài khoản quản trị viên.", 500)

    return jsonify({
        "status": "updated",
        "message": "Cập nhật tài khoản quản trị viên thành công.",
        "admin": updated.to_dict(include_password=False),
    }), 200


@api_bp.route("/admins/<string:admin_id>", methods=["DELETE"])
@require_auth
def delete_admin(admin_id: str):
    """Xóa mềm tài khoản quản trị viên / giảng viên (chỉ SUPER_ADMIN)."""
    current_admin, err = _get_authenticated_admin()
    if err:
        return err

    if current_admin.role != "SUPER_ADMIN":
        return error_response(
            "FORBIDDEN",
            "Chỉ Super Admin được quyền xóa tài khoản quản trị viên.",
            403,
        )

    target_admin = AdminRepository.get_by_id(admin_id)
    if not target_admin:
        return error_response(
            "ADMIN_NOT_FOUND",
            f"Không tìm thấy tài khoản quản trị viên '{admin_id}'.",
            404,
        )

    if target_admin.admin_id == current_admin.admin_id:
        return error_response(
            "CANNOT_DELETE_SELF",
            "Không thể tự xóa tài khoản quản trị viên đang đăng nhập.",
            400,
        )

    if (
        target_admin.role == "SUPER_ADMIN"
        and AdminRepository.count_active_super_admins(exclude_admin_id=target_admin.admin_id) == 0
    ):
        return error_response(
            "LAST_SUPER_ADMIN",
            "Không thể xóa tài khoản SUPER_ADMIN hoạt động cuối cùng của hệ thống.",
            409,
        )

    try:
        AdminRepository.soft_delete_admin(target_admin.admin_id)
        db.session.add(
            AuditEvent(
                request_id=str(uuid.uuid4()),
                actor_type="ADMIN",
                actor_id=current_admin.admin_id,
                action="ADMIN_DELETE",
                target_type="ADMIN",
                target_id=target_admin.admin_id,
                result="SUCCESS",
            )
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Delete admin failed")
        return error_response("INTERNAL_ERROR", "Không thể xóa tài khoản quản trị viên.", 500)

    return jsonify({
        "status": "deleted",
        "message": "Xóa tài khoản quản trị viên thành công.",
        "admin_id": target_admin.admin_id,
    }), 200


@api_bp.route("/import/csv", methods=["POST"])
@require_auth
def import_csv():
    admin, err = _get_authenticated_admin()
    if err:
        return err

    if "file" not in request.files:
        return error_response(
            "MISSING_FILE",
            "Thiếu tệp CSV tải lên (trường 'file' trong multipart/form-data là bắt buộc).",
            400,
        )

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        return error_response(
            "EMPTY_FILENAME",
            "Tên tệp tải lên không hợp lệ hoặc trống.",
            400,
        )

    raw_bytes = uploaded_file.read()
    if not raw_bytes or not raw_bytes.strip():
        return error_response(
            "EMPTY_FILE",
            "Tệp CSV tải lên rỗng.",
            400,
        )

    try:
        csv_content = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        csv_content = raw_bytes.decode("latin-1")

    import_type = request.form.get("type") or request.args.get("type")
    subject_id = request.form.get("subject_id") or request.args.get("subject_id")

    # Kiểm tra phân quyền (RBAC) ngay tại cổng API trước khi đưa vào hàng đợi nền
    import csv as _csv
    import io as _io

    clean_csv = csv_content.lstrip("\ufeff").strip()
    reader = _csv.reader(_io.StringIO(clean_csv))
    first_row = next(reader, [])
    headers = [str(h).strip().lower() for h in first_row if h is not None]

    resolved_type = (import_type or "").strip().lower()
    if not resolved_type:
        if "subject_name" in headers:
            resolved_type = "subjects"
        elif "admin_id" in headers or ("email" in headers and "role" in headers and "student_id" not in headers):
            resolved_type = "admin"
        else:
            resolved_type = "students"

    if admin.role != "SUPER_ADMIN":
        if resolved_type in ("admin", "admins", "lecturer", "lecturers"):
            return error_response(
                "FORBIDDEN",
                "Chỉ quản trị viên cấp cao (SUPER_ADMIN) mới có quyền nhập danh sách tài khoản quản trị/giảng viên.",
                403,
            )

        if subject_id and not can_access_subject(subject_id):
            return error_response(
                "FORBIDDEN",
                "Bạn không có quyền nhập dữ liệu CSV vào môn học của giảng viên khác.",
                403,
            )

        dict_reader = _csv.DictReader(_io.StringIO(clean_csv))
        for raw_r in dict_reader:
            row_map = {str(k).strip().lower(): str(v).strip() for k, v in raw_r.items() if k is not None and v is not None}
            if resolved_type in ("student", "students"):
                row_subj = row_map.get("subject_id")
                if row_subj and not can_access_subject(row_subj):
                    return error_response(
                        "FORBIDDEN",
                        f"Bạn không có quyền ghi danh sinh viên vào môn học '{row_subj}'.",
                        403,
                    )
            elif resolved_type in ("subject", "subjects"):
                row_sid = row_map.get("subject_id") or row_map.get("subject_code")
                row_inst = row_map.get("instructor_id")
                row_creator = row_map.get("created_by")
                if (row_inst and row_inst != admin.admin_id) or (row_creator and row_creator != admin.admin_id):
                    return error_response(
                        "FORBIDDEN",
                        "Giảng viên chỉ được phép nhập môn học do chính mình phụ trách.",
                        403,
                    )
                if row_sid:
                    existing_subj = SubjectRepository.get_by_id(row_sid)
                    if existing_subj and existing_subj.instructor_id != admin.admin_id:
                        return error_response(
                            "FORBIDDEN",
                            f"Bạn không có quyền ghi đè môn học '{row_sid}' của giảng viên khác.",
                            403,
                        )

    current_admin = getattr(g, "current_admin", None) or admin
    try:
        conn = _get_redis_conn()
        queue = Queue("default", connection=conn)
        job = queue.enqueue(
            process_csv_import,
            csv_content,
            import_type,
            subject_id,
            job_timeout=300,
            result_ttl=86400,
            meta={
                "owner_admin_id": current_admin.admin_id if current_admin else None,
                "subject_id": subject_id,
                "job_type": "csv_import",
            },
        )
    except Exception as exc:
        return error_response(
            "JOB_QUEUE_UNAVAILABLE",
            f"Dịch vụ hàng đợi Redis tạm thời không khả dụng: {str(exc)}",
            503,
        )

    return (
        jsonify(
            {
                "job_id": job.id,
                "status": "queued",
                "message": "Đã nhận file CSV và đưa vào hàng đợi xử lý.",
            }
        ),
        202,
    )


@api_bp.route("/jobs/<string:job_id>", methods=["GET"])
@require_auth
def get_job_status(job_id: str):
    current_admin = getattr(g, "current_admin", None)
    if current_admin is None:
        current_admin, err = _get_authenticated_admin()
        if err:
            return err

    try:
        conn = _get_redis_conn()
        job = Job.fetch(job_id, connection=conn)
        raw_status = job.get_status(refresh=True)
    except NoSuchJobError:
        return error_response(
            "JOB_NOT_FOUND",
            f"Không tìm thấy tác vụ nền với id '{job_id}'.",
            404,
        )
    except Exception as exc:
        return error_response(
            "JOB_QUEUE_UNAVAILABLE",
            f"Không thể kết nối dịch vụ hàng đợi để truy vấn trạng thái job: {str(exc)}",
            503,
        )

    if current_admin.role != "SUPER_ADMIN":
        job_meta = getattr(job, "meta", None) or {}
        owner_admin_id = job_meta.get("owner_admin_id")
        job_subject_id = job_meta.get("subject_id")
        authorized = False
        if owner_admin_id and owner_admin_id == current_admin.admin_id:
            authorized = True
        elif job_subject_id:
            subj = SubjectRepository.get_by_id(job_subject_id)
            if subj and subj.instructor_id == current_admin.admin_id:
                authorized = True
        if not authorized:
            return error_response(
                "FORBIDDEN",
                "Bạn không có quyền xem trạng thái tác vụ nền này.",
                403,
            )

    status_str = raw_status.value if hasattr(raw_status, "value") else str(raw_status)

    return (
        jsonify(
            {
                "job_id": job.id,
                "status": status_str,
                "created_at": job.created_at.strftime("%Y-%m-%dT%H:%M:%SZ") if job.created_at else None,
                "ended_at": job.ended_at.strftime("%Y-%m-%dT%H:%M:%SZ") if job.ended_at else None,
                "result": job.result if status_str == "finished" else None,
                "error": job.exc_info if status_str == "failed" else None,
            }
        ),
        200,
    )


@api_bp.route("/sync/push", methods=["POST"])
@require_auth
def sync_push():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response(
            "INVALID_JSON",
            "Body request phải là một JSON object chứa dữ liệu đồng bộ.",
            400,
        )

    try:
        result = SyncRepository.push_changes(payload)
        return jsonify(result), 200
    except IntegrityError as exc:
        db.session.rollback()
        orig_msg = str(getattr(exc, "orig", exc))
        return error_response(
            "INTEGRITY_CONFLICT",
            "Vi phạm ràng buộc khóa ngoại (Foreign Key) hoặc tính duy nhất (Unique) khi đồng bộ.",
            409,
            details={"db_error": orig_msg},
        )
    except (ValueError, DataError) as exc:
        db.session.rollback()
        return error_response(
            "VALIDATION_ERROR",
            str(exc),
            422,
        )


@api_bp.route("/sync/pull", methods=["GET", "POST"])
@require_auth
def sync_pull():
    is_android_since_seq = "since_seq" in request.args
    if request.method == "POST":
        raw_payload = request.get_data(cache=True)
        if raw_payload and raw_payload.strip():
            body = request.get_json(silent=True)
            if not isinstance(body, dict):
                return error_response(
                    "INVALID_JSON",
                    "Body request của POST /sync/pull phải là một JSON object hợp lệ.",
                    400,
                )
        else:
            body = {}
        if "since_seq" in body:
            is_android_since_seq = True
        raw_after_seq = body.get(
            "after_seq",
            body.get("since_seq", request.args.get("after_seq", request.args.get("since_seq", 0))),
        )
        raw_limit = body.get("limit", request.args.get("limit", 100))
    else:
        raw_after_seq = request.args.get("after_seq", request.args.get("since_seq", 0))
        raw_limit = request.args.get("limit", 100)

    try:
        after_seq = int(raw_after_seq)
        limit = int(raw_limit)
    except (TypeError, ValueError):
        return error_response(
            "INVALID_PARAMS",
            "Tham số 'after_seq' (hoặc 'since_seq') và 'limit' phải là số nguyên.",
            400,
        )

    if after_seq < 0 or limit <= 0 or limit > 500:
        return error_response(
            "INVALID_PARAMS",
            "Tham số 'after_seq' phải >= 0 và 'limit' phải nằm trong khoảng từ 1 đến 500.",
            400,
        )

    flat_mode = is_android_since_seq or request.args.get("format") == "flat"
    result = SyncRepository.pull_all_changes(
        after_seq=after_seq,
        limit=limit,
        flat_changes=flat_mode,
    )
    return jsonify(result), 200


@api_bp.route("/sync/status", methods=["GET"])
@require_auth
def sync_status():
    return (
        jsonify(
            {
                "status": "ok",
                "latest_seq": SyncRepository.get_latest_seq(),
            }
        ),
        200,
    )


@api_bp.app_errorhandler(PermissionDenied)
def handle_permission_denied(error):
    db.session.rollback()
    return error_response(
        "FORBIDDEN",
        str(error),
        403
    )


@api_bp.route("/auth/forgot-password", methods=["POST"])
@api_bp.route("/auth/password-reset/request", methods=["POST"])
def auth_forgot_password():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Dữ liệu JSON không hợp lệ.",
            400
        )

    email = data.get("email")

    if not isinstance(email, str) or not email.strip():
        return error_response(
            "VALIDATION_ERROR",
            "Email không được để trống.",
            422
        )

    email = email.strip().lower()

    ok_email, err_email = validate_student_email(email)
    if not ok_email:
        return error_response(
            "VALIDATION_ERROR",
            err_email or "Địa chỉ email không đúng định dạng.",
            422,
        )

    # Không tiết lộ email có tồn tại trong hệ thống hay không.
    success_response = {
        "message": (
            "Nếu email tồn tại trong hệ thống, "
            "hướng dẫn đặt lại mật khẩu sẽ được gửi."
        )
    }

    try:
        token = create_password_reset_token(email)

        if token is not None:
            send_password_reset_email(email, token)

    except Exception:
        # Không ghi token hoặc thông tin nhạy cảm vào log.
        current_app.logger.exception(
            "Password reset request failed"
        )

        return error_response(
            "RESET_REQUEST_FAILED",
            "Không thể xử lý yêu cầu lúc này.",
            503
        )

    return jsonify(success_response), 200


@api_bp.route("/auth/reset-password", methods=["POST"])
@api_bp.route("/auth/password-reset/confirm", methods=["POST"])
def auth_reset_password():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Dữ liệu JSON không hợp lệ.",
            400
        )

    email = data.get("email")
    token = data.get("token")
    new_password = data.get("new_password")
    confirm_password = data.get("confirm_password")
    if request.path.endswith("/password-reset/confirm"):
        token = data.get("code")
        new_password = confirm_password = data.get("password")

    if not all(
        isinstance(value, str) and value.strip()
        for value in [email, token, new_password, confirm_password]
    ):
        return error_response(
            "VALIDATION_ERROR",
            "Vui lòng nhập đầy đủ thông tin.",
            422
        )

    email = email.strip().lower()

    ok_email, err_email = validate_student_email(email)
    if not ok_email:
        return error_response(
            "VALIDATION_ERROR",
            err_email or "Địa chỉ email không đúng định dạng.",
            422,
        )

    if len(new_password) < 6:
        return error_response(
            "INVALID_PASSWORD",
            "Mật khẩu mới phải có ít nhất 6 ký tự.",
            422
        )

    if new_password != confirm_password:
        return error_response(
            "PASSWORD_MISMATCH",
            "Mật khẩu xác nhận không khớp.",
            422
        )

    try:
        success = reset_password(email, token, new_password)

        if not success:
            return error_response(
                "INVALID_RESET_TOKEN",
                "Token không hợp lệ hoặc đã hết hạn.",
                400
            )

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Password reset failed")
        return error_response(
            "RESET_FAILED",
            "Không thể đặt lại mật khẩu lúc này.",
            500
        )

    return jsonify({
        "message": "Đặt lại mật khẩu thành công. Vui lòng đăng nhập lại."
    }), 200


# ==========================================
# EMAIL REPORTS: NGƯỜI NHẬN BÁO CÁO & GỬI BÁO CÁO EMAIL
# ==========================================

def _check_subject_access_for_email(subject_id: str):
    """Kiểm tra môn học tồn tại và quyền truy cập của giảng viên / SUPER_ADMIN."""
    admin, err = _get_authenticated_admin()
    if err:
        return None, None, err

    subject = SubjectRepository.get_by_id(subject_id)
    if not subject:
        return None, None, error_response(
            "SUBJECT_NOT_FOUND",
            f"Không tìm thấy môn học với mã '{subject_id}'.",
            404,
        )

    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return None, None, error_response(
            "FORBIDDEN",
            "Bạn không có quyền thao tác danh sách email nhận báo cáo của môn học này.",
            403,
        )

    return admin, subject, None


@api_bp.route("/subjects/<string:subject_id>/email-recipients", methods=["GET"])
@require_auth
def list_subject_email_recipients(subject_id: str):
    _, _, err = _check_subject_access_for_email(subject_id)
    if err:
        return err

    raw_limit = request.args.get("limit", 50)
    raw_offset = request.args.get("offset", 0)
    try:
        limit = int(raw_limit)
        offset = int(raw_offset)
    except (TypeError, ValueError):
        return error_response(
            "VALIDATION_ERROR",
            "Tham số 'limit' và 'offset' phải là số nguyên.",
            422,
        )

    if limit < 1 or limit > 500 or offset < 0:
        return error_response(
            "VALIDATION_ERROR",
            "Tham số 'limit' phải trong khoảng 1..500 và 'offset' phải >= 0.",
            422,
        )

    query = (
        EmailRecipient.query.filter(
            EmailRecipient.subject_id == subject_id,
            EmailRecipient.deleted_at.is_(None),
        )
        .order_by(EmailRecipient.email_id.asc())
    )

    total = query.count()
    records = query.limit(limit).offset(offset).all()
    items = [r.to_dict() for r in records]

    return jsonify({
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }), 200


@api_bp.route("/subjects/<string:subject_id>/email-recipients", methods=["POST"])
@require_auth
def create_subject_email_recipient(subject_id: str):
    _, _, err = _check_subject_access_for_email(subject_id)
    if err:
        return err

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Body request phải là JSON object.",
            400,
        )

    raw_email = data.get("email_address")
    if not isinstance(raw_email, str) or not raw_email.strip():
        return error_response(
            "VALIDATION_ERROR",
            "Trường 'email_address' là bắt buộc.",
            422,
        )

    email_address = raw_email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email_address):
        return error_response(
            "VALIDATION_ERROR",
            "Địa chỉ email không hợp lệ.",
            422,
        )

    recipient_name = data.get("recipient_name")
    if recipient_name is not None and not isinstance(recipient_name, str):
        return error_response(
            "VALIDATION_ERROR",
            "Trường 'recipient_name' phải là chuỗi ký tự hoặc null.",
            422,
        )
    if isinstance(recipient_name, str):
        recipient_name = recipient_name.strip() or None

    is_selected = data.get("is_selected", True)
    if not isinstance(is_selected, bool):
        return error_response(
            "VALIDATION_ERROR",
            "Trường 'is_selected' phải là kiểu boolean.",
            422,
        )

    now = datetime.utcnow()
    added_date = data.get("added_date")
    if not isinstance(added_date, str) or not added_date.strip():
        added_date = now.strftime("%Y-%m-%d")
    else:
        added_date = added_date.strip()

    existing = EmailRecipient.query.filter_by(
        subject_id=subject_id,
        email_address=email_address,
    ).first()

    if existing is not None:
        if existing.deleted_at is None:
            return error_response(
                "EMAIL_RECIPIENT_CONFLICT",
                f"Email '{email_address}' đã tồn tại trong danh sách nhận báo cáo của môn '{subject_id}'.",
                409,
            )
        existing.deleted_at = None
        existing.recipient_name = recipient_name
        existing.is_selected = is_selected
        existing.added_date = added_date
        existing.updated_at = now
        db.session.commit()
        return jsonify(existing.to_dict()), 201

    record = EmailRecipient(
        subject_id=subject_id,
        email_address=email_address,
        recipient_name=recipient_name,
        added_date=added_date,
        is_selected=is_selected,
        uuid=str(uuid.uuid4()),
        updated_at=now,
    )
    db.session.add(record)
    db.session.commit()
    return jsonify(record.to_dict()), 201


@api_bp.route(
    "/subjects/<string:subject_id>/email-recipients/<int:email_id>",
    methods=["PUT"],
)
@require_auth
def update_subject_email_recipient(subject_id: str, email_id: int):
    _, _, err = _check_subject_access_for_email(subject_id)
    if err:
        return err

    record = EmailRecipient.query.filter_by(
        email_id=email_id,
        subject_id=subject_id,
        deleted_at=None,
    ).first()
    if not record:
        return error_response(
            "EMAIL_RECIPIENT_NOT_FOUND",
            f"Không tìm thấy người nhận báo cáo với id '{email_id}' trong môn '{subject_id}'.",
            404,
        )

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response(
            "INVALID_JSON",
            "Body request phải là JSON object.",
            400,
        )

    email_address = record.email_address
    if "email_address" in data:
        raw_email = data.get("email_address")
        if not isinstance(raw_email, str) or not raw_email.strip():
            return error_response(
                "VALIDATION_ERROR",
                "Trường 'email_address' không được để trống.",
                422,
            )

        email_address = raw_email.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email_address):
            return error_response(
                "VALIDATION_ERROR",
                "Địa chỉ email không hợp lệ.",
                422,
            )

        if email_address != record.email_address:
            conflict = EmailRecipient.query.filter(
                EmailRecipient.subject_id == subject_id,
                EmailRecipient.email_address == email_address,
                EmailRecipient.email_id != email_id,
            ).first()
            if conflict is not None:
                if conflict.deleted_at is None:
                    return error_response(
                        "EMAIL_RECIPIENT_CONFLICT",
                        f"Email '{email_address}' đã tồn tại trong danh sách nhận báo cáo của môn '{subject_id}'.",
                        409,
                    )
                db.session.delete(conflict)
                db.session.flush()

    if "recipient_name" in data:
        recipient_name = data.get("recipient_name")
        if recipient_name is not None and not isinstance(recipient_name, str):
            return error_response(
                "VALIDATION_ERROR",
                "Trường 'recipient_name' phải là chuỗi ký tự hoặc null.",
                422,
            )
        record.recipient_name = recipient_name.strip() or None if isinstance(recipient_name, str) else None

    if "is_selected" in data:
        is_selected = data.get("is_selected")
        if not isinstance(is_selected, bool):
            return error_response(
                "VALIDATION_ERROR",
                "Trường 'is_selected' phải là kiểu boolean.",
                422,
            )
        record.is_selected = is_selected

    record.email_address = email_address
    record.updated_at = datetime.utcnow()
    db.session.commit()
    return jsonify(record.to_dict()), 200


@api_bp.route(
    "/subjects/<string:subject_id>/email-recipients/<int:email_id>",
    methods=["DELETE"],
)
@require_auth
def delete_subject_email_recipient(subject_id: str, email_id: int):
    _, _, err = _check_subject_access_for_email(subject_id)
    if err:
        return err

    record = EmailRecipient.query.filter_by(
        email_id=email_id,
        subject_id=subject_id,
        deleted_at=None,
    ).first()
    if not record:
        return error_response(
            "EMAIL_RECIPIENT_NOT_FOUND",
            f"Không tìm thấy người nhận báo cáo với id '{email_id}' trong môn '{subject_id}'.",
            404,
        )

    now = datetime.utcnow()
    record.deleted_at = now
    record.updated_at = now
    db.session.commit()
    return "", 204


@api_bp.route("/subjects/<string:subject_id>/send-report", methods=["POST"])
@require_auth
def send_subject_attendance_report(subject_id: str):
    current_admin, _, err = _check_subject_access_for_email(subject_id)
    if err:
        return err
    selected_count = EmailRecipient.query.filter_by(
        subject_id=subject_id,
        is_selected=True,
        deleted_at=None,
    ).count()
    if selected_count == 0:
        return error_response(
            "NO_RECIPIENTS",
            "Môn học chưa có người nhận báo cáo nào được chọn.",
            409,
        )
    if request.data and request.data.strip():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return error_response(
                "INVALID_JSON",
                "Body request phải là JSON object.",
                400,
            )
    else:
        data = {}

    date_from = data.get("date_from")
    date_to = data.get("date_to")

    parsed_from = None
    parsed_to = None

    if date_from is not None:
        if not isinstance(date_from, str) or not date_from.strip():
            return error_response(
                "VALIDATION_ERROR",
                "Trường 'date_from' phải có định dạng YYYY-MM-DD.",
                422,
            )
        try:
            parsed_from = date.fromisoformat(date_from.strip())
            date_from = parsed_from.isoformat()
        except ValueError:
            return error_response(
                "VALIDATION_ERROR",
                "Trường 'date_from' phải có định dạng YYYY-MM-DD.",
                422,
            )

    if date_to is not None:
        if not isinstance(date_to, str) or not date_to.strip():
            return error_response(
                "VALIDATION_ERROR",
                "Trường 'date_to' phải có định dạng YYYY-MM-DD.",
                422,
            )
        try:
            parsed_to = date.fromisoformat(date_to.strip())
            date_to = parsed_to.isoformat()
        except ValueError:
            return error_response(
                "VALIDATION_ERROR",
                "Trường 'date_to' phải có định dạng YYYY-MM-DD.",
                422,
            )

    if parsed_from and parsed_to and parsed_from > parsed_to:
        return error_response(
            "VALIDATION_ERROR",
            "Trường 'date_from' không được lớn hơn 'date_to'.",
            422,
        )

    try:
        conn = _get_redis_conn()
        queue = Queue("default", connection=conn)
        job = queue.enqueue(
            send_attendance_report_task,
            subject_id,
            date_from,
            date_to,
            job_timeout=300,
            result_ttl=86400,
            meta={
                "owner_admin_id": current_admin.admin_id,
                "subject_id": subject_id,
                "job_type": "send_report",
            },
        )
    except Exception as exc:
        return error_response(
            "JOB_QUEUE_UNAVAILABLE",
            f"Dịch vụ hàng đợi Redis tạm thời không khả dụng: {str(exc)}",
            503,
        )

    return (
        jsonify(
            {
                "job_id": job.id,
                "status": "queued",
                "message": "Đã nhận yêu cầu gửi báo cáo điểm danh qua email.",
            }
        ),
        202,
    )

