"""
test_detail_rbac_security.py – Kiểm thử bảo mật & phân quyền cho 3 API chi tiết (TV5)
Khắc phục:
- BUG-STU-SUB-001: GET /subjects/{id} không có token phải trả 401
- BUG-STU-SUB-002: GET /subjects/{id} chặn Admin B xem môn của Admin A (403)
- BUG-STU-SUB-003: GET /students/{id} không có token trả 401; có token không trả checkin_password, face_embedding, face_embedding_512
- BUG-STU-SUB-004: GET /admins/{id} không có token phải trả 401; Admin thường không xem được Admin khác (403)
"""
import os
import uuid
import pytest
import requests

pytestmark = pytest.mark.api

SUPER_EMAIL = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
SUPER_PASSWORD = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
GV_EMAIL = "lecturer@hkdn.edu.vn"
GV_PASSWORD = "lecturer123"


@pytest.fixture(scope="module")
def tokens(v1):
    r_super = requests.post(f"{v1}/auth/login", json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD}, timeout=5)
    assert r_super.status_code == 200
    h_super = {"Authorization": f"Bearer {r_super.json()['access_token']}"}

    r_gv = requests.post(f"{v1}/auth/login", json={"email": GV_EMAIL, "password": GV_PASSWORD}, timeout=5)
    assert r_gv.status_code == 200
    h_gv = {"Authorization": f"Bearer {r_gv.json()['access_token']}"}
    return h_super, h_gv


@pytest.fixture(scope="module")
def seeded_entities(v1, tokens):
    h_super, _ = tokens
    subj_sadm = f"SUB_SADM_{uuid.uuid4().hex[:5].upper()}"
    stu_sadm = f"SV_SADM_{uuid.uuid4().hex[:5].upper()}"

    r = requests.post(
        f"{v1}/sync/push",
        headers=h_super,
        json={
            "subjects": [{
                "subject_id": subj_sadm,
                "subject_name": "Môn của Super Admin",
                "instructor_id": "SADM_001",
                "subject_status": "ACTIVE",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-12-08T08:00:00Z",
            }],
            "students": [{
                "student_id": stu_sadm,
                "full_name": "Sinh Viên Bảo Mật",
                "checkin_password": '$checkin$1$600000$00112233445566778899aabbccddeeff$b6579bd51794353d1c7e3ddad2e44147ca2e049455c4813a62acc57c100565ec',
                "face_embedding": [0.1] * 192,
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-12-08T08:00:00Z",
            }],
            "enrollments": [{
                "student_id": stu_sadm,
                "subject_id": subj_sadm,
                "enrollment_status": "ACTIVE",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-12-08T08:00:00Z",
            }],
        },
        timeout=5,
    )
    assert r.status_code == 200, r.text
    return subj_sadm, stu_sadm


# ---------------------------------------------------------------------------
# BUG-STU-SUB-001 & 002: GET /subjects/{subject_id}
# ---------------------------------------------------------------------------
def test_get_subject_detail_requires_token(v1, seeded_entities):
    subj_sadm, _ = seeded_entities
    r = requests.get(f"{v1}/subjects/{subj_sadm}", timeout=5)
    assert r.status_code == 401


def test_get_subject_detail_blocks_other_lecturer(v1, tokens, seeded_entities):
    _, h_gv = tokens
    subj_sadm, _ = seeded_entities
    r = requests.get(f"{v1}/subjects/{subj_sadm}", headers=h_gv, timeout=5)
    assert r.status_code == 403


# ---------------------------------------------------------------------------
# BUG-STU-SUB-003: GET /students/{student_id}
# ---------------------------------------------------------------------------
def test_get_student_detail_requires_token(v1, seeded_entities):
    _, stu_sadm = seeded_entities
    r = requests.get(f"{v1}/students/{stu_sadm}", timeout=5)
    assert r.status_code == 401


def test_get_student_detail_blocks_other_lecturer(v1, tokens, seeded_entities):
    _, h_gv = tokens
    _, stu_sadm = seeded_entities
    r = requests.get(f"{v1}/students/{stu_sadm}", headers=h_gv, timeout=5)
    assert r.status_code == 403


def test_get_student_detail_hides_sensitive_fields(v1, tokens, seeded_entities):
    h_super, _ = tokens
    _, stu_sadm = seeded_entities
    r = requests.get(f"{v1}/students/{stu_sadm}", headers=h_super, timeout=5)
    assert r.status_code == 200
    stu = r.json().get("student", {})
    assert "checkin_password" not in stu
    assert "face_embedding" not in stu
    assert "face_embedding_512" not in stu


# ---------------------------------------------------------------------------
# BUG-STU-SUB-004: GET /admins/{admin_id}
# ---------------------------------------------------------------------------
def test_get_admin_detail_requires_token(v1):
    r = requests.get(f"{v1}/admins/ADM_001", timeout=5)
    assert r.status_code == 401


def test_get_admin_detail_blocks_other_admin(v1, tokens):
    _, h_gv = tokens
    r = requests.get(f"{v1}/admins/SADM_001", headers=h_gv, timeout=5)
    assert r.status_code == 403


def test_get_admin_detail_allows_self(v1, tokens):
    _, h_gv = tokens
    r = requests.get(f"{v1}/admins/ADM_001", headers=h_gv, timeout=5)
    assert r.status_code == 200
    assert r.json().get("admin", {}).get("admin_id") == "ADM_001"
