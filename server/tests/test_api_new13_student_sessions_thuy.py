"""
Bộ kiểm thử tự động (pytest) – Đỗ Thị Thanh Thùy (nhánh dev-thuy)
Phạm vi: 13 API mới đầu tiên trong HKDN_Danh_sach_API_moi.docx + 3 API Auth mở rộng cho Student (tổng 16 API):

  [Mục 6 – Auth mở rộng cho Student – 3 API]
    A1. POST /api/v1/auth/login    (Student login)
    A2. POST /api/v1/auth/refresh  (Student refresh)
    A3. GET  /api/v1/auth/me       (Student me)

  [Mục 1 – Student Account & Self-service – 8 API]
    01. GET   /api/v1/students/{student_id}/account
    02. POST  /api/v1/students/{student_id}/account
    03. POST  /api/v1/students/{student_id}/account/reset-password
    04. GET   /api/v1/student/me
    05. PATCH /api/v1/student/me
    06. GET   /api/v1/student/me/courses
    07. GET   /api/v1/student/me/history
    08. GET   /api/v1/student/me/sessions

  [Mục 2 – Attendance Sessions – 5 API]
    09. GET  /api/v1/subjects/{subject_id}/sessions
    10. POST /api/v1/subjects/{subject_id}/sessions
    11. POST /api/v1/subjects/{subject_id}/sessions/{session_id}/state
    12. GET  /api/v1/subjects/{subject_id}/sessions/{session_id}/roster
    13. GET  /api/v1/subjects/{subject_id}/sessions/{session_id}/results

  [Phát hiện Bug tiềm ẩn – 3 ca chuyên biệt trước khi bàn giao Nhóm 6]
    - BUG-INT-01: Email tài khoản Student phân biệt hoa/thường khi chống trùng & đăng nhập
    - BUG-INT-02: PATCH /student/me không cập nhật student.updated_at (ảnh hưởng LWW Sync)
    - BUG-INT-03: GET /student/me/courses & /history nuốt tham số phân trang sai (trả 200 thay vì 422)

Cách chạy trong Docker:
  docker.exe exec -e TEST_ADMIN_EMAIL=admin@hkdn.edu.vn -e TEST_ADMIN_PASSWORD=admin123 \
      hkdn_api python -m pytest tests/test_api_new13_student_sessions_thuy.py -v
"""
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import pytest

SUPER_EMAIL = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
SUPER_PASSWORD = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
GV_EMAIL = os.getenv("TEST_LECTURER_EMAIL", "lecturer@hkdn.edu.vn")
GV_PASSWORD = os.getenv("TEST_LECTURER_PASSWORD", "lecturer123")

SENSITIVE_STUDENT_FIELDS = (
    "password",
    "checkin_password",
    "face_embedding",
    "face_embedding_512",
    "reset_token",
    "expire_at",
)


def _error_code(body: Any) -> Optional[str]:
    if not isinstance(body, dict):
        return None
    err = body.get("error")
    if isinstance(err, dict):
        return err.get("code")
    if isinstance(err, str):
        return err
    return body.get("code")


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _login_headers(api, v1: str, email: str, password: str) -> Dict[str, str]:
    r = api.post(
        f"{v1}/auth/login",
        json={"email": email, "password": password},
        timeout=10,
    )
    assert r.status_code == 200, f"Login thất bại ({email}): {r.status_code} {r.text}"
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_student(api, v1: str, headers: Dict[str, str], prefix: str = "SV_N13") -> str:
    sid = f"{prefix}_{uuid.uuid4().hex[:6].upper()}"
    r = api.post(
        f"{v1}/students",
        headers=headers,
        json={
            "student_id": sid,
            "full_name": "Nguyễn Kiểm Thử Mới",
            "email": f"{sid.lower()}@contact.local",
            "phone": "0901234567",
        },
        timeout=10,
    )
    assert r.status_code == 201, f"Tạo SV {sid} thất bại: {r.status_code} {r.text}"
    return sid


def _create_subject(
    api,
    v1: str,
    headers: Dict[str, str],
    prefix: str = "MH_N13",
    semester_start: Optional[str] = None,
    semester_end: Optional[str] = None,
) -> str:
    subj_id = f"{prefix}_{uuid.uuid4().hex[:6].upper()}"
    payload: Dict[str, Any] = {
        "subject_id": subj_id,
        "subject_name": f"Môn Kiểm Thử {subj_id[-4:]}",
    }
    if semester_start is not None:
        payload["semester_start_date"] = semester_start
    if semester_end is not None:
        payload["semester_end_date"] = semester_end
    r = api.post(f"{v1}/subjects", headers=headers, json=payload, timeout=10)
    assert r.status_code == 201, f"Tạo môn {subj_id} thất bại: {r.status_code} {r.text}"
    return subj_id


def _enroll_student(
    api,
    v1: str,
    headers: Dict[str, str],
    subject_id: str,
    student_id: str,
    status: str = "Enrolled",
) -> None:
    r = api.post(
        f"{v1}/subjects/{subject_id}/students",
        headers=headers,
        json={"student_id": student_id, "enrollment_status": status},
        timeout=10,
    )
    assert r.status_code in (200, 201), f"Ghi danh thất bại: {r.status_code} {r.text}"


def _provision_account(
    api,
    v1: str,
    super_headers: Dict[str, str],
    student_id: str,
    email: Optional[str] = None,
    password: str = "Student@123",
) -> Dict[str, str]:
    acc_email = email or f"{student_id.lower()}@student.hkdn.local"
    r = api.post(
        f"{v1}/students/{student_id}/account",
        headers=super_headers,
        json={"email": acc_email, "password": password},
        timeout=10,
    )
    assert r.status_code == 201, f"Tạo tài khoản SV thất bại: {r.status_code} {r.text}"
    return {"student_id": student_id, "email": acc_email, "password": password}


