"""
Bộ kiểm thử hồi quy cho 5 bug QA Tuần 10 (ngày 29/12/2026):
- BUG-SEC-02: Chặn / chuyển hướng request HTTP không mã hóa trên tên miền công khai.
- BUG-SEC-03: Giới hạn số lần nhập sai mật khẩu đăng nhập (khóa tạm HTTP 429).
- BUG-SEC-04: GET /subjects/{subject_id}/students không lộ checkin_password, face_embedding, face_embedding_512.
- BUG-API-01: 10 API thiếu token trả HTTP 401 đúng dạng {"error": {"code": "MISSING_TOKEN", "message": "..."}}.
- BUG-API-02: OpenAPI có server HTTPS https://api.hkdnsvnhom1.dpdns.org/api/v1 và đủ credits, description cho /student/me/courses.
"""
import os
import uuid
from itertools import count

import pytest
import yaml
from sqlalchemy import ColumnDefault

from app import create_app, db
from app.models import Admin, Enrollment, Student, Subject
from app.services.token_revocation_service import clear_login_failed_attempts


# ---------------------------------------------------------------------------
# BUG-SEC-02: Từ chối / chuyển hướng HTTP không mã hóa trên tên miền công khai
# ---------------------------------------------------------------------------

def test_bug_sec_02_public_http_get_redirects_and_post_login_is_rejected(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-week10-qa-secret-key-at-least-32-chars")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    app = create_app()
    app.config["TESTING"] = True

    with app.test_client() as client:
        # 1. GET http://api.hkdnsvnhom1.dpdns.org/health -> 301 chuyển hướng HTTPS
        r_get = client.get(
            "/health",
            base_url="http://api.hkdnsvnhom1.dpdns.org",
            headers={"X-Forwarded-Proto": "http"},
        )
        assert r_get.status_code == 301
        assert r_get.headers.get("Location") == "https://api.hkdnsvnhom1.dpdns.org/health"

        # 2. POST http://api.hkdnsvnhom1.dpdns.org/api/v1/auth/login -> 426 HTTPS_REQUIRED (không xử lý đăng nhập)
        r_post = client.post(
            "/api/v1/auth/login",
            base_url="http://api.hkdnsvnhom1.dpdns.org",
            headers={"X-Forwarded-Proto": "http"},
            json={"email": "khong-co-qa@example.com", "password": "sai-mat-khau"},
        )
        assert r_post.status_code == 426
        assert r_post.get_json()["error"]["code"] == "HTTPS_REQUIRED"

        # 3. HTTPS qua proxy hoạt động bình thường + có HSTS
        r_https = client.get(
            "/health",
            base_url="http://api.hkdnsvnhom1.dpdns.org",
            headers={"X-Forwarded-Proto": "https"},
        )
        assert r_https.status_code == 200
        assert "max-age=" in r_https.headers.get("Strict-Transport-Security", "")

        # 4. Localhost HTTP nội bộ (pytest / Docker) vẫn hoạt động bình thường
        r_local = client.get("/health", base_url="http://localhost:5000")
        assert r_local.status_code == 200


# ---------------------------------------------------------------------------
# BUG-API-01: 10 API trả 401 đúng chuẩn {"error": {"code": "MISSING_TOKEN", "message": ...}}
# ---------------------------------------------------------------------------

MISSING_TOKEN_ENDPOINTS = [
    ("GET", "/api/v1/students/KHONG-CO-QA"),
    ("GET", "/api/v1/students/KHONG-CO-QA/photo"),
    ("PUT", "/api/v1/admins/ADM_QA"),
    ("DELETE", "/api/v1/admins/ADM_QA"),
    ("GET", "/api/v1/system/backups"),
    ("POST", "/api/v1/system/backups"),
    ("GET", "/api/v1/system/backups/bkp_20260101_000000_abcdef"),
    ("DELETE", "/api/v1/system/backups/bkp_20260101_000000_abcdef"),
    ("POST", "/api/v1/system/backups/bkp_20260101_000000_abcdef/restore"),
    ("POST", "/api/v1/system/restore"),
]


@pytest.mark.parametrize("method,path", MISSING_TOKEN_ENDPOINTS)
def test_bug_api_01_missing_token_returns_standard_error_code(monkeypatch, method, path):
    monkeypatch.setenv("SECRET_KEY", "test-week10-qa-secret-key-at-least-32-chars")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    app = create_app()
    app.config["TESTING"] = True

    with app.test_client() as client:
        resp = client.open(path, method=method)
        assert resp.status_code == 401, f"{method} {path} trả {resp.status_code}: {resp.get_data(as_text=True)}"
        body = resp.get_json()
        assert isinstance(body.get("error"), dict), f"{method} {path} sai định dạng error: {body}"
        assert body["error"].get("code") == "MISSING_TOKEN"
        assert isinstance(body["error"].get("message"), str) and body["error"]["message"]


# ---------------------------------------------------------------------------
# BUG-API-02: OpenAPI có server HTTPS cố định và đủ credits, description
# ---------------------------------------------------------------------------

def test_bug_api_02_openapi_has_https_server_and_course_fields(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-week10-qa-secret-key-at-least-32-chars")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    app = create_app()
    app.config["TESTING"] = True

    with app.test_client() as client:
        r = client.get("/openapi.yml")
        assert r.status_code == 200
        spec = yaml.safe_load(r.get_data(as_text=True))

    server_urls = [s.get("url") for s in spec.get("servers", [])]
    assert "https://api.hkdnsvnhom1.dpdns.org/api/v1" in server_urls
    assert server_urls[0] == "https://api.hkdnsvnhom1.dpdns.org/api/v1"

    courses_props = (
        spec["paths"]["/student/me/courses"]["get"]["responses"]["200"]
        ["content"]["application/json"]["schema"]["properties"]["items"]["items"]["properties"]
    )
    assert "credits" in courses_props
    assert "description" in courses_props

    # Đồng thời kiểm tra schema EnrolledStudent đã dùng StudentPublic (BUG-SEC-04)
    enrolled_refs = [
        item.get("$ref") for item in spec["components"]["schemas"]["EnrolledStudent"]["allOf"]
        if isinstance(item, dict) and "$ref" in item
    ]
    assert "#/components/schemas/StudentPublic" in enrolled_refs


# ---------------------------------------------------------------------------
# BUG-SEC-03 & BUG-SEC-04: Kiểm thử trực tiếp trên Docker server sống (@pytest.mark.api)
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_bug_sec_03_live_login_locks_out_after_5_failed_attempts(api, v1):
    """Lặp đăng nhập sai mật khẩu với tài khoản test riêng -> bị chặn HTTP 429 trước lần thứ 10."""
    test_email = f"qa_lockout_{uuid.uuid4().hex[:8]}@example.com"
    statuses = []
    for _ in range(6):
        r = api.post(
            f"{v1}/auth/login",
            json={"email": test_email, "password": "sai-mat-khau"},
            timeout=10,
        )
        statuses.append(r.status_code)
        if r.status_code == 429:
            body = r.json()
            assert body["error"]["code"] == "TOO_MANY_LOGIN_ATTEMPTS"
            assert int(r.headers.get("Retry-After", "0")) > 0
            break

    assert statuses[:4] == [401, 401, 401, 401], f"4 lần đầu phải trả 401, nhận: {statuses}"
    assert 429 in statuses, f"Phải bị chặn 429 ở lần thứ 5, nhận: {statuses}"

    # Gọi lại khi đang khóa -> vẫn trả 429
    r_locked = api.post(
        f"{v1}/auth/login",
        json={"email": test_email, "password": "sai-mat-khau"},
        timeout=10,
    )
    assert r_locked.status_code == 429
    assert r_locked.json()["error"]["code"] == "TOO_MANY_LOGIN_ATTEMPTS"


@pytest.mark.api
def test_bug_sec_04_live_subject_students_hides_sensitive_fields(api, v1):
    """GET /subjects/{subject_id}/students không được chứa checkin_password, face_embedding, face_embedding_512."""
    email = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
    password = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
    r_login = api.post(f"{v1}/auth/login", json={"email": email, "password": password}, timeout=10)
    assert r_login.status_code == 200, r_login.text
    super_headers = {"Authorization": f"Bearer {r_login.json()['access_token']}"}

    r_gv = api.post(f"{v1}/auth/login", json={"email": "lecturer@hkdn.edu.vn", "password": "lecturer123"}, timeout=10)
    assert r_gv.status_code == 200, r_gv.text
    gv_headers = {"Authorization": f"Bearer {r_gv.json()['access_token']}"}

    subj_id = f"MH_S04_{uuid.uuid4().hex[:6].upper()}"
    stu_id = f"SV_S04_{uuid.uuid4().hex[:6].upper()}"

    r_push = api.post(
        f"{v1}/sync/push",
        headers=super_headers,
        json={
            "subjects": [{
                "subject_id": subj_id,
                "subject_name": "Mon Test BUG-SEC-04",
                "instructor_id": "ADM_001",
                "subject_status": "ACTIVE",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-12-29T00:00:00Z",
            }],
            "students": [{
                "student_id": stu_id,
                "full_name": "Sinh Vien Test BUG-SEC-04",
                "face_embedding": [0.1] * 192,
                "face_embedding_512": [0.05] * 512,
                "face_embedding_512_model": "r50",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-12-29T00:00:00Z",
            }],
            "enrollments": [{
                "student_id": stu_id,
                "subject_id": subj_id,
                "enrollment_status": "Enrolled",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-12-29T00:00:00Z",
            }],
        },
        timeout=10,
    )
    assert r_push.status_code == 200, r_push.text

    sensitive = {"checkin_password", "face_embedding", "face_embedding_512", "face_embedding_512_model"}
    try:
        for role_name, hdrs in (("SUPER_ADMIN", super_headers), ("ADMIN", gv_headers)):
            r_list = api.get(f"{v1}/subjects/{subj_id}/students", headers=hdrs, timeout=10)
            assert r_list.status_code == 200, f"{role_name}: {r_list.text}"
            items = r_list.json().get("items", [])
            assert len(items) == 1
            leaked = sensitive.intersection(items[0].keys())
            assert not leaked, f"[BUG-SEC-04] {role_name} bị lộ trường nhạy cảm: {leaked}"
            assert items[0]["student_id"] == stu_id
            assert items[0]["enrollment_status"] == "Enrolled"
    finally:
        api.delete(f"{v1}/subjects/{subj_id}/students/{stu_id}", headers=super_headers, timeout=10)
        api.delete(f"{v1}/students/{stu_id}", headers=super_headers, timeout=10)
        api.delete(f"{v1}/subjects/{subj_id}", headers=super_headers, timeout=10)


@pytest.mark.api
@pytest.mark.parametrize("method,path", MISSING_TOKEN_ENDPOINTS)
def test_bug_api_01_live_server_missing_token_returns_standard_format(api, method, path):
    base = os.getenv("TEST_BASE_URL", "http://localhost:5000").rstrip("/")
    resp = api.request(method, f"{base}{path}", timeout=10)
    assert resp.status_code == 401
    body = resp.json()
    assert isinstance(body.get("error"), dict), f"{method} {path} trả sai dạng: {body}"
    assert body["error"]["code"] == "MISSING_TOKEN"
