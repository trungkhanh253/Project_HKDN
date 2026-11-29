from app.repositories.student_repository import StudentRepository
from app.services.student_photo_service import StudentPhotoService
from app.services.face_service_client import get_face_service_client
from app import db
import logging
import re

class StudentRegistrationError(ValueError):
    pass


class StudentRegistrationService:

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
            filename=f"student{extension}"
        )

        embedding_192 = StudentRepository.validate_embedding(
            embeddings.get("embedding_192"),
            192
        )

        embedding_512 = StudentRepository.validate_embedding(
            embeddings.get("embedding"),
            512
        )

        if embedding_192 is None or embedding_512 is None:
            raise StudentRegistrationError(
                "Face Service không trả về đầy đủ hai vector."
            )

        return embedding_192, embedding_512

    @classmethod
    def register_student(cls, data, photo):
        prepared = cls.prepare_registration(data, photo)

        student_data = prepared["student_data"]
        student_id = student_data["student_id"]
        subject_id = student_data.pop("subject_id", None)

        # Kiểm tra sinh viên đã tồn tại
        existing = StudentRepository.get_by_id(student_id)

        if existing:
            raise StudentRegistrationError(
                f"Sinh viên '{student_id}' đã tồn tại."
            )

        # Gọi Face Service thật để sinh cả hai vector
        embedding_192, embedding_512 = cls.extract_face_embeddings(
            prepared["image_bytes"],
            prepared["extension"]
        )

        photo_filename = None

        try:
            # Lưu ảnh sinh viên
            photo_filename = StudentPhotoService.save_photo(photo)

            # Gán dữ liệu nhận diện
            student_data["photo_path"] = photo_filename
            student_data["face_embedding"] = embedding_192
            student_data["face_embedding_512"] = embedding_512

            # Lưu database
            student = StudentRepository.create_student(
                student_data,
                subject_id=subject_id
            )

        except Exception:
            db.session.rollback()

            if photo_filename:
                try:
                    StudentPhotoService.delete_photo(
                        photo_filename
                    )
                except OSError:
                    logging.exception(
                        "Failed to clean up student photo"
                    )

            raise

        return student


    @classmethod
    def update_student_photo(cls, student_id, photo):
        # Kiểm tra sinh viên tồn tại
        student = StudentRepository.get_by_id(student_id)

        if not student:
            raise StudentRegistrationError(
                f"Sinh viên '{student_id}' không tồn tại."
            )

        # Ghi nhớ ảnh cũ
        old_photo = student.photo_path

        # Kiểm tra ảnh mới
        image_bytes, extension = (
            StudentPhotoService.validate_photo(photo)
        )

        # Sinh lại cả hai vector từ ảnh mới
        embedding_192, embedding_512 = (
            cls.extract_face_embeddings(
                image_bytes,
                extension
            )
        )

        new_photo = None

        try:
            # Lưu ảnh mới
            new_photo = StudentPhotoService.save_photo(photo)

            # Cập nhật ảnh và hai vector
            update_data = {
                "photo_path": new_photo,
                "face_embedding": embedding_192,
                "face_embedding_512": embedding_512,
            }

            updated = StudentRepository.update_student(
                student_id,
                update_data
            )

            if updated is None:
                raise StudentRegistrationError(
                    "Không thể cập nhật ảnh sinh viên."
                )

        except Exception:
            db.session.rollback()

            # Xóa ảnh mới nếu cập nhật thất bại
            if new_photo:
                try:
                    StudentPhotoService.delete_photo(new_photo)
                except Exception:
                    logging.exception(
                        "Failed to clean up new student photo"
                    )

            raise

        # Chỉ xóa ảnh cũ sau khi DB cập nhật thành công.
        # Chỉ xử lý tên ảnh do StudentPhotoService tạo.
        if (
            old_photo
            and old_photo != new_photo
            and re.fullmatch(
                r"[a-f0-9]{32}\.(jpg|png)",
                old_photo
            )
        ):
            try:
                StudentPhotoService.delete_photo(old_photo)
            except Exception:
                logging.exception(
                    "Failed to delete old student photo"
                )

        return updated