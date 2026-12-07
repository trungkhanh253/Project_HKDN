<<<<<<< HEAD
import uuid
import io
import base64
import hashlib
import pytest
from PIL import Image

pytestmark = pytest.mark.api


=======
"""
Bộ kiểm thử Task 16, 17, 18 (TV6 - Đồng bộ Server MBF 512D + Model Identity + Avatar):
- Phần 1 (Unit Tests): Chạy nhanh không cần Docker/DB, kiểm tra toàn bộ logic SyncRepository.
- Phần 2 (API Integration Tests - @pytest.mark.api): Chạy trên Docker hkdn_api thật.

Blocker ghi nhận (Task 18):
App Android phiên bản MBF 512D từ Nhóm 3 -> Nhóm 2 hiện chưa bàn giao;
khi có app chính thức sẽ phối hợp TV7 chạy thêm E2E 2 thiết bị A -> Server -> B.
"""
import base64
import hashlib
import io
import math
import types
import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.repositories.sync_repository import SyncRepository
from app.services.face_service_client import (
    FaceServiceModelMismatchError,
    FaceServiceTimeoutError,
    FaceServiceUnavailableError,
)
from app.services.student_registration_service import (
    DuplicateFaceError,
    DuplicatePhotoError,
)


def _unit_vec(dim: int, offset: float = 0.01) -> list:
    raw = [math.sin((i + 1) * 0.13 + offset) for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [round(x / norm, 6) for x in raw]


def _make_jpeg_bytes(width: int = 120, height: int = 120, color: str = "blue") -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="JPEG")
    return buf.getvalue()


class _FakeStudentRow:
    __tablename__ = "students"

    def __init__(self, student_id="SV001", **kwargs):
        self.student_id = student_id
        self.full_name = kwargs.get("full_name", "Nguyen Van A")
        self.email = kwargs.get("email")
        self.phone = kwargs.get("phone")
        self.photo_path = kwargs.get("photo_path")
        self.photo_sha256 = kwargs.get("photo_sha256")
        self.checkin_password = kwargs.get("checkin_password")
        self.face_embedding = kwargs.get("face_embedding")
        self.face_embedding_512 = kwargs.get("face_embedding_512")
        self.face_embedding_512_model = kwargs.get("face_embedding_512_model")
        self.uuid = kwargs.get("uuid", str(uuid.uuid4()))
        self.updated_at = kwargs.get("updated_at")
        self.deleted_at = kwargs.get("deleted_at")
        self.seq = kwargs.get("seq", 1)

    def to_dict(self):
        return {
            "student_id": self.student_id,
            "full_name": self.full_name,
            "email": self.email,
            "phone": self.phone,
            "photo_path": self.photo_path,
            "checkin_password": self.checkin_password,
            "face_embedding": self.face_embedding,
            "face_embedding_512": self.face_embedding_512,
            "face_embedding_512_model": self.face_embedding_512_model,
            "uuid": self.uuid,
            "updated_at": self.updated_at,
            "deleted_at": self.deleted_at,
            "seq": self.seq,
        }


# ============================================================================
# PHẦN 1: UNIT TESTS (Logic Task 16, 17, 18 - không cần Docker)
# ============================================================================

