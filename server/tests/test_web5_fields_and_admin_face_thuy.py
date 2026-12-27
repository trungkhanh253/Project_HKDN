"""
Bộ kiểm thử bổ sung yêu cầu Web Nhóm 5 — Phần Thanh Thùy:
1. Cột mới cho Môn học (credits, description) trên POST/PUT/GET /api/v1/subjects.
2. Cột mới cho Sinh viên (class_name) trên POST/PUT/GET /api/v1/students.
3. API Đăng ký ảnh, xem ảnh và xác thực khuôn mặt 512D cho Admin:
   - POST /api/v1/admins/{admin_id}/face
   - GET  /api/v1/admins/{admin_id}/photo
   - POST /api/v1/admins/{admin_id}/face/verify
   - POST /api/v1/auth/face-verify
"""

import io
import os
import uuid
from typing import Dict, List, Optional

import numpy as np
import pytest
import requests
from PIL import Image

from app import create_app, db
from app.auth import create_jwt_token, hash_password
from app.models import Admin
from app.services import admin_face_service as afs_mod
from app.services import face_matching_service as fms_mod
from app.services.face_service_client import (
    FaceServiceTimeoutError,
    FaceServiceUnavailableError,
    MultipleFacesDetectedError,
    NoFaceDetectedError,
)


