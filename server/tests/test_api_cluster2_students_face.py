"""
Bộ kiểm thử tự động (pytest) tổng hợp Cụm 2 – Thanh Thùy (STT 9–14):
  9.  GET    /api/v1/students
  10. POST   /api/v1/students
  11. GET    /api/v1/students/{student_id}
  12. PUT    /api/v1/students/{student_id}
  13. DELETE /api/v1/students/{student_id}
  14. POST   /api/v1/attendance/face

Cấu trúc file:
- PHẦN 1 (Unit / Service Tests): Không cần Docker, kiểm thử chính xác toàn bộ luồng
  đăng ký ảnh 512 chiều (MBF), chống trùng ảnh SHA-256, chống trùng khuôn mặt, rollback
  khi lỗi DB/Face Service, điểm danh đa model (mbf/r50/NULL), và giá trị biên ngưỡng 0.40.
- PHẦN 2 (API Integration Tests – đánh dấu @pytest.mark.api): Chạy trực tiếp trên Server
  Docker (http://localhost:5000/api/v1), tự tạo và tự dọn dữ liệu sau khi chạy.

Cách chạy trong Docker:
  docker.exe exec -e TEST_ADMIN_EMAIL=admin@hkdn.edu.vn -e TEST_ADMIN_PASSWORD=admin123 \
      hkdn_api python -m pytest tests/test_api_cluster2_students_face.py -v
"""
import io
import math
import os
import uuid
from types import SimpleNamespace
from typing import Optional
from unittest.mock import Mock, patch

import pytest
from PIL import Image
from werkzeug.datastructures import FileStorage

from app.services.face_matching_service import (
    FaceMatchingService,
    FaceNotDetectedError,
    FaceServiceUnavailableError,
    STATUS_FACE_VERIFICATION_FAILED,
    STATUS_MATCHED,
    STATUS_MISSING_MODEL_512,
    STATUS_MISSING_VECTOR_512,
    STATUS_MODEL_MISMATCH,
)
from app.services.face_service_client import (
    FaceServiceModelMismatchError,
    FaceServiceTimeoutError,
    FaceServiceUnavailableError as ClientUnavailableError,
    MultipleFacesDetectedError,
    NoFaceDetectedError,
)
from app.services.student_photo_service import PhotoValidationError
from app.services.student_registration_service import (
    DuplicateFaceError,
    DuplicatePhotoError,
    StudentRegistrationError,
    StudentRegistrationService,
)

SUPER_EMAIL = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
SUPER_PASSWORD = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
GV_EMAIL = os.getenv("TEST_LECTURER_EMAIL", "lecturer@hkdn.edu.vn")
GV_PASSWORD = os.getenv("TEST_LECTURER_PASSWORD", "lecturer123")

SENSITIVE_FIELDS = ("checkin_password", "face_embedding", "face_embedding_512")


# ============================================================================
# TIỆN ÍCH TẠO ẢNH & VECTOR MẪU
# ============================================================================