def test_unit_push_offline_photo_saves_mbf_model_and_192():
    """Task 17: Push ảnh offline gọi FaceServiceClient(model='mbf', include_192=True) và lưu đủ MBF + model + sha256."""
    raw_img = b"normalized_jpeg_bytes_valid_content" * 10
    photo_b64 = base64.b64encode(raw_img).decode("ascii")
    expected_sha = hashlib.sha256(raw_img).hexdigest()
    mbf_512 = _unit_vec(512, 0.2)
    vec_192 = _unit_vec(192, 0.3)

    fake_client = MagicMock()
    fake_client.mock = False
    fake_client.extract_embeddings.return_value = {
        "model": "mbf",
        "dim": 512,
        "embedding": mbf_512,
        "dim_192": 192,
        "embedding_192": vec_192,
        "detector": "retinaface",
    }

    student = _FakeStudentRow(student_id="SV_OFFLINE_1")

    with (
        patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=expected_sha),
        patch("app.services.student_photo_service.StudentPhotoService.save_photo_from_bytes", return_value="saved_mbf.jpg") as mock_save,
        patch.object(SyncRepository, "_ensure_photo_not_duplicate") as mock_dup_photo,
        patch.object(SyncRepository, "_ensure_face_not_duplicate_same_model") as mock_dup_face,
        patch("app.services.face_service_client.get_face_service_client", return_value=fake_client),
    ):
        SyncRepository._apply_fields(
            "students",
            student,
            {
                "student_id": "SV_OFFLINE_1",
                "full_name": "Sinh Vien Offline",
                "photo_base64": photo_b64,
                # Cố tình gửi kèm 512/model giả từ client -> phải bị bỏ qua
                "face_embedding_512": [0.99] * 512,
                "face_embedding_512_model": "r50",
            },
            is_new=True,
        )

    mock_dup_photo.assert_called_once_with(expected_sha, exclude_student_id="SV_OFFLINE_1")
    fake_client.extract_embeddings.assert_called_once_with(
        raw_img,
        filename="SV_OFFLINE_1.jpg",
        model="mbf",
        include_192=True,
    )
    mock_dup_face.assert_called_once_with(mbf_512, "mbf", exclude_student_id="SV_OFFLINE_1")
    mock_save.assert_called_once_with(raw_img)

    assert student.photo_path == "saved_mbf.jpg"
    assert student.photo_sha256 == expected_sha
    assert student.face_embedding_512 == mbf_512
    assert student.face_embedding_512_model == "mbf"
    assert student.face_embedding == vec_192


def test_unit_never_trust_client_512_or_model_or_sha256():
    """Task 16 & 17: Client tự gửi face_embedding_512, face_embedding_512_model, photo_sha256 -> bị bỏ qua hoàn toàn."""
    student = _FakeStudentRow(
        student_id="SV_NO_TRUST",
        face_embedding_512=None,
        face_embedding_512_model=None,
        photo_sha256=None,
    )
    SyncRepository._apply_fields(
        "students",
        student,
        {
            "student_id": "SV_NO_TRUST",
            "full_name": "Hack Client",
            "face_embedding": _unit_vec(192),
            "face_embedding_512": [0.5] * 512,
            "face_embedding_512_model": "mbf",
            "photo_sha256": "a" * 64,
        },
        is_new=True,
    )
    assert student.face_embedding_512 is None
    assert student.face_embedding_512_model is None
    assert student.photo_sha256 is None


def test_unit_preserve_legacy_r50_vector_on_errors_and_metadata_update():
    """Task 18: Vector r50 cũ trong DB KHÔNG bị ghi đè sai hay gắn nhầm nhãn mbf khi ảnh lỗi / Face Service lỗi / sửa tên."""
    old_r50 = _unit_vec(512, 0.7)
    student = _FakeStudentRow(
        student_id="SV_LEGACY_R50",
        photo_path="old_r50.jpg",
        photo_sha256="b" * 64,
        face_embedding_512=list(old_r50),
        face_embedding_512_model="r50",
    )

    # 1. Cập nhật thông tin không gửi ảnh -> giữ nguyên r50
    SyncRepository._apply_fields(
        "students",
        student,
        {"student_id": "SV_LEGACY_R50", "full_name": "Updated Name"},
        is_new=False,
    )
    assert student.face_embedding_512 == old_r50
    assert student.face_embedding_512_model == "r50"

    # 2. Gửi ảnh hỏng/corrupt -> giữ nguyên r50 + ảnh cũ
    SyncRepository._apply_fields(
        "students",
        student,
        {"student_id": "SV_LEGACY_R50", "photo_base64": "not-valid-base64!!!"},
        is_new=False,
    )
    assert student.face_embedding_512 == old_r50
    assert student.face_embedding_512_model == "r50"
    assert student.photo_path == "old_r50.jpg"

    # 3. Face Service timeout hoặc trả sai model -> giữ nguyên r50, KHÔNG đổi nhãn sang mbf
    raw_img = b"valid_new_avatar_bytes_payload" * 10
    photo_b64 = base64.b64encode(raw_img).decode("ascii")
    new_sha = hashlib.sha256(raw_img).hexdigest()

    for err in (
        FaceServiceTimeoutError("timeout"),
        FaceServiceModelMismatchError("returned r50 instead of mbf"),
        FaceServiceUnavailableError("service down"),
    ):
        fake_client = MagicMock()
        fake_client.mock = False
        fake_client.extract_embeddings.side_effect = err

        with (
            patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
            patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=new_sha),
            patch("app.services.student_photo_service.StudentPhotoService.save_photo_from_bytes", return_value="new_avatar.jpg"),
            patch.object(SyncRepository, "_ensure_photo_not_duplicate"),
            patch("app.services.face_service_client.get_face_service_client", return_value=fake_client),
        ):
            SyncRepository._apply_fields(
                "students",
                student,
                {"student_id": "SV_LEGACY_R50", "photo_base64": photo_b64},
                is_new=False,
            )

        assert student.face_embedding_512 == old_r50
        assert student.face_embedding_512_model == "r50"


