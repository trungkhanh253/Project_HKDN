"""Dịch vụ đăng ký, lưu ảnh và xác thực khuôn mặt 512 chiều cho Admin."""

import logging
import os
import re
import uuid
from pathlib import Path
from typing import Optional, Tuple

from sqlalchemy.exc import IntegrityError
from werkzeug.datastructures import FileStorage

from app import db
from app.models import Admin
from app.repositories.base_repository import BaseRepository
from app.repositories.student_repository import StudentRepository
from app.services.face_matching_service import FaceMatchingService, FaceVerifyOutcome
from app.services.face_service_client import get_face_service_client
from app.services.student_photo_service import PhotoValidationError, StudentPhotoService

ADMIN_SHA256_UNIQUE_INDEX = "uq_admin_photo_sha256_active"


class AdminFaceError(ValueError):
    pass


class AdminFaceAlreadyRegisteredError(AdminFaceError):
    code = "FACE_ALREADY_REGISTERED"

    def __init__(self, admin_id: Optional[str] = None):
        self.admin_id = admin_id
        super().__init__(
            "Khuôn mặt hoặc tệp ảnh này đã được đăng ký cho quản trị viên khác, "
            "vui lòng sử dụng ảnh của chính bạn."
        )


class AdminPhotoService:
    """Lưu trữ và đọc ảnh khuôn mặt Admin trong thư mục riêng."""

    @classmethod
    def _upload_directory(cls) -> Path:
        return Path(os.getenv("ADMIN_PHOTO_DIR", "uploads/admins")).resolve()

    @classmethod
    def validate_photo(cls, photo: FileStorage) -> Tuple[bytes, str]:
        if photo is None or not photo.filename:
            raise PhotoValidationError("Vui lòng cung cấp ảnh khuôn mặt quản trị viên.")
        return StudentPhotoService.validate_photo(photo)

    @classmethod
    def save_photo_bytes(cls, content: bytes, extension: str) -> str:
        upload_dir = cls._upload_directory()
        upload_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{uuid.uuid4().hex}{extension}"
        file_path = upload_dir / filename

        try:
            with file_path.open("xb") as f:
                f.write(content)
        except OSError:
            file_path.unlink(missing_ok=True)
            raise

        return filename

    @classmethod
    def read_photo(cls, filename: Optional[str]) -> bytes:
        if not filename:
            raise PhotoValidationError("Tên file ảnh quản trị viên không hợp lệ.")

        upload_dir = cls._upload_directory()
        file_path = (upload_dir / filename).resolve()

        if file_path.parent != upload_dir:
            raise PhotoValidationError("Đường dẫn ảnh quản trị viên không hợp lệ.")

        if not file_path.is_file():
            raise FileNotFoundError("Không tìm thấy file ảnh quản trị viên.")

        with file_path.open("rb") as f:
            content = f.read(StudentPhotoService.MAX_FILE_SIZE + 1)

        if len(content) > StudentPhotoService.MAX_FILE_SIZE:
            raise PhotoValidationError("Dung lượng ảnh vượt quá giới hạn.")

        return content

    @classmethod
    def delete_photo(cls, filename: Optional[str]) -> None:
        if not filename:
            return

        upload_dir = cls._upload_directory()
        file_path = (upload_dir / filename).resolve()

        if file_path.parent != upload_dir:
            raise PhotoValidationError("Đường dẫn ảnh quản trị viên không hợp lệ.")

        file_path.unlink(missing_ok=True)