@pytest.fixture(scope="module")
def super_headers(api, v1):
    r = api.post(
        f"{v1}/auth/login",
        json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD},
        timeout=10,
    )
    if r.status_code != 200:
        pytest.skip(f"Không đăng nhập được Super Admin {SUPER_EMAIL}: HTTP {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def gv_headers(api, v1):
    r = api.post(
        f"{v1}/auth/login",
        json={"email": GV_EMAIL, "password": GV_PASSWORD},
        timeout=10,
    )
    if r.status_code != 200:
        pytest.skip(f"Không đăng nhập được Giảng viên {GV_EMAIL}: HTTP {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def env_data(api, v1, super_headers, gv_headers):
    """
    Khởi tạo bộ dữ liệu cô lập cho 16 API:
    - subject_gv: môn của Giảng viên (có student_a Enrolled + student_b Enrolled)
    - subject_gv_dropped: môn thứ 2 của Giảng viên (student_a trạng thái Dropped)
    - subject_other: môn của Super Admin (ngoài phạm vi Giảng viên)
    - student_a, student_b: đã cấp StudentAccount hoạt động
    """
    subject_gv = _create_subject(api, v1, gv_headers, prefix="MH_N13_GV")
    subject_gv_dropped = _create_subject(api, v1, gv_headers, prefix="MH_N13_DR")
    subject_other = _create_subject(api, v1, super_headers, prefix="MH_N13_OT")

    student_a = _create_student(api, v1, super_headers, prefix="SV_N13A")
    student_b = _create_student(api, v1, super_headers, prefix="SV_N13B")

    _enroll_student(api, v1, gv_headers, subject_gv, student_a, status="Enrolled")
    _enroll_student(api, v1, gv_headers, subject_gv, student_b, status="Enrolled")
    _enroll_student(api, v1, gv_headers, subject_gv_dropped, student_a, status="Dropped")

    acc_a = _provision_account(api, v1, super_headers, student_a)
    acc_b = _provision_account(api, v1, super_headers, student_b)

    # Tạo 1 lượt điểm danh thật cho student_a và 1 lượt cho student_b để test /student/me/history
    now_str = datetime.utcnow().strftime("%Y-%m-%d")
    for sid in (student_a, student_b):
        r_chk = api.post(
            f"{v1}/attendance",
            headers=gv_headers,
            json={
                "student_id": sid,
                "subject_id": subject_gv,
                "checkin_date": now_str,
                "checkin_time": "08:15:00",
                "uuid": str(uuid.uuid4()),
            },
            timeout=10,
        )
        assert r_chk.status_code in (200, 201), r_chk.text

    yield {
        "subject_gv": subject_gv,
        "subject_gv_dropped": subject_gv_dropped,
        "subject_other": subject_other,
        "student_a": student_a,
        "student_b": student_b,
        "acc_a": acc_a,
        "acc_b": acc_b,
    }


# ============================================================================
# MỤC 6: 3 API AUTH MỞ RỘNG CHO STUDENT (/auth/login, /auth/refresh, /auth/me)
# ============================================================================

@pytest.mark.api
def test_m6_a1_student_auth_login_valid_errors_and_soft_deleted(api, v1, super_headers, env_data):
    """[Mục 6 - A1] POST /api/v1/auth/login cho Student: hợp lệ, sai MK, thiếu trường, JSON lỗi, SV đã xóa mềm."""
    acc_a = env_data["acc_a"]

    # 1. Đăng nhập hợp lệ bằng email -> 200 + access_token + refresh_token + student (không lộ password)
    r_ok = api.post(
        f"{v1}/auth/login",
        json={"email": acc_a["email"], "password": acc_a["password"]},
        timeout=10,
    )
    assert r_ok.status_code == 200, r_ok.text
    body = r_ok.json()
    assert body.get("access_token") and body.get("refresh_token")
    assert body.get("token_type") == "Bearer"
    stu = body.get("student") or {}
    assert stu.get("student_id") == acc_a["student_id"]
    assert stu.get("role") == "STUDENT"
    assert stu.get("email") == acc_a["email"]
    for field in SENSITIVE_STUDENT_FIELDS:
        assert field not in stu, f"POST /auth/login làm lộ trường nhạy cảm '{field}'!"

    # 2. Hỗ trợ trường username thay email
    r_uname = api.post(
        f"{v1}/auth/login",
        json={"username": acc_a["email"], "password": acc_a["password"]},
        timeout=10,
    )
    assert r_uname.status_code == 200

    # 3. Sai mật khẩu -> 401 INVALID_CREDENTIALS
    r_wrong = api.post(
        f"{v1}/auth/login",
        json={"email": acc_a["email"], "password": "WrongPassword!"},
        timeout=10,
    )
    assert r_wrong.status_code == 401 and _error_code(r_wrong.json()) == "INVALID_CREDENTIALS"

    # 4. Thiếu trường / sai kiểu / JSON hỏng -> 422 / 400
    assert api.post(f"{v1}/auth/login", json={"email": acc_a["email"]}, timeout=10).status_code == 422
    assert api.post(f"{v1}/auth/login", json={"email": 12345, "password": "abc"}, timeout=10).status_code == 422
    r_bad_json = api.post(
        f"{v1}/auth/login",
        headers={"Content-Type": "application/json"},
        data="{not-json",
        timeout=10,
    )
    assert r_bad_json.status_code == 400

    # 5. Sinh viên bị xóa mềm -> không cho đăng nhập (401)
    sid_del = _create_student(api, v1, super_headers, prefix="SV_DEL")
    acc_del = _provision_account(api, v1, super_headers, sid_del)
    r_del = api.delete(f"{v1}/students/{sid_del}", headers=super_headers, timeout=10)
    assert r_del.status_code == 200
    r_del_login = api.post(
        f"{v1}/auth/login",
        json={"email": acc_del["email"], "password": acc_del["password"]},
        timeout=10,
    )
    assert r_del_login.status_code == 401


@pytest.mark.api
def test_m6_a2_student_auth_refresh_valid_wrong_type_and_revoked(api, v1, env_data):
    """[Mục 6 - A2] POST /api/v1/auth/refresh cho Student: Bearer, JSON body, sai loại token, sau logout."""
    acc_a = env_data["acc_a"]
    r_login = api.post(
        f"{v1}/auth/login",
        json={"email": acc_a["email"], "password": acc_a["password"]},
        timeout=10,
    )
    assert r_login.status_code == 200
    access_tk = r_login.json()["access_token"]
    refresh_tk = r_login.json()["refresh_token"]

    # 1. Thiếu token -> 401
    assert api.post(f"{v1}/auth/refresh", json={}, timeout=10).status_code == 401

    # 2. Truyền nhầm access_token vào /auth/refresh -> 401
    r_wrong_type = api.post(
        f"{v1}/auth/refresh",
        headers={"Authorization": f"Bearer {access_tk}"},
        timeout=10,
    )
    assert r_wrong_type.status_code == 401

    # 3. Refresh hợp lệ qua Authorization Bearer -> 200 access_token mới dùng gọi /student/me được
    r_ref1 = api.post(
        f"{v1}/auth/refresh",
        headers={"Authorization": f"Bearer {refresh_tk}"},
        timeout=10,
    )
    assert r_ref1.status_code == 200, r_ref1.text
    new_access = r_ref1.json()["access_token"]
    assert api.get(
        f"{v1}/student/me",
        headers={"Authorization": f"Bearer {new_access}"},
        timeout=10,
    ).status_code == 200

    # 4. Refresh hợp lệ qua JSON body {"refresh_token": ...} -> 200
    r_ref2 = api.post(f"{v1}/auth/refresh", json={"refresh_token": refresh_tk}, timeout=10)
    assert r_ref2.status_code == 200

    # 5. Sau khi logout, cả access_token lẫn refresh_token đều bị thu hồi (401)
    r_logout = api.post(
        f"{v1}/auth/logout",
        headers={"Authorization": f"Bearer {access_tk}"},
        json={"refresh_token": refresh_tk},
        timeout=10,
    )
    assert r_logout.status_code == 200, r_logout.text
    assert api.post(f"{v1}/auth/refresh", json={"refresh_token": refresh_tk}, timeout=10).status_code == 401
    assert api.get(
        f"{v1}/student/me",
        headers={"Authorization": f"Bearer {access_tk}"},
        timeout=10,
    ).status_code == 401


@pytest.mark.api
def test_m6_a3_student_auth_me_profile_and_token_guards(api, v1, super_headers, env_data):
    """[Mục 6 - A3] GET /api/v1/auth/me cho Student: trả đúng hồ sơ student, chặn thiếu/sai/refresh token."""
    acc_a = env_data["acc_a"]
    r_login = api.post(
        f"{v1}/auth/login",
        json={"email": acc_a["email"], "password": acc_a["password"]},
        timeout=10,
    )
    assert r_login.status_code == 200
    access_tk = r_login.json()["access_token"]
    refresh_tk = r_login.json()["refresh_token"]

    # Không token & token sai -> 401
    assert api.get(f"{v1}/auth/me", timeout=10).status_code == 401
    assert api.get(f"{v1}/auth/me", headers={"Authorization": "Bearer bad.jwt.token"}, timeout=10).status_code == 401
    # Dùng refresh token thay access token -> 401
    assert api.get(f"{v1}/auth/me", headers={"Authorization": f"Bearer {refresh_tk}"}, timeout=10).status_code == 401

    # Token Student hợp lệ -> 200 {"student": ...} không lộ dữ liệu nhạy cảm
    r_me = api.get(f"{v1}/auth/me", headers={"Authorization": f"Bearer {access_tk}"}, timeout=10)
    assert r_me.status_code == 200, r_me.text
    stu = r_me.json().get("student") or {}
    assert stu.get("student_id") == acc_a["student_id"]
    assert stu.get("role") == "STUDENT"
    for field in SENSITIVE_STUDENT_FIELDS:
        assert field not in stu

    # Token Super Admin vẫn trả {"admin": ...} như cũ
    r_admin_me = api.get(f"{v1}/auth/me", headers=super_headers, timeout=10)
    assert r_admin_me.status_code == 200 and "admin" in r_admin_me.json()


# ============================================================================
# MỤC 1: 8 API STUDENT ACCOUNT & SELF-SERVICE (student_routes.py)
# ============================================================================

@pytest.mark.api
def test_m1_api01_get_student_account_status_rbac_and_not_found(api, v1, super_headers, gv_headers, env_data):
    """[Mục 1 - API 1] GET /api/v1/students/{student_id}/account."""
    sid_fresh = _create_student(api, v1, super_headers, prefix="SV_ACC1")
    stu_headers = _login_headers(api, v1, env_data["acc_a"]["email"], env_data["acc_a"]["password"])

    # 1. Không token -> 401; Giảng viên & Student -> 403 FORBIDDEN (chỉ Super Admin)
    assert api.get(f"{v1}/students/{sid_fresh}/account", timeout=10).status_code == 401
    assert api.get(f"{v1}/students/{sid_fresh}/account", headers=gv_headers, timeout=10).status_code == 403
    assert api.get(f"{v1}/students/{sid_fresh}/account", headers=stu_headers, timeout=10).status_code == 403

    # 2. SV không tồn tại -> 404
    assert api.get(f"{v1}/students/SV_NO_SUCH_999/account", headers=super_headers, timeout=10).status_code == 404

    # 3. SV chưa có tài khoản -> 200 status="NONE", email=None
    r_none = api.get(f"{v1}/students/{sid_fresh}/account", headers=super_headers, timeout=10)
    assert r_none.status_code == 200
    acc_none = r_none.json()["account"]
    assert acc_none == {"student_id": sid_fresh, "email": None, "status": "NONE"}

    # 4. SV đã có tài khoản -> 200 status="ACTIVE", email khớp, không lộ password
    acc_a = env_data["acc_a"]
    r_act = api.get(f"{v1}/students/{acc_a['student_id']}/account", headers=super_headers, timeout=10)
    assert r_act.status_code == 200
    acc_act = r_act.json()["account"]
    assert acc_act["status"] == "ACTIVE"
    assert acc_act["email"] == acc_a["email"]
    assert "password" not in acc_act

    # 5. SV bị xóa mềm -> 404
    assert api.delete(f"{v1}/students/{sid_fresh}", headers=super_headers, timeout=10).status_code == 200
    assert api.get(f"{v1}/students/{sid_fresh}/account", headers=super_headers, timeout=10).status_code == 404


@pytest.mark.api
def test_m1_api02_post_student_account_validation_conflict_and_rbac(api, v1, super_headers, gv_headers, env_data):
    """[Mục 1 - API 2] POST /api/v1/students/{student_id}/account."""
    sid_1 = _create_student(api, v1, super_headers, prefix="SV_ACC2A")
    sid_2 = _create_student(api, v1, super_headers, prefix="SV_ACC2B")
    stu_headers = _login_headers(api, v1, env_data["acc_a"]["email"], env_data["acc_a"]["password"])

    # 1. Không token -> 401; Giảng viên / Student -> 403
    assert api.post(f"{v1}/students/{sid_1}/account", json={}, timeout=10).status_code == 401
    assert api.post(
        f"{v1}/students/{sid_1}/account",
        headers=gv_headers,
        json={"email": "gvtry@student.local", "password": "Password123"},
        timeout=10,
    ).status_code == 403
    assert api.post(
        f"{v1}/students/{sid_1}/account",
        headers=stu_headers,
        json={"email": "stutry@student.local", "password": "Password123"},
        timeout=10,
    ).status_code == 403

    # 2. JSON hỏng -> 400
    r_bad_json = api.post(
        f"{v1}/students/{sid_1}/account",
        headers={**super_headers, "Content-Type": "application/json"},
        data="{broken",
        timeout=10,
    )
    assert r_bad_json.status_code == 400

    # 3. Validation chặt (mật khẩu < 6, > 128, dư field, email sai định dạng) -> 422
    bad_payloads = [
        {"email": f"{sid_1.lower()}@test.local", "password": "12345"},
        {"email": f"{sid_1.lower()}@test.local", "password": "x" * 129},
        {"email": f"{sid_1.lower()}@test.local", "password": "Password123", "role": "SUPER_ADMIN"},
        {"email": "not-an-email", "password": "Password123"},
        {"password": "Password123"},
    ]
    for payload in bad_payloads:
        r_bad = api.post(f"{v1}/students/{sid_1}/account", headers=super_headers, json=payload, timeout=10)
        assert r_bad.status_code == 422, f"Payload sai phải trả 422: {payload} -> {r_bad.status_code}"

    # 4. SV không tồn tại -> 404
    assert api.post(
        f"{v1}/students/SV_GHOST_999/account",
        headers=super_headers,
        json={"email": "ghost@student.local", "password": "Password123"},
        timeout=10,
    ).status_code == 404

    # 5. Email trùng với Admin hiện có -> 409 ACCOUNT_CONFLICT
    r_adm_col = api.post(
        f"{v1}/students/{sid_1}/account",
        headers=super_headers,
        json={"email": SUPER_EMAIL, "password": "Password123"},
        timeout=10,
    )
    assert r_adm_col.status_code == 409 and _error_code(r_adm_col.json()) == "ACCOUNT_CONFLICT"

    # 6. Tạo hợp lệ -> 201 ACTIVE
    email_1 = f"{sid_1.lower()}@student.local"
    r_ok = api.post(
        f"{v1}/students/{sid_1}/account",
        headers=super_headers,
        json={"email": f"  {email_1}  ", "password": "Password123"},
        timeout=10,
    )
    assert r_ok.status_code == 201, r_ok.text
    assert r_ok.json()["account"] == {"student_id": sid_1, "email": email_1, "status": "ACTIVE"}

    # 7. Tạo lần 2 cho cùng SV -> 409 ACCOUNT_CONFLICT
    r_dup_stu = api.post(
        f"{v1}/students/{sid_1}/account",
        headers=super_headers,
        json={"email": f"other_{email_1}", "password": "Password123"},
        timeout=10,
    )
    assert r_dup_stu.status_code == 409 and _error_code(r_dup_stu.json()) == "ACCOUNT_CONFLICT"

    # 8. Dùng trùng email của SV khác -> 409 ACCOUNT_CONFLICT
    r_dup_email = api.post(
        f"{v1}/students/{sid_2}/account",
        headers=super_headers,
        json={"email": email_1, "password": "Password123"},
        timeout=10,
    )
    assert r_dup_email.status_code == 409 and _error_code(r_dup_email.json()) == "ACCOUNT_CONFLICT"


@pytest.mark.api
def test_m1_api03_post_student_reset_password_and_session_invalidation(api, v1, super_headers, gv_headers, env_data):
    """[Mục 1 - API 3] POST /api/v1/students/{student_id}/account/reset-password."""
    sid_no_acc = _create_student(api, v1, super_headers, prefix="SV_NOACC")
    sid_rst = _create_student(api, v1, super_headers, prefix="SV_RST")
    acc = _provision_account(api, v1, super_headers, sid_rst, password="OldPass@123")

    # Đăng nhập lấy token cũ trước khi reset
    r_login = api.post(
        f"{v1}/auth/login",
        json={"email": acc["email"], "password": "OldPass@123"},
        timeout=10,
    )
    assert r_login.status_code == 200
    old_access = r_login.json()["access_token"]
    old_refresh = r_login.json()["refresh_token"]

    # 1. Phân quyền: không token 401; GV & Student -> 403
    assert api.post(f"{v1}/students/{sid_rst}/account/reset-password", json={"password": "NewPass@456"}, timeout=10).status_code == 401
    assert api.post(
        f"{v1}/students/{sid_rst}/account/reset-password",
        headers=gv_headers,
        json={"password": "NewPass@456"},
        timeout=10,
    ).status_code == 403
    assert api.post(
        f"{v1}/students/{sid_rst}/account/reset-password",
        headers={"Authorization": f"Bearer {old_access}"},
        json={"password": "NewPass@456"},
        timeout=10,
    ).status_code == 403

    # 2. Validation (< 6, dư field email) -> 422; JSON hỏng -> 400
    assert api.post(
        f"{v1}/students/{sid_rst}/account/reset-password",
        headers=super_headers,
        json={"password": "123"},
        timeout=10,
    ).status_code == 422
    assert api.post(
        f"{v1}/students/{sid_rst}/account/reset-password",
        headers=super_headers,
        json={"password": "NewPass@456", "email": acc["email"]},
        timeout=10,
    ).status_code == 422

    # 3. SV chưa có tài khoản -> 404
    assert api.post(
        f"{v1}/students/{sid_no_acc}/account/reset-password",
        headers=super_headers,
        json={"password": "NewPass@456"},
        timeout=10,
    ).status_code == 404

    # 4. Reset hợp lệ -> 200; mật khẩu cũ & token cũ (cả access lẫn refresh) lập tức vô hiệu hóa!
    r_rst = api.post(
        f"{v1}/students/{sid_rst}/account/reset-password",
        headers=super_headers,
        json={"password": "NewPass@456"},
        timeout=10,
    )
    assert r_rst.status_code == 200, r_rst.text
    assert r_rst.json()["account"]["status"] == "ACTIVE"

    assert api.get(f"{v1}/student/me", headers={"Authorization": f"Bearer {old_access}"}, timeout=10).status_code == 401
    assert api.get(f"{v1}/auth/me", headers={"Authorization": f"Bearer {old_access}"}, timeout=10).status_code == 401
    assert api.post(f"{v1}/auth/refresh", json={"refresh_token": old_refresh}, timeout=10).status_code == 401
    assert api.post(f"{v1}/auth/login", json={"email": acc["email"], "password": "OldPass@123"}, timeout=10).status_code == 401

    # 5. Đăng nhập mật khẩu mới thành công
    r_new = api.post(f"{v1}/auth/login", json={"email": acc["email"], "password": "NewPass@456"}, timeout=10)
    assert r_new.status_code == 200


@pytest.mark.api
def test_m1_api04_get_student_me_profile_and_role_isolation(api, v1, super_headers, gv_headers, env_data):
    """[Mục 1 - API 4] GET /api/v1/student/me."""
    acc_a = env_data["acc_a"]
    stu_headers = _login_headers(api, v1, acc_a["email"], acc_a["password"])

    # Không token -> 401; Super Admin & Giảng viên -> 403
    assert api.get(f"{v1}/student/me", timeout=10).status_code == 401
    assert api.get(f"{v1}/student/me", headers=super_headers, timeout=10).status_code == 403
    assert api.get(f"{v1}/student/me", headers=gv_headers, timeout=10).status_code == 403

    r = api.get(f"{v1}/student/me", headers=stu_headers, timeout=10)
    assert r.status_code == 200, r.text
    stu = r.json()["student"]
    assert stu["student_id"] == acc_a["student_id"]
    assert stu["login_email"] == acc_a["email"]
    assert stu["iris_status"] == "UNAVAILABLE"
    for field in SENSITIVE_STUDENT_FIELDS:
        assert field not in stu


@pytest.mark.api
def test_m1_api05_patch_student_me_contact_validation_and_guards(api, v1, super_headers, gv_headers, env_data):
    """[Mục 1 - API 5] PATCH /api/v1/student/me."""
    acc_a = env_data["acc_a"]
    stu_headers = _login_headers(api, v1, acc_a["email"], acc_a["password"])

    # 1. Phân quyền & JSON hỏng
    assert api.patch(f"{v1}/student/me", json={"phone": "0988777666"}, timeout=10).status_code == 401
    assert api.patch(f"{v1}/student/me", headers=super_headers, json={"phone": "0988777666"}, timeout=10).status_code == 403
    assert api.patch(f"{v1}/student/me", headers=gv_headers, json={"phone": "0988777666"}, timeout=10).status_code == 403
    r_bad_json = api.patch(
        f"{v1}/student/me",
        headers={**stu_headers, "Content-Type": "application/json"},
        data="{invalid",
        timeout=10,
    )
    assert r_bad_json.status_code == 400

    # 2. Chặn body rỗng, trường ngoài email/phone, sai kiểu, email sai định dạng, ký tự điều khiển -> 422
    invalid_bodies = [
        {},
        {"full_name": "Hack Name"},
        {"student_id": "SV_HACK"},
        {"password": "HackPassword"},
        {"email": "bad-email-format"},
        {"email": 12345},
        {"phone": "090\x011234"},
        {"phone": "9" * 51},
    ]
    for bad in invalid_bodies:
        r_bad = api.patch(f"{v1}/student/me", headers=stu_headers, json=bad, timeout=10)
        assert r_bad.status_code == 422, f"Body sai phải trả 422: {bad} -> {r_bad.status_code}"

    # 3. Cập nhật email liên hệ & SĐT hợp lệ -> 200 (login_email không bị thay đổi!)
    new_contact_email = f"contact.{uuid.uuid4().hex[:6]}@example.com"
    r_ok = api.patch(
        f"{v1}/student/me",
        headers=stu_headers,
        json={"email": f"  {new_contact_email}  ", "phone": " 0911222333 "},
        timeout=10,
    )
    assert r_ok.status_code == 200, r_ok.text
    stu = r_ok.json()["student"]
    assert stu["email"] == new_contact_email
    assert stu["phone"] == "0911222333"
    assert stu["login_email"] == acc_a["email"]

    # 4. Cho phép xóa SĐT về null bằng "" hoặc None
    r_clear = api.patch(f"{v1}/student/me", headers=stu_headers, json={"phone": ""}, timeout=10)
    assert r_clear.status_code == 200 and r_clear.json()["student"]["phone"] is None


@pytest.mark.api
def test_m1_api06_get_student_me_courses_enrolled_only_and_pagination(api, v1, super_headers, gv_headers, env_data):
    """[Mục 1 - API 6] GET /api/v1/student/me/courses."""
    acc_a = env_data["acc_a"]
    stu_headers = _login_headers(api, v1, acc_a["email"], acc_a["password"])

    assert api.get(f"{v1}/student/me/courses", timeout=10).status_code == 401
    assert api.get(f"{v1}/student/me/courses", headers=super_headers, timeout=10).status_code == 403
    assert api.get(f"{v1}/student/me/courses", headers=gv_headers, timeout=10).status_code == 403

    r = api.get(f"{v1}/student/me/courses", headers=stu_headers, params={"limit": 10, "offset": 0}, timeout=10)
    assert r.status_code == 200, r.text
    body = r.json()
    course_ids = [c["subject_id"] for c in body["items"]]
    assert env_data["subject_gv"] in course_ids
    # Môn có enrollment_status="Dropped" và môn chưa ghi danh KHÔNG được xuất hiện
    assert env_data["subject_gv_dropped"] not in course_ids
    assert env_data["subject_other"] not in course_ids
    assert body["total"] >= 1
    assert "has_more" in body


@pytest.mark.api
def test_m1_api07_get_student_me_history_filter_and_isolation(api, v1, super_headers, gv_headers, env_data):
    """[Mục 1 - API 7] GET /api/v1/student/me/history."""
    acc_a = env_data["acc_a"]
    stu_a_headers = _login_headers(api, v1, acc_a["email"], acc_a["password"])

    assert api.get(f"{v1}/student/me/history", timeout=10).status_code == 401
    assert api.get(f"{v1}/student/me/history", headers=gv_headers, timeout=10).status_code == 403

    # 1. Lấy lịch sử của chính student_a -> thấy bản ghi của subject_gv, tổng đúng 1
    r_all = api.get(f"{v1}/student/me/history", headers=stu_a_headers, timeout=10)
    assert r_all.status_code == 200, r_all.text
    body = r_all.json()
    assert body["total"] >= 1
    assert any(item["subject_id"] == env_data["subject_gv"] for item in body["items"])

    # 2. Lọc theo subject_id khớp & không khớp
    r_match = api.get(
        f"{v1}/student/me/history",
        headers=stu_a_headers,
        params={"subject_id": env_data["subject_gv"]},
        timeout=10,
    )
    assert r_match.status_code == 200 and r_match.json()["total"] == 1

    r_empty = api.get(
        f"{v1}/student/me/history",
        headers=stu_a_headers,
        params={"subject_id": env_data["subject_other"]},
        timeout=10,
    )
    assert r_empty.status_code == 200 and r_empty.json()["items"] == []


@pytest.mark.api
def test_m1_api08_get_student_me_sessions_roster_visibility_and_strict_pagination(
    api, v1, super_headers, gv_headers, env_data
):
    """[Mục 1 - API 8] GET /api/v1/student/me/sessions."""
    acc_a = env_data["acc_a"]
    stu_headers = _login_headers(api, v1, acc_a["email"], acc_a["password"])

    assert api.get(f"{v1}/student/me/sessions", timeout=10).status_code == 401
    assert api.get(f"{v1}/student/me/sessions", headers=gv_headers, timeout=10).status_code == 403

    # 1. Validation chặt tham số query -> 422
    for bad_params in (
        {"subject_id": env_data["subject_gv"]},
        {"offset": "-1"},
        {"limit": "0"},
        {"limit": "101"},
        {"limit": "abc"},
    ):
        r_bad = api.get(f"{v1}/student/me/sessions", headers=stu_headers, params=bad_params, timeout=10)
        assert r_bad.status_code == 422, f"Params sai phải trả 422: {bad_params} -> {r_bad.status_code}"

    # 2. Tạo 1 buổi DRAFT (chưa mở) -> chưa được hiện ở /student/me/sessions
    now = datetime.now(timezone.utc)
    sess_id = str(uuid.uuid4())
    r_create = api.post(
        f"{v1}/subjects/{env_data['subject_gv']}/sessions",
        headers=gv_headers,
        json={
            "session_id": sess_id,
            "title": "Buổi Test Student Sessions",
            "starts_at": _iso_utc(now - timedelta(minutes=10)),
            "ends_at": _iso_utc(now + timedelta(minutes=50)),
        },
        timeout=10,
    )
    assert r_create.status_code == 201, r_create.text

    r_before = api.get(f"{v1}/student/me/sessions", headers=stu_headers, timeout=10)
    assert r_before.status_code == 200
    assert sess_id not in [it["session_id"] for it in r_before.json()["items"]]

    # 3. Mở buổi (DRAFT -> OPEN) -> SV thuộc frozen roster thấy ngay buổi đó với status=UNRECORDED
    r_open = api.post(
        f"{v1}/subjects/{env_data['subject_gv']}/sessions/{sess_id}/state",
        headers=gv_headers,
        json={"state": "OPEN", "expected_version": 0},
        timeout=10,
    )
    assert r_open.status_code == 200, r_open.text

    r_after = api.get(f"{v1}/student/me/sessions", headers=stu_headers, timeout=10)
    assert r_after.status_code == 200
    body = r_after.json()
    matched = [it for it in body["items"] if it["session_id"] == sess_id]
    assert len(matched) == 1
    assert matched[0]["state"] == "OPEN"
    assert matched[0]["status"] == "UNRECORDED"
    assert body["denominator"] == "FIRST_OPEN_ROSTER_ALL_STATUSES"
    assert body["summary"]["eligible_sessions"] >= 1


# ============================================================================
# MỤC 2: 5 API ATTENDANCE SESSIONS (session_routes.py)
# ============================================================================

@pytest.mark.api
def test_m2_api09_and_10_create_and_list_subject_sessions(api, v1, super_headers, gv_headers, env_data):
    """[Mục 2 - API 9 & 10] POST & GET /api/v1/subjects/{subject_id}/sessions."""
    subj_gv = env_data["subject_gv"]
    subj_other = env_data["subject_other"]
    stu_headers = _login_headers(api, v1, env_data["acc_a"]["email"], env_data["acc_a"]["password"])
    now = datetime.now(timezone.utc)

    # 1. Phân quyền POST /sessions: không token 401; GV môn người khác 403; Student 403; môn không tồn tại 404
    base_payload = {
        "session_id": str(uuid.uuid4()),
        "title": "Buổi 1",
        "starts_at": _iso_utc(now - timedelta(minutes=5)),
        "ends_at": _iso_utc(now + timedelta(hours=1)),
    }
    assert api.post(f"{v1}/subjects/{subj_gv}/sessions", json=base_payload, timeout=10).status_code == 401
    assert api.post(f"{v1}/subjects/{subj_other}/sessions", headers=gv_headers, json=base_payload, timeout=10).status_code == 403
    assert api.post(f"{v1}/subjects/{subj_gv}/sessions", headers=stu_headers, json=base_payload, timeout=10).status_code == 403
    assert api.post(f"{v1}/subjects/MH_NO_EXIST/sessions", headers=super_headers, json=base_payload, timeout=10).status_code == 404

    # 2. JSON hỏng -> 400; Validation chặt -> 422
    r_bad_json = api.post(
        f"{v1}/subjects/{subj_gv}/sessions",
        headers={**gv_headers, "Content-Type": "application/json"},
        data="{bad",
        timeout=10,
    )
    assert r_bad_json.status_code == 400

    invalid_payloads = [
        {**base_payload, "session_id": "not-a-uuid"},
        {**base_payload, "title": "   "},
        {**base_payload, "title": "A" * 201},
        {**base_payload, "title": "Buổi\x00lỗi"},
        {**base_payload, "starts_at": "2026-12-13T08:00:00"},  # thiếu UTC offset
        {**base_payload, "ends_at": base_payload["starts_at"]},  # ends_at <= starts_at
        {**base_payload, "ends_at": _iso_utc(now + timedelta(hours=25))},  # > 24h
        {**base_payload, "extra_field": 1},  # dư field
    ]
    for bad in invalid_payloads:
        r_bad = api.post(f"{v1}/subjects/{subj_gv}/sessions", headers=gv_headers, json=bad, timeout=10)
        assert r_bad.status_code == 422, f"Payload sai phải trả 422: {bad} -> {r_bad.status_code} {r_bad.text}"

    # 3. Tạo hợp lệ -> 201 DRAFT v0; Retry y hệt -> 200; Trùng session_id khác nội dung -> 409 SESSION_CONFLICT
    r_c1 = api.post(f"{v1}/subjects/{subj_gv}/sessions", headers=gv_headers, json=base_payload, timeout=10)
    assert r_c1.status_code == 201, r_c1.text
    s_obj = r_c1.json()["session"]
    assert s_obj["state"] == "DRAFT" and s_obj["version"] == 0 and s_obj["opened_at"] is None

    r_retry = api.post(f"{v1}/subjects/{subj_gv}/sessions", headers=gv_headers, json=base_payload, timeout=10)
    assert r_retry.status_code == 200 and r_retry.json()["session"]["session_id"] == base_payload["session_id"]

    r_conf = api.post(
        f"{v1}/subjects/{subj_gv}/sessions",
        headers=gv_headers,
        json={**base_payload, "title": "Tiêu đề khác"},
        timeout=10,
    )
    assert r_conf.status_code == 409 and _error_code(r_conf.json()) == "SESSION_CONFLICT"

    # 4. GET /subjects/{subject_id}/sessions: RBAC + phân trang + validate page/page_size
    assert api.get(f"{v1}/subjects/{subj_gv}/sessions", timeout=10).status_code == 401
    assert api.get(f"{v1}/subjects/{subj_other}/sessions", headers=gv_headers, timeout=10).status_code == 403
    assert api.get(f"{v1}/subjects/{subj_gv}/sessions", headers=stu_headers, timeout=10).status_code == 403
    assert api.get(f"{v1}/subjects/MH_NO_EXIST/sessions", headers=super_headers, timeout=10).status_code == 404

    for bad_q in ({"page": "0"}, {"page_size": "0"}, {"page_size": "101"}, {"page": "abc"}):
        assert api.get(f"{v1}/subjects/{subj_gv}/sessions", headers=gv_headers, params=bad_q, timeout=10).status_code == 422

    r_list = api.get(
        f"{v1}/subjects/{subj_gv}/sessions",
        headers=gv_headers,
        params={"page": 1, "page_size": 20},
        timeout=10,
    )
    assert r_list.status_code == 200
    assert base_payload["session_id"] in [x["session_id"] for x in r_list.json()["sessions"]]


@pytest.mark.api
def test_m2_api11_session_state_transitions_guards_and_optimistic_lock(api, v1, super_headers, gv_headers, env_data):
    """[Mục 2 - API 11] POST /api/v1/subjects/{subject_id}/sessions/{session_id}/state."""
    subj_gv = env_data["subject_gv"]
    subj_other = env_data["subject_other"]
    now = datetime.now(timezone.utc)

    # 1. Tạo buổi trong tương lai -> mở trước giờ phải báo 409 SESSION_IN_FUTURE
    future_id = str(uuid.uuid4())
    assert api.post(
        f"{v1}/subjects/{subj_gv}/sessions",
        headers=gv_headers,
        json={
            "session_id": future_id,
            "title": "Buổi tương lai",
            "starts_at": _iso_utc(now + timedelta(hours=2)),
            "ends_at": _iso_utc(now + timedelta(hours=4)),
        },
        timeout=10,
    ).status_code == 201
    r_fut = api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{future_id}/state",
        headers=gv_headers,
        json={"state": "OPEN", "expected_version": 0},
        timeout=10,
    )
    assert r_fut.status_code == 409 and _error_code(r_fut.json()) == "SESSION_IN_FUTURE"

    # 2. Tạo môn có khung học kỳ đã kết thúc trong năm 2026 -> mở buổi ngoài học kỳ phải báo 409 OUTSIDE_SEMESTER
    subj_sem = _create_subject(
        api,
        v1,
        gv_headers,
        prefix="MH_SEM",
        semester_start="2026-01-01",
        semester_end="2026-06-01",
    )
    sem_sess_id = str(uuid.uuid4())
    assert api.post(
        f"{v1}/subjects/{subj_sem}/sessions",
        headers=gv_headers,
        json={
            "session_id": sem_sess_id,
            "title": "Buổi ngoài học kỳ",
            "starts_at": _iso_utc(now - timedelta(minutes=10)),
            "ends_at": _iso_utc(now + timedelta(minutes=50)),
        },
        timeout=10,
    ).status_code == 201
    r_out = api.post(
        f"{v1}/subjects/{subj_sem}/sessions/{sem_sess_id}/state",
        headers=gv_headers,
        json={"state": "OPEN", "expected_version": 0},
        timeout=10,
    )
    assert r_out.status_code == 409 and _error_code(r_out.json()) == "OUTSIDE_SEMESTER"

    # 3. Tạo buổi hợp lệ để test đủ vòng đời DRAFT -> OPEN -> CLOSED -> OPEN
    sid = str(uuid.uuid4())
    assert api.post(
        f"{v1}/subjects/{subj_gv}/sessions",
        headers=gv_headers,
        json={
            "session_id": sid,
            "title": "Buổi vòng đời đầy đủ",
            "starts_at": _iso_utc(now - timedelta(minutes=10)),
            "ends_at": _iso_utc(now + timedelta(minutes=50)),
        },
        timeout=10,
    ).status_code == 201

    # Chặn đóng trực tiếp DRAFT -> CLOSED (422), sai kiểu expected_version (bool/âm -> 422), sai state (422)
    assert api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{sid}/state",
        headers=gv_headers,
        json={"state": "CLOSED", "expected_version": 0},
        timeout=10,
    ).status_code == 422
    assert api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{sid}/state",
        headers=gv_headers,
        json={"state": "OPEN", "expected_version": True},
        timeout=10,
    ).status_code == 422
    assert api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{sid}/state",
        headers=gv_headers,
        json={"state": "INVALID", "expected_version": 0},
        timeout=10,
    ).status_code == 422

    # Sai expected_version khi chuyển trạng thái -> 409 SESSION_CONFLICT
    r_stale = api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{sid}/state",
        headers=gv_headers,
        json={"state": "OPEN", "expected_version": 5},
        timeout=10,
    )
    assert r_stale.status_code == 409 and _error_code(r_stale.json()) == "SESSION_CONFLICT"

    # Mở buổi v0 -> v1
    r_open = api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{sid}/state",
        headers=gv_headers,
        json={"state": "OPEN", "expected_version": 0},
        timeout=10,
    )
    assert r_open.status_code == 200
    assert r_open.json()["session"]["state"] == "OPEN" and r_open.json()["session"]["version"] == 1
    first_opened_at = r_open.json()["session"]["opened_at"]
    assert first_opened_at is not None

    # Idempotent retry OPEN -> OPEN (version giữ nguyên 1)
    r_open_retry = api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{sid}/state",
        headers=gv_headers,
        json={"state": "OPEN", "expected_version": 1},
        timeout=10,
    )
    assert r_open_retry.status_code == 200 and r_open_retry.json()["session"]["version"] == 1

    # Đóng buổi v1 -> v2
    r_close = api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{sid}/state",
        headers=gv_headers,
        json={"state": "CLOSED", "expected_version": 1},
        timeout=10,
    )
    assert r_close.status_code == 200
    assert r_close.json()["session"]["state"] == "CLOSED"
    assert r_close.json()["session"]["version"] == 2
    assert r_close.json()["session"]["closed_at"] is not None

    # Mở lại buổi (reopen) v2 -> v3: closed_at về None, opened_at giữ nguyên lần mở đầu
    r_reopen = api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{sid}/state",
        headers=gv_headers,
        json={"state": "OPEN", "expected_version": 2},
        timeout=10,
    )
    assert r_reopen.status_code == 200
    assert r_reopen.json()["session"]["state"] == "OPEN"
    assert r_reopen.json()["session"]["version"] == 3
    assert r_reopen.json()["session"]["closed_at"] is None
    assert r_reopen.json()["session"]["opened_at"] == first_opened_at

    # Chéo môn / RBAC -> 403 / 404
    assert api.post(
        f"{v1}/subjects/{subj_other}/sessions/{sid}/state",
        headers=gv_headers,
        json={"state": "CLOSED", "expected_version": 3},
        timeout=10,
    ).status_code == 403
    assert api.post(
        f"{v1}/subjects/{subj_other}/sessions/{sid}/state",
        headers=super_headers,
        json={"state": "CLOSED", "expected_version": 3},
        timeout=10,
    ).status_code == 404


