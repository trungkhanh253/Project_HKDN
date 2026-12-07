"""
Unit & API tests xác minh 3 bug Tuần 6 (Linh):
- BUG-AUTH-01: Chặn Pass-the-Hash (không cho đăng nhập bằng chuỗi SHA-256).
- BUG-SYNC-01: Đồng bộ checkin_password tự hash mật khẩu thô và giữ nguyên hash hợp lệ (HTTP 200).
- BUG-STU-SUB-005: Chặn enrollment_status bất thường (VD: 'HACK') khi ghi danh sinh viên (HTTP 422).
"""
import hashlib
import uuid
from types import SimpleNamespace

import pytest

from app.auth import hash_password_sha256, verify_password
from app.repositories.subject_repository import validate_enrollment_status
from app.repositories.sync_repository import (
    SyncRepository,
    _format_checkin_password_on_push,
)


# ============================================================================
# PHẦN 1: UNIT TESTS (Chạy nhanh không cần Docker)
# ============================================================================

def test_bug_auth_01_rejects_pass_the_hash():
    """BUG-AUTH-01: verify_password chấp nhận mật khẩu gốc và TỪ CHỐI chuỗi SHA-256 trực tiếp."""
    raw_pwd = "admin123"
    stored_hash = hash_password_sha256(raw_pwd)

    assert verify_password(raw_pwd, stored_hash) is True
    assert verify_password(stored_hash, stored_hash) is False
    assert verify_password(stored_hash.upper(), stored_hash) is False
    assert verify_password("wrong_password", stored_hash) is False
    assert verify_password("", stored_hash) is False
    assert verify_password(None, stored_hash) is False


def test_bug_sync_01_checkin_password_auto_hash_and_preserve():
    """BUG-SYNC-01: Tự động hash mật khẩu thô, giữ nguyên hash hợp lệ, chặn rỗng/sai kiểu."""
    raw = "password123"
    pre_hashed = "$checkin$1$600000$salt$hashvalue12345"
    pbkdf2_hashed = "pbkdf2_sha256$260000$salt$hashvalue"

    stu_raw = SimpleNamespace(student_id="SV_BUG_SYNC_RAW")
    SyncRepository._apply_fields(
        "students",
        stu_raw,
        {"student_id": "SV_BUG_SYNC_RAW", "checkin_password": raw},
        is_new=True,
    )
    assert stu_raw.checkin_password != raw
    assert stu_raw.checkin_password.startswith("pbkdf2_sha256$")

    stu_hash = SimpleNamespace(student_id="SV_BUG_SYNC_HASH")
    SyncRepository._apply_fields(
        "students",
        stu_hash,
        {"student_id": "SV_BUG_SYNC_HASH", "checkin_password": pre_hashed},
        is_new=True,
    )
    assert stu_hash.checkin_password == pre_hashed

    assert _format_checkin_password_on_push(pbkdf2_hashed) == pbkdf2_hashed
    assert _format_checkin_password_on_push(None) is None

    for bad_val in ("", "   ", 123456, True, [], {}):
        with pytest.raises(ValueError, match="checkin_password"):
            _format_checkin_password_on_push(bad_val)


def test_bug_stu_sub_005_validate_enrollment_status():
    """BUG-STU-SUB-005: Chặn giá trị enrollment_status bất thường như 'HACK'."""
    assert validate_enrollment_status(None) == "Enrolled"
    assert validate_enrollment_status("Enrolled") == "Enrolled"
    assert validate_enrollment_status("enrolled") == "Enrolled"
    assert validate_enrollment_status("ACTIVE") == "ACTIVE"
    assert validate_enrollment_status("active") == "ACTIVE"
    assert validate_enrollment_status("Dropped") == "Dropped"
    assert validate_enrollment_status("Completed") == "Completed"
    assert validate_enrollment_status("Pending") == "Pending"

    for bad_status in ("HACK", "hack", "", "   ", "INVALID_STATUS", 123, True, []):
        with pytest.raises(ValueError):
            validate_enrollment_status(bad_status)


# ============================================================================
# PHẦN 2: API INTEGRATION TESTS (Chạy trên Server Docker hkdn_api)
# ============================================================================

@pytest.mark.api
def test_api_bug_auth_01_login_rejects_sha256_hash(api, v1):
    """BUG-AUTH-01: POST /auth/login với chuỗi SHA-256 phải trả 401."""
    import os

    email = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
    password = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
    sha_hex = hashlib.sha256(password.encode("utf-8")).hexdigest()

    r = api.post(f"{v1}/auth/login", json={"email": email, "password": sha_hex}, timeout=10)
    assert r.status_code == 401, f"Expected 401 for Pass-the-Hash, got {r.status_code}: {r.text}"


@pytest.mark.api
def test_api_bug_sync_01_push_raw_and_hashed_checkin_password(api, auth, v1):
    """BUG-SYNC-01: POST /sync/push nhận cả mật khẩu thô lẫn hash hợp lệ -> 200 OK."""
    sid_raw = f"SV_RAW_{uuid.uuid4().hex[:8].upper()}"
    sid_hash = f"SV_HASH_{uuid.uuid4().hex[:8].upper()}"
    pre_hashed = "$checkin$1$600000$salt$hashvalue12345"

    r_push = api.post(
        f"{v1}/sync/push",
        headers=auth,
        json={
            "students": [
                {
                    "student_id": sid_raw,
                    "full_name": "Sinh Vien Raw Password",
                    "checkin_password": "password123",
                    "uuid": str(uuid.uuid4()),
                    "updated_at": "2026-12-07T10:00:00Z",
                },
                {
                    "student_id": sid_hash,
                    "full_name": "Sinh Vien Hashed Password",
                    "checkin_password": pre_hashed,
                    "uuid": str(uuid.uuid4()),
                    "updated_at": "2026-12-07T10:00:00Z",
                },
            ]
        },
        timeout=10,
    )
    assert r_push.status_code == 200, r_push.text


@pytest.mark.api
def test_api_bug_stu_sub_005_rejects_invalid_enrollment_status(api, auth, v1):
    """BUG-STU-SUB-005: POST /subjects/{id}/students với enrollment_status='HACK' -> 422."""
    subject_id = f"SUBJ_ENR_{uuid.uuid4().hex[:8].upper()}"
    student_id = f"STU_ENR_{uuid.uuid4().hex[:8].upper()}"

    r_sub = api.post(
        f"{v1}/subjects",
        headers=auth,
        json={"subject_id": subject_id, "subject_name": "Mon Test Enroll Status"},
        timeout=10,
    )
    assert r_sub.status_code == 201, r_sub.text

    r_stu = api.post(
        f"{v1}/students",
        headers=auth,
        json={"student_id": student_id, "full_name": "Nguyen Van Test"},
        timeout=10,
    )
    assert r_stu.status_code in (200, 201), r_stu.text

    try:
        r_hack = api.post(
            f"{v1}/subjects/{subject_id}/students",
            headers=auth,
            json={"student_id": student_id, "enrollment_status": "HACK"},
            timeout=10,
        )
        assert r_hack.status_code == 422, f"Expected 422 for 'HACK', got {r_hack.status_code}: {r_hack.text}"

        r_ok = api.post(
            f"{v1}/subjects/{subject_id}/students",
            headers=auth,
            json={"student_id": student_id, "enrollment_status": "Enrolled"},
            timeout=10,
        )
        assert r_ok.status_code == 201, r_ok.text
    finally:
        api.delete(f"{v1}/subjects/{subject_id}", headers=auth, timeout=10)
        api.delete(f"{v1}/students/{student_id}", headers=auth, timeout=10)