def test_unit_duplicate_photo_and_duplicate_face_blocked():
    """Task 17: Chống trùng ảnh (SHA-256) và chống trùng khuôn mặt cùng model MBF phải chặn và không lưu ảnh."""
    raw_img = b"duplicate_student_photo_bytes" * 10
    photo_b64 = base64.b64encode(raw_img).decode("ascii")
    digest = hashlib.sha256(raw_img).hexdigest()
    mbf_512 = _unit_vec(512, 0.5)

    # Case A: Trùng ảnh SHA-256 -> chặn ngay trước khi gọi Face Service
    student_a = _FakeStudentRow(student_id="SV_DUP_PHOTO")
    fake_client = MagicMock()
    fake_client.mock = False

    with (
        patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=digest),
        patch("app.services.student_photo_service.StudentPhotoService.save_photo_from_bytes") as mock_save,
        patch.object(SyncRepository, "_ensure_photo_not_duplicate", side_effect=DuplicatePhotoError("SV_OWNER")),
        patch("app.services.face_service_client.get_face_service_client", return_value=fake_client),
    ):
        with pytest.raises(DuplicatePhotoError):
            SyncRepository._apply_fields(
                "students",
                student_a,
                {"student_id": "SV_DUP_PHOTO", "photo_base64": photo_b64},
                is_new=True,
            )
    fake_client.extract_embeddings.assert_not_called()
    mock_save.assert_not_called()

    # Case B: Trùng khuôn mặt MBF -> chặn, không lưu file và không gán vector 512
    student_b = _FakeStudentRow(student_id="SV_DUP_FACE")
    fake_client.extract_embeddings.return_value = {
        "model": "mbf",
        "dim": 512,
        "embedding": mbf_512,
        "dim_192": 192,
        "embedding_192": _unit_vec(192),
    }
    with (
        patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=digest),
        patch("app.services.student_photo_service.StudentPhotoService.save_photo_from_bytes") as mock_save_b,
        patch.object(SyncRepository, "_ensure_photo_not_duplicate"),
        patch.object(SyncRepository, "_ensure_face_not_duplicate_same_model", side_effect=DuplicateFaceError("SV_OWNER")),
        patch("app.services.face_service_client.get_face_service_client", return_value=fake_client),
    ):
        with pytest.raises(DuplicateFaceError):
            SyncRepository._apply_fields(
                "students",
                student_b,
                {"student_id": "SV_DUP_FACE", "photo_base64": photo_b64},
                is_new=True,
            )
    mock_save_b.assert_not_called()
    assert student_b.face_embedding_512 is None
    assert student_b.face_embedding_512_model is None


