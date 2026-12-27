"""
Kiểm thử hồi quy bảo mật BUG-FACE-01:
Chặn tuyệt đối việc bỏ qua xác thực khuôn mặt qua header `X-Mock-Face-Matching`
hoặc form field `mock_face_matching` trên mọi API xác thực/điểm danh khuôn mặt
(kể cả khi `DISABLE_MOCK_FACE_HEADER=false`).
"""
import io
import os
import uuid
from itertools import count
from typing import Dict, List
from unittest.mock import Mock

import pytest
from flask import Flask
from PIL import Image
from sqlalchemy import ColumnDefault

from app import db
from app.admin_face_routes import admin_face_bp
from app.auth import create_jwt_token
from app.models import Admin, AuditEvent, CheckinHistory, Enrollment, Student, Subject
from app.routes import api_bp
from app.services import token_revocation_service
from app.services.face_matching_service import FaceMatchingService
from app.services.face_service_client import (
    FaceServiceUnavailableError,
    NoFaceDetectedError,
)


def _blank_jpeg_bytes() -> bytes:
    """Tạo ảnh JPEG trắng trơn (không có khuôn mặt người)."""
    buf = io.BytesIO()
    Image.new("RGB", (120, 120), (255, 255, 255)).save(buf, format="JPEG")
    return buf.getvalue()


def _unit_vec(index: int = 0) -> List[float]:
    vec = [0.0] * 512
    vec[index] = 1.0
    return vec


@pytest.fixture
def isolated_env(monkeypatch):
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SECRET_KEY="test-bug-face-01-secret",
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
    )
    db.init_app(app)
    app.register_blueprint(api_bp, url_prefix="/api/v1")
    app.register_blueprint(admin_face_bp, url_prefix="/api/v1")

    # Cố tình đặt DISABLE_MOCK_FACE_HEADER=false để chứng minh cửa sau HTTP
    # đã bị xóa hoàn toàn khỏi code production (không còn phụ thuộc env).
    monkeypatch.setenv("DISABLE_MOCK_FACE_HEADER", "false")
    monkeypatch.setattr(token_revocation_service, "is_token_revoked", lambda _t: False)
    monkeypatch.setattr(
        token_revocation_service,
        "record_failed_face_verify_attempt",
        lambda *_a, **_kw: (1, False),
    )
    monkeypatch.setattr(FaceMatchingService, "_mock_handler", None)

    seq = count(1)
    tables = [Admin, Subject, Student, Enrollment, CheckinHistory, AuditEvent]
    for model in tables:
        if "seq" in model.__table__.c:
            col = model.__table__.c.seq
            monkeypatch.setattr(col, "server_default", None)
            monkeypatch.setattr(col, "default", ColumnDefault(lambda: next(seq)))

    service = Mock()
    service.extract_embeddings.side_effect = NoFaceDetectedError(
        "Không phát hiện được khuôn mặt trong ảnh."
    )
    monkeypatch.setattr(
        FaceMatchingService,
        "_resolve_default_client",
        staticmethod(lambda: service),
    )

    with app.app_context():
        for model in tables:
            model.__table__.create(db.engine)
        gv = Admin(
            admin_id="GV_SEC_01",
            email="gv_sec@test.local",
            password="unused",
            full_name="Giang Vien Security Test",
            role="ADMIN",
            is_active=True,
            face_embedding_512=_unit_vec(0),
            face_embedding_512_model="r50",
        )
        subj = Subject(
            subject_id="MH_SEC_01",
            subject_name="An toan thong tin",
            instructor_id="GV_SEC_01",
        )
        stu = Student(
            student_id="SV_SEC_01",
            full_name="Sinh Vien Security Test",
            face_embedding_512=_unit_vec(1),
            face_embedding_512_model="r50",
        )
        enr = Enrollment(
            student_id="SV_SEC_01",
            subject_id="MH_SEC_01",
            enrollment_status="Enrolled",
        )
        db.session.add_all([gv, subj, stu, enr])
        db.session.commit()

        gv_access_token = create_jwt_token("GV_SEC_01", "gv_sec@test.local", "ADMIN")
        gv_face_verify_token = create_jwt_token(
            "GV_SEC_01",
            "gv_sec@test.local",
            "ADMIN",
            token_type="face_verify",
        )

    yield {
        "app": app,
        "client": app.test_client(),
        "service": service,
        "gv_headers": {"Authorization": f"Bearer {gv_access_token}"},
        "mfa_headers": {"Authorization": f"Bearer {gv_face_verify_token}"},
    }


def _err_code(body: Dict) -> str:
    err = body.get("error")
    if isinstance(err, dict):
        return err.get("code") or ""
    return body.get("code") or ""


@pytest.mark.parametrize(
    "endpoint",
    ["/api/v1/attendance/face", "/api/v1/attendance"],
)
def test_bug_face_01_attendance_blocks_mock_header_and_form_field(isolated_env, endpoint):
    """Gửi ảnh không có mặt người + X-Mock-Face-Matching / mock_face_matching -> PHẢI bị chặn 422, KHÔNG lưu DB."""
    app = isolated_env["app"]
    client = isolated_env["client"]
    img = _blank_jpeg_bytes()

    # 1. Thử bypass qua HTTP header X-Mock-Face-Matching
    r_hdr = client.post(
        endpoint,
        headers={
            **isolated_env["gv_headers"],
            "X-Mock-Face-Matching": "score:0.99",
        },
        data={
            "student_id": "SV_SEC_01",
            "subject_id": "MH_SEC_01",
            "uuid": str(uuid.uuid4()),
            "image": (io.BytesIO(img), "blank.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert r_hdr.status_code == 422, (
        f"[BUG-FACE-01] Header X-Mock-Face-Matching vẫn bypass được {endpoint}: "
        f"HTTP {r_hdr.status_code} {r_hdr.get_data(as_text=True)}"
    )
    assert _err_code(r_hdr.get_json()) == "FACE_NOT_DETECTED"

    # 2. Thử bypass qua form field mock_face_matching
    r_form = client.post(
        endpoint,
        headers=isolated_env["gv_headers"],
        data={
            "student_id": "SV_SEC_01",
            "subject_id": "MH_SEC_01",
            "uuid": str(uuid.uuid4()),
            "mock_face_matching": "score:0.99",
            "image": (io.BytesIO(img), "blank.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert r_form.status_code == 422, (
        f"[BUG-FACE-01] Form mock_face_matching vẫn bypass được {endpoint}: "
        f"HTTP {r_form.status_code} {r_form.get_data(as_text=True)}"
    )
    assert _err_code(r_form.get_json()) == "FACE_NOT_DETECTED"

    with app.app_context():
        assert CheckinHistory.query.count() == 0


def test_bug_face_01_service_error_cannot_be_bypassed_by_mock_header(isolated_env):
    """Khi Face Service lỗi (503), gửi X-Mock-Face-Matching vẫn phải trả 503 và không lưu điểm danh."""
    app = isolated_env["app"]
    client = isolated_env["client"]
    isolated_env["service"].extract_embeddings.side_effect = FaceServiceUnavailableError(
        "Face service down"
    )

    r = client.post(
        "/api/v1/attendance/face",
        headers={
            **isolated_env["gv_headers"],
            "X-Mock-Face-Matching": "score:0.99",
        },
        data={
            "student_id": "SV_SEC_01",
            "subject_id": "MH_SEC_01",
            "uuid": str(uuid.uuid4()),
            "image": (io.BytesIO(_blank_jpeg_bytes()), "blank.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert r.status_code == 503
    assert _err_code(r.get_json()) == "FACE_SERVICE_ERROR"
    with app.app_context():
        assert CheckinHistory.query.count() == 0


def test_bug_face_01_admin_face_verify_and_mfa_login_block_mock_header(isolated_env):
    """Không thể dùng X-Mock-Face-Matching / mock_face_matching để vượt xác thực mặt giảng viên & MFA 2 bước."""
    client = isolated_env["client"]
    img = _blank_jpeg_bytes()

    # 1. POST /admins/{id}/face/verify
    r_adm = client.post(
        "/api/v1/admins/GV_SEC_01/face/verify",
        headers={
            **isolated_env["gv_headers"],
            "X-Mock-Face-Matching": "score:0.99",
        },
        data={
            "mock_face_matching": "score:0.99",
            "image": (io.BytesIO(img), "blank.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert r_adm.status_code == 422
    assert _err_code(r_adm.get_json()) == "FACE_NOT_DETECTED"

    # 2. POST /auth/face-verify (đăng nhập giảng viên bước 2)
    r_mfa = client.post(
        "/api/v1/auth/face-verify",
        headers={
            **isolated_env["mfa_headers"],
            "X-Mock-Face-Matching": "score:0.99",
        },
        data={
            "mock_face_matching": "score:0.99",
            "image": (io.BytesIO(img), "blank.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert r_mfa.status_code == 422
    body = r_mfa.get_json()
    assert _err_code(body) == "FACE_NOT_DETECTED"
    assert "access_token" not in body


@pytest.mark.api
def test_bug_face_01_live_http_server_rejects_mock_header_on_blank_image(api, v1):
    """Kiểm thử trực tiếp HTTP trên Docker server (BUG-FACE-01): gửi ảnh trắng + X-Mock-Face-Matching PHẢI bị từ chối."""
    email = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
    password = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
    r_login = api.post(f"{v1}/auth/login", json={"email": email, "password": password}, timeout=10)
    assert r_login.status_code == 200, r_login.text
    headers = {"Authorization": f"Bearer {r_login.json()['access_token']}"}

    subj_id = f"MH_BF01_{uuid.uuid4().hex[:6].upper()}"
    stu_id = f"SV_BF01_{uuid.uuid4().hex[:6].upper()}"
    checkin_uuid = str(uuid.uuid4())

    r_push = api.post(
        f"{v1}/sync/push",
        headers=headers,
        json={
            "subjects": [{
                "subject_id": subj_id,
                "subject_name": "Kiem thu BUG-FACE-01",
                "instructor_id": "SADM_001",
                "subject_status": "ACTIVE",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-12-28T00:00:00Z",
            }],
            "students": [{
                "student_id": stu_id,
                "full_name": "Sinh Vien BUG-FACE-01",
                "face_embedding_512": _unit_vec(0),
                "face_embedding_512_model": "r50",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-12-28T00:00:00Z",
            }],
            "enrollments": [{
                "student_id": stu_id,
                "subject_id": subj_id,
                "enrollment_status": "Enrolled",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-12-28T00:00:00Z",
            }],
        },
        timeout=10,
    )
    assert r_push.status_code == 200, r_push.text

    try:
        r_bypass = api.post(
            f"{v1}/attendance/face",
            headers={**headers, "X-Mock-Face-Matching": "score:0.99"},
            data={
                "student_id": stu_id,
                "subject_id": subj_id,
                "uuid": checkin_uuid,
                "mock_face_matching": "score:0.99",
            },
            files={"image": ("blank.jpg", io.BytesIO(_blank_jpeg_bytes()), "image/jpeg")},
            timeout=15,
        )
        assert r_bypass.status_code in (422, 503), (
            f"[BUG-FACE-01 CHƯA FIX] Server trả HTTP {r_bypass.status_code} "
            f"dù ảnh không có mặt người: {r_bypass.text}"
        )

        r_hist = api.get(
            f"{v1}/attendance",
            headers=headers,
            params={"subject_id": subj_id, "student_id": stu_id},
            timeout=10,
        )
        assert r_hist.status_code == 200
        assert not any(i.get("uuid") == checkin_uuid for i in r_hist.json().get("items", []))
    finally:
        api.delete(f"{v1}/subjects/{subj_id}/students/{stu_id}", headers=headers, timeout=10)
        api.delete(f"{v1}/students/{stu_id}", headers=headers, timeout=10)
        api.delete(f"{v1}/subjects/{subj_id}", headers=headers, timeout=10)
