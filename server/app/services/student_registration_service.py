import logging
import os
import re

from sqlalchemy.exc import IntegrityError

from app import db
from app.repositories.student_repository import StudentRepository
from app.services.face_service_client import get_face_service_client
from app.services.student_photo_service import StudentPhotoService

SHA256_UNIQUE_INDEX = "uq_students_photo_sha256_active"


class StudentRegistrationError(ValueError):
    pass


class FaceAlreadyRegisteredError(StudentRegistrationError):
    code = "FACE_ALREADY_REGISTERED"

    def __init__(self, student_id=None):
        self.student_id = student_id

        super().__init__(
            "Khuôn mặt này đã được đăng ký cho sinh viên khác, "
            "vui lòng dùng ảnh của chính sinh viên."
        )


class DuplicatePhotoError(FaceAlreadyRegisteredError):
    pass


class DuplicateFaceError(FaceAlreadyRegisteredError):
    pass


class StudentRegistrationService:

    @staticmethod
    def face_duplicate_threshold() -> float:
        # Cosine similarity. Chỉnh lại theo model nhận diện đang dùng.
        return float(os.getenv("FACE_DUPLICATE_THRESHOLD", "0.40"))

    @staticmethod
    def validate_student_data(data):
        if not isinstance(data, dict):
            raise StudentRegistrationError(
                "Dữ liệu sinh viên không hợp lệ."
            )

        result = {}

        for field in ("student_id", "full_name"):
            value = data.get(field)

            if not isinstance(value, str) or not value.strip():
                raise StudentRegistrationError(
                    f"Trường {field} không được để trống."
                )

            result[field] = value.strip()

        for field in ("email", "phone", "subject_id"):
            value = data.get(field)

            if value is not None:
                if not isinstance(value, str):
                    raise StudentRegistrationError(
                        f"Trường {field} không hợp lệ."
                    )

                result[field] = value.strip() or None

        # Kiểm tra và giữ lại hash mật khẩu điểm danh
        if "checkin_password" in data:
            password_hash = data["checkin_password"]

            if password_hash is not None:
                if (
                    not isinstance(password_hash, str)
                    or not password_hash.startswith(
                        ("pbkdf2_sha256$", "$checkin$")
                    )
                ):
                    raise StudentRegistrationError(
                        "checkin_password phải là hash hợp lệ."
                    )

            result["checkin_password"] = password_hash

        return result

    @classmethod
    def prepare_registration(cls, data, photo):
        student_data = cls.validate_student_data(data)

        image_bytes, extension = (
            StudentPhotoService.validate_photo(photo)
        )

        return {
            "student_data": student_data,
            "image_bytes": image_bytes,
            "extension": extension,
        }

    @classmethod
    def extract_face_embedding(
        cls,
        image_bytes,
        extension,
        *,
        allow_mock=False
    ):
        client = get_face_service_client()

        if client.mock and not allow_mock:
            raise StudentRegistrationError(
                "Face Service thật chưa được cấu hình."
            )

        embedding = client.extract_embedding(
            image_bytes,
            filename=f"student{extension}"
        )

        embedding = StudentRepository.validate_embedding(
            embedding,
            512
        )

        if embedding is None:
            raise StudentRegistrationError(
                "Không nhận được vector khuôn mặt."
            )

        return embedding

    @classmethod
    def extract_face_embeddings(cls, image_bytes, extension):
        client = get_face_service_client()

        if client.mock:
            raise StudentRegistrationError(
                "Face Service thật chưa được cấu hình."
            )

        embeddings = client.extract_embeddings(
            image_bytes,
<<<<<<< HEAD
            filename=f"student{extension}"
=======
            filename=f"student{extension}",
            model="mbf",
            include_192=True,
>>>>>>> origin/dtk
        )

        embedding_192 = StudentRepository.validate_embedding(
            embeddings.get("embedding_192"),
            192
        )

        embedding_512 = StudentRepository.validate_embedding(
            embeddings.get("embedding"),
            512
        )

<<<<<<< HEAD
=======
        embedding_model = embeddings.get("model")

>>>>>>> origin/dtk
        if embedding_192 is None or embedding_512 is None:
            raise StudentRegistrationError(
                "Face Service không trả về đầy đủ hai vector."
            )