def test_unit_idempotent_retry_same_photo_skips_reextract():
    """Task 18: Retry gửi lại cùng ảnh khi sinh viên đã có MBF -> bỏ qua lưu lại & gọi thừa Face Service."""
    raw_img = b"same_student_photo_bytes_retry" * 10
    photo_b64 = base64.b64encode(raw_img).decode("ascii")
    digest = hashlib.sha256(raw_img).hexdigest()
    existing_mbf = _unit_vec(512, 0.9)

    student = _FakeStudentRow(
        student_id="SV_RETRY",
        photo_path="existing.jpg",
        photo_sha256=digest,
        face_embedding_512=existing_mbf,
        face_embedding_512_model="mbf",
    )
    fake_client = MagicMock()
    fake_client.mock = False

    with (
        patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=digest),
        patch("app.services.student_photo_service.StudentPhotoService.save_photo_from_bytes") as mock_save,
        patch.object(SyncRepository, "_ensure_photo_not_duplicate"),
        patch("app.services.face_service_client.get_face_service_client", return_value=fake_client),
    ):
        SyncRepository._apply_fields(
            "students",
            student,
            {"student_id": "SV_RETRY", "photo_base64": photo_b64},
            is_new=False,
        )

    fake_client.extract_embeddings.assert_not_called()
    mock_save.assert_not_called()
    assert student.face_embedding_512 == existing_mbf
    assert student.face_embedding_512_model == "mbf"


def test_unit_pull_safe_dict_strips_512_and_512_model():
    """Task 16 & 17: Pull giữ nguyên contract Android cũ -> lọc bỏ cả face_embedding_512 và face_embedding_512_model."""
    raw_img = b"avatar_for_pull_bytes" * 5
    photo_b64 = base64.b64encode(raw_img).decode("ascii")
    expected_sha = hashlib.sha256(raw_img).hexdigest()

    row = _FakeStudentRow(
        student_id="SV_PULL_1",
        photo_path="avatar.jpg",
        checkin_password="pbkdf2_sha256$260000$salt$hash",
        face_embedding=_unit_vec(192),
        face_embedding_512=_unit_vec(512),
        face_embedding_512_model="mbf",
    )

    with (
        patch("app.services.student_photo_service.StudentPhotoService.read_photo_as_base64", return_value=photo_b64),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=expected_sha),
    ):
        safe = SyncRepository._to_safe_dict(row)

    assert "face_embedding_512" not in safe
    assert "face_embedding_512_model" not in safe
    assert len(safe["face_embedding"]) == 192
    assert safe["photo_base64"] == photo_b64
    assert safe["photo_sha256"] == expected_sha
    assert safe["checkin_password"] == "pbkdf2_sha256$260000$salt$hash"


# ============================================================================
# PHẦN 2: LIVE API INTEGRATION TESTS (Chạy khi có Server Docker hkdn_api)
# ============================================================================

>>>>>>> origin/dtk
@pytest.fixture
def api_auth(api, auth):
    session = api
    old_headers = dict(session.headers)
    session.headers.update(auth)
    try:
        yield session
    finally:
        session.headers.clear()
        session.headers.update(old_headers)


<<<<<<< HEAD
def _create_test_image_b64(width=200, height=200, color="blue"):
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=color)
    img.save(buf, format="JPEG")
    raw = buf.getvalue()
    return base64.b64encode(raw).decode("ascii"), raw


=======
>>>>>>> origin/dtk
def _get_students_from_pull(pull_data):
    changes = pull_data.get("changes", [])
    if isinstance(changes, list):
        return [c.get("payload", {}) for c in changes if c.get("table_name") == "students"]
    elif isinstance(changes, dict):
        return changes.get("students", [])
    return []


<<<<<<< HEAD
def test_sync_push_saves_real_photo_and_generates_512(api_auth, v1):
    """Task 17 & Bug Avatar: Khi push sinh viên có ảnh hợp lệ, server lưu ảnh thật và tự động sinh 512."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_PHOTO_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = [round(0.01 * (i % 10), 4) for i in range(192)]
    photo_b64, photo_raw = _create_test_image_b64()

    # 1. Push sinh viên kèm photo_base64
=======
@pytest.mark.api
def test_sync_push_and_pull_avatar_never_leaks_512_or_model(api_auth, v1):
    """Task 17 & 18: Push ảnh offline -> Pull trả photo_base64 + photo_sha256, tuyệt đối không lộ 512/model."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_MBF_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = _unit_vec(192, 0.11)
    # Ảnh duy nhất theo uuid để tránh đụng SHA-256 giữa các lần chạy test
    raw_img = _make_jpeg_bytes(width=140, height=140, color="navy")
    photo_b64 = base64.b64encode(raw_img).decode("ascii")

    r_init = api_auth.get(f"{v1}/sync/status")
    base_seq = r_init.json().get("latest_seq", 0)

