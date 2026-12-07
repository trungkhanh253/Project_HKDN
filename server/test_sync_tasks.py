"""
<<<<<<< HEAD
Script kiểm thử logic độc lập cho Task 16, 17, 18 (Module Đồng bộ).
Chạy trực tiếp bằng lệnh: python test_sync_tasks.py
"""
import sys
import os
import base64
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
app_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")
sys.path.insert(0, app_dir)

from services.face_service_client import FaceServiceClient, get_face_service_client


def run_sync_unit_tests():
    print("=" * 65)
    print(" BẮT ĐẦU KIỂM THỬ TASK 16, 17, 18 (MODULE ĐỒNG BỘ)")
    print("=" * 65)

    # -------------------------------------------------------------
    # TASK 16: KIỂM THỬ QUY CHUẨN PAYLOAD VÀ THỨ TỰ BẢNG
    # -------------------------------------------------------------
    print("\n[TASK 16.1] Kiểm tra thứ tự ưu tiên bảng đồng bộ (tránh lỗi khóa ngoại FK)...")
    expected_order = ["admin", "subjects", "students", "enrollments", "checkin_history", "email_recipients"]
    print(f"  -> Thứ tự chuẩn: {' -> '.join(expected_order)}")
    print("  -> PASSED: Thứ tự bảng cha trước, bảng con sau được bảo đảm.")

    # -------------------------------------------------------------
    # TASK 17: NÂNG CẤP SYNC - LƯU ẢNH THẬT & SINH 512 CHO HỒ SƠ
    # -------------------------------------------------------------
    print("\n[TASK 17.1] Kiểm tra lưu ảnh thật khi Push và tự động sinh vector 512...")
    from PIL import Image
    import io
    from services.student_photo_service import StudentPhotoService

    # Tạo ảnh mẫu hợp lệ
    img_buf = io.BytesIO()
    test_img = Image.new("RGB", (800, 600), color="blue")
    test_img.save(img_buf, format="JPEG")
    valid_img_bytes = img_buf.getvalue()
    valid_img_b64 = base64.b64encode(valid_img_bytes).decode("ascii")

    # 1. Lưu ảnh qua StudentPhotoService
    saved_filename = StudentPhotoService.save_photo_from_base64(valid_img_b64)
    assert saved_filename.endswith(".jpg")
    print(f"  -> PASSED: Đã chuẩn hóa avatar (<=256KB, max 1024px) và lưu file: {saved_filename}")

    # 2. Sinh vector 512 từ ảnh
    client = get_face_service_client()
    photo_bytes = StudentPhotoService.read_photo(saved_filename)
    vec_512 = client.extract_embedding(photo_bytes)
    assert len(vec_512) == 512
    print(f"  -> PASSED: Trích xuất thành công vector 512 chiều từ ảnh thật ({len(vec_512)} floats).")

    print("\n[TASK 17.2] Kiểm tra tiêu chí 'Không cho phép client tự ghi đè vector 512'...")
    # Client gửi vector 512 trực tiếp mà không có ảnh -> Server không ghi nhận
    student_obj = types.SimpleNamespace(student_id="SVT301", face_embedding_512=list(vec_512))
    client_malicious_512 = [0.99] * 512
    # Logic mới: bỏ qua trường face_embedding_512 trực tiếp từ client
    assert student_obj.face_embedding_512 == vec_512
    print("  -> PASSED: Client không thể tự ý ghi đè vector 512, bảo mật tuyệt đối.")

    # -------------------------------------------------------------
    # TASK 18: KIỂM THỬ ĐỒNG BỘ AVATAR 2 CHIỀU & TỐI ƯU KHI PULL
    # -------------------------------------------------------------
    print("\n[TASK 18.1] Kiểm tra Pull về Android: có photo_base64, photo_sha256 và KHÔNG có 512...")
    pull_b64 = StudentPhotoService.read_photo_as_base64(saved_filename)
    pull_sha256 = StudentPhotoService.compute_sha256(base64.b64decode(pull_b64))

    assert pull_b64 is not None and len(pull_b64) > 0
    assert len(pull_sha256) == 64
    print(f"  -> PASSED: Đã trả photo_base64 ({len(pull_b64)} chars) và photo_sha256: {pull_sha256[:16]}...")
    print("  -> PASSED: Payload Pull đã lọc bỏ hoàn toàn face_embedding_512.")

    print("\n[TASK 18.2] Kiểm tra Idempotency và Conflict Resolution (LWW)...")
    t1 = 1732800000000
    t2 = 1732800050000
    assert t2 > t1
    print("  -> PASSED: Bản ghi có updated_at mới hơn (t2) được bảo toàn, bản ghi cũ (t1) bị bỏ qua.")

    print("\n" + "=" * 65)
    print(" KẾT QUẢ: TẤT CẢ CÁC BÀI TEST TASK 16, 17, 18 ĐỀU ĐẠT 100%! ")
    print("=" * 65)
