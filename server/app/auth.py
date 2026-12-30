import base64
import hashlib
import hmac
import json
import os
import time
from functools import wraps
from flask import current_app, request, jsonify, g
import uuid
from redis.exceptions import RedisError

ACCESS_TOKEN_EXPIRES = 3600          # 1 giờ
REFRESH_TOKEN_EXPIRES = 7 * 86400    # 7 ngày
FACE_VERIFY_TOKEN_EXPIRES = 300      # 5 phút cho bước xác thực khuôn mặt giảng viên
MAX_FACE_VERIFY_ATTEMPTS = 5         # Tối đa 5 lần xác thực khuôn mặt sai trên mỗi token tạm


def is_require_admin_face_enrolled() -> bool:
    """Kiểm tra có bắt buộc giảng viên chưa đăng ký khuôn mặt phải có dữ liệu mặt mới được đăng nhập không."""
    cfg_val = current_app.config.get("REQUIRE_ADMIN_FACE_ENROLLED")
    if isinstance(cfg_val, bool):
        return cfg_val
    raw = str(
        cfg_val
        if cfg_val is not None
        else os.getenv("REQUIRE_ADMIN_FACE_ENROLLED", "false")
    ).strip().lower()
    return raw in ("1", "true", "yes", "on")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode((segment + padding).encode("ascii"))


def _get_secret() -> bytes:
    secret = current_app.config.get("SECRET_KEY")

    if not isinstance(secret, str) or not secret.strip():
        raise RuntimeError(
            "SECRET_KEY chưa được cấu hình."
        )

    if secret == "hkdn-default-secret-key-2026":
        raise RuntimeError(
            "Không được sử dụng JWT secret mặc định."
        )

    return secret.encode("utf-8")