def _make_jpeg_bytes(color="blue", size=(120, 120)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def _make_file_storage(raw_bytes: bytes, filename="student.jpg", content_type="image/jpeg") -> FileStorage:
    return FileStorage(stream=io.BytesIO(raw_bytes), filename=filename, content_type=content_type)


def _unit_vec_512(angle_rad: float = 0.0) -> list[float]:
    """Tạo vector đơn vị 512 chiều với góc lệch chính xác để test giá trị biên cosine."""
    vec = [0.0] * 512
    vec[0] = math.cos(angle_rad)
    vec[1] = math.sin(angle_rad)
    return vec


def _vec_with_cosine_similarity(target_sim: float) -> list[float]:
    """Trả về vector đơn vị 512 chiều có cosine similarity đúng bằng target_sim so với _unit_vec_512(0.0)."""
    clamped = max(-1.0, min(1.0, float(target_sim)))
    vec = [0.0] * 512
    vec[0] = clamped
    vec[1] = math.sqrt(max(0.0, 1.0 - clamped * clamped))
    return vec


def _error_code(body) -> Optional[str]:
    if not isinstance(body, dict):
        return None
    err = body.get("error")
    if isinstance(err, dict):
        return err.get("code")
    return body.get("code")


# ============================================================================
# PHẦN 1: UNIT & SERVICE TESTS (ĐĂNG KÝ ẢNH 512D, CHỐNG TRÙNG, ROLLBACK,
#         FACE SERVICE LỖI/TIMEOUT, GIÁ TRỊ BIÊN NGƯỠNG 0.40)
# ============================================================================

class TestCluster2PhotoAndMatchingUnit:
    """Kiểm thử sâu nghiệp vụ ảnh 512 chiều và nhận diện khuôn mặt không phụ thuộc hạ tầng."""

    def test_u01_register_student_valid_photo_saves_512_mbf_and_192(self, tmp_path, monkeypatch):
        """Đăng ký ảnh hợp lệ -> trích xuất & lưu đúng vector 512 (model='mbf'), vector 192 và photo_sha256."""
        monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path))
        img_bytes = _make_jpeg_bytes("navy")
        photo = _make_file_storage(img_bytes)

        vec_192 = [0.1] * 192
        vec_512 = _unit_vec_512(0.0)
        created_stub = SimpleNamespace(student_id="SV_CL2_U01")

        mod = "app.services.student_registration_service"
        with (
            patch(f"{mod}.StudentRepository.get_by_id", return_value=None),
            patch(f"{mod}.StudentRepository.find_by_photo_sha256", return_value=None),
            patch(f"{mod}.StudentRepository.find_duplicate_face", return_value=None),
            patch(f"{mod}.StudentRepository.has_face_embeddings", return_value=False),
            patch.object(
                StudentRegistrationService,
                "extract_face_embeddings",
                return_value=(vec_192, vec_512, "mbf"),
            ),
            patch(f"{mod}.StudentRepository.create_student", return_value=created_stub) as mock_create,
        ):
            res = StudentRegistrationService.register_student(
                {"student_id": "SV_CL2_U01", "full_name": "Nguyễn Văn Hợp Lệ"},
                photo,
            )

        assert res is created_stub
        saved_payload = mock_create.call_args.args[0]
        assert len(saved_payload["face_embedding"]) == 192
        assert len(saved_payload["face_embedding_512"]) == 512
        assert saved_payload["face_embedding_512_model"] == "mbf"
        assert saved_payload["photo_sha256"] and len(saved_payload["photo_sha256"]) == 64
        assert (tmp_path / saved_payload["photo_path"]).exists()

    @pytest.mark.parametrize(
        "bad_bytes,filename",
        [
            (b"", "empty.jpg"),
            (b"this is plain text not an image", "fake.jpg"),
            (b"\x89PNG\r\n\x1a\ncorrupted_bytes", "broken.png"),
        ],
    )
    def test_u02_register_student_rejects_corrupted_or_empty_image(self, bad_bytes, filename):
        """Ảnh rỗng / file text giả đuôi ảnh / ảnh hỏng -> ném PhotoValidationError, không lưu DB."""
        photo = _make_file_storage(bad_bytes, filename=filename)
        with pytest.raises(PhotoValidationError):
            StudentRegistrationService.register_student(
                {"student_id": "SV_CL2_BADIMG", "full_name": "Nguyễn Văn Ảnh Lỗi"},
                photo,
            )

    @pytest.mark.parametrize(
        "face_exc",
        [
            NoFaceDetectedError("Không phát hiện khuôn mặt trong ảnh."),
            MultipleFacesDetectedError("Ảnh chứa nhiều hơn một khuôn mặt."),
            ClientUnavailableError("Face Service không phản hồi."),
            FaceServiceTimeoutError("Face Service timeout."),
            FaceServiceModelMismatchError("Face Service trả sai model."),
        ],
    )
    def test_u03_register_student_face_service_errors_do_not_save_file_or_db(
        self, tmp_path, monkeypatch, face_exc
    ):
        """Ảnh không mặt / nhiều mặt / Face Service tắt / timeout / dữ liệu lỗi -> không tạo SV và không lưu file rác."""
        monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path))
        photo = _make_file_storage(_make_jpeg_bytes("green"))

        mod = "app.services.student_registration_service"
        with (
            patch(f"{mod}.StudentRepository.get_by_id", return_value=None),
            patch(f"{mod}.StudentRepository.find_by_photo_sha256", return_value=None),
            patch.object(StudentRegistrationService, "extract_face_embeddings", side_effect=face_exc),
            patch(f"{mod}.StudentRepository.create_student") as mock_create,
        ):
            with pytest.raises(type(face_exc)):
                StudentRegistrationService.register_student(
                    {"student_id": "SV_CL2_ERR", "full_name": "Nguyễn Văn Lỗi"},
                    photo,
                )

        mock_create.assert_not_called()
        assert list(tmp_path.iterdir()) == []

    def test_u04_two_students_same_photo_file_blocked_by_sha256(self, tmp_path, monkeypatch):
        """Hai sinh viên sử dụng cùng một file ảnh -> chặn DuplicatePhotoError (FACE_ALREADY_REGISTERED) trước khi gọi AI."""
        monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path))
        photo = _make_file_storage(_make_jpeg_bytes("purple"))
        existing_owner = SimpleNamespace(student_id="SV_OWNER_01")

        mod = "app.services.student_registration_service"
        with (
            patch(f"{mod}.StudentRepository.get_by_id", return_value=None),
            patch(f"{mod}.StudentRepository.find_by_photo_sha256", return_value=existing_owner),
            patch.object(StudentRegistrationService, "extract_face_embeddings") as mock_extract,
            patch(f"{mod}.StudentRepository.create_student") as mock_create,
        ):
            with pytest.raises(DuplicatePhotoError) as exc_info:
                StudentRegistrationService.register_student(
                    {"student_id": "SV_DUP_PHOTO", "full_name": "Trần Văn Trùng Ảnh"},
                    photo,
                )

        assert exc_info.value.code == "FACE_ALREADY_REGISTERED"
        assert exc_info.value.student_id == "SV_OWNER_01"
        mock_extract.assert_not_called()
        mock_create.assert_not_called()

    def test_u05_two_students_different_photos_same_face_blocked_by_vector_512(self, tmp_path, monkeypatch):
        """Hai sinh viên dùng 2 ảnh khác nhau nhưng cùng khuôn mặt -> chặn DuplicateFaceError và không lưu ảnh."""
        monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path))
        photo = _make_file_storage(_make_jpeg_bytes("orange"))
        existing_owner = SimpleNamespace(student_id="SV_FACE_OWNER")

        mod = "app.services.student_registration_service"
        with (
            patch(f"{mod}.StudentRepository.get_by_id", return_value=None),
            patch(f"{mod}.StudentRepository.find_by_photo_sha256", return_value=None),
            patch.object(
                StudentRegistrationService,
                "extract_face_embeddings",
                return_value=([0.1] * 192, _unit_vec_512(0.0), "mbf"),
            ),
            patch(f"{mod}.StudentRepository.find_duplicate_face", return_value=existing_owner),
            patch(f"{mod}.StudentRepository.create_student") as mock_create,
        ):
            with pytest.raises(DuplicateFaceError) as exc_info:
                StudentRegistrationService.register_student(
                    {"student_id": "SV_DUP_FACE", "full_name": "Lê Thị Trùng Mặt"},
                    photo,
                )

        assert exc_info.value.code == "FACE_ALREADY_REGISTERED"
        assert exc_info.value.student_id == "SV_FACE_OWNER"
        mock_create.assert_not_called()
        assert list(tmp_path.iterdir()) == []

    def test_u06_update_photo_success_updates_512_vector_and_removes_old_file(self, tmp_path, monkeypatch):
        """Cập nhật ảnh hợp lệ -> cập nhật vector 512 mới (mbf), lưu ảnh mới và dọn ảnh cũ."""
        monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path))
        old_name = "1" * 32 + ".jpg"
        old_file = tmp_path / old_name
        old_file.write_bytes(_make_jpeg_bytes("red"))

        old_student = SimpleNamespace(
            student_id="SV_UPD_OK",
            photo_path=old_name,
            face_embedding=[0.1] * 192,
            face_embedding_512=_unit_vec_512(0.5),
            face_embedding_512_model="r50",
        )
        new_vec_512 = _unit_vec_512(0.0)
        new_photo = _make_file_storage(_make_jpeg_bytes("cyan"))

        mod = "app.services.student_registration_service"
        with (
            patch(f"{mod}.StudentRepository.get_by_id", return_value=old_student),
            patch(f"{mod}.StudentRepository.find_by_photo_sha256", return_value=None),
            patch(f"{mod}.StudentRepository.find_duplicate_face", return_value=None),
            patch(f"{mod}.StudentRepository.has_face_embeddings", return_value=False),
            patch.object(
                StudentRegistrationService,
                "extract_face_embeddings",
                return_value=([0.2] * 192, new_vec_512, "mbf"),
            ),
            patch(f"{mod}.StudentRepository.update_student", return_value=old_student) as mock_update,
        ):
            StudentRegistrationService.update_student_photo("SV_UPD_OK", new_photo)

        payload = mock_update.call_args.args[1]
        assert payload["face_embedding_512"] == new_vec_512
        assert payload["face_embedding_512_model"] == "mbf"
        assert (tmp_path / payload["photo_path"]).exists()
        assert not old_file.exists()

    def test_u07_update_photo_rollback_keeps_old_file_and_vector_on_failure(self, tmp_path, monkeypatch):
        """Cập nhật ảnh lỗi DB -> rollback, xóa ảnh mới tạm, giữ nguyên ảnh cũ & vector cũ."""
        monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path))
        old_name = "a" * 32 + ".jpg"
        old_file = tmp_path / old_name
        old_bytes = _make_jpeg_bytes("yellow")
        old_file.write_bytes(old_bytes)

        old_vec = _unit_vec_512(0.3)
        student = SimpleNamespace(
            student_id="SV_UPD_RB",
            photo_path=old_name,
            face_embedding=[0.1] * 192,
            face_embedding_512=old_vec,
            face_embedding_512_model="r50",
        )
        new_photo = _make_file_storage(_make_jpeg_bytes("black"))

        mod = "app.services.student_registration_service"
        with (
            patch(f"{mod}.StudentRepository.get_by_id", return_value=student),
            patch(f"{mod}.StudentRepository.find_by_photo_sha256", return_value=None),
            patch(f"{mod}.StudentRepository.find_duplicate_face", return_value=None),
            patch(f"{mod}.StudentRepository.has_face_embeddings", return_value=False),
            patch.object(
                StudentRegistrationService,
                "extract_face_embeddings",
                return_value=([0.2] * 192, _unit_vec_512(0.0), "mbf"),
            ),
            patch(f"{mod}.StudentRepository.update_student", side_effect=RuntimeError("DB boom")),
            patch(f"{mod}.db.session.rollback") as mock_rb,
        ):
            with pytest.raises(RuntimeError, match="DB boom"):
                StudentRegistrationService.update_student_photo("SV_UPD_RB", new_photo)

        mock_rb.assert_called_once()
        assert old_file.exists() and old_file.read_bytes() == old_bytes
        assert len(list(tmp_path.iterdir())) == 1
        assert student.face_embedding_512 == old_vec
        assert student.face_embedding_512_model == "r50"

    @pytest.mark.parametrize(
        "similarity,expected_matched,expected_status,expected_http",
        [
            (0.3999, False, STATUS_FACE_VERIFICATION_FAILED, 422),
            (0.4000, True, STATUS_MATCHED, 200),
            (0.4001, True, STATUS_MATCHED, 200),
            (0.9500, True, STATUS_MATCHED, 200),
            (0.1000, False, STATUS_FACE_VERIFICATION_FAILED, 422),
        ],
    )
    def test_u08_threshold_boundary_verification_mbf_and_r50(
        self, similarity, expected_matched, expected_status, expected_http
    ):
        """Kiểm thử giá trị biên ngưỡng nhận diện khuôn mặt 0.40 (0.3999 FAIL vs 0.4000 PASS)."""
        stored_vec = _unit_vec_512(0.0)
        query_vec = _vec_with_cosine_similarity(similarity)

        for model_name in ("mbf", "r50"):
            student = SimpleNamespace(
                student_id=f"SV_THR_{model_name}",
                face_embedding_512=stored_vec,
                face_embedding_512_model=model_name,
            )
            outcome = FaceMatchingService.verify_face_with_model(
                student=student,
                image_data={"embedding": query_vec, "model": model_name, "dim": 512},
                threshold=0.40,
            )
            assert outcome.matched is expected_matched, (
                f"model={model_name}, sim={similarity}: expected matched={expected_matched}, got {outcome}"
            )
            assert outcome.status == expected_status
            assert outcome.http_status == expected_http
            assert outcome.model == model_name

    def test_u09_verify_face_rejects_unregistered_missing_model_and_cross_model(self):
        """Sinh viên chưa có vector 512 / thiếu nhãn model / lệch model (mbf vs r50) đều phải bị từ chối 422."""
        query_mbf = {"embedding": _unit_vec_512(0.0), "model": "mbf", "dim": 512}
        query_r50 = {"embedding": _unit_vec_512(0.0), "model": "r50", "dim": 512}

        stu_no_vec = SimpleNamespace(
            student_id="SV_NO_VEC", face_embedding_512=None, face_embedding_512_model=None
        )
        out1 = FaceMatchingService.verify_face_with_model(stu_no_vec, query_mbf)
        assert out1.matched is False and out1.status == STATUS_MISSING_VECTOR_512 and out1.http_status == 422

        stu_no_model = SimpleNamespace(
            student_id="SV_NO_MOD", face_embedding_512=_unit_vec_512(0.0), face_embedding_512_model=None
        )
        out2 = FaceMatchingService.verify_face_with_model(stu_no_model, query_mbf)
        assert out2.matched is False and out2.status == STATUS_MISSING_MODEL_512 and out2.http_status == 422

        stu_mbf = SimpleNamespace(
            student_id="SV_MBF", face_embedding_512=_unit_vec_512(0.0), face_embedding_512_model="mbf"
        )
        out3 = FaceMatchingService.verify_face_with_model(stu_mbf, query_r50)
        assert out3.matched is False and out3.status == STATUS_MODEL_MISMATCH and out3.http_status == 422

    @pytest.mark.parametrize(
        "client_exc,expected_exc",
        [
            (ClientUnavailableError("Service down"), FaceServiceUnavailableError),
            (FaceServiceTimeoutError("Timeout 15s"), FaceServiceUnavailableError),
            (NoFaceDetectedError("No face"), FaceNotDetectedError),
            (MultipleFacesDetectedError("2 faces"), MultipleFacesDetectedError),
            (FaceServiceModelMismatchError("Wrong model"), FaceServiceUnavailableError),
        ],
    )
    def test_u10_verify_face_with_image_handles_face_service_failures(self, client_exc, expected_exc):
        """Face Service tắt / timeout / không có mặt / nhiều mặt / sai model khi điểm danh -> ném lỗi chuẩn."""
        student = SimpleNamespace(
            student_id="SV_FS_ERR",
            face_embedding_512=_unit_vec_512(0.0),
            face_embedding_512_model="mbf",
        )
        fake_client = Mock()
        fake_client.extract_embeddings.side_effect = client_exc

        with pytest.raises(expected_exc):
            FaceMatchingService.verify_face_with_model(
                student=student,
                image_data=_make_jpeg_bytes("gray"),
                face_service_client=fake_client,
            )


