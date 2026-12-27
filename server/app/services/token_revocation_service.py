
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