class AdminFaceService:
    """Đăng ký khuôn mặt 512D (mbf) và xác thực 1:1 cho tài khoản Admin."""

    @staticmethod
    def _cleanup_photo(filename: Optional[str]) -> None:
        if not filename:
            return
        try:
            AdminPhotoService.delete_photo(filename)
        except Exception:
            logging.exception("Failed to clean up admin photo")

    @staticmethod
    def _is_sha256_conflict(exc: IntegrityError) -> bool:
        return ADMIN_SHA256_UNIQUE_INDEX in str(getattr(exc, "orig", exc))

    @staticmethod
    def find_by_photo_sha256(
        photo_sha256: str,
        exclude_admin_id: Optional[str] = None,
    ) -> Optional[Admin]:
        if not photo_sha256:
            return None
        query = Admin.query.filter(
            Admin.photo_sha256 == photo_sha256,
            Admin.deleted_at.is_(None),
        )
        if exclude_admin_id:
            query = query.filter(Admin.admin_id != exclude_admin_id)
        return query.first()

    @staticmethod
    def has_face_embeddings(
        model: str,
        exclude_admin_id: Optional[str] = None,
    ) -> bool:
        query = Admin.query.filter(
            Admin.deleted_at.is_(None),
            Admin.face_embedding_512.isnot(None),
            Admin.face_embedding_512_model == model,
        )
        if exclude_admin_id:
            query = query.filter(Admin.admin_id != exclude_admin_id)
        return query.first() is not None

    @staticmethod
    def find_duplicate_face(
        embedding_512,
        threshold: float,
        exclude_admin_id: Optional[str] = None,
        model: str = "mbf",
    ) -> Optional[Admin]:
        validated = StudentRepository.validate_embedding(embedding_512, 512)
        if validated is None:
            return None

        distance_col = Admin.face_embedding_512.cosine_distance(validated).label("distance")
        query = db.session.query(Admin, distance_col).filter(
            Admin.deleted_at.is_(None),
            Admin.face_embedding_512.isnot(None),
            Admin.face_embedding_512_model == model,
        )
        if exclude_admin_id:
            query = query.filter(Admin.admin_id != exclude_admin_id)

        result = query.order_by(distance_col.asc()).first()
        if result is None or result.distance is None:
            return None

        similarity = 1.0 - float(result.distance)
        if similarity >= float(threshold):
            return result.Admin
        return None

    @classmethod
    def extract_face_embeddings(cls, image_bytes: bytes, extension: str):
        client = get_face_service_client()
        if client.mock:
            raise AdminFaceError("Face Service thật chưa được cấu hình.")

        embeddings = client.extract_embeddings(
            image_bytes,
            filename=f"admin{extension}",
            model="mbf",
            include_192=True,
        )

        embedding_192 = StudentRepository.validate_embedding(
            embeddings.get("embedding_192"),
            192,
        )
        embedding_512 = StudentRepository.validate_embedding(
            embeddings.get("embedding"),
            512,
        )
        embedding_model = embeddings.get("model")

        if embedding_192 is None or embedding_512 is None:
            raise AdminFaceError("Face Service không trả về đầy đủ hai vector 192D và 512D.")

        if embedding_model != "mbf":
            raise AdminFaceError("Face Service không trả về đúng model MBF.")

        return embedding_192, embedding_512, embedding_model

    @classmethod
    def _ensure_face_not_duplicate(
        cls,
        embedding_512,
        model: str,
        exclude_admin_id: Optional[str] = None,
    ) -> None:
        client = get_face_service_client()
        threshold = client.get_threshold(model)
        dup = cls.find_duplicate_face(
            embedding_512,
            threshold,
            exclude_admin_id=exclude_admin_id,
            model=model,
        )
        if dup is not None:
            raise AdminFaceAlreadyRegisteredError(admin_id=dup.admin_id)

    @classmethod
    def _ensure_legacy_face_not_duplicate(
        cls,
        image_bytes: bytes,
        extension: str,
        exclude_admin_id: Optional[str] = None,
    ) -> None:
        if not cls.has_face_embeddings(model="r50", exclude_admin_id=exclude_admin_id):
            return

        client = get_face_service_client()
        embeddings = client.extract_embeddings(
            image_bytes,
            filename=f"admin{extension}",
            model="r50",
            include_192=False,
        )
        embedding_r50 = StudentRepository.validate_embedding(embeddings.get("embedding"), 512)
        if embedding_r50 is None or embeddings.get("model") != "r50":
            raise AdminFaceError("Không thể kiểm tra trùng khuôn mặt R50.")

        cls._ensure_face_not_duplicate(
            embedding_r50,
            model="r50",
            exclude_admin_id=exclude_admin_id,
        )

    @classmethod
    def register_admin_face(cls, admin_id: str, photo: FileStorage) -> Optional[Admin]:
        target_admin = Admin.query.filter_by(admin_id=admin_id, deleted_at=None).first()
        if target_admin is None:
            return None

        old_photo = target_admin.photo_path

        image_bytes, extension = AdminPhotoService.validate_photo(photo)
        digest = StudentPhotoService.compute_sha256(image_bytes)

        # 1. Kiểm tra trùng file ảnh (loại trừ chính admin này)
        dup_photo = cls.find_by_photo_sha256(digest, exclude_admin_id=admin_id)
        if dup_photo is not None:
            raise AdminFaceAlreadyRegisteredError(admin_id=dup_photo.admin_id)

        # 2. Gọi Face Service sinh vector 192D + 512D (mbf) & chống trùng khuôn mặt
        embedding_192, embedding_512, embedding_model = cls.extract_face_embeddings(
            image_bytes,
            extension,
        )
        cls._ensure_face_not_duplicate(
            embedding_512,
            model=embedding_model,
            exclude_admin_id=admin_id,
        )
        cls._ensure_legacy_face_not_duplicate(
            image_bytes,
            extension,
            exclude_admin_id=admin_id,
        )

        new_photo = None
        try:
            new_photo = AdminPhotoService.save_photo_bytes(image_bytes, extension)
            target_admin.photo_path = new_photo
            target_admin.photo_sha256 = digest
            target_admin.face_embedding = embedding_192
            target_admin.face_embedding_512 = embedding_512
            target_admin.face_embedding_512_model = embedding_model
            target_admin.updated_at = BaseRepository.get_current_time()
            db.session.commit()
        except IntegrityError as exc:
            db.session.rollback()
            cls._cleanup_photo(new_photo)
            if cls._is_sha256_conflict(exc):
                dup = cls.find_by_photo_sha256(digest, exclude_admin_id=admin_id)
                raise AdminFaceAlreadyRegisteredError(
                    admin_id=dup.admin_id if dup is not None else None
                ) from exc
            raise
        except Exception:
            db.session.rollback()
            cls._cleanup_photo(new_photo)
            raise

        # Xóa ảnh cũ sau khi DB commit thành công
        if (
            old_photo
            and old_photo != new_photo
            and re.fullmatch(r"[a-f0-9]{32}\.(jpg|png)", old_photo)
        ):
            cls._cleanup_photo(old_photo)

        return target_admin

    @classmethod
    def verify_admin_face(
        cls,
        target_admin: Admin,
        image_data,
        threshold: Optional[float] = None,
        face_service_client=None,
    ) -> FaceVerifyOutcome:
        return FaceMatchingService.verify_face_with_model(
            student=target_admin,
            image_data=image_data,
            threshold=threshold,
            face_service_client=face_service_client,
        )
