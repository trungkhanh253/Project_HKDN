
import hashlib
import os
import time

import redis
from flask import current_app


def _get_redis_client():
    redis_url = current_app.config.get("REDIS_URL") or os.getenv(
        "REDIS_URL", "redis://redis:6379/0"
    )
    return redis.Redis.from_url(
        redis_url,
        decode_responses=True,
        socket_connect_timeout=3,
        socket_timeout=3,
    )


def _token_key(token: str) -> str:
    # Dùng hash để không lưu JWT gốc trong Redis
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"auth:revoked:{token_hash}"


def _face_attempt_key(token: str) -> str:
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"auth:face_attempts:{token_hash}"


def revoke_token(token: str, payload: dict) -> bool:
    """Thu hồi token đến khi token hết hạn."""
    remaining_seconds = int(payload["exp"]) - int(time.time())

    if remaining_seconds <= 0:
        return False

    client = _get_redis_client()
    client.set(
        _token_key(token),
        "1",
        ex=remaining_seconds,
    )
    return True


def is_token_revoked(token: str) -> bool:
    """Kiểm tra token có nằm trong danh sách thu hồi không."""
    client = _get_redis_client()
    return client.exists(_token_key(token)) == 1


def record_failed_face_verify_attempt(
    token: str, payload: dict, max_attempts: int = 5
):
    """Tăng số lần xác thực khuôn mặt thất bại; tự động thu hồi token tạm khi chạm ngưỡng."""
    remaining_seconds = max(1, int(payload["exp"]) - int(time.time()))
    client = _get_redis_client()
    key = _face_attempt_key(token)
    attempts = int(client.incr(key))
    client.expire(key, remaining_seconds)

    if attempts >= max_attempts:
        revoke_token(token, payload)
        client.delete(key)
        return attempts, True

    return attempts, False


def clear_face_verify_attempts(token: str) -> None:
    """Xóa bộ đếm lần thử sai sau khi xác thực khuôn mặt thành công."""
    client = _get_redis_client()
    client.delete(_face_attempt_key(token))


# ============================================================================
# Giới hạn số lần nhập sai mật khẩu khi đăng nhập (BUG-SEC-03)
# ============================================================================

_MEM_LOGIN_FAILS = {}
_MEM_LOGIN_LOCKS = {}


def get_login_lockout_config():
    """Đọc ngưỡng khóa tạm khi đăng nhập sai mật khẩu (mặc định: 5 lần -> khóa 300 giây)."""
    try:
        max_attempts = max(1, int(os.getenv("LOGIN_MAX_FAILED_ATTEMPTS", "5")))
    except ValueError:
        max_attempts = 5
    try:
        lockout_seconds = max(10, int(os.getenv("LOGIN_LOCKOUT_SECONDS", "300")))
    except ValueError:
        lockout_seconds = 300
    return max_attempts, lockout_seconds


def _normalize_login_id(identifier: str) -> str:
    return (identifier or "").strip().lower()


def _login_fail_key(identifier: str) -> str:
    ident_hash = hashlib.sha256(_normalize_login_id(identifier).encode("utf-8")).hexdigest()
    return f"auth:login_fail:{ident_hash}"


def _login_lock_key(identifier: str) -> str:
    ident_hash = hashlib.sha256(_normalize_login_id(identifier).encode("utf-8")).hexdigest()
    return f"auth:login_lock:{ident_hash}"


def get_login_lockout_remaining(identifier: str) -> int:
    """Trả về số giây khóa còn lại của tài khoản (0 nếu chưa bị khóa)."""
    norm = _normalize_login_id(identifier)
    if not norm:
        return 0
    lock_key = _login_lock_key(norm)
    try:
        client = _get_redis_client()
        ttl = int(client.ttl(lock_key))
        return max(0, ttl)
    except Exception:
        expires_at = _MEM_LOGIN_LOCKS.get(lock_key, 0.0)
        rem = int(expires_at - time.time())
        if rem <= 0:
            _MEM_LOGIN_LOCKS.pop(lock_key, None)
            return 0
        return rem


def record_failed_login_attempt(
    identifier: str,
    max_attempts: int = None,
    lockout_seconds: int = None,
):
    """Ghi nhận 1 lần đăng nhập sai mật khẩu; trả về (attempts, locked, retry_after_seconds)."""
    default_max, default_lock = get_login_lockout_config()
    limit = default_max if max_attempts is None else max(1, int(max_attempts))
    lock_ttl = default_lock if lockout_seconds is None else max(10, int(lockout_seconds))

    norm = _normalize_login_id(identifier)
    if not norm:
        return 0, False, 0

    fail_key = _login_fail_key(norm)
    lock_key = _login_lock_key(norm)

    try:
        client = _get_redis_client()
        attempts = int(client.incr(fail_key))
        client.expire(fail_key, lock_ttl)
        if attempts >= limit:
            client.set(lock_key, "1", ex=lock_ttl)
            client.delete(fail_key)
            return attempts, True, lock_ttl
        return attempts, False, 0
    except Exception:
        now = time.time()
        count, expires_at = _MEM_LOGIN_FAILS.get(fail_key, (0, 0.0))
        if expires_at <= now:
            count = 0
        count += 1
        if count >= limit:
            _MEM_LOGIN_LOCKS[lock_key] = now + lock_ttl
            _MEM_LOGIN_FAILS.pop(fail_key, None)
            return count, True, lock_ttl
        _MEM_LOGIN_FAILS[fail_key] = (count, now + lock_ttl)
        return count, False, 0


def clear_login_failed_attempts(identifier: str) -> None:
    """Xóa bộ đếm sai mật khẩu & khóa tạm sau khi đăng nhập thành công."""
    norm = _normalize_login_id(identifier)
    if not norm:
        return
    fail_key = _login_fail_key(norm)
    lock_key = _login_lock_key(norm)
    _MEM_LOGIN_FAILS.pop(fail_key, None)
    _MEM_LOGIN_LOCKS.pop(lock_key, None)
    try:
        client = _get_redis_client()
        client.delete(fail_key, lock_key)
    except Exception:
        pass
