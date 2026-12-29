
import hashlib
import secrets
import time

from app import db
from app.models import Admin, Student, StudentAccount
from app.auth import hash_password, hash_password_sha256


RESET_TOKEN_TTL_SECONDS = 120


def _hash_token(token: str) -> str:
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def _find_active_reset_target(email: str):
    """
    Tìm đúng một tài khoản đang hoạt động (Admin hoặc StudentAccount) theo email.

    Nếu email trùng giữa cả hai loại tài khoản hoặc tài khoản bị khóa/xóa mềm,
    trả về None để không tự chọn nhầm tài khoản.
    """
    normalized = (email or "").strip().lower()
    if not normalized:
        return None

    admin = (
        Admin.query.filter(
            db.func.lower(Admin.email) == normalized,
            Admin.deleted_at.is_(None),
            Admin.is_active.is_(True),
        )
        .first()
    )

    student_account = (
        StudentAccount.query.join(
            Student,
            Student.student_id == StudentAccount.student_id,
        )
        .filter(
            db.func.lower(StudentAccount.email) == normalized,
            StudentAccount.deleted_at.is_(None),
            Student.deleted_at.is_(None),
        )
        .first()
    )

    if admin is not None and student_account is not None:
        return None
    if admin is not None:
        return ("admin", admin)
    if student_account is not None:
        return ("student", student_account)
    return None


def create_password_reset_token(email: str):
    """
    Tạo reset token cho tài khoản Admin hoặc StudentAccount còn hiệu lực.

    Token có hiệu lực trong 120 giây.
    Chỉ lưu SHA-256 của token trong database.
    """
    target = _find_active_reset_target(email)
    if target is None:
        return None

    _, account = target
    token = secrets.token_urlsafe(32)

    account.reset_token = _hash_token(token)
    account.expire_at = (
        int(time.time() * 1000)
        + RESET_TOKEN_TTL_SECONDS * 1000
    )

    db.session.commit()

    return token


def is_reset_token_valid(email: str, token: str) -> bool:
    """
    Kiểm tra token và thời gian hết hạn cho Admin hoặc StudentAccount còn hiệu lực.
    """
    if not email or not token:
        return False

    target = _find_active_reset_target(email)
    if target is None:
        return False

    _, account = target

    if not account.reset_token or account.expire_at is None:
        return False

    current_time = int(time.time() * 1000)

    if current_time > account.expire_at:
        return False

    provided_hash = _hash_token(token)

    return secrets.compare_digest(
        account.reset_token,
        provided_hash
    )


def reset_password(
    email: str,
    token: str,
    new_password: str
) -> bool:
    if not email or not token or not new_password:
        return False

    target = _find_active_reset_target(email)
    if target is None:
        return False

    kind, account = target
    current_time = int(time.time() * 1000)
    token_hash = _hash_token(token)

    # UPDATE có điều kiện giúp token chỉ được sử dụng một lần.
    if kind == "admin":
        rows_updated = (
            db.session.query(Admin)
            .filter(
                Admin.admin_id == account.admin_id,
                Admin.deleted_at.is_(None),
                Admin.is_active.is_(True),
                Admin.reset_token == token_hash,
                Admin.expire_at.isnot(None),
                Admin.expire_at >= current_time,
            )
            .update(
                {
                    Admin.password: hash_password_sha256(new_password),
                    Admin.reset_token: None,
                    Admin.expire_at: None,
                },
                synchronize_session=False,
            )
        )
    else:
        rows_updated = (
            db.session.query(StudentAccount)
            .filter(
                StudentAccount.account_id == account.account_id,
                StudentAccount.deleted_at.is_(None),
                StudentAccount.reset_token == token_hash,
                StudentAccount.expire_at.isnot(None),
                StudentAccount.expire_at >= current_time,
            )
            .update(
                {
                    StudentAccount.password: hash_password(new_password),
                    StudentAccount.must_change_password: False,
                    StudentAccount.reset_token: None,
                    StudentAccount.expire_at: None,
                },
                synchronize_session=False,
            )
        )

    db.session.commit()

    return rows_updated == 1