@pytest.mark.api
def test_m2_api12_and_13_session_roster_frozen_snapshot_and_results(
    api, v1, super_headers, gv_headers, env_data
):
    """[Mục 2 - API 12 & 13] GET /roster (đóng băng tại lần mở đầu) và GET /results (thống kê chuẩn)."""
    subj_gv = env_data["subject_gv"]
    subj_other = env_data["subject_other"]
    stu_headers = _login_headers(api, v1, env_data["acc_a"]["email"], env_data["acc_a"]["password"])
    now = datetime.now(timezone.utc)

    # Tạo 1 buổi DRAFT mới
    sess_id = str(uuid.uuid4())
    assert api.post(
        f"{v1}/subjects/{subj_gv}/sessions",
        headers=gv_headers,
        json={
            "session_id": sess_id,
            "title": "Buổi kiểm tra Roster & Results",
            "starts_at": _iso_utc(now - timedelta(minutes=10)),
            "ends_at": _iso_utc(now + timedelta(minutes=50)),
        },
        timeout=10,
    ).status_code == 201

    # 1. Trước khi mở (DRAFT): roster và results đều rỗng (0)
    r_ros_draft = api.get(f"{v1}/subjects/{subj_gv}/sessions/{sess_id}/roster", headers=gv_headers, timeout=10)
    assert r_ros_draft.status_code == 200 and r_ros_draft.json()["roster"] == []

    r_res_draft = api.get(f"{v1}/subjects/{subj_gv}/sessions/{sess_id}/results", headers=gv_headers, timeout=10)
    assert r_res_draft.status_code == 200
    assert r_res_draft.json()["summary"]["roster_count"] == 0

    # 2. Mở buổi -> roster chốt cứng student_a và student_b
    assert api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{sess_id}/state",
        headers=gv_headers,
        json={"state": "OPEN", "expected_version": 0},
        timeout=10,
    ).status_code == 200

    # Ghi danh thêm 1 sinh viên mới SAU KHI mở buổi -> KHÔNG được làm thay đổi frozen roster!
    late_student = _create_student(api, v1, super_headers, prefix="SV_LATE")
    _enroll_student(api, v1, gv_headers, subj_gv, late_student, status="Enrolled")

    r_ros_open = api.get(f"{v1}/subjects/{subj_gv}/sessions/{sess_id}/roster", headers=gv_headers, timeout=10)
    assert r_ros_open.status_code == 200
    roster_ids = [x["student_id"] for x in r_ros_open.json()["roster"]]
    assert env_data["student_a"] in roster_ids
    assert env_data["student_b"] in roster_ids
    assert late_student not in roster_ids, "Frozen roster bị thay đổi khi ghi danh thêm SV sau lần mở đầu!"

    # 3. GET /results: khớp roster_count, mặc định UNRECORDED, tổng counts == roster_count
    r_res_open = api.get(f"{v1}/subjects/{subj_gv}/sessions/{sess_id}/results", headers=gv_headers, timeout=10)
    assert r_res_open.status_code == 200
    res_body = r_res_open.json()
    summary = res_body["summary"]
    assert summary["roster_count"] == len(roster_ids)
    assert summary["counts"]["UNRECORDED"] == len(roster_ids)
    assert sum(summary["counts"].values()) == summary["roster_count"]

    # 4. Phân quyền & chéo môn cho cả /roster và /results
    for suffix in ("roster", "results"):
        assert api.get(f"{v1}/subjects/{subj_gv}/sessions/{sess_id}/{suffix}", timeout=10).status_code == 401
        assert api.get(f"{v1}/subjects/{subj_gv}/sessions/{sess_id}/{suffix}", headers=stu_headers, timeout=10).status_code == 403
        assert api.get(f"{v1}/subjects/{subj_other}/sessions/{sess_id}/{suffix}", headers=gv_headers, timeout=10).status_code == 403
        assert api.get(f"{v1}/subjects/{subj_other}/sessions/{sess_id}/{suffix}", headers=super_headers, timeout=10).status_code == 404