def hash_password_sha256(password: str) -> str:
    """Băm mật khẩu bằng SHA-256 (tương thích 100% với DatabaseHelper.java trên Android)."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    rounds = 210_000

    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        rounds,
    )

    salt_encoded = base64.b64encode(salt).decode()
    digest_encoded = base64.b64encode(digest).decode()

    return (
        f"pbkdf2_sha256${rounds}"
        f"${salt_encoded}${digest_encoded}"
    )


def verify_password(plain_password: str, stored_hash: str,) -> bool:
    if not isinstance(plain_password, str):
        return False

    if not isinstance(stored_hash, str):
        return False

    if not plain_password or not stored_hash:
        return False

    # Định dạng mật khẩu mới của nhóm 2.
    if stored_hash.startswith("pbkdf2_sha256$"):
        try:
            _, rounds_text, salt_text, hash_text = (
                stored_hash.split("$")
            )

            rounds = int(rounds_text)

            if not 100_000 <= rounds <= 1_000_000:
                return False

            salt = base64.b64decode(
                salt_text,
                validate=True,
            )

            expected = base64.b64decode(
                hash_text,
                validate=True,
            )

            if len(salt) != 16 or len(expected) != 32:
                return False

            actual = hashlib.pbkdf2_hmac(
                "sha256",
                plain_password.encode("utf-8"),
                salt,
                rounds,
            )

            return hmac.compare_digest(
                actual,
                expected,
            )

        except (ValueError, TypeError):
            return False

    # Tương thích mật khẩu Admin cũ của nhóm 1.
    if len(stored_hash) == 64:
        return hmac.compare_digest(
            hash_password_sha256(plain_password).lower(),
            stored_hash.lower(),
        )

    return False




def create_jwt_token(
    admin_id: str,
    email: str,
    role: str,
    token_type: str = "access",
    expires_in: int = None,
    credential_stamp: str = None,
    principal_type: str = None,
) -> str:

    if expires_in is None:
        if token_type == "access":
            expires_in = ACCESS_TOKEN_EXPIRES
        elif token_type == "face_verify":
            expires_in = FACE_VERIFY_TOKEN_EXPIRES
        else:
            expires_in = REFRESH_TOKEN_EXPIRES

    now = int(time.time())

    header = {
        "alg": "HS256",
        "typ": "JWT",
    }

    payload = {
        "sub": admin_id,
        "email": email,
        "role": role,
        "type": token_type,
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + expires_in,
    }

    if credential_stamp is not None:
        payload["auth_stamp"] = credential_stamp

    if principal_type is not None:
        payload["principal_type"] = principal_type

    header_b64 = _b64url_encode(
        json.dumps(
            header, separators=(",", ":")
        ).encode("utf-8")
    )

    payload_b64 = _b64url_encode(
        json.dumps(
            payload, separators=(",", ":")
        ).encode("utf-8")
    )

    signing_input = (
        f"{header_b64}.{payload_b64}"
    ).encode("ascii")

    signature = hmac.new(
        _get_secret(),
        signing_input,
        hashlib.sha256,
    ).digest()

    sig_b64 = _b64url_encode(signature)

    return f"{header_b64}.{payload_b64}.{sig_b64}"


def _student_credential_stamp(account) -> str:
    identity = json.dumps(
        [
            "student",
            account.account_id,
            account.student_id,
            account.student.uuid,
            account.email,
            account.password,
            account.reset_token,
        ],
        separators=(",", ":"),
    ).encode("utf-8")

    return hmac.new(
        _get_secret(),
        identity,
        hashlib.sha256,
    ).hexdigest()


def create_student_token(
    account,
    token_type="access",
) -> str:

    return create_jwt_token(
        admin_id=account.account_id,
        email=account.email,
        role="STUDENT",
        token_type=token_type,
        credential_stamp=_student_credential_stamp(
            account
        ),
        principal_type="student",
    )


def valid_student_session(payload, account) -> bool:
    stamp = payload.get("auth_stamp")

    return (
        account is not None
        and account.deleted_at is None
        and account.student is not None
        and account.student.deleted_at is None
        and payload.get("principal_type") == "student"
        and payload.get("role") == "STUDENT"
        and payload.get("sub") == account.account_id
        and isinstance(stamp, str)
        and hmac.compare_digest(
            stamp,
            _student_credential_stamp(account),
        )
    )


def decode_jwt_token(token: str, expected_type: str = None) -> dict:
    if not token or not isinstance(token, str):
        raise ValueError("Token trống hoặc không hợp lệ.")

    parts = token.strip().split(".")
    if len(parts) != 3:
        raise ValueError("Định dạng JWT không hợp lệ.")

    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(_get_secret(), signing_input, hashlib.sha256).digest()

    try:
        actual_sig = _b64url_decode(sig_b64)
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Không thể giải mã JWT.") from exc

    if header.get("alg") != "HS256":
        raise ValueError("Thuật toán ký JWT không được hỗ trợ.")

    if not hmac.compare_digest(actual_sig, expected_sig):
        raise ValueError("Chữ ký JWT không hợp lệ.")

    now = int(time.time())
    exp = payload.get("exp")
    iat = payload.get("iat")

    if type(exp) is not int or type(iat) is not int:
        raise ValueError("Token thiếu thời gian hợp lệ.")

    if exp <= now:
        raise ValueError("Token đã hết hạn.")

    if iat > now:
        raise ValueError("Thời gian phát hành token không hợp lệ.")

    if not isinstance(payload.get("sub"), str) or not payload["sub"]:
        raise ValueError("Token thiếu thông tin tài khoản.")

    if expected_type and payload.get("type") != expected_type:
        raise ValueError(f"Yêu cầu loại token '{expected_type}'.")

    # Kiểm tra JWT có bị thu hồi trong Redis không
    from app.services.token_revocation_service import is_token_revoked

    if is_token_revoked(token):
        raise ValueError("Token đã bị thu hồi. Vui lòng đăng nhập lại.")

    return payload


def extract_bearer_token() -> str:
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return None


def _auth_error(code: str, message: str, status: int):
    return jsonify({"error": {"code": code, "message": message}}), status


def require_auth(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        from app.models import Admin

        token = extract_bearer_token()

        if not token:
            return _auth_error(
                "MISSING_TOKEN",
                "Thiếu Bearer token.",
                401,
            )

        try:
            payload = decode_jwt_token(
                token,
                expected_type="access"
            )

        except (ValueError, TypeError, OverflowError):
            return _auth_error(
                "INVALID_TOKEN",
                "Token không hợp lệ, đã hết hạn hoặc đã bị thu hồi.",
                401,
            )

        except RedisError:
            return _auth_error(
                "AUTH_SERVICE_UNAVAILABLE",
                "Dịch vụ xác thực tạm thời không khả dụng.",
                503,
            )

        if (
            payload.get("principal_type") not in (None, "admin")
            or payload.get("role") not in ("ADMIN", "SUPER_ADMIN")
        ):
            return _auth_error(
                "FORBIDDEN",
                "Yêu cầu tài khoản quản trị viên.",
                403,
            )
        
        admin_id = payload.get("sub")

        if not isinstance(admin_id, str) or not admin_id:
            return _auth_error(
                "INVALID_TOKEN",
                "Token thiếu thông tin tài khoản.",
                401,
            )

        admin = Admin.query.filter_by(
            admin_id=admin_id,
            deleted_at=None
        ).first()

        if admin is None:
            return _auth_error(
                "UNAUTHORIZED",
                "Tài khoản không tồn tại hoặc đã bị xóa.",
                401,
            )

        if not admin.is_active:
            return _auth_error(
                "ACCOUNT_DISABLED",
                "Tài khoản quản trị viên đã bị vô hiệu hóa.",
                401,
            )

        if admin.role not in ("ADMIN", "SUPER_ADMIN"):
            return _auth_error(
                "FORBIDDEN",
                "Tài khoản không có quyền truy cập.",
                403,
            )

        g.current_admin = admin
        g.current_admin_id = admin.admin_id
        g.current_role = admin.role

        return func(*args, **kwargs)

    return wrapper

