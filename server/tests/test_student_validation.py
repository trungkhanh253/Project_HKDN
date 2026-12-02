"""
test_student_validation.py – Kiểm thử chặn dữ liệu đầu vào không hợp lệ cho Sinh viên (TV5)
Khắc phục:
- BUG-SRV-002: Chặn số điện thoại chứa chữ / sai định dạng khi Thêm, Sửa, Import CSV
- BUG-SRV-003: Chặn họ tên chứa chữ số hoặc ký tự đặc biệt (@#$%...) khi Thêm, Sửa, Import CSV
- BUG-SRV-005: Chặn email sai định dạng (abc@...) khi Thêm, Sửa, Import CSV
"""
import os
import uuid
import pytest
import requests

from app.tasks import process_csv_import

pytestmark = pytest.mark.api

SUPER_EMAIL = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
SUPER_PASSWORD = os.getenv("TEST_ADMIN_PASSWORD", "admin123")


@pytest.fixture(scope="module")
def api_super(v1):
    s = requests.Session()
    r = s.post(f"{v1}/auth/login", json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD}, timeout=5)
    assert r.status_code == 200, f"Đăng nhập thất bại: {r.text}"
    s.headers.update({"Authorization": f"Bearer {r.json()['access_token']}"})
    return s


@pytest.fixture(scope="module")
def valid_student(api_super, v1):
    sid = f"SV_VAL_{uuid.uuid4().hex[:6].upper()}"
    r = api_super.post(
        f"{v1}/students",
        json={
            "student_id": sid,
            "full_name": "Nguyễn Văn Hợp Lệ",
            "phone": "0988776655",
            "email": f"{sid.lower()}@hkdn.edu.vn",
        },
        timeout=5,
    )
    assert r.status_code == 201, f"Tạo sinh viên hợp lệ thất bại: {r.text}"
    return sid


# ---------------------------------------------------------------------------
# BUG-SRV-002: Số điện thoại chứa chữ hoặc sai định dạng
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_phone", ["0988abc123", "sodienthoai", "123", "0988@#$123"])
def test_create_student_rejects_invalid_phone(api_super, v1, bad_phone):
    sid = f"SV_PH_{uuid.uuid4().hex[:6].upper()}"
    r = api_super.post(
        f"{v1}/students",
        json={"student_id": sid, "full_name": "Nguyễn Văn An", "phone": bad_phone},
        timeout=5,
    )
    assert r.status_code == 422, f"Mong đợi 422 với phone='{bad_phone}', nhận {r.status_code}"


def test_update_student_rejects_invalid_phone(api_super, v1, valid_student):
    r = api_super.put(
        f"{v1}/students/{valid_student}",
        json={"phone": "09abc12345"},
        timeout=5,
    )
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# BUG-SRV-003: Họ tên chứa chữ số hoặc ký tự đặc biệt
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_name", ["@#$%", "Nguyen Van 123", "Tran@Binh", "123456", "   "])
def test_create_student_rejects_invalid_full_name(api_super, v1, bad_name):
    sid = f"SV_NM_{uuid.uuid4().hex[:6].upper()}"
    r = api_super.post(
        f"{v1}/students",
        json={"student_id": sid, "full_name": bad_name},
        timeout=5,
    )
    assert r.status_code == 422, f"Mong đợi 422 với full_name='{bad_name}', nhận {r.status_code}"


def test_update_student_rejects_invalid_full_name(api_super, v1, valid_student):
    r = api_super.put(
        f"{v1}/students/{valid_student}",
        json={"full_name": "Nguyen Van @#$"},
        timeout=5,
    )
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# BUG-SRV-005: Email sai định dạng
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_email", ["abc@", "@abc.com", "khongphaigmail", "abc@def", "abc..def@gmail.com"])
def test_create_student_rejects_invalid_email(api_super, v1, bad_email):
    sid = f"SV_EM_{uuid.uuid4().hex[:6].upper()}"
    r = api_super.post(
        f"{v1}/students",
        json={"student_id": sid, "full_name": "Lê Thị Bình", "email": bad_email},
        timeout=5,
    )
    assert r.status_code == 422, f"Mong đợi 422 với email='{bad_email}', nhận {r.status_code}"


def test_update_student_rejects_invalid_email(api_super, v1, valid_student):
    r = api_super.put(
        f"{v1}/students/{valid_student}",
        json={"email": "abc@"},
        timeout=5,
    )
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# Import CSV: Bỏ qua và báo lỗi các dòng có SĐT chữ, Họ tên ký tự đặc biệt, Email sai
# ---------------------------------------------------------------------------
def test_csv_import_rejects_invalid_student_rows():
    ok_sid = f"SV_CSV_OK_{uuid.uuid4().hex[:5].upper()}"
    bad_phone_sid = f"SV_CSV_PH_{uuid.uuid4().hex[:5].upper()}"
    bad_name_sid = f"SV_CSV_NM_{uuid.uuid4().hex[:5].upper()}"
    bad_email_sid = f"SV_CSV_EM_{uuid.uuid4().hex[:5].upper()}"

    csv_content = "\n".join([
        "student_id,full_name,phone,email",
        f"{ok_sid},Trần Văn Hợp Lệ,0912345678,{ok_sid.lower()}@hkdn.edu.vn",
        f"{bad_phone_sid},Nguyễn Văn A,0988abc123,a@hkdn.edu.vn",
        f"{bad_name_sid},@#$% 123,0912345679,b@hkdn.edu.vn",
        f"{bad_email_sid},Lê Thị C,0912345670,abc@",
    ])

    result = process_csv_import(csv_content, import_type="students")
    assert result["total_rows"] == 4
    assert result["imported"] == 1
    assert result["skipped"] == 3
    assert len(result["errors"]) == 3