# ============================================================================
# PHÁT HIỆN BUG TIỀM ẨN (3 CA CHUYÊN BIỆT TRƯỚC KHI BÀN GIAO NHÓM 6)
# ============================================================================

@pytest.mark.api
def test_bug_int_01_student_account_email_case_sensitivity_login_and_conflict(api, v1, super_headers):
    """
    [BUG-INT-01] Kiểm tra chuẩn hóa chữ hoa/thường email tài khoản Student:
    - Tạo tài khoản với email có chữ hoa (vd: SV.Case@Example.COM).
    - Kỳ vọng 1: Đăng nhập bằng email chữ thường (sv.case@example.com) PHẢI thành công (200).
    - Kỳ vọng 2: Tạo tài khoản thứ 2 với cùng email chữ thường PHẢI bị chặn 409 ACCOUNT_CONFLICT.
    """
    sid_1 = _create_student(api, v1, super_headers, prefix="SV_CASE1")
    sid_2 = _create_student(api, v1, super_headers, prefix="SV_CASE2")
    mixed_email = f"SV.Case.{uuid.uuid4().hex[:6]}@Example.COM"
    lower_email = mixed_email.lower()

    r_create = api.post(
        f"{v1}/students/{sid_1}/account",
        headers=super_headers,
        json={"email": mixed_email, "password": "Password123"},
        timeout=10,
    )
    assert r_create.status_code == 201, r_create.text

    r_login_lower = api.post(
        f"{v1}/auth/login",
        json={"email": lower_email, "password": "Password123"},
        timeout=10,
    )
    r_dup_lower = api.post(
        f"{v1}/students/{sid_2}/account",
        headers=super_headers,
        json={"email": lower_email, "password": "Password123"},
        timeout=10,
    )

    assert r_login_lower.status_code == 200 and r_dup_lower.status_code == 409, (
        f"[BUG-INT-01 PHÁT HIỆN] Email tài khoản Student không chuẩn hóa lowercase: "
        f"login bằng '{lower_email}' trả HTTP {r_login_lower.status_code} (mong đợi 200), "
        f"tạo trùng email khác hoa/thường trả HTTP {r_dup_lower.status_code} (mong đợi 409 ACCOUNT_CONFLICT)!"
    )


