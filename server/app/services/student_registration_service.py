import hashlib
import logging
import os
import re
import io
from werkzeug.datastructures import FileStorage
from app.services.face_crop_service import (
    FaceCropService,
    FaceCropError,
)
from sqlalchemy.exc import IntegrityError

from app import db
from app.repositories.student_repository import StudentRepository
from app.services.face_service_client import get_face_service_client
from app.services.student_photo_service import StudentPhotoService
from app.services.checkin_password_service import (
    normalize_checkin_password,
)
SHA256_UNIQUE_INDEX = "uq_students_photo_sha256_active"


class StudentRegistrationError(ValueError):
    pass


class FirstFaceConflict(StudentRegistrationError):
    code = "FACE_ALREADY_REGISTERED"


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
    def auto_crop_photo(photo):
        image_bytes, _ = StudentPhotoService.validate_photo(photo)

        try:
            cropped_bytes = FaceCropService.crop_face(image_bytes)

            logging.info(
                "[AUTO_CROP] Crop successful: %s -> %s bytes",
                len(image_bytes),
                len(cropped_bytes),
            )

            return FileStorage(
                stream=io.BytesIO(cropped_bytes),
                filename="student.jpg",
                content_type="image/jpeg",
            )

        except FaceCropError as exc:
            logging.warning(
                "[AUTO_CROP] Using original image: %s",
                str(exc),
            )

            photo.stream.seek(0)
            return photo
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

        for field in ("email", "phone", "class_name", "subject_id"):
            value = data.get(field)

            if value is not None:
                if not isinstance(value, str):
                    raise StudentRegistrationError(
                        f"Trường {field} không hợp lệ."
                    )

                result[field] = value.strip() or None
                if field == "email" and result[field] and len(result[field]) > 255:
                    raise StudentRegistrationError(
                        "Địa chỉ email không được vượt quá 255 ký tự."
                    )

        if "date_of_birth" in data and data["date_of_birth"] is not None:
            if not isinstance(data["date_of_birth"], str):
                raise StudentRegistrationError(
                    "Trường date_of_birth không hợp lệ."
                )

        # Kiểm tra và giữ lại hash mật khẩu điểm danh
        # Chuẩn hóa mật khẩu điểm danh
        if "checkin_password" in data:
            try:
                result["checkin_password"] = (
                    normalize_checkin_password(
                        data["checkin_password"]
                    )
                )
            except ValueError as exc:
                raise StudentRegistrationError(
                    str(exc)
                ) from exc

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
            filename=f"student{extension}",
            model="r50",
            include_192=True,
        )

        embedding_192 = StudentRepository.validate_embedding(
            embeddings.get("embedding_192"),
            192
        )

        embedding_512 = StudentRepository.validate_embedding(
            embeddings.get("embedding"),
            512
        )

        embedding_model = embeddings.get("model")

        if embedding_192 is None or embedding_512 is None:
            raise StudentRegistrationError(
                "Face Service không trả về đầy đủ hai vector."
            )

        if embedding_model != "r50":
            raise StudentRegistrationError(
                "Face Service không trả về đúng model R50."
            )

        return embedding_192, embedding_512, embedding_model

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
            # The chained database exception can contain embedding parameters.
            logging.error("Failed to clean up student photo")

    # ---------- Đăng ký ----------

    @classmethod
    def register_student(cls, data, photo):
        # if photo is not None and photo.filename:
        #     photo = cls.auto_crop_photo(photo)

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

        photo_filename = None

        try:
            photo_filename = StudentPhotoService.save_photo(photo)

            student_data["photo_path"] = photo_filename
            student_data["photo_sha256"] = digest
            student_data["face_embedding"] = embedding_192
            student_data["face_embedding_512"] = embedding_512
            student_data["face_embedding_512_model"] = embedding_model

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

    @staticmethod
    def needs_r50_update(student):
        from app.services.face_matching_service import extract_student_stored_vector_and_model_512
        _, model, error = extract_student_stored_vector_and_model_512(student)
        return (student.face_embedding_512 is not None or student.face_embedding is not None) and (bool(error) or model != "r50")

    @classmethod
    def request_reference(cls, student):
        """Reject an already valid R50 enrollment; bind replacement to original data."""
        if cls.needs_r50_update(student):
            digest = hashlib.sha256()
            for vector in (student.face_embedding_512, student.face_embedding):
                if vector is not None:
                    digest.update(repr(list(vector)).encode("utf-8"))
            digest.update((student.face_embedding_512_model or "").encode())
            digest.update((student.photo_path or "").encode())
            return digest.hexdigest()
        if student.face_embedding_512 is not None:
            return None
        return ""

    @classmethod
    def approve_face_request(cls, student_id, image_bytes, reference):
        # Use the normal R50 + legacy 192D registration path; never persist a
        # phone-supplied vector. Keep the exact photo the lecturer reviewed.
        photo = FileStorage(stream=io.BytesIO(image_bytes), filename="request.jpg")
        return cls.update_student_photo(student_id, photo, approval_reference=reference)

    @classmethod
    def update_student_photo(
        cls,
        student_id,
        photo,
        student_data=None,
        *,
        approval_reference=None,
    ):
        student = StudentRepository.get_by_id(student_id, for_update=True)

        if not student:
            raise StudentRegistrationError(
                f"Sinh viên '{student_id}' không tồn tại."
            )

        if approval_reference is not None and approval_reference != cls.request_reference(student):
            raise FirstFaceConflict("Sinh viên đã đăng ký hoặc thay đổi khuôn mặt.")

        old_photo = student.photo_path

        if approval_reference is None:
            photo = cls.auto_crop_photo(photo)

        image_bytes, extension = (
            StudentPhotoService.validate_photo(photo)
        )

        # 1. Trùng file ảnh, loại trừ chính sinh viên này
        digest = StudentPhotoService.compute_sha256(image_bytes)
        cls._ensure_photo_not_duplicate(digest, exclude_student_id=student_id)

        # 2. Sinh vector rồi kiểm tra trùng khuôn mặt, loại trừ chính sinh viên này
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

        new_photo = None

        try:
            new_photo = StudentPhotoService.save_photo(photo)

            allowed_fields = (
                "full_name",
                "email",
                "phone",
                "class_name",
            )

            update_data = {
                field: student_data[field]
                for field in allowed_fields
                if student_data is not None
                and field in student_data
            }

            update_data.update({
                "photo_path": new_photo,
                "photo_sha256": digest,
                "face_embedding": embedding_192,
                "face_embedding_512": embedding_512,
                "face_embedding_512_model": embedding_model,
            })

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