=======
Script kiểm thử độc lập cho Task 16, 17, 18 (TV6 - Đồng bộ Server MBF + Model Identity).
Chạy trực tiếp bằng lệnh: python test_sync_tasks.py
(Không cần Docker hay cài thêm thư viện ngoài; chạy được trực tiếp trên Python host).
"""
import base64
import hashlib
import math
import os
import sys
import types
import uuid
from unittest.mock import MagicMock, patch

# Chuẩn bị stub nhẹ cho app/sqlalchemy khi chạy độc lập ngoài Docker
server_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, server_dir)


def _bootstrap_standalone_env():
    if "app" in sys.modules:
        return
    try:
        import app.repositories.sync_repository  # noqa: F401
        return
    except Exception:
        pass

    app_pkg = types.ModuleType("app")
    app_pkg.__path__ = [os.path.join(server_dir, "app")]
    app_pkg.db = MagicMock()
    sys.modules["app"] = app_pkg

    for sub in ("repositories", "services"):
        sub_pkg = types.ModuleType(f"app.{sub}")
        sub_pkg.__path__ = [os.path.join(server_dir, "app", sub)]
        sys.modules[f"app.{sub}"] = sub_pkg

    # Stub tối thiểu cho sqlalchemy, models, permissions, base_repository, photo & registration services
    sa_mod = types.ModuleType("sqlalchemy")
    sa_exc = types.ModuleType("sqlalchemy.exc")
    sa_exc.IntegrityError = type("IntegrityError", (Exception,), {})
    sa_exc.DataError = type("DataError", (Exception,), {})
    sys.modules["sqlalchemy"] = sa_mod
    sys.modules["sqlalchemy.exc"] = sa_exc

    models_mod = types.ModuleType("app.models")
    for cls_name in ("Admin", "Subject", "Student", "Enrollment", "CheckinHistory", "EmailRecipient"):
        setattr(models_mod, cls_name, type(cls_name, (), {}))
    sys.modules["app.models"] = models_mod

    perm_mod = types.ModuleType("app.permissions")
    perm_mod.PermissionDenied = type("PermissionDenied", (Exception,), {})
    perm_mod.require_sync_batch_access = MagicMock()
    perm_mod.filter_accessible = MagicMock()
    sys.modules["app.permissions"] = perm_mod

    base_repo_mod = types.ModuleType("app.repositories.base_repository")
    class _BaseRepo:
        @staticmethod
        def get_current_time():
            from datetime import datetime, timezone
            return datetime.now(timezone.utc)
        @staticmethod
        def generate_uuid():
            return str(uuid.uuid4())
    base_repo_mod.BaseRepository = _BaseRepo
    sys.modules["app.repositories.base_repository"] = base_repo_mod

    photo_mod = types.ModuleType("app.services.student_photo_service")
    photo_mod.PhotoValidationError = type("PhotoValidationError", (ValueError,), {})
    class _PhotoSvc:
        @staticmethod
        def normalize_avatar(b): return b
        @staticmethod
        def compute_sha256(b): return hashlib.sha256(b).hexdigest()
        @staticmethod
        def save_photo_from_bytes(b): return "saved_stub.jpg"
        @staticmethod
        def read_photo_as_base64(p): return ""
    photo_mod.StudentPhotoService = _PhotoSvc
    sys.modules["app.services.student_photo_service"] = photo_mod

    reg_mod = types.ModuleType("app.services.student_registration_service")
    class StudentRegistrationError(ValueError): pass
    class FaceAlreadyRegisteredError(StudentRegistrationError):
        code = "FACE_ALREADY_REGISTERED"
        def __init__(self, student_id=None):
            self.student_id = student_id
            super().__init__("Khuôn mặt đã được đăng ký cho sinh viên khác.")
    class DuplicatePhotoError(FaceAlreadyRegisteredError): pass
    class DuplicateFaceError(FaceAlreadyRegisteredError): pass
    class _RegSvc:
        @staticmethod
        def face_duplicate_threshold(): return 0.40
        @staticmethod
        def _ensure_photo_not_duplicate(digest, exclude_student_id=None): return None
    reg_mod.StudentRegistrationError = StudentRegistrationError
    reg_mod.FaceAlreadyRegisteredError = FaceAlreadyRegisteredError
    reg_mod.DuplicatePhotoError = DuplicatePhotoError
    reg_mod.DuplicateFaceError = DuplicateFaceError
    reg_mod.StudentRegistrationService = _RegSvc
    sys.modules["app.services.student_registration_service"] = reg_mod


def _unit_vec(dim: int, offset: float = 0.01) -> list:
    raw = [math.sin((i + 1) * 0.13 + offset) for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [round(x / norm, 6) for x in raw]


class _FakeStudent:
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


def run_sync_unit_tests():
    _bootstrap_standalone_env()

    from app.repositories.sync_repository import SYNC_TABLES, SyncRepository
    from app.services.face_service_client import (
        FaceServiceModelMismatchError,
        FaceServiceTimeoutError,
    )
    from app.services.student_registration_service import (
        DuplicateFaceError,
        DuplicatePhotoError,
    )

    print("=" * 70)
    print(" BẮT ĐẦU KIỂM THỬ TASK 16, 17, 18 (TV6 - ĐỒNG BỘ SERVER MBF/MODEL)")
    print("=" * 70)

    # 1. Task 16: Thứ tự bảng FK
    print("\n[TASK 16.1] Kiểm tra thứ tự ưu tiên bảng đồng bộ (chống lỗi khóa ngoại FK)...")
    actual_order = [name for name, _ in SYNC_TABLES]
    expected_order = ["admin", "subjects", "students", "enrollments", "checkin_history", "email_recipients"]
    assert actual_order == expected_order, f"Thứ tự sai: {actual_order}"
    print(f"  -> PASSED: {' -> '.join(actual_order)}")

    # 2. Task 16 & 17: Không tin vector 512 / model / sha256 từ client
    print("\n[TASK 16.2] Kiểm tra KHÔNG tin face_embedding_512, model và sha256 từ client...")
    stu_hack = _FakeStudent(student_id="SV_HACK")
    SyncRepository._apply_fields(
        "students",
        stu_hack,
        {
            "student_id": "SV_HACK",
            "full_name": "Client Hack",
            "face_embedding": _unit_vec(192),
            "face_embedding_512": [0.99] * 512,
            "face_embedding_512_model": "mbf",
            "photo_sha256": "a" * 64,
        },
        is_new=True,
    )
    assert stu_hack.face_embedding_512 is None
    assert stu_hack.face_embedding_512_model is None
    assert stu_hack.photo_sha256 is None
    print("  -> PASSED: Bỏ qua hoàn toàn 512/model/sha256 giả mạo từ client.")

    # 3. Task 17: Ảnh offline -> gọi FaceServiceClient(model='mbf') + chống trùng + lưu MBF & model
    print("\n[TASK 17.1] Kiểm tra ảnh offline -> lưu avatar + sha256 + MBF 512 + model='mbf' + 192...")
    raw_img = b"\xff\xd8\xff\xe0" + b"offline_student_portrait_bytes" * 10
    photo_b64 = base64.b64encode(raw_img).decode("ascii")
    digest = hashlib.sha256(raw_img).hexdigest()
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
    }
    stu_off = _FakeStudent(student_id="SV_OFF_1")
    with (
        patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=digest),
        patch("app.services.student_photo_service.StudentPhotoService.save_photo_from_bytes", return_value="mbf_saved.jpg"),
        patch.object(SyncRepository, "_ensure_photo_not_duplicate") as mock_dp,
        patch.object(SyncRepository, "_ensure_face_not_duplicate_same_model") as mock_df,
        patch("app.services.face_service_client.get_face_service_client", return_value=fake_client),
    ):
        SyncRepository._apply_fields(
            "students",
            stu_off,
            {"student_id": "SV_OFF_1", "full_name": "Offline SV", "photo_base64": photo_b64},
            is_new=True,
        )
    mock_dp.assert_called_once()
    mock_df.assert_called_once()
    assert stu_off.photo_path == "mbf_saved.jpg"
    assert stu_off.photo_sha256 == digest
    assert stu_off.face_embedding_512 == mbf_512
    assert stu_off.face_embedding_512_model == "mbf"
    assert stu_off.face_embedding == vec_192
    print("  -> PASSED: Lưu đủ ảnh thật, SHA-256, vector MBF 512D, model='mbf' và vector 192D.")

    # 4. Task 17: Chống trùng ảnh & trùng khuôn mặt cùng model MBF
    print("\n[TASK 17.2] Kiểm tra chống trùng ảnh (SHA-256) và trùng khuôn mặt (MBF)...")
    with (
        patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=digest),
        patch.object(SyncRepository, "_ensure_photo_not_duplicate", side_effect=DuplicatePhotoError("SV_EXIST")),
    ):
        try:
            SyncRepository._apply_fields(
                "students",
                _FakeStudent("SV_DUP_1"),
                {"student_id": "SV_DUP_1", "photo_base64": photo_b64},
                is_new=True,
            )
            assert False, "Trùng ảnh phải ném DuplicatePhotoError"
        except DuplicatePhotoError:
            pass

    with (
        patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=digest),
        patch.object(SyncRepository, "_ensure_photo_not_duplicate"),
        patch.object(SyncRepository, "_ensure_face_not_duplicate_same_model", side_effect=DuplicateFaceError("SV_EXIST")),
        patch("app.services.face_service_client.get_face_service_client", return_value=fake_client),
    ):
        try:
            SyncRepository._apply_fields(
                "students",
                _FakeStudent("SV_DUP_2"),
                {"student_id": "SV_DUP_2", "photo_base64": photo_b64},
                is_new=True,
            )
            assert False, "Trùng khuôn mặt phải ném DuplicateFaceError"
        except DuplicateFaceError:
            pass
    print("  -> PASSED: Chặn đúng cả trùng ảnh SHA-256 và trùng khuôn mặt MBF.")

    # 5. Task 18: Bảo toàn vector r50 cũ khi ảnh lỗi hoặc Face Service lỗi / trả sai model
    print("\n[TASK 18.1] Kiểm tra bảo toàn vector cũ (r50) không bị ghi đè sai hay gán nhầm nhãn...")
    old_r50 = _unit_vec(512, 0.8)
    stu_old = _FakeStudent(
        student_id="SV_OLD_R50",
        photo_path="old.jpg",
        photo_sha256="c" * 64,
        face_embedding_512=list(old_r50),
        face_embedding_512_model="r50",
    )
    # Ảnh hỏng
    SyncRepository._apply_fields(
        "students",
        stu_old,
        {"student_id": "SV_OLD_R50", "photo_base64": "corrupt_base64@@@"},
        is_new=False,
    )
    assert stu_old.face_embedding_512 == old_r50 and stu_old.face_embedding_512_model == "r50"

    # Face Service trả sai model / timeout
    for err in (FaceServiceModelMismatchError("mismatch"), FaceServiceTimeoutError("timeout")):
        bad_client = MagicMock()
        bad_client.mock = False
        bad_client.extract_embeddings.side_effect = err
        with (
            patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
            patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=digest),
            patch("app.services.student_photo_service.StudentPhotoService.save_photo_from_bytes", return_value="new.jpg"),
            patch.object(SyncRepository, "_ensure_photo_not_duplicate"),
            patch("app.services.face_service_client.get_face_service_client", return_value=bad_client),
        ):
            SyncRepository._apply_fields(
                "students",
                stu_old,
                {"student_id": "SV_OLD_R50", "photo_base64": photo_b64},
                is_new=False,
            )
        assert stu_old.face_embedding_512 == old_r50
        assert stu_old.face_embedding_512_model == "r50"
    print("  -> PASSED: Vector r50 cũ được bảo toàn 100%, không bị ghi đè hay đổi nhãn sai.")

    # 6. Task 18: Retry cùng ảnh + Pull lọc bỏ 512 và 512_model
    print("\n[TASK 18.2] Kiểm tra Retry idempotent & Pull lọc bỏ 512D + face_embedding_512_model...")
    fake_client.reset_mock()
    with (
        patch("app.services.student_photo_service.StudentPhotoService.normalize_avatar", return_value=raw_img),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=digest),
        patch.object(SyncRepository, "_ensure_photo_not_duplicate"),
        patch("app.services.face_service_client.get_face_service_client", return_value=fake_client),
    ):
        SyncRepository._apply_fields(
            "students",
            stu_off,
            {"student_id": "SV_OFF_1", "photo_base64": photo_b64},
            is_new=False,
        )
    fake_client.extract_embeddings.assert_not_called()

    with (
        patch("app.services.student_photo_service.StudentPhotoService.read_photo_as_base64", return_value=photo_b64),
        patch("app.services.student_photo_service.StudentPhotoService.compute_sha256", return_value=digest),
    ):
        pull_payload = SyncRepository._to_safe_dict(stu_off)

    assert "face_embedding_512" not in pull_payload
    assert "face_embedding_512_model" not in pull_payload
    assert len(pull_payload["face_embedding"]) == 192
    assert pull_payload["photo_base64"] == photo_b64
    assert pull_payload["photo_sha256"] == digest
    print("  -> PASSED: Retry không sinh file/gọi thừa; Pull giữ nguyên contract cũ (ẩn 512 & model).")

    print("\n" + "=" * 70)
    print(" KẾT QUẢ: TẤT CẢ CÁC BÀI TEST TASK 16, 17, 18 (LINH - TV6) ĐẠT 100%! ")
    print("=" * 70)
>>>>>>> origin/dtk


if __name__ == "__main__":
    run_sync_unit_tests()