<<<<<<< HEAD
        return embedding_192, embedding_512
=======
        if embedding_model != "mbf":
            raise StudentRegistrationError(
                "Face Service không trả về đúng model MBF."
            )

        return embedding_192, embedding_512, embedding_model
>>>>>>> origin/dtk

    # ---------- Chống trùng ----------

    @staticmethod
    def _ensure_photo_not_duplicate(digest, exclude_student_id=None):
        dup = StudentRepository.find_by_photo_sha256(
            digest,
            exclude_student_id=exclude_student_id,
        )

        if dup is not None:
            raise DuplicatePhotoError(
                student_id=dup.student_id
            )

    @classmethod
<<<<<<< HEAD
    def _ensure_face_not_duplicate(cls, embedding_512, exclude_student_id=None):
        dup = StudentRepository.find_duplicate_face(
            embedding_512,
            cls.face_duplicate_threshold(),
            exclude_student_id=exclude_student_id,
        )

        if dup is not None:
            raise DuplicateFaceError(student_id=dup.student_id)
=======
    def _ensure_face_not_duplicate(
        cls,
        embedding_512,
        model,
        exclude_student_id=None,
    ):
        client = get_face_service_client()

        threshold = client.get_threshold(model)

        dup = StudentRepository.find_duplicate_face(
            embedding_512,
            threshold,
            exclude_student_id=exclude_student_id,
            model=model,
        )

        if dup is not None:
            raise DuplicateFaceError(
                student_id=dup.student_id
            )
>>>>>>> origin/dtk

    @staticmethod
    def _is_sha256_conflict(exc: IntegrityError) -> bool:
        return SHA256_UNIQUE_INDEX in str(getattr(exc, "orig", exc))

    @staticmethod
    def _cleanup_photo(filename):
        if not filename:
            return
        try:
            StudentPhotoService.delete_photo(filename)
        except Exception:
            logging.exception("Failed to clean up student photo")

    # ---------- Đăng ký ----------

    @classmethod
    def register_student(cls, data, photo):
        prepared = cls.prepare_registration(data, photo)

        student_data = prepared["student_data"]
        student_id = student_data["student_id"]
        subject_id = student_data.pop("subject_id", None)

        existing = StudentRepository.get_by_id(student_id)

        if existing:
            raise StudentRegistrationError(
                f"Sinh viên '{student_id}' đã tồn tại."
            )

        # 1. Trùng file ảnh (rẻ, kiểm tra trước khi gọi Face Service)
        digest = StudentPhotoService.compute_sha256(prepared["image_bytes"])
        cls._ensure_photo_not_duplicate(digest)

        # 2. Sinh vector rồi kiểm tra trùng khuôn mặt
<<<<<<< HEAD
        embedding_192, embedding_512 = cls.extract_face_embeddings(
            prepared["image_bytes"],
            prepared["extension"]
        )
        cls._ensure_face_not_duplicate(embedding_512)
=======
        embedding_192, embedding_512, embedding_model = cls.extract_face_embeddings(
            prepared["image_bytes"],
            prepared["extension"]
        )
        cls._ensure_face_not_duplicate(
            embedding_512,
            model=embedding_model,
        )
        cls._ensure_legacy_face_not_duplicate(
            prepared["image_bytes"],
            prepared["extension"],
        )
>>>>>>> origin/dtk

        photo_filename = None

        try:
            photo_filename = StudentPhotoService.save_photo(photo)

            student_data["photo_path"] = photo_filename
            student_data["photo_sha256"] = digest
            student_data["face_embedding"] = embedding_192
            student_data["face_embedding_512"] = embedding_512
<<<<<<< HEAD
=======
            student_data["face_embedding_512_model"] = embedding_model