def _make_jpeg_bytes(color=(120, 160, 200), size=(96, 96)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _unit_vec(dim: int, seed: int) -> List[float]:
    rng = np.random.default_rng(seed)
    v = rng.normal(size=dim).astype(np.float64)
    v = v / np.linalg.norm(v)
    return [float(x) for x in v]


def _base_url() -> str:
    return os.getenv("TEST_BASE_URL", "http://localhost:5000").rstrip("/")


def _v1() -> str:
    return f"{_base_url()}/api/v1"


def _login(session: requests.Session, email: str, password: str) -> Dict:
    r = session.post(
        f"{_v1()}/auth/login",
        json={"email": email, "password": password},
        timeout=10,
    )
    assert r.status_code == 200, f"Login thất bại ({email}): {r.status_code} {r.text}"
    return r.json()


def _auth_header(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def http_session():
    s = requests.Session()
    yield s
    s.close()


@pytest.fixture(scope="module")
def super_headers(http_session):
    email = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
    password = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
    data = _login(http_session, email, password)
    return _auth_header(data["access_token"])


@pytest.fixture(scope="module")
def gv_context(http_session):
    email = os.getenv("TEST_LECTURER_EMAIL", "lecturer@hkdn.edu.vn")
    password = os.getenv("TEST_LECTURER_PASSWORD", "lecturer123")
    data = _login(http_session, email, password)
    admin_obj = data.get("admin") or data.get("user") or {}
    return {
        "headers": _auth_header(data["access_token"]),
        "admin_id": admin_obj.get("admin_id", "ADM_001"),
    }


# =====================================================================
# PHẦN 1: SUBJECT CREDITS & DESCRIPTION (HTTP INTEGRATION)
# =====================================================================

@pytest.mark.api
def test_w5_01_subject_credits_and_description_crud_and_search(http_session, super_headers):
    sid = f"MH_W5_{uuid.uuid4().hex[:6].upper()}"
    desc_kw = f"MoTaWeb5_{uuid.uuid4().hex[:5]}"

    # Tạo môn học có credits & description
    r_create = http_session.post(
        f"{_v1()}/subjects",
        headers=super_headers,
        json={
            "subject_id": sid,
            "subject_name": "Lập trình Web Nâng Cao",
            "credits": 4,
            "description": f"Học phần thực hành {desc_kw}",
        },
        timeout=10,
    )
    assert r_create.status_code == 201, r_create.text
    body = r_create.json()
    assert body["credits"] == 4
    assert desc_kw in body["description"]

    # GET chi tiết môn học
    r_get = http_session.get(
        f"{_v1()}/subjects/{sid}",
        headers=super_headers,
        timeout=10,
    )
    assert r_get.status_code == 200
    assert r_get.json()["subject"]["credits"] == 4
    assert desc_kw in r_get.json()["subject"]["description"]

    # Tìm kiếm theo từ khóa trong description
    r_list = http_session.get(
        f"{_v1()}/subjects",
        headers=super_headers,
        params={"q": desc_kw},
        timeout=10,
    )
    assert r_list.status_code == 200
    found_ids = [s["subject_id"] for s in r_list.json()["items"]]
    assert sid in found_ids

    # PUT cập nhật credits & description
    r_upd = http_session.put(
        f"{_v1()}/subjects/{sid}",
        headers=super_headers,
        json={"credits": 3, "description": "Mô tả đã cập nhật"},
        timeout=10,
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["credits"] == 3
    assert r_upd.json()["description"] == "Mô tả đã cập nhật"

    # PUT xóa về null
    r_clear = http_session.put(
        f"{_v1()}/subjects/{sid}",
        headers=super_headers,
        json={"credits": None, "description": None},
        timeout=10,
    )
    assert r_clear.status_code == 200, r_clear.text
    assert r_clear.json()["credits"] is None
    assert r_clear.json()["description"] is None

    # Dọn dẹp
    http_session.delete(f"{_v1()}/subjects/{sid}", headers=super_headers, timeout=10)


@pytest.mark.api
@pytest.mark.parametrize(
    "bad_payload",
    [
        {"credits": 0},
        {"credits": -3},
        {"credits": 31},
        {"credits": "ba"},
        {"credits": True},
        {"description": 12345},
        {"description": "A" * 2001},
    ],
)
def test_w5_02_subject_credits_and_description_validation(http_session, super_headers, bad_payload):
    sid = f"MH_W5B_{uuid.uuid4().hex[:6].upper()}"
    payload = {"subject_id": sid, "subject_name": "Môn Kiểm Tra Validate"}
    payload.update(bad_payload)

    r = http_session.post(
        f"{_v1()}/subjects",
        headers=super_headers,
        json=payload,
        timeout=10,
    )
    assert r.status_code == 422, f"Kỳ vọng 422 cho {bad_payload}, nhận {r.status_code}: {r.text}"


# =====================================================================
# PHẦN 2: STUDENT CLASS_NAME (HTTP INTEGRATION)
# =====================================================================

@pytest.mark.api
def test_w5_03_student_class_name_crud_filter_and_validation(http_session, super_headers):
    st_id = f"SV_W5_{uuid.uuid4().hex[:6].upper()}"
    cls_tag = f"22DTHD_{uuid.uuid4().hex[:4].upper()}"

    # Tạo sinh viên có class_name
    r_create = http_session.post(
        f"{_v1()}/students",
        headers=super_headers,
        json={
            "student_id": st_id,
            "full_name": "Nguyễn Thị Lớp Học",
            "email": f"{st_id.lower()}@student.hkdn.local",
            "phone": "0912345678",
            "class_name": cls_tag,
        },
        timeout=10,
    )
    assert r_create.status_code == 201, r_create.text
    assert r_create.json()["student"]["class_name"] == cls_tag

    # GET chi tiết
    r_get = http_session.get(f"{_v1()}/students/{st_id}", headers=super_headers, timeout=10)
    assert r_get.status_code == 200
    assert r_get.json()["student"]["class_name"] == cls_tag

    # Lọc theo query ?class_name= và ?q=
    r_filter = http_session.get(
        f"{_v1()}/students",
        headers=super_headers,
        params={"class_name": cls_tag},
        timeout=10,
    )
    assert r_filter.status_code == 200
    assert st_id in [s["student_id"] for s in r_filter.json()["items"]]

    r_q = http_session.get(
        f"{_v1()}/students",
        headers=super_headers,
        params={"q": cls_tag},
        timeout=10,
    )
    assert r_q.status_code == 200
    assert st_id in [s["student_id"] for s in r_q.json()["items"]]

    # PUT cập nhật class_name (JSON)
    r_upd = http_session.put(
        f"{_v1()}/students/{st_id}",
        headers=super_headers,
        json={"class_name": "22DTHD_UPDATED"},
        timeout=10,
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["student"]["class_name"] == "22DTHD_UPDATED"

    # Validate class_name quá dài (>100 ký tự) -> 422
    r_bad = http_session.put(
        f"{_v1()}/students/{st_id}",
        headers=super_headers,
        json={"class_name": "L" * 101},
        timeout=10,
    )
    assert r_bad.status_code == 422, r_bad.text

    # PUT cập nhật class_name qua multipart/form-data (không đổi ảnh)
    r_mp = http_session.put(
        f"{_v1()}/students/{st_id}",
        headers=super_headers,
        files={"class_name": (None, "22DTHD_MP")},
        timeout=10,
    )
    assert r_mp.status_code == 200, r_mp.text
    assert r_mp.json()["student"]["class_name"] == "22DTHD_MP"

    # Dọn dẹp
    http_session.delete(f"{_v1()}/students/{st_id}", headers=super_headers, timeout=10)


# =====================================================================
# PHẦN 3: ADMIN FACE REGISTER, PHOTO & VERIFY (APP TEST CLIENT + MOCK AI)
# =====================================================================

class _FakeFaceClient:
    """Giả lập FaceServiceClient có kiểm soát theo màu ảnh/vector."""

    def __init__(self, behavior_fn):
        self.mock = False
        self._behavior_fn = behavior_fn

    def get_threshold(self, model: str) -> float:
        return 0.40

    def extract_embeddings(self, image_bytes: bytes, filename: str = "img.jpg", model: str = "r50", include_192: bool = True):
        return self._behavior_fn(image_bytes, filename, model, include_192)


@pytest.fixture
def flask_client(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PHOTO_DIR", str(tmp_path / "admin_photos"))
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield app, client


def _create_temp_admin(app, role: str = "ADMIN") -> Dict[str, str]:
    suffix = uuid.uuid4().hex[:8].upper()
    admin_id = f"ADM_W5_{suffix}"
    email = f"adm_w5_{suffix.lower()}@hkdn.local"
    with app.app_context():
        adm = Admin(
            admin_id=admin_id,
            email=email,
            password=hash_password("Admin@123"),
            full_name=f"Admin Test {suffix}",
            role=role,
            is_active=True,
        )
        db.session.add(adm)
        db.session.commit()
        token = create_jwt_token(adm.admin_id, adm.email, adm.role)
    return {"admin_id": admin_id, "email": email, "token": token}


def _cleanup_admins(app, admin_ids: List[str]):
    with app.app_context():
        for aid in admin_ids:
            adm = Admin.query.filter_by(admin_id=aid).first()
            if adm is not None:
                db.session.delete(adm)
        db.session.commit()


def test_w5_04_admin_face_register_photo_verify_and_duplicates(flask_client, monkeypatch):
    app, client = flask_client
    sadm = _create_temp_admin(app, role="SUPER_ADMIN")
    adm1 = _create_temp_admin(app, role="ADMIN")
    adm2 = _create_temp_admin(app, role="ADMIN")

    img_a1 = _make_jpeg_bytes(color=(20, 100, 200))
    img_a2 = _make_jpeg_bytes(color=(25, 105, 205))  # ảnh khác bytes nhưng cùng khuôn mặt A
    img_b = _make_jpeg_bytes(color=(220, 60, 40))    # khuôn mặt B khác hoàn toàn

    vec_a_512 = _unit_vec(512, seed=101)
    vec_a_192 = _unit_vec(192, seed=102)
    vec_b_512 = _unit_vec(512, seed=202)
    vec_b_192 = _unit_vec(192, seed=203)

    def _fake_extract(image_bytes, filename, model, include_192):
        if image_bytes in (img_a1, img_a2):
            res = {"model": model, "dim": 512, "embedding": vec_a_512}
            if include_192:
                res["embedding_192"] = vec_a_192
            return res
        res = {"model": model, "dim": 512, "embedding": vec_b_512}
        if include_192:
            res["embedding_192"] = vec_b_192
        return res

    fake_client = _FakeFaceClient(_fake_extract)
    monkeypatch.setattr(afs_mod, "get_face_service_client", lambda: fake_client)
    monkeypatch.setattr(fms_mod.FaceMatchingService, "_resolve_default_client", staticmethod(lambda: fake_client))

    try:
        # 1. Chưa đăng ký khuôn mặt -> verify phải trả 422 MISSING_VECTOR_512
        r_unreg = client.post(
            f"/api/v1/admins/{adm1['admin_id']}/face/verify",
            headers=_auth_header(adm1["token"]),
            data={"image": (io.BytesIO(img_a1), "verify.jpg")},
            content_type="multipart/form-data",
        )
        assert r_unreg.status_code == 422, r_unreg.get_json()
        assert r_unreg.get_json()["error"]["code"] == "MISSING_VECTOR_512"

        # 2. RBAC: adm2 không được đăng ký khuôn mặt cho adm1 -> 403
        r_forb = client.post(
            f"/api/v1/admins/{adm1['admin_id']}/face",
            headers=_auth_header(adm2["token"]),
            data={"photo": (io.BytesIO(img_a1), "face_a.jpg")},
            content_type="multipart/form-data",
        )
        assert r_forb.status_code == 403

        # 3. adm1 tự đăng ký ảnh hợp lệ -> 200, lưu vector 512D & không lộ vector ra response
        r_reg = client.post(
            f"/api/v1/admins/{adm1['admin_id']}/face",
            headers=_auth_header(adm1["token"]),
            data={"photo": (io.BytesIO(img_a1), "face_a.jpg")},
            content_type="multipart/form-data",
        )
        assert r_reg.status_code == 200, r_reg.get_json()
        reg_json = r_reg.get_json()
        assert reg_json["model"] == "r50"
        assert reg_json["admin"]["has_face_embedding"] is True
        assert "face_embedding" not in reg_json["admin"]
        assert "face_embedding_512" not in reg_json["admin"]

        # Kiểm tra lưu đủ vector 512D trong DB
        with app.app_context():
            db_adm1 = Admin.query.filter_by(admin_id=adm1["admin_id"]).first()
            assert db_adm1.face_embedding_512 is not None
            assert len(list(db_adm1.face_embedding_512)) == 512
            assert db_adm1.face_embedding_512_model == "r50"
            assert db_adm1.photo_sha256 is not None

        # 4. GET /admins/{id}/photo trả đúng ảnh đã đăng ký
        r_photo = client.get(
            f"/api/v1/admins/{adm1['admin_id']}/photo",
            headers=_auth_header(adm1["token"]),
        )
        assert r_photo.status_code == 200
        assert r_photo.mimetype == "image/jpeg"
        assert r_photo.data == img_a1

        # 5. Chống trùng file ảnh (SHA-256) trên adm2 -> 409 FACE_ALREADY_REGISTERED
        r_dup_file = client.post(
            f"/api/v1/admins/{adm2['admin_id']}/face",
            headers=_auth_header(adm2["token"]),
            data={"photo": (io.BytesIO(img_a1), "same_file.jpg")},
            content_type="multipart/form-data",
        )
        assert r_dup_file.status_code == 409
        assert r_dup_file.get_json()["error"]["code"] == "FACE_ALREADY_REGISTERED"

        # 6. Chống trùng khuôn mặt (ảnh khác bytes nhưng cùng vector A) trên adm2 -> 409
        r_dup_face = client.post(
            f"/api/v1/admins/{adm2['admin_id']}/face",
            headers=_auth_header(adm2["token"]),
            data={"photo": (io.BytesIO(img_a2), "same_person.jpg")},
            content_type="multipart/form-data",
        )
        assert r_dup_face.status_code == 409
        assert r_dup_face.get_json()["error"]["code"] == "FACE_ALREADY_REGISTERED"

        # 7. Xác thực đúng người qua /admins/{id}/face/verify -> 200
        r_ok = client.post(
            f"/api/v1/admins/{adm1['admin_id']}/face/verify",
            headers=_auth_header(adm1["token"]),
            data={"image": (io.BytesIO(img_a2), "checkin_a.jpg")},
            content_type="multipart/form-data",
        )
        assert r_ok.status_code == 200, r_ok.get_json()
        ok_body = r_ok.get_json()
        assert ok_body["verified"] is True
        assert ok_body["matched"] is True
        assert ok_body["status"] == "MATCHED"
        assert ok_body["score"] >= 0.99

        # 8. Xác thực đúng người qua /auth/face-verify (dùng JWT hiện tại) -> 200
        r_me_ok = client.post(
            "/api/v1/auth/face-verify",
            headers=_auth_header(adm1["token"]),
            data={"image": (io.BytesIO(img_a1), "me_a.jpg")},
            content_type="multipart/form-data",
        )
        assert r_me_ok.status_code == 200
        assert r_me_ok.get_json()["admin_id"] == adm1["admin_id"]

        # 9. Xác thực sai người (ảnh B) -> 422 FACE_VERIFICATION_FAILED
        r_wrong = client.post(
            f"/api/v1/admins/{adm1['admin_id']}/face/verify",
            headers=_auth_header(adm1["token"]),
            data={"image": (io.BytesIO(img_b), "wrong.jpg")},
            content_type="multipart/form-data",
        )
        assert r_wrong.status_code == 422
        assert r_wrong.get_json()["error"]["code"] == "FACE_VERIFICATION_FAILED"

        # 10. SUPER_ADMIN cập nhật ảnh mới (ảnh B) cho adm1 -> 200 & verify ảnh B khớp
        r_sadm_upd = client.post(
            f"/api/v1/admins/{adm1['admin_id']}/face",
            headers=_auth_header(sadm["token"]),
            data={"photo": (io.BytesIO(img_b), "new_b.jpg")},
            content_type="multipart/form-data",
        )
        assert r_sadm_upd.status_code == 200
        r_verify_b = client.post(
            f"/api/v1/admins/{adm1['admin_id']}/face/verify",
            headers=_auth_header(adm1["token"]),
            data={"image": (io.BytesIO(img_b), "verify_b.jpg")},
            content_type="multipart/form-data",
        )
        assert r_verify_b.status_code == 200
        assert r_verify_b.get_json()["matched"] is True

    finally:
        _cleanup_admins(app, [sadm["admin_id"], adm1["admin_id"], adm2["admin_id"]])


@pytest.mark.parametrize(
    "exc_to_raise,expected_status,expected_code",
    [
        (NoFaceDetectedError("Không tìm thấy khuôn mặt."), 422, "INVALID_FACE_IMAGE"),
        (MultipleFacesDetectedError("Phát hiện nhiều khuôn mặt."), 422, "INVALID_FACE_IMAGE"),
        (FaceServiceUnavailableError("Service down"), 503, "FACE_SERVICE_UNAVAILABLE"),
        (FaceServiceTimeoutError("Timeout"), 504, "FACE_SERVICE_TIMEOUT"),
    ],
)
def test_w5_05_admin_face_register_error_handling_and_bad_photo(
    flask_client, monkeypatch, exc_to_raise, expected_status, expected_code
):
    app, client = flask_client
    adm = _create_temp_admin(app, role="ADMIN")
    img = _make_jpeg_bytes(color=(50, 120, 80))

    def _raise_err(*args, **kwargs):
        raise exc_to_raise

    fake_client = _FakeFaceClient(_raise_err)
    monkeypatch.setattr(afs_mod, "get_face_service_client", lambda: fake_client)

    try:
        # File hỏng -> 400 INVALID_PHOTO
        r_bad = client.post(
            f"/api/v1/admins/{adm['admin_id']}/face",
            headers=_auth_header(adm["token"]),
            data={"photo": (io.BytesIO(b"not-an-image"), "bad.jpg")},
            content_type="multipart/form-data",
        )
        assert r_bad.status_code == 400
        assert r_bad.get_json()["error"]["code"] == "INVALID_PHOTO"

        # Lỗi từ Face Service -> đúng mã HTTP & không lưu dữ liệu lỗi vào DB
        r_err = client.post(
            f"/api/v1/admins/{adm['admin_id']}/face",
            headers=_auth_header(adm["token"]),
            data={"photo": (io.BytesIO(img), "good.jpg")},
            content_type="multipart/form-data",
        )
        assert r_err.status_code == expected_status
        assert r_err.get_json()["error"]["code"] == expected_code

        with app.app_context():
            db_adm = Admin.query.filter_by(admin_id=adm["admin_id"]).first()
            assert db_adm.face_embedding_512 is None
            assert db_adm.photo_path is None
    finally:
        _cleanup_admins(app, [adm["admin_id"]])


@pytest.mark.parametrize(
    "scenario,expected_status,expected_flag",
    [
        ("score:0.3999", 422, "FACE_VERIFICATION_FAILED"),
        ("score:0.4000", 200, "MATCHED"),
        ("score:0.4001", 200, "MATCHED"),
        ("service_error", 503, "FACE_SERVICE_ERROR"),
    ],
)
def test_w5_06_admin_face_verify_threshold_boundaries_live_http(
    flask_client, scenario, expected_status, expected_flag
):
    app, client = flask_client
    adm = _create_temp_admin(app, role="ADMIN")
    img = _make_jpeg_bytes(color=(80, 90, 100))

    def _mock_verify(_admin, _image):
        if scenario == "service_error":
            raise FaceServiceUnavailableError("Dịch vụ nhận diện khuôn mặt tạm thời không phản hồi.")
        val = float(scenario.split(":", 1)[1])
        ok = fms_mod.is_match(val, 0.40, model="r50")
        return fms_mod.FaceVerifyOutcome(
            matched=ok,
            score=val,
            threshold=0.40,
            model="r50",
            status=fms_mod.STATUS_MATCHED if ok else fms_mod.STATUS_FACE_VERIFICATION_FAILED,
            http_status=200 if ok else 422,
            message="OK" if ok else "Khuôn mặt không khớp.",
        )

    fms_mod.FaceMatchingService.set_mock_handler(_mock_verify)
    try:
        r = client.post(
            f"/api/v1/admins/{adm['admin_id']}/face/verify",
            headers=_auth_header(adm["token"]),
            data={"image": (io.BytesIO(img), "face.jpg")},
            content_type="multipart/form-data",
        )
        assert r.status_code == expected_status, f"Kỳ vọng {expected_status}, nhận {r.status_code}: {r.get_data(as_text=True)}"
        body = r.get_json()
        if expected_status == 200:
            assert body["verified"] is True
            assert body["status"] == expected_flag
        else:
            assert body["error"]["code"] == expected_flag
    finally:
        fms_mod.FaceMatchingService.reset_mock_handler()
        _cleanup_admins(app, [adm["admin_id"]])


@pytest.mark.api
def test_w5_07_admin_face_verify_missing_image_and_auth_guards(http_session, gv_context):
    # Không token -> 401
    r_no_auth = http_session.post(
        f"{_v1()}/auth/face-verify",
        timeout=10,
    )
    assert r_no_auth.status_code == 401

    # Thiếu ảnh -> 422 MISSING_IMAGE
    r_no_img = http_session.post(
        f"{_v1()}/auth/face-verify",
        headers=gv_context["headers"],
        timeout=10,
    )
    assert r_no_img.status_code == 422
    assert r_no_img.json()["error"]["code"] == "MISSING_IMAGE"

    # Không tìm thấy admin (SUPER_ADMIN hỏi admin không tồn tại) -> 404
    r_not_found = http_session.post(
        f"{_v1()}/admins/ADM_KHONG_TON_TAI/face/verify",
        headers=_auth_header(
            _login(
                http_session,
                os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn"),
                os.getenv("TEST_ADMIN_PASSWORD", "admin123"),
            )["access_token"]
        ),
        files={"image": ("face.jpg", _make_jpeg_bytes(), "image/jpeg")},
        timeout=10,
    )
    assert r_not_found.status_code == 404
