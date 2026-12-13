from typing import Optional
import base64
import binascii
import hashlib
import secrets
import re

HASH_PREFIXES = (
    "pbkdf2_sha256$",
    "$checkin$",
    "pbkdf2:",
)

PBKDF2_ITERATIONS = 600000
MAX_PASSWORD_LENGTH = 255


def is_checkin_password_hash(value) -> bool:
    """
    Kiểm tra định dạng hash PBKDF2-SHA256.
    Tạm giữ tương thích với các định dạng hash cũ.
    """
    if not isinstance(value, str):
        return False

    if len(value) > MAX_PASSWORD_LENGTH:
        return False

    if value.startswith("$checkin$"):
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

    if value.startswith("pbkdf2_sha256$"):
        try:
            algorithm, iterations, salt, digest = value.split("$")

            if not iterations.isascii() or not iterations.isdigit():
                return False

            if not 1 <= int(iterations) <= 2000000:
                return False

            if not salt or any(c.isspace() for c in salt):
                return False

            decoded = base64.b64decode(
                digest,
                validate=True,
            )

            return len(decoded) == 32

        except (ValueError, binascii.Error):
            return False

    # Tương thích tạm thời với hash của client cũ.
    # Chưa xác nhận đầy đủ cấu trúc từ Android.
    if value.startswith(("$checkin$", "pbkdf2:")):
        return (
            len(value) > len("$checkin$")
            and not any(c.isspace() for c in value)
        )

    return False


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

    # Đã là hash thì kiểm tra và giữ nguyên.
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