>>>>>>> origin/dtk

            student = StudentRepository.create_student(
                student_data,
                subject_id=subject_id
            )

        except IntegrityError as exc:
            db.session.rollback()
            cls._cleanup_photo(photo_filename)

            if cls._is_sha256_conflict(exc):
                duplicate = StudentRepository.find_by_photo_sha256(
                    digest,
                    exclude_student_id=student_id
                )

                raise DuplicatePhotoError(
                    student_id=(
                        duplicate.student_id
                        if duplicate is not None
                        else None
                    )
                ) from exc

            raise

        except Exception:
            db.session.rollback()
            cls._cleanup_photo(photo_filename)
            raise

        return student

    # ---------- Đổi ảnh ----------

    @classmethod
    def update_student_photo(cls, student_id, photo):
        student = StudentRepository.get_by_id(student_id)

        if not student:
            raise StudentRegistrationError(
                f"Sinh viên '{student_id}' không tồn tại."
            )

        old_photo = student.photo_path

        image_bytes, extension = (
            StudentPhotoService.validate_photo(photo)
        )

        # 1. Trùng file ảnh, loại trừ chính sinh viên này
        digest = StudentPhotoService.compute_sha256(image_bytes)
        cls._ensure_photo_not_duplicate(digest, exclude_student_id=student_id)

        # 2. Sinh vector rồi kiểm tra trùng khuôn mặt, loại trừ chính sinh viên này
<<<<<<< HEAD
        embedding_192, embedding_512 = (
            cls.extract_face_embeddings(image_bytes, extension)
        )
        cls._ensure_face_not_duplicate(embedding_512, exclude_student_id=student_id)
=======
        embedding_192, embedding_512, embedding_model = (
            cls.extract_face_embeddings(image_bytes, extension)
        )

        cls._ensure_face_not_duplicate(
            embedding_512,
            model=embedding_model,
            exclude_student_id=student_id,
        )

        cls._ensure_legacy_face_not_duplicate(
            image_bytes,
            extension,
            exclude_student_id=student_id,
        )
>>>>>>> origin/dtk

        new_photo = None

        try:
            new_photo = StudentPhotoService.save_photo(photo)

            update_data = {
                "photo_path": new_photo,
                "photo_sha256": digest,
                "face_embedding": embedding_192,
                "face_embedding_512": embedding_512,
<<<<<<< HEAD
=======
                "face_embedding_512_model": embedding_model,
>>>>>>> origin/dtk
            }

            updated = StudentRepository.update_student(
                student_id,
                update_data
            )

            if updated is None:
                raise StudentRegistrationError(
                    "Không thể cập nhật ảnh sinh viên."
                )

        except IntegrityError as exc:
            db.session.rollback()
            cls._cleanup_photo(new_photo)

            if cls._is_sha256_conflict(exc):
                duplicate = StudentRepository.find_by_photo_sha256(
                    digest,
                    exclude_student_id=student_id
                )

                raise DuplicatePhotoError(
                    student_id=(
                        duplicate.student_id
                        if duplicate is not None
                        else None
                    )
                ) from exc

            raise

        except Exception:
            db.session.rollback()
            cls._cleanup_photo(new_photo)
            raise

        # Chỉ xóa ảnh cũ sau khi DB cập nhật thành công
        if (
            old_photo
            and old_photo != new_photo
            and re.fullmatch(r"[a-f0-9]{32}\.(jpg|png)", old_photo)
        ):
            try:
                StudentPhotoService.delete_photo(old_photo)
            except Exception:
                logging.exception("Failed to delete old student photo")

<<<<<<< HEAD
        return updated
=======
        return updated

    @classmethod
    def _ensure_legacy_face_not_duplicate(
        cls,
        image_bytes,
        extension,
        exclude_student_id=None,
    ):
        if not StudentRepository.has_face_embeddings(
            model="r50",
            exclude_student_id=exclude_student_id,
        ):
            return

        client = get_face_service_client()

        embeddings = client.extract_embeddings(
            image_bytes,
            filename=f"student{extension}",
            model="r50",
            include_192=False,
        )

        embedding_r50 = StudentRepository.validate_embedding(
            embeddings.get("embedding"),
            512,
        )

        if (
            embedding_r50 is None
            or embeddings.get("model") != "r50"
        ):
            raise StudentRegistrationError(
                "Không thể kiểm tra trùng khuôn mặt R50."
            )

        cls._ensure_face_not_duplicate(
            embedding_r50,
            model="r50",
            exclude_student_id=exclude_student_id,
        )
>>>>>>> origin/dtk