@pytest.mark.api
def test_bug_int_02_patch_student_me_should_update_student_updated_at(api, v1, super_headers):
    """
    [BUG-INT-02] Khi sinh viên cập nhật liên hệ qua PATCH /api/v1/student/me,
    server PHẢI cập nhật student.updated_at mới hơn để không bị Android /sync/push (LWW) ghi đè ngược.
    """
    sid = _create_student(api, v1, super_headers, prefix="SV_UPD")
    acc = _provision_account(api, v1, super_headers, sid)
    stu_headers = _login_headers(api, v1, acc["email"], acc["password"])

    r_before = api.get(f"{v1}/students/{sid}", headers=super_headers, timeout=10)
    assert r_before.status_code == 200
    updated_before = r_before.json()["student"]["updated_at"]

    time.sleep(1.1)

    r_patch = api.patch(
        f"{v1}/student/me",
        headers=stu_headers,
        json={"phone": "0933444555"},
        timeout=10,
    )
    assert r_patch.status_code == 200, r_patch.text

    r_after = api.get(f"{v1}/students/{sid}", headers=super_headers, timeout=10)
    assert r_after.status_code == 200
    updated_after = r_after.json()["student"]["updated_at"]

    assert updated_after != updated_before, (
        f"[BUG-INT-02 PHÁT HIỆN] PATCH /student/me sửa phone thành công nhưng không cập nhật "
        f"students.updated_at (trước={updated_before}, sau={updated_after}), dễ gây mất dữ liệu khi LWW Sync!"
    )


@pytest.mark.api
def test_bug_int_03_student_courses_and_history_should_validate_pagination(api, v1, env_data):
    """
    [BUG-INT-03] GET /student/me/courses và GET /student/me/history nên trả 422 với
    limit=0 / limit=-5 / offset=-1 (nhất quán với GET /student/me/sessions và GET /subjects/{id}/sessions),
    không âm thầm kẹp giá trị rồi trả 200.
    """
    stu_headers = _login_headers(api, v1, env_data["acc_a"]["email"], env_data["acc_a"]["password"])

    r_c = api.get(f"{v1}/student/me/courses", headers=stu_headers, params={"limit": 0, "offset": -1}, timeout=10)
    r_h = api.get(f"{v1}/student/me/history", headers=stu_headers, params={"limit": -5, "offset": -1}, timeout=10)

    assert r_c.status_code == 422 and r_h.status_code == 422, (
        f"[BUG-INT-03 PHÁT HIỆN] Tham số phân trang sai (limit<=0, offset<0) bị âm thầm bỏ qua và trả 200 "
        f"thay vì 422 (courses={r_c.status_code}, history={r_h.status_code}), "
        f"không nhất quán với GET /student/me/sessions (trả 422)!"
    )