# ============================================================================
# PHẦN 2: API INTEGRATION TESTS TRÊN SERVER DOCKER (STT 9–14)
# ============================================================================

@pytest.fixture(scope="module")
def super_headers(api, v1):
    r = api.post(f"{v1}/auth/login", json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD}, timeout=10)
    if r.status_code != 200:
        pytest.skip(f"Không đăng nhập được Super Admin {SUPER_EMAIL}: HTTP {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def gv_headers(api, v1):
    r = api.post(f"{v1}/auth/login", json={"email": GV_EMAIL, "password": GV_PASSWORD}, timeout=10)
    if r.status_code != 200:
        pytest.skip(f"Không đăng nhập được Giảng viên {GV_EMAIL}: HTTP {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def gv_admin_id(api, v1, gv_headers):
    r = api.get(f"{v1}/auth/me", headers=gv_headers, timeout=10)
    assert r.status_code == 200
    body = r.json()
    return (body.get("admin") or body).get("admin_id")


@pytest.fixture(scope="module")
def cluster2_env(api, v1, super_headers, gv_admin_id):
    """
    Khởi tạo dữ liệu cô lập cho Cụm 2:
    - subject_gv: môn do Giảng viên phụ trách
    - subject_other: môn do SUPER_ADMIN phụ trách (ngoài phạm vi Giảng viên)
    - student_gv: SV đã ghi danh 'Enrolled' vào subject_gv
    - student_other: SV chỉ ghi danh vào subject_other (ngoài phạm vi Giảng viên)
    - student_dropped: SV có enrollment trạng thái 'Dropped' trong subject_gv
    """
    suffix = uuid.uuid4().hex[:6].upper()
    subject_gv = f"MH_CL2_GV_{suffix}"
    subject_other = f"MH_CL2_OT_{suffix}"
    student_gv = f"SV_CL2_GV_{suffix}"
    student_other = f"SV_CL2_OT_{suffix}"
    student_dropped = f"SV_CL2_DR_{suffix}"
    student_unenrolled = f"SV_CL2_UN_{suffix}"

    r_me_super = api.get(f"{v1}/auth/me", headers=super_headers, timeout=10)
    super_admin_id = (r_me_super.json().get("admin") or r_me_super.json()).get("admin_id")

    for sid, name, instr in (
        (subject_gv, f"Môn Cụm 2 GV {suffix}", gv_admin_id),
        (subject_other, f"Môn Cụm 2 Khác {suffix}", super_admin_id),
    ):
        r = api.post(
            f"{v1}/subjects",
            headers=super_headers,
            json={"subject_id": sid, "subject_name": name, "instructor_id": instr},
            timeout=10,
        )
        assert r.status_code in (200, 201), f"Tạo môn {sid} lỗi: {r.status_code} {r.text}"

    for stid, fname, subj in (
        (student_gv, "Nguyễn Thị Thanh Thùy", subject_gv),
        (student_other, "Trần Văn Ngoài Lớp", subject_other),
        (student_dropped, "Phạm Văn Đã Hủy", None),
        (student_unenrolled, "Lê Thị Chưa Ghi Danh", None),
    ):
        payload = {
            "student_id": stid,
            "full_name": fname,
            "email": f"{stid.lower()}@hkdn.edu.vn",
            "phone": "0912345678",
        }
        if subj:
            payload["subject_id"] = subj
        r = api.post(f"{v1}/students", headers=super_headers, json=payload, timeout=10)
        assert r.status_code in (200, 201), f"Tạo SV {stid} lỗi: {r.status_code} {r.text}"

    # Ghi danh student_dropped với trạng thái Dropped qua sync/push
    r_drop = api.post(
        f"{v1}/sync/push",
        headers=super_headers,
        json={
            "enrollments": [
                {
                    "student_id": student_dropped,
                    "subject_id": subject_gv,
                    "enrollment_status": "Dropped",
                    "uuid": str(uuid.uuid4()),
                    "updated_at": "2026-12-12T06:00:00Z",
                }
            ]
        },
        timeout=10,
    )
    assert r_drop.status_code == 200, r_drop.text

    env = {
        "suffix": suffix,
        "subject_gv": subject_gv,
        "subject_other": subject_other,
        "student_gv": student_gv,
        "student_other": student_other,
        "student_dropped": student_dropped,
        "student_unenrolled": student_unenrolled,
    }
    yield env

    # Dọn dữ liệu test sau module
    for stid in (student_gv, student_other, student_dropped, student_unenrolled):
        api.delete(f"{v1}/students/{stid}", headers=super_headers, timeout=10)
    for sid in (subject_gv, subject_other):
        api.delete(f"{v1}/subjects/{sid}", headers=super_headers, timeout=10)


# ---------------------------------------------------------------------------
# API 9: GET /api/v1/students
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api09_list_students_requires_auth(api, v1):
    assert api.get(f"{v1}/students", timeout=10).status_code == 401
    assert api.get(
        f"{v1}/students", headers={"Authorization": "Bearer invalid.jwt.token"}, timeout=10
    ).status_code == 401


@pytest.mark.api
def test_api09_list_students_search_pagination_sort_and_no_sensitive_fields(
    api, v1, super_headers, cluster2_env
):
    sid = cluster2_env["student_gv"]
    r = api.get(f"{v1}/students", headers=super_headers, params={"q": sid, "limit": 10, "offset": 0}, timeout=10)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body.get("items", [])
    assert any(i.get("student_id") == sid for i in items)
    for item in items:
        for field in SENSITIVE_FIELDS:
            assert field not in item, f"GET /students làm lộ trường nhạy cảm '{field}'"

    # Tìm kiếm bằng chuỗi tiếng Việt có dấu
    r_vn = api.get(f"{v1}/students", headers=super_headers, params={"q": "Thanh Thùy"}, timeout=10)
    assert r_vn.status_code == 200
    assert any(i.get("student_id") == sid for i in r_vn.json().get("items", []))

    # Thử SQL Injection trong tham số q -> không được văng 500
    r_sqli = api.get(f"{v1}/students", headers=super_headers, params={"q": "' OR '1'='1"}, timeout=10)
    assert r_sqli.status_code == 200

    # Phân trang biên không hợp lệ -> 400 hoặc 422
    for bad_params in ({"limit": 0}, {"limit": -5}, {"limit": "abc"}, {"offset": -1}):
        r_bad = api.get(f"{v1}/students", headers=super_headers, params=bad_params, timeout=10)
        assert r_bad.status_code in (400, 422), f"params={bad_params} trả {r_bad.status_code}"


@pytest.mark.api
def test_api09_list_students_rbac_lecturer_scope(api, v1, gv_headers, cluster2_env):
    """Giảng viên chỉ thấy sinh viên thuộc lớp mình phụ trách, không thấy sinh viên lớp khác."""
    r_own = api.get(
        f"{v1}/students", headers=gv_headers, params={"q": cluster2_env["student_gv"]}, timeout=10
    )
    assert r_own.status_code == 200
    assert any(i.get("student_id") == cluster2_env["student_gv"] for i in r_own.json().get("items", []))

    r_other = api.get(
        f"{v1}/students", headers=gv_headers, params={"q": cluster2_env["student_other"]}, timeout=10
    )
    assert r_other.status_code == 200
    assert not any(i.get("student_id") == cluster2_env["student_other"] for i in r_other.json().get("items", []))


# ---------------------------------------------------------------------------
# API 10: POST /api/v1/students
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api10_create_student_auth_conflict_and_validation(api, v1, super_headers, gv_headers, cluster2_env):
    # Không có token -> 401
    assert api.post(f"{v1}/students", json={"student_id": "SV_NOAUTH", "full_name": "Test"}, timeout=10).status_code == 401

    # Trùng student_id -> 409
    r_dup = api.post(
        f"{v1}/students",
        headers=super_headers,
        json={"student_id": cluster2_env["student_gv"], "full_name": "Nguyễn Trùng Mã"},
        timeout=10,
    )
    assert r_dup.status_code == 409

    # Thiếu trường bắt buộc / sai kiểu / sai định dạng -> 422
    for bad_body in (
        {"full_name": "Thiếu Mã"},
        {"student_id": f"SV_MISS_{uuid.uuid4().hex[:5]}"},
        {"student_id": 12345, "full_name": "Sai Kiểu ID"},
        {"student_id": f"SV_NM_{uuid.uuid4().hex[:5]}", "full_name": "Ten @#$ 123"},
        {"student_id": f"SV_PH_{uuid.uuid4().hex[:5]}", "full_name": "Nguyễn Văn An", "phone": "0988abc123"},
        {"student_id": f"SV_EM_{uuid.uuid4().hex[:5]}", "full_name": "Nguyễn Văn An", "email": "sai-email@"},
    ):
        r_bad = api.post(f"{v1}/students", headers=super_headers, json=bad_body, timeout=10)
        assert r_bad.status_code == 422, f"body={bad_body} trả {r_bad.status_code}: {r_bad.text}"

    # Giảng viên tạo SV nhưng thiếu subject_id -> 422
    r_gv_nosub = api.post(
        f"{v1}/students",
        headers=gv_headers,
        json={"student_id": f"SV_GVNS_{uuid.uuid4().hex[:5]}", "full_name": "Nguyễn Văn Thiếu Môn"},
        timeout=10,
    )
    assert r_gv_nosub.status_code == 422

    # Giảng viên tạo SV vào môn người khác -> 403
    r_gv_forbid = api.post(
        f"{v1}/students",
        headers=gv_headers,
        json={
            "student_id": f"SV_GVFB_{uuid.uuid4().hex[:5]}",
            "full_name": "Nguyễn Văn Sai Quyền",
            "subject_id": cluster2_env["subject_other"],
        },
        timeout=10,
    )
    assert r_gv_forbid.status_code == 403


@pytest.mark.api
def test_api10_create_student_multipart_rejects_corrupt_or_missing_photo(api, v1, super_headers):
    """Đăng ký multipart với file ảnh hỏng hoặc thiếu file photo -> 400 INVALID_PHOTO."""
    sid = f"SV_MPBAD_{uuid.uuid4().hex[:6].upper()}"
    r_fake = api.post(
        f"{v1}/students",
        headers=super_headers,
        data={"student_id": sid, "full_name": "Nguyễn Ảnh Giả"},
        files={"photo": ("fake.jpg", io.BytesIO(b"not-an-image"), "image/jpeg")},
        timeout=10,
    )
    assert r_fake.status_code == 400, f"Kỳ vọng 400 cho ảnh giả, nhận {r_fake.status_code}: {r_fake.text}"
    assert _error_code(r_fake.json()) == "INVALID_PHOTO"

    # Kiểm tra chắc chắn SV không bị tạo rác trong DB
    assert api.get(f"{v1}/students/{sid}", headers=super_headers, timeout=10).status_code == 404


# ---------------------------------------------------------------------------
# API 11: GET /api/v1/students/{student_id}
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api11_get_student_detail_auth_rbac_and_sensitive_fields(
    api, v1, super_headers, gv_headers, cluster2_env
):
    sid_gv = cluster2_env["student_gv"]
    sid_other = cluster2_env["student_other"]

    # Không có token -> 401
    assert api.get(f"{v1}/students/{sid_gv}", timeout=10).status_code == 401

    # Không tồn tại -> 404
    assert api.get(f"{v1}/students/SV_KHONG_TON_TAI_999", headers=super_headers, timeout=10).status_code == 404

    # Giảng viên xem SV lớp mình -> 200 và KHÔNG lộ trường nhạy cảm
    r_gv = api.get(f"{v1}/students/{sid_gv}", headers=gv_headers, timeout=10)
    assert r_gv.status_code == 200
    stu = r_gv.json().get("student", {})
    assert stu.get("student_id") == sid_gv
    for field in SENSITIVE_FIELDS:
        assert field not in stu, f"GET /students/{{id}} lộ trường nhạy cảm '{field}'"

    # Giảng viên xem SV lớp khác -> 403
    assert api.get(f"{v1}/students/{sid_other}", headers=gv_headers, timeout=10).status_code == 403

    # Super Admin xem mọi SV -> 200
    assert api.get(f"{v1}/students/{sid_other}", headers=super_headers, timeout=10).status_code == 200


# ---------------------------------------------------------------------------
# API 12: PUT /api/v1/students/{student_id}
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api12_update_student_crud_validation_rbac_and_protected_fields(
    api, v1, super_headers, gv_headers, cluster2_env
):
    sid_gv = cluster2_env["student_gv"]
    sid_other = cluster2_env["student_other"]

    # Không token -> 401
    assert api.put(f"{v1}/students/{sid_gv}", json={"full_name": "Test"}, timeout=10).status_code == 401

    # SV không tồn tại -> 404
    assert api.put(
        f"{v1}/students/SV_NOT_FOUND_999", headers=super_headers, json={"full_name": "Test"}, timeout=10
    ).status_code == 404

    # Giảng viên sửa SV lớp khác -> 403
    assert api.put(
        f"{v1}/students/{sid_other}", headers=gv_headers, json={"full_name": "Không Được Sửa"}, timeout=10
    ).status_code == 403

    # Chặn sửa trực tiếp các trường ảnh/vector qua JSON -> 400
    for bad_field in ("photo_path", "face_embedding", "face_embedding_512", "photo_sha256"):
        r_prot = api.put(
            f"{v1}/students/{sid_gv}",
            headers=super_headers,
            json={bad_field: "hack"},
            timeout=10,
        )
        assert r_prot.status_code == 400, f"Cho phép sửa trực tiếp '{bad_field}' qua JSON!"

    # Sai dữ liệu Họ tên / Email / SĐT -> 422
    assert api.put(f"{v1}/students/{sid_gv}", headers=gv_headers, json={"phone": "abc123"}, timeout=10).status_code == 422
    assert api.put(f"{v1}/students/{sid_gv}", headers=gv_headers, json={"email": "bad@"}, timeout=10).status_code == 422
    assert api.put(f"{v1}/students/{sid_gv}", headers=gv_headers, json={"full_name": "A@#123"}, timeout=10).status_code == 422

    # Cập nhật ảnh multipart bằng file lỗi -> 400 INVALID_PHOTO
    r_bad_img = api.put(
        f"{v1}/students/{sid_gv}",
        headers=gv_headers,
        files={"photo": ("bad.jpg", io.BytesIO(b"corrupt"), "image/jpeg")},
        timeout=10,
    )
    assert r_bad_img.status_code == 400
    assert _error_code(r_bad_img.json()) == "INVALID_PHOTO"

    # Cập nhật thông tin hợp lệ bởi Giảng viên phụ trách -> 200
    r_ok = api.put(
        f"{v1}/students/{sid_gv}",
        headers=gv_headers,
        json={"full_name": "Nguyễn Thị Thanh Thùy Updated", "phone": "0909888777"},
        timeout=10,
    )
    assert r_ok.status_code == 200
    assert r_ok.json().get("student", {}).get("phone") == "0909888777"


# ---------------------------------------------------------------------------
# API 13: DELETE /api/v1/students/{student_id}
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api13_delete_student_soft_delete_and_rbac(api, v1, super_headers, gv_headers, cluster2_env):
    sid_del = f"SV_DEL_{uuid.uuid4().hex[:6].upper()}"
    r_new = api.post(
        f"{v1}/students",
        headers=super_headers,
        json={
            "student_id": sid_del,
            "full_name": "Trần Văn Xóa Mềm",
            "subject_id": cluster2_env["subject_other"],
        },
        timeout=10,
    )
    assert r_new.status_code == 201

    # Không token -> 401
    assert api.delete(f"{v1}/students/{sid_del}", timeout=10).status_code == 401

    # Giảng viên xóa SV lớp khác -> 403
    assert api.delete(f"{v1}/students/{sid_del}", headers=gv_headers, timeout=10).status_code == 403

    # Super Admin xóa mềm -> 200
    r_del = api.delete(f"{v1}/students/{sid_del}", headers=super_headers, timeout=10)
    assert r_del.status_code == 200

    # Sau khi xóa mềm: GET / PUT / DELETE lần 2 đều 404
    assert api.get(f"{v1}/students/{sid_del}", headers=super_headers, timeout=10).status_code == 404
    assert api.put(f"{v1}/students/{sid_del}", headers=super_headers, json={"full_name": "Test"}, timeout=10).status_code == 404
    assert api.delete(f"{v1}/students/{sid_del}", headers=super_headers, timeout=10).status_code == 404


# ---------------------------------------------------------------------------
# API 14: POST /api/v1/attendance/face
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api14_attendance_face_validation_rbac_and_enrollment_guards(
    api, v1, super_headers, gv_headers, cluster2_env
):
    subj_gv = cluster2_env["subject_gv"]
    subj_other = cluster2_env["subject_other"]
    stu_gv = cluster2_env["student_gv"]
    img = _make_jpeg_bytes("blue")

    # Không token -> 401
    assert api.post(
        f"{v1}/attendance/face",
        data={"student_id": stu_gv, "subject_id": subj_gv},
        files={"image": ("face.jpg", io.BytesIO(img), "image/jpeg")},
        timeout=10,
    ).status_code == 401

    # Thiếu file ảnh -> 422 MISSING_IMAGE
    r_no_img = api.post(
        f"{v1}/attendance/face",
        headers=gv_headers,
        data={"student_id": stu_gv, "subject_id": subj_gv},
        timeout=10,
    )
    assert r_no_img.status_code == 422 and _error_code(r_no_img.json()) == "MISSING_IMAGE"

    # Sinh viên không tồn tại -> 404
    r_no_stu = api.post(
        f"{v1}/attendance/face",
        headers=gv_headers,
        data={"student_id": "SV_GHOST_999", "subject_id": subj_gv},
        files={"image": ("face.jpg", io.BytesIO(img), "image/jpeg")},
        timeout=10,
    )
    assert r_no_stu.status_code == 404

    # Giảng viên điểm danh môn không phụ trách -> 403
    r_forbid = api.post(
        f"{v1}/attendance/face",
        headers=gv_headers,
        data={"student_id": cluster2_env["student_other"], "subject_id": subj_other},
        files={"image": ("face.jpg", io.BytesIO(img), "image/jpeg")},
        timeout=10,
    )
    assert r_forbid.status_code == 403

    # Sinh viên chưa ghi danh vào môn -> 422 STUDENT_NOT_ENROLLED
    r_unenr = api.post(
        f"{v1}/attendance/face",
        headers=gv_headers,
        data={"student_id": cluster2_env["student_unenrolled"], "subject_id": subj_gv},
        files={"image": ("face.jpg", io.BytesIO(img), "image/jpeg")},
        timeout=10,
    )
    assert r_unenr.status_code == 422 and _error_code(r_unenr.json()) == "STUDENT_NOT_ENROLLED"

    # Sinh viên có bản ghi enrollment nhưng trạng thái Dropped (không phải Enrolled) -> 422 STUDENT_NOT_ENROLLED
    r_drop = api.post(
        f"{v1}/attendance/face",
        headers=gv_headers,
        data={"student_id": cluster2_env["student_dropped"], "subject_id": subj_gv},
        files={"image": ("face.jpg", io.BytesIO(img), "image/jpeg")},
        timeout=10,
    )
    assert r_drop.status_code == 422 and _error_code(r_drop.json()) == "STUDENT_NOT_ENROLLED"

    # Sinh viên chưa đăng ký vector 512 (không dùng mock header) -> 422 MISSING_VECTOR_512
    r_novec = api.post(
        f"{v1}/attendance/face",
        headers=gv_headers,
        data={"student_id": stu_gv, "subject_id": subj_gv},
        files={"image": ("face.jpg", io.BytesIO(img), "image/jpeg")},
        timeout=15,
    )
    assert r_novec.status_code == 422 and _error_code(r_novec.json()) == "MISSING_VECTOR_512"


@pytest.mark.api
def test_api14_attendance_face_match_fail_service_error_and_threshold_boundaries(
    api, v1, gv_headers, cluster2_env
):
    """
    Kiểm thử giá trị biên ngưỡng 0.40 & lỗi dịch vụ qua Flask test_client + FaceMatchingService._mock_handler
    (không dùng header HTTP X-Mock-Face-Matching đã bị loại bỏ theo BUG-FACE-01):
    - Dưới biên 0.3999 -> 422 FACE_VERIFICATION_FAILED & KHÔNG lưu DB
    - Đúng biên 0.4000 -> 201 Created & lưu DB
    - Trùng UUID -> 200 already_exists (idempotency)
    - Face Service lỗi -> 503 & KHÔNG lưu DB
    - Không phát hiện mặt -> 422 FACE_NOT_DETECTED & KHÔNG lưu DB
    """
    from app import create_app
    from app.services.face_matching_service import FaceVerifyOutcome, is_match

    subj_gv = cluster2_env["subject_gv"]
    stu_gv = cluster2_env["student_gv"]
    img = _make_jpeg_bytes("blue")

    def _has_checkin_uuid(target_uuid: str) -> bool:
        r_list = api.get(
            f"{v1}/attendance",
            headers=gv_headers,
            params={"subject_id": subj_gv, "student_id": stu_gv, "limit": 200},
            timeout=10,
        )
        assert r_list.status_code == 200
        return any(i.get("uuid") == target_uuid for i in r_list.json().get("items", []))

    def _set_score_mock(score_val: float):
        def _handler(_stu, _img):
            ok = is_match(score_val, 0.40, model="r50")
            return FaceVerifyOutcome(
                matched=ok,
                score=score_val,
                threshold=0.40,
                model="r50",
                status=STATUS_MATCHED if ok else STATUS_FACE_VERIFICATION_FAILED,
                http_status=200 if ok else 422,
                message="OK" if ok else "Khuôn mặt không khớp.",
            )
        FaceMatchingService.set_mock_handler(_handler)

    app = create_app()
    app.config["TESTING"] = True
    try:
        with app.test_client() as client:
            # 1. Sát biên dưới (0.3999 < 0.40) -> FAIL 422 & không lưu DB
            _set_score_mock(0.3999)
            u_below = str(uuid.uuid4())
            r_below = client.post(
                "/api/v1/attendance/face",
                headers=gv_headers,
                data={
                    "student_id": stu_gv,
                    "subject_id": subj_gv,
                    "uuid": u_below,
                    "image": (io.BytesIO(img), "face.jpg"),
                },
                content_type="multipart/form-data",
            )
            assert r_below.status_code == 422 and _error_code(r_below.get_json()) == "FACE_VERIFICATION_FAILED"
            assert not _has_checkin_uuid(u_below), "LỖI: Lưu điểm danh dù score 0.3999 < ngưỡng 0.40!"

            # 2. Đúng biên (0.4000 == 0.40) -> PASS 201 & lưu DB
            _set_score_mock(0.4000)
            u_exact = str(uuid.uuid4())
            r_exact = client.post(
                "/api/v1/attendance/face",
                headers=gv_headers,
                data={
                    "student_id": stu_gv,
                    "subject_id": subj_gv,
                    "uuid": u_exact,
                    "image": (io.BytesIO(img), "face.jpg"),
                },
                content_type="multipart/form-data",
            )
            assert r_exact.status_code == 201, f"Đúng biên 0.4000 phải PASS 201, nhận {r_exact.status_code}: {r_exact.get_data(as_text=True)}"
            assert r_exact.get_json().get("created") is True
            assert _has_checkin_uuid(u_exact)

            # 3. Gửi lại cùng UUID -> idempotency 200 created=False
            _set_score_mock(0.95)
            r_dup = client.post(
                "/api/v1/attendance/face",
                headers=gv_headers,
                data={
                    "student_id": stu_gv,
                    "subject_id": subj_gv,
                    "uuid": u_exact,
                    "image": (io.BytesIO(img), "face.jpg"),
                },
                content_type="multipart/form-data",
            )
            assert r_dup.status_code == 200 and r_dup.get_json().get("created") is False

            # 4. Face Service lỗi -> 503 & không lưu DB
            def _raise_service_err(_stu, _img):
                raise FaceServiceUnavailableError("Face Service tạm ngưng.")

            FaceMatchingService.set_mock_handler(_raise_service_err)
            u_err = str(uuid.uuid4())
            r_err = client.post(
                "/api/v1/attendance/face",
                headers=gv_headers,
                data={
                    "student_id": stu_gv,
                    "subject_id": subj_gv,
                    "uuid": u_err,
                    "image": (io.BytesIO(img), "face.jpg"),
                },
                content_type="multipart/form-data",
            )
            assert r_err.status_code == 503 and _error_code(r_err.get_json()) == "FACE_SERVICE_ERROR"
            assert not _has_checkin_uuid(u_err), "LỖI: Lưu điểm danh dù Face Service trả 503!"

            # 5. Ảnh không phát hiện khuôn mặt -> 422 FACE_NOT_DETECTED & không lưu DB
            def _raise_not_detected(_stu, _img):
                raise FaceNotDetectedError("Không phát hiện được khuôn mặt trong ảnh.")

            FaceMatchingService.set_mock_handler(_raise_not_detected)
            u_nof = str(uuid.uuid4())
            r_nof = client.post(
                "/api/v1/attendance/face",
                headers=gv_headers,
                data={
                    "student_id": stu_gv,
                    "subject_id": subj_gv,
                    "uuid": u_nof,
                    "image": (io.BytesIO(img), "face.jpg"),
                },
                content_type="multipart/form-data",
            )
            assert r_nof.status_code == 422 and _error_code(r_nof.get_json()) == "FACE_NOT_DETECTED"
            assert not _has_checkin_uuid(u_nof), "LỖI: Lưu điểm danh dù ảnh không phát hiện khuôn mặt!"
    finally:
        FaceMatchingService.reset_mock_handler()


# ---------------------------------------------------------------------------
# PHẦN MỞ RỘNG: PHÁT HIỆN BUG BẢO MẬT THẬT TRÊN SOURCE HIỆN TẠI (CỤM 2)
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_bug_cl2_01_post_and_put_student_should_not_leak_sensitive_fields(api, v1, super_headers):
    """
    [BUG-CL2-01] Kiểm tra bảo mật mở rộng: POST /students và PUT /students/{id}
    KHÔNG được trả về checkin_password, face_embedding, face_embedding_512 (giống BUG-STU-SUB-003).
    """
    sid = f"SV_LEAK_{uuid.uuid4().hex[:6].upper()}"
    try:
        r_post = api.post(
            f"{v1}/students",
            headers=super_headers,
            json={"student_id": sid, "full_name": "Nguyễn Kiểm Tra Bảo Mật"},
            timeout=10,
        )
        assert r_post.status_code == 201
        post_stu = r_post.json().get("student", {})
        leaked_post = [f for f in SENSITIVE_FIELDS if f in post_stu]

        r_put = api.put(
            f"{v1}/students/{sid}",
            headers=super_headers,
            json={"full_name": "Nguyễn Kiểm Tra Cập Nhật"},
            timeout=10,
        )
        assert r_put.status_code == 200
        put_stu = r_put.json().get("student", {})
        leaked_put = [f for f in SENSITIVE_FIELDS if f in put_stu]

        assert not leaked_post and not leaked_put, (
            f"[BUG-CL2-01 PHÁT HIỆN] Response còn lộ trường nhạy cảm do gọi to_dict() thay vì to_public_dict(): "
            f"POST={leaked_post}, PUT={leaked_put}"
        )
    finally:
        api.delete(f"{v1}/students/{sid}", headers=super_headers, timeout=10)


@pytest.mark.api
def test_bug_cl2_02_put_student_json_should_block_face_embedding_512_model(api, v1, super_headers, cluster2_env):
    """
    [BUG-CL2-02] Kiểm tra bảo mật mở rộng: PUT /students/{id} (JSON) phải chặn client tự sửa
    'face_embedding_512_model' giống như đã chặn 'face_embedding_512'.
    """
    r = api.put(
        f"{v1}/students/{cluster2_env['student_gv']}",
        headers=super_headers,
        json={"face_embedding_512_model": "r50"},
        timeout=10,
    )
    assert r.status_code in (400, 422), (
        f"[BUG-CL2-02 PHÁT HIỆN] PUT /students/{{id}} JSON chấp nhận 'face_embedding_512_model' "
        f"(trả HTTP {r.status_code} thay vì 400/422) do thiếu trong protected_fields!"
    )