>>>>>>> origin/dtk
    r_push = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
<<<<<<< HEAD
                    "full_name": "Sinh Vien Co Anh That",
                    "face_embedding": vector_192,
                    "photo_base64": photo_b64,
                    "checkin_password": "pbkdf2_sha256$260000$test$validhash",
                    "updated_at": "2026-11-28T10:00:00Z",
=======
                    "full_name": "Sinh Vien Sync MBF",
                    "face_embedding": vector_192,
                    "face_embedding_512": [0.99] * 512,
                    "face_embedding_512_model": "r50",
                    "photo_base64": photo_b64,
                    "checkin_password": "pbkdf2_sha256$260000$test$validhash",
                    "updated_at": "2026-12-06T10:00:00Z",
>>>>>>> origin/dtk
                }
            ]
        },
    )
    assert r_push.status_code == 200, f"Push thất bại: {r_push.text}"
<<<<<<< HEAD
    push_res = r_push.json()
    assert stu_uuid in push_res.get("synced_uuids", [])


def test_sync_pull_returns_photo_base64_and_sha256_never_512(api_auth, v1):
    """Task 18 & Bug Avatar: Khi pull về client (Android), payload trả photo_base64, photo_sha256 và KHÔNG có 512."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_AVATAR_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = [round(0.02 * (i % 5), 4) for i in range(192)]
    photo_b64, photo_raw = _create_test_image_b64(width=150, height=150, color="red")

    r_init = api_auth.get(f"{v1}/sync/status")
    base_seq = r_init.json().get("latest_seq", 0)

    # 1. Push sinh viên kèm ảnh avatar
    r_push = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
                    "full_name": "Test Dong Bo Avatar 2 Chieu",
                    "face_embedding": vector_192,
                    "photo_base64": photo_b64,
                    "checkin_password": "pbkdf2_sha256$260000$test$validhash",
                    "updated_at": "2026-11-28T11:00:00Z",
                }
            ]
        },
    )
    assert r_push.status_code == 200

    # 2. Pull về và kiểm tra payload avatar
    r_pull = api_auth.get(f"{v1}/sync/pull?since_seq={base_seq}")
    assert r_pull.status_code == 200
    pull_data = r_pull.json()

    students = _get_students_from_pull(pull_data)
    matched = [s for s in students if s.get("student_id") == student_id]
    assert len(matched) == 1

    stu = matched[0]
    # Phải có vector 192 cho MobileFaceNet
    assert stu.get("face_embedding") is not None
    assert len(stu["face_embedding"]) == 192
    # Tuyệt đối KHÔNG có vector 512 (tiết kiệm băng thông)
    assert "face_embedding_512" not in stu

    # Đầy đủ photo_base64 và photo_sha256 cho Android
    assert stu.get("photo_base64") is not None
    assert stu.get("photo_sha256") is not None
    # Kiểm tra mã hash SHA-256 trùng khớp với dữ liệu ảnh pull về
    pulled_bytes = base64.b64decode(stu["photo_base64"])
    computed_sha = hashlib.sha256(pulled_bytes).hexdigest()
    assert stu["photo_sha256"] == computed_sha


def test_sync_push_ignores_direct_client_512_embedding(api_auth, v1):
    """Bảo mật: Client cố tình gửi trực tiếp vector 512 mà không có ảnh -> Server không ghi nhận."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_SEC512_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = [0.05] * 192
    malicious_512 = [0.99] * 512

    r_init = api_auth.get(f"{v1}/sync/status")
    base_seq = r_init.json().get("latest_seq", 0)

    # Push sinh viên gửi trực tiếp 512 không có ảnh
    r_push = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
                    "full_name": "Sinh Vien Hack 512",
                    "face_embedding": vector_192,
                    "face_embedding_512": malicious_512,
                    "updated_at": "2026-11-28T12:00:00Z",
                }
            ]
        },
    )
    assert r_push.status_code == 200

    # Pull về: Đảm bảo bản ghi tạo thành công nhưng face_embedding_512 không bị lộ
    r_pull = api_auth.get(f"{v1}/sync/pull?since_seq={base_seq}")
    assert r_pull.status_code == 200
    students = _get_students_from_pull(r_pull.json())
    matched = [s for s in students if s.get("student_id") == student_id]
    assert len(matched) == 1
    assert "face_embedding_512" not in matched[0]


