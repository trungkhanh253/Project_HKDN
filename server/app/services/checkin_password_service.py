from typing import Optional
import hashlib
import secrets
import re

HASH_PREFIXES = ("$checkin$",)

LEGACY_HASH_PREFIXES = (
    "pbkdf2_sha256$",
    "pbkdf2:",
)

PBKDF2_ITERATIONS = 600000
MAX_PASSWORD_LENGTH = 255


def is_checkin_password_hash(value) -> bool:
    """
    Kiểm tra định dạng hash mật khẩu điểm danh
    tương thích với Android.
    """
    if not isinstance(value, str):
        return False

    if len(value) > MAX_PASSWORD_LENGTH:
        return False

    if not value.startswith("$checkin$"):
        return False

    parts = value.split("$")

    if len(parts) != 6:
        return False

    _, scheme, version, rounds, salt, digest = parts

    if scheme != "checkin" or version != "1":
        return False

    if not re.fullmatch(r"[0-9]{6,7}", rounds):
        return False

    if not 600000 <= int(rounds) <= 1200000:
        return False

    if not re.fullmatch(r"[0-9a-f]{32}", salt):
        return False

    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        return False

    return True


def normalize_checkin_password(
    value: Optional[str],
) -> Optional[str]:

    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError(
            "checkin_password phải là chuỗi hợp lệ."
        )

    if not value.strip():
        raise ValueError(
            "checkin_password không được để trống."
        )

    if len(value) > MAX_PASSWORD_LENGTH:
        raise ValueError(
            "checkin_password vượt quá độ dài cho phép."
        )

    # Từ chối hash cũ, tránh băm lại hash.
    if value.startswith(LEGACY_HASH_PREFIXES):
        raise ValueError(
            "checkin_password sử dụng định dạng hash cũ "
            "không còn được hỗ trợ."
        )

    # Hash Android: kiểm tra và giữ nguyên.
    if value.startswith(HASH_PREFIXES):
        if not is_checkin_password_hash(value):
            raise ValueError(
                "checkin_password có định dạng hash không hợp lệ."
            )

        return value

    # Mật khẩu thô: hash trước khi lưu.
    salt = secrets.token_bytes(16)

    derived = hashlib.pbkdf2_hmac(
        "sha256",
        value.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
        dklen=32,
    )

    return (
        f"$checkin$1$"
        f"{PBKDF2_ITERATIONS}$"
        f"{salt.hex()}$"
        f"{derived.hex()}"
    )