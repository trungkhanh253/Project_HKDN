"""
Bộ kiểm thử Yêu cầu 4 (Web Nhóm 5):
Đăng nhập Giảng viên (role = ADMIN) 2 bước — chỉ cấp token chính thức (access_token + refresh_token)
sau khi xác thực khuôn mặt thành công tại POST /api/v1/auth/face-verify.
"""

import io
import uuid
from typing import Dict, List

import numpy as np
import pytest
from PIL import Image

from app import create_app, db
from app.auth import MAX_FACE_VERIFY_ATTEMPTS, create_jwt_token, hash_password
from app.models import Admin, AuditEvent
from app.services import face_matching_service as fms_mod


def _make_jpeg_bytes(color=(100, 150, 210), size=(96, 96)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _unit_vec(dim: int, seed: int) -> List[float]:
    rng = np.random.default_rng(seed)
    v = rng.normal(size=dim).astype(np.float64)
    v = v / np.linalg.norm(v)
    return [float(x) for x in v]


class _FakeFaceClient:
    def __init__(self, mapping: Dict[bytes, List[float]]):
        self.mock = False
        self._mapping = mapping

    def get_threshold(self, model: str) -> float:
        return 0.40

    def extract_embeddings(
        self,
        image_bytes: bytes,
        filename: str = "face.jpg",
        model: str = "mbf",
        include_192: bool = False,
    ):
        vec512 = self._mapping[image_bytes]
        return {
            "model": model,
            "dim": 512,
            "embedding": vec512,
            "dim_192": None,
            "embedding_192": None,
            "detector": "retinaface",
        }


@pytest.fixture
def mfa_client():
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield app, client


def _create_admin(
    app,
    *,
    role: str = "ADMIN",
    password: str = "Lecturer@123",
    vec512: List[float] = None,
) -> Dict[str, str]:
    suffix = uuid.uuid4().hex[:8].upper()
    admin_id = f"ADM_MFA_{suffix}"
    email = f"mfa_{suffix.lower()}@hkdn.local"
    with app.app_context():
        adm = Admin(
            admin_id=admin_id,
            email=email,
            password=hash_password(password),
            full_name=f"Giảng Viên MFA {suffix}",
            role=role,
            is_active=True,
            face_embedding=_unit_vec(192, 11) if vec512 is not None else None,
            face_embedding_512=vec512,
            face_embedding_512_model="mbf" if vec512 is not None else None,
        )
        db.session.add(adm)
        db.session.commit()
    return {"admin_id": admin_id, "email": email, "password": password}


def _cleanup(app, admin_ids: List[str]):
    with app.app_context():
        for aid in admin_ids:
            AuditEvent.query.filter_by(target_id=aid).delete(synchronize_session=False)
            adm = Admin.query.filter_by(admin_id=aid).first()
            if adm is not None:
                db.session.delete(adm)
        db.session.commit()


def test_mfa_01_enrolled_lecturer_withholds_official_tokens_until_face_matched(
    mfa_client, monkeypatch
):
    """
    Giảng viên đã có khuôn mặt:
    1. POST /auth/login đúng mật khẩu -> chỉ trả face_verify_token, KHÔNG trả access_token / refresh_token.
    2. Dùng face_verify_token gọi các API nghiệp vụ hoặc tự đổi ảnh mặt đều bị chặn 401.
    3. POST /auth/face-verify đúng khuôn mặt -> cấp access_token + refresh_token chính thức, dùng gọi API thành công.
    4. Dùng lại face_verify_token lần 2 bị từ chối 401 (one-time token).
    """
    app, client = mfa_client
    vec_lecturer = _unit_vec(512, 101)
    vec_other = _unit_vec(512, 202)
    img_lecturer = _make_jpeg_bytes((40, 120, 200))
    img_other = _make_jpeg_bytes((220, 50, 60))

    fake_ai = _FakeFaceClient({img_lecturer: vec_lecturer, img_other: vec_other})
    monkeypatch.setattr(
        fms_mod.FaceMatchingService,
        "_resolve_default_client",
        staticmethod(lambda: fake_ai),
    )

    gv = _create_admin(app, role="ADMIN", vec512=vec_lecturer)
    try:
        # Bước 1: Đăng nhập mật khẩu
        r_login = client.post(
            "/api/v1/auth/login",
            json={"email": gv["email"], "password": gv["password"]},
        )
        assert r_login.status_code == 200
        login_body = r_login.get_json()
        assert login_body["requires_face_verification"] is True
        assert "face_verify_token" in login_body and login_body["face_verify_token"]
        assert "access_token" not in login_body
        assert "refresh_token" not in login_body
        assert login_body["expires_in"] == 300
        assert login_body["admin"]["has_face_embedding"] is True

        temp_token = login_body["face_verify_token"]
        temp_headers = {"Authorization": f"Bearer {temp_token}"}

        # Bước 1b: Mọi nỗ lực dùng face_verify_token để vượt rào gọi API nghiệp vụ đều bị chặn 401
        for method, path in [
            ("GET", "/api/v1/auth/me"),
            ("POST", "/api/v1/auth/refresh"),
            ("GET", "/api/v1/students"),
            ("GET", "/api/v1/subjects"),
            ("GET", "/api/v1/admins"),
        ]:
            resp = client.open(path, method=method, headers=temp_headers)
            assert resp.status_code == 401, f"{method} {path} không được chấp nhận face_verify_token!"

        # Kẻ tấn công có mật khẩu cũng KHÔNG được dùng face_verify_token để ghi đè khuôn mặt giảng viên
        r_hijack = client.post(
            f"/api/v1/admins/{gv['admin_id']}/face",
            headers=temp_headers,
            data={"photo": (io.BytesIO(img_other), "attacker.jpg")},
            content_type="multipart/form-data",
        )
        assert r_hijack.status_code == 401

        # Bước 2a: Gửi sai khuôn mặt -> 422 FACE_VERIFICATION_FAILED, vẫn không có access_token
        r_wrong = client.post(
            "/api/v1/auth/face-verify",
            headers=temp_headers,
            data={"image": (io.BytesIO(img_other), "wrong.jpg")},
            content_type="multipart/form-data",
        )
        assert r_wrong.status_code == 422
        wrong_body = r_wrong.get_json()
        assert wrong_body["error"]["code"] == "FACE_VERIFICATION_FAILED"
        assert wrong_body["error"]["details"]["remaining_attempts"] == MAX_FACE_VERIFY_ATTEMPTS - 1
        assert "access_token" not in wrong_body

        # Bước 2b: Gửi đúng khuôn mặt -> 200 OK + cấp access_token & refresh_token chính thức
        r_ok = client.post(
            "/api/v1/auth/face-verify",
            headers=temp_headers,
            data={"photo": (io.BytesIO(img_lecturer), "lecturer.jpg")},
            content_type="multipart/form-data",
        )
        assert r_ok.status_code == 200, r_ok.get_json()
        ok_body = r_ok.get_json()
        assert ok_body["verified"] is True
        assert ok_body["matched"] is True
        assert ok_body["access_token"]
        assert ok_body["refresh_token"]
        assert ok_body["token_type"] == "Bearer"
        assert ok_body["admin"]["admin_id"] == gv["admin_id"]

        # Token chính thức hoạt động bình thường trên các API nghiệp vụ & refresh
        real_headers = {"Authorization": f"Bearer {ok_body['access_token']}"}
        assert client.get("/api/v1/auth/me", headers=real_headers).status_code == 200
        assert client.get("/api/v1/subjects", headers=real_headers).status_code == 200
        assert (
            client.post(
                "/api/v1/auth/refresh",
                headers={"Authorization": f"Bearer {ok_body['refresh_token']}"},
            ).status_code
            == 200
        )

        # Bước 2c: Dùng lại face_verify_token cũ lần thứ 2 -> bị chặn 401 (one-time use)
        r_replay = client.post(
            "/api/v1/auth/face-verify",
            headers=temp_headers,
            data={"image": (io.BytesIO(img_lecturer), "replay.jpg")},
            content_type="multipart/form-data",
        )
        assert r_replay.status_code == 401
        assert r_replay.get_json()["error"]["code"] == "INVALID_TOKEN"
    finally:
        _cleanup(app, [gv["admin_id"]])


def test_mfa_02_exceeding_max_failed_attempts_revokes_face_verify_token(
    mfa_client, monkeypatch
):
    """Thử sai khuôn mặt 5 lần liên tiếp trên cùng face_verify_token -> hủy phiên tạm (401), kể cả ảnh đúng sau đó cũng bị từ chối."""
    app, client = mfa_client
    vec_lecturer = _unit_vec(512, 303)
    vec_attacker = [0.0] * 512
    vec_attacker[0] = 1.0  # đảm bảo khác biệt với vec_lecturer ngẫu nhiên
    # Tạo vector đối ngược chắc chắn âm cosine similarity (< 0.40)
    vec_opposite = [-x for x in vec_lecturer]

    img_right = _make_jpeg_bytes((10, 200, 50))
    img_wrong = _make_jpeg_bytes((200, 10, 50))

    fake_ai = _FakeFaceClient({img_right: vec_lecturer, img_wrong: vec_opposite})
    monkeypatch.setattr(
        fms_mod.FaceMatchingService,
        "_resolve_default_client",
        staticmethod(lambda: fake_ai),
    )

    gv = _create_admin(app, role="ADMIN", vec512=vec_lecturer)
    try:
        temp_token = client.post(
            "/api/v1/auth/login",
            json={"email": gv["email"], "password": gv["password"]},
        ).get_json()["face_verify_token"]
        headers = {"Authorization": f"Bearer {temp_token}"}

        for attempt in range(1, MAX_FACE_VERIFY_ATTEMPTS):
            r = client.post(
                "/api/v1/auth/face-verify",
                headers=headers,
                data={"image": (io.BytesIO(img_wrong), "wrong.jpg")},
                content_type="multipart/form-data",
            )
            assert r.status_code == 422
            assert r.get_json()["error"]["code"] == "FACE_VERIFICATION_FAILED"
            assert (
                r.get_json()["error"]["details"]["remaining_attempts"]
                == MAX_FACE_VERIFY_ATTEMPTS - attempt
            )

        # Lần thứ 5 chạm ngưỡng -> 401 TOO_MANY_FACE_ATTEMPTS & thu hồi token
        r_lock = client.post(
            "/api/v1/auth/face-verify",
            headers=headers,
            data={"image": (io.BytesIO(img_wrong), "wrong5.jpg")},
            content_type="multipart/form-data",
        )
        assert r_lock.status_code == 401
        assert r_lock.get_json()["error"]["code"] == "TOO_MANY_FACE_ATTEMPTS"

        # Gửi ảnh ĐÚNG sau khi token đã bị hủy vẫn bị từ chối 401
        r_after = client.post(
            "/api/v1/auth/face-verify",
            headers=headers,
            data={"image": (io.BytesIO(img_right), "right.jpg")},
            content_type="multipart/form-data",
        )
        assert r_after.status_code == 401
        assert r_after.get_json()["error"]["code"] == "INVALID_TOKEN"
    finally:
        _cleanup(app, [gv["admin_id"]])


def test_mfa_03_super_admin_and_unenrolled_lecturer_policy_modes(mfa_client):
    """
    1. SUPER_ADMIN (kể cả đã có khuôn mặt) vẫn nhận access_token trực tiếp khi đúng mật khẩu.
    2. Giảng viên (ADMIN) chưa đăng ký khuôn mặt:
       - Khi REQUIRE_ADMIN_FACE_ENROLLED = True -> chặn 403 FACE_NOT_REGISTERED.
       - Khi REQUIRE_ADMIN_FACE_ENROLLED = False -> cấp access_token bình thường (tương thích bộ test cũ).
    3. Refresh token không thể đem dùng ở /api/v1/auth/face-verify -> 401 INVALID_TOKEN.
    """
    app, client = mfa_client
    sadm = _create_admin(app, role="SUPER_ADMIN", vec512=_unit_vec(512, 404))
    gv_no_face = _create_admin(app, role="ADMIN", vec512=None)

    try:
        # 1. SUPER_ADMIN luôn nhận token ngay
        app.config["REQUIRE_ADMIN_FACE_ENROLLED"] = True
        r_sadm = client.post(
            "/api/v1/auth/login",
            json={"email": sadm["email"], "password": sadm["password"]},
        )
        assert r_sadm.status_code == 200
        sadm_body = r_sadm.get_json()
        assert sadm_body["requires_face_verification"] is False
        assert "access_token" in sadm_body and "refresh_token" in sadm_body

        # Refresh token không được chấp nhận tại /auth/face-verify
        r_bad_type = client.post(
            "/api/v1/auth/face-verify",
            headers={"Authorization": f"Bearer {sadm_body['refresh_token']}"},
            data={"image": (io.BytesIO(_make_jpeg_bytes()), "img.jpg")},
            content_type="multipart/form-data",
        )
        assert r_bad_type.status_code == 401
        assert r_bad_type.get_json()["error"]["code"] == "INVALID_TOKEN"

        # 2a. Giảng viên chưa có mặt khi bật REQUIRE_ADMIN_FACE_ENROLLED=True -> 403 FACE_NOT_REGISTERED
        r_blocked = client.post(
            "/api/v1/auth/login",
            json={"email": gv_no_face["email"], "password": gv_no_face["password"]},
        )
        assert r_blocked.status_code == 403
        assert r_blocked.get_json()["error"]["code"] == "FACE_NOT_REGISTERED"
        assert "access_token" not in r_blocked.get_json()

        # 2b. Khi REQUIRE_ADMIN_FACE_ENROLLED=False (môi trường pytest cũ) -> 200 + access_token
        app.config["REQUIRE_ADMIN_FACE_ENROLLED"] = False
        r_compat = client.post(
            "/api/v1/auth/login",
            json={"email": gv_no_face["email"], "password": gv_no_face["password"]},
        )
        assert r_compat.status_code == 200
        assert r_compat.get_json()["requires_face_verification"] is False
        assert "access_token" in r_compat.get_json()
    finally:
        app.config.pop("REQUIRE_ADMIN_FACE_ENROLLED", None)
        _cleanup(app, [sadm["admin_id"], gv_no_face["admin_id"]])