def test_sync_idempotency_push_duplicate_ignored(api_auth, v1):
    """Task 18: Idempotency - Gửi cùng một bản ghi 2 lần liên tiếp không sinh trùng lặp."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_IDEM_{uuid.uuid4().hex[:8].upper()}"

    payload = {
=======
    assert stu_uuid in r_push.json().get("synced_uuids", [])

    r_pull = api_auth.get(f"{v1}/sync/pull?since_seq={base_seq}")
    assert r_pull.status_code == 200
    matched = [s for s in _get_students_from_pull(r_pull.json()) if s.get("student_id") == student_id]
    assert len(matched) == 1
    stu = matched[0]

    assert len(stu["face_embedding"]) == 192
    assert "face_embedding_512" not in stu
    assert "face_embedding_512_model" not in stu
    assert stu.get("photo_base64") is not None
    assert stu.get("photo_sha256") == hashlib.sha256(base64.b64decode(stu["photo_base64"])).hexdigest()


@pytest.mark.api
def test_sync_retry_idempotency_and_lww_conflict(api_auth, v1):
    """Task 18: Retry cùng bản ghi không sinh trùng & LWW bỏ qua bản ghi updated_at cũ hơn."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_LWW_{uuid.uuid4().hex[:8].upper()}"

    payload_new = {
>>>>>>> origin/dtk
        "students": [
            {
                "uuid": stu_uuid,
                "student_id": student_id,
<<<<<<< HEAD
                "full_name": "Sinh Vien Idempotent",
                "face_embedding": [0.02] * 192,
                "updated_at": "2026-11-28T13:00:00Z",
            }
        ]
    }

    # Gửi lần 1
    r1 = api_auth.post(f"{v1}/sync/push", json=payload)
    assert r1.status_code == 200
    assert stu_uuid in r1.json().get("synced_uuids", [])

    # Gửi lần 2 (ngay sau đó, giả lập retry)
    r2 = api_auth.post(f"{v1}/sync/push", json=payload)
    assert r2.status_code == 200
    assert stu_uuid in r2.json().get("synced_uuids", [])
=======
                "full_name": "Ten Moi Hon",
                "face_embedding": _unit_vec(192, 0.2),
                "updated_at": "2026-12-06T12:00:00Z",
            }
        ]
    }
    r1 = api_auth.post(f"{v1}/sync/push", json=payload_new)
    assert r1.status_code == 200
    assert stu_uuid in r1.json().get("synced_uuids", [])

    # Retry lần 2
    r_retry = api_auth.post(f"{v1}/sync/push", json=payload_new)
    assert r_retry.status_code == 200

    # Push bản ghi cũ hơn -> phải bị LWW bỏ qua (skipped)
    payload_old = {
        "students": [
            {
                "uuid": stu_uuid,
                "student_id": student_id,
                "full_name": "Ten Cu Bi Bo Qua",
                "face_embedding": _unit_vec(192, 0.3),
                "updated_at": "2026-12-06T11:00:00Z",
            }
        ]
    }
    r_old = api_auth.post(f"{v1}/sync/push", json=payload_old)
    assert r_old.status_code == 200
    assert r_old.json().get("skipped", {}).get("students", 0) >= 1


@pytest.mark.api
def test_sync_requires_auth_access_control(api, v1):
    """Task 18: Kiểm tra quyền truy cập - không có JWT token phải trả 401."""
    r_push = api.post(f"{v1}/sync/push", json={"students": []}, timeout=10)
    assert r_push.status_code == 401
    r_pull = api.get(f"{v1}/sync/pull?since_seq=0", timeout=10)
    assert r_pull.status_code == 401
>>>>>>> origin/dtk
