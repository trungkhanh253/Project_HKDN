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
import base64
import hashlib
from app.auth import hash_password_sha256, verify_password
from app.repositories.subject_repository import validate_enrollment_status
from app.repositories.sync_repository import (
    SyncRepository,
    _format_checkin_password_on_push,
)
from app.services.checkin_password_service import (
    normalize_checkin_password,
    is_checkin_password_hash,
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
    raw = "password123"
    pre_hashed = normalize_checkin_password(raw)

    # 1. Mật khẩu thô phải được hash.
    stu_raw = SimpleNamespace(
        student_id="SV_BUG_SYNC_RAW",
        deleted_at=None,
    )

    SyncRepository._apply_fields(
        "students",
        stu_raw,
        {
            "student_id": "SV_BUG_SYNC_RAW",
            "checkin_password": raw,
        },
        is_new=False,
    )

    assert stu_raw.checkin_password != raw
    assert stu_raw.checkin_password.startswith(
        "$checkin$1$600000$"
    )
    assert is_checkin_password_hash(
        stu_raw.checkin_password
    )

    # 2. Hash Android hợp lệ phải được giữ nguyên.
    stu_hash = SimpleNamespace(
        student_id="SV_BUG_SYNC_HASH",
        deleted_at=None,
    )

    SyncRepository._apply_fields(
        "students",
        stu_hash,
        {
            "student_id": "SV_BUG_SYNC_HASH",
            "checkin_password": pre_hashed,
        },
        is_new=False,
    )

    assert stu_hash.checkin_password == pre_hashed

    # 3. Không còn hỗ trợ hash cũ.
    legacy_hash = (
        "pbkdf2_sha256$260000$test-salt$"
        "2ha9L+qGOLMqHaCSX/M8/I6O1uH1lDeA4govewMLTXI="
    )

    assert not is_checkin_password_hash(legacy_hash)

    with pytest.raises(ValueError):
        normalize_checkin_password(legacy_hash)

    with pytest.raises(ValueError):
        normalize_checkin_password("pbkdf2:test")

    # 4. Từ chối dữ liệu không hợp lệ.
    for invalid in ("", "   ", 123456, True, [], {}):
        with pytest.raises(ValueError):
            normalize_checkin_password(invalid)

    # 5. Mật khẩu điểm danh không bắt buộc.
    assert normalize_checkin_password(None) is None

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


def test_bug_stu_sub_003_student_public_dict_hides_sensitive_fields():
    """BUG-STU-SUB-003: to_public_dict() phải ẩn hoàn toàn checkin_password, face_embedding, face_embedding_512."""
    from app.models import Student

    stu = Student(
        student_id="T1DYUSO",
        full_name="Nguyen Van Test",
        checkin_password="$checkin$1$600000$00112233445566778899aabbccddeeff$b6579bd51794353d1c7e3ddad2e44147ca2e049455c4813a62acc57c100565ec",
        face_embedding=[0.1] * 192,
        face_embedding_512=[0.2] * 512,
    )
    pub = stu.to_public_dict()
    assert pub["student_id"] == "T1DYUSO"
    assert "checkin_password" not in pub
    assert "face_embedding" not in pub
    assert "face_embedding_512" not in pub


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
    pre_hashed = '$checkin$1$600000$00112233445566778899aabbccddeeff$b6579bd51794353d1c7e3ddad2e44147ca2e049455c4813a62acc57c100565ec'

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


@pytest.mark.api
def test_api_bug_stu_sub_003_student_detail_requires_auth_and_hides_sensitive_fields(api, auth, v1):
    """BUG-STU-SUB-003: GET /students/{id} không có token -> 401; có token -> 200 và KHÔNG trả trường nhạy cảm."""
    student_id = f"STU_SEC_{uuid.uuid4().hex[:8].upper()}"

    r_create = api.post(
        f"{v1}/students",
        headers=auth,
        json={"student_id": student_id, "full_name": "Nguyen Van Bao Mat"},
        timeout=10,
    )
    assert r_create.status_code in (200, 201), r_create.text

    try:
        # 1. Không truyền Authorization token -> bắt buộc 401
        r_unauth = api.get(f"{v1}/students/{student_id}", timeout=10)
        assert r_unauth.status_code == 401, f"Expected 401 without token, got {r_unauth.status_code}: {r_unauth.text}"

        # 2. Có Authorization token -> 200 và tuyệt đối không chứa trường nhạy cảm
        r_auth = api.get(f"{v1}/students/{student_id}", headers=auth, timeout=10)
        assert r_auth.status_code == 200, r_auth.text
        stu = r_auth.json().get("student", {})
        assert stu.get("student_id") == student_id
        for sensitive in ("checkin_password", "face_embedding", "face_embedding_512"):
            assert sensitive not in stu, f"Lộ trường nhạy cảm '{sensitive}' trên GET /students/{{id}}"
    finally:
        api.delete(f"{v1}/students/{student_id}", headers=auth, timeout=10)


@pytest.mark.parametrize(
    "invalid_status",
    ["HACK", "INVALID", "", "   ", 123, True, [], {}],
)
def test_sync_rejects_invalid_enrollment_status(invalid_status):
    enrollment = SimpleNamespace()

    with pytest.raises(ValueError):
        SyncRepository._apply_fields(
            "enrollments",
            enrollment,
            {
                "student_id": "SV_TEST_001",
                "subject_id": "SUB_TEST_001",
                "enrollment_status": invalid_status,
            },
            is_new=True,
        )


@pytest.mark.parametrize(
    "input_status",
    ["ACTIVE", "active", "Active", "Enrolled", "enrolled"],
)
def test_sync_normalizes_enrollment_status(input_status):
    enrollment = SimpleNamespace()

    SyncRepository._apply_fields(
        "enrollments",
        enrollment,
        {
            "student_id": "SV_TEST_001",
            "subject_id": "SUB_TEST_001",
            "enrollment_status": input_status,
        },
        is_new=True,
    )

    assert enrollment.enrollment_status == "Enrolled"


def test_sync_default_enrollment_status():
    enrollment = SimpleNamespace()

    SyncRepository._apply_fields(
        "enrollments",
        enrollment,
        {
            "student_id": "SV_TEST_001",
            "subject_id": "SUB_TEST_001",
        },
        is_new=True,
    )

    assert enrollment.enrollment_status == "Enrolled"


def test_sync_update_without_status_preserves_existing():
    enrollment = SimpleNamespace(
        student_id="SV_TEST_001",
        subject_id="SUB_TEST_001",
        enrollment_status="Dropped",
    )

    SyncRepository._apply_fields(
        "enrollments",
        enrollment,
        {},
        is_new=False,
    )

    assert enrollment.enrollment_status == "Dropped"


def test_checkin_password_raw_is_hashed():
    raw = "123456"

    result = normalize_checkin_password(raw)

    assert result != raw
    assert result.startswith("$checkin$1$600000$")
    assert is_checkin_password_hash(result)


def test_checkin_password_no_double_hash():
    hashed = normalize_checkin_password("123456")

    assert normalize_checkin_password(hashed) == hashed


def test_checkin_password_random_salt():
    first = normalize_checkin_password("123456")
    second = normalize_checkin_password("123456")

    assert first != second




def test_checkin_password_preserves_whitespace():
    raw = " 123456 "
    result = normalize_checkin_password(raw)

    _, scheme, version, rounds, salt, digest = result.split("$")

    assert scheme == "checkin"
    assert version == "1"
    assert int(rounds) == 600000

    expected = hashlib.pbkdf2_hmac(
        "sha256",
        raw.encode("utf-8"),
        bytes.fromhex(salt),
        int(rounds),
        dklen=32,
    )

    assert expected.hex() == digest

    stripped = hashlib.pbkdf2_hmac(
        "sha256",
        raw.strip().encode("utf-8"),
        bytes.fromhex(salt),
        int(rounds),
        dklen=32,
    )

    assert stripped.hex() != digest



@pytest.mark.parametrize(
    "invalid_value",
    [
        "",
        "   ",
        123456,
        True,
        [],
        {},
        "pbkdf2_sha256$HACK",
        "pbkdf2_sha256$260000$salt$invalid",
        "pbkdf2_sha256$0$salt$hash",
        "pbkdf2_sha256$999999999$salt$hash",
    ],
)
def test_checkin_password_rejects_invalid_values(
    invalid_value,
):
    with pytest.raises(ValueError):
        normalize_checkin_password(invalid_value)


def test_checkin_password_accepts_none():
    assert normalize_checkin_password(None) is None


def test_student_registration_normalizes_password():
    from app.services.student_registration_service import (
        StudentRegistrationService,
    )

    result = StudentRegistrationService.validate_student_data(
        {
            "student_id": "SV_TEST_001",
            "full_name": "Nguyen Van Test",
            "checkin_password": "123456",
        }
    )

    assert is_checkin_password_hash(
        result["checkin_password"]
    )


def test_student_registration_without_password():
    from app.services.student_registration_service import (
        StudentRegistrationService,
    )

    result = StudentRegistrationService.validate_student_data(
        {
            "student_id": "SV_TEST_001",
            "full_name": "Nguyen Van Test",
        }
    )

    assert "checkin_password" not in result

def test_checkin_password_android_format():
    result = normalize_checkin_password("123456")

    parts = result.split("$")

    assert len(parts) == 6
    assert parts[0] == ""
    assert parts[1] == "checkin"
    assert parts[2] == "1"
    assert parts[3] == "600000"

    assert len(bytes.fromhex(parts[4])) == 16
    assert len(bytes.fromhex(parts[5])) == 32

    assert is_checkin_password_hash(result)


@pytest.mark.parametrize(
    "invalid_hash",
    [
        "$checkin$",
        "$checkin$1$600000$salt$hash",
        "$checkin$2$600000$" + "a" * 32 + "$" + "b" * 64,
        "$checkin$1$1000$" + "a" * 32 + "$" + "b" * 64,
        "$checkin$1$600000$" + "z" * 32 + "$" + "b" * 64,
    ],
)
def test_reject_invalid_android_hash(invalid_hash):
    with pytest.raises(ValueError):
        normalize_checkin_password(invalid_hash)
def test_sync_allows_new_student_without_photo():
    student = SimpleNamespace(student_id="TEST_NO_FACE")
    SyncRepository._apply_fields(
        "students", student,
        {"student_id": "TEST_NO_FACE", "full_name": "Test No Face",
         "checkin_password": "123456"},
        is_new=True,
    )
    assert student.student_id == "TEST_NO_FACE"
    assert student.full_name == "Test No Face"
    assert is_checkin_password_hash(student.checkin_password)
    assert getattr(student, "photo_path", None) is None
    assert getattr(student, "face_embedding_512", None) is None


def test_sync_does_not_trust_android_local_photo_path():
    student = SimpleNamespace(student_id="TEST_ANDROID_PATH")
    SyncRepository._apply_fields(
        "students", student,
        {"student_id": "TEST_ANDROID_PATH", "full_name": "Test Android Path",
         "photo_path": "/storage/emulated/0/avatar.jpg",
         "face_embedding": [0.1] * 192, "face_embedding_512": [0.1] * 512,
         "face_embedding_512_model": "mbf", "checkin_password": "123456"},
        is_new=True,
    )
    assert student.student_id == "TEST_ANDROID_PATH"
    assert getattr(student, "photo_path", None) is None
    assert getattr(student, "face_embedding", None) is None
    assert getattr(student, "face_embedding_512", None) is None
    assert getattr(student, "face_embedding_512_model", None) is None
