"""
Unit & API tests xác minh sửa lỗi BUG-AUTH-01 (TV2 - Đỗ Thị Thanh Thủy):
Chặn đăng nhập bằng chuỗi băm SHA-256 trực tiếp (Pass-the-Hash) tại POST /api/v1/auth/login.
"""
import hashlib
import os

import pytest

from app.auth import hash_password_sha256, verify_password


def test_verify_password_accepts_plaintext_and_rejects_sha256_hash():
    """BUG-AUTH-01: Chỉ chấp nhận mật khẩu gốc, từ chối chuỗi SHA-256 hex (Pass-the-Hash)."""
    raw_pwd = "admin123"
    stored_hash = hash_password_sha256(raw_pwd)

    assert verify_password(raw_pwd, stored_hash) is True
    assert verify_password(stored_hash, stored_hash) is False
    assert verify_password(stored_hash.upper(), stored_hash) is False
    assert verify_password("wrong_password", stored_hash) is False
    assert verify_password("", stored_hash) is False
    assert verify_password(None, stored_hash) is False


@pytest.mark.api
def test_api_login_rejects_pass_the_hash(api, v1):
    """BUG-AUTH-01: POST /api/v1/auth/login gửi trực tiếp chuỗi SHA-256 phải trả HTTP 401."""
    email = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
    password = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
    sha_hex = hashlib.sha256(password.encode("utf-8")).hexdigest()

    r_hash = api.post(
        f"{v1}/auth/login",
        json={"email": email, "password": sha_hex},
        timeout=10,
    )
    assert r_hash.status_code == 401, f"Expected 401 for Pass-the-Hash, got {r_hash.status_code}: {r_hash.text}"

    r_ok = api.post(
        f"{v1}/auth/login",
        json={"email": email, "password": password},
        timeout=10,
    )
    assert r_ok.status_code == 200, r_ok.text
