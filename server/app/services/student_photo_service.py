import io
import os
import uuid
from pathlib import Path
import base64
import binascii
import hashlib

from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.datastructures import FileStorage


class PhotoValidationError(ValueError):
    pass


class StudentPhotoService:

    MAX_FILE_SIZE = 5 * 1024 * 1024
    MAX_PIXELS = 20_000_000
    MAX_AVATAR_SIZE = 256 * 1024
    MAX_AVATAR_DIMENSION = 1024

    ALLOWED_FORMATS = {
        "JPEG": ".jpg",
        "PNG": ".png",
    }

    @classmethod
    def validate_photo(cls, photo: FileStorage):
        if photo is None or not photo.filename:
            raise PhotoValidationError(
                "Vui lòng cung cấp ảnh sinh viên."
            )

        photo.stream.seek(0)
        content = photo.stream.read(cls.MAX_FILE_SIZE + 1)
        photo.stream.seek(0)

        if not content:
            raise PhotoValidationError(
                "File ảnh không có dữ liệu."
            )

        if len(content) > cls.MAX_FILE_SIZE:
            raise PhotoValidationError(
                "Dung lượng ảnh không được vượt quá 5MB."
            )

        try:
            with Image.open(io.BytesIO(content)) as image:
                image_format = image.format

                if image_format not in cls.ALLOWED_FORMATS:
                    raise PhotoValidationError(
                        "Chỉ hỗ trợ ảnh JPEG và PNG."
                    )

                if image.width * image.height > cls.MAX_PIXELS:
                    raise PhotoValidationError(
                        "Kích thước ảnh quá lớn."
                    )

                image.verify()

            with Image.open(io.BytesIO(content)) as image:
                image.load()

        except (
            UnidentifiedImageError,
            OSError,
            SyntaxError,
            Image.DecompressionBombError,
        ) as exc:
            raise PhotoValidationError(
                "File ảnh không hợp lệ hoặc đã bị hỏng."
            ) from exc

        return content, cls.ALLOWED_FORMATS[image_format]

    @classmethod
    def _upload_directory(cls):
        return Path(
            os.getenv(
                "STUDENT_PHOTO_DIR",
                "uploads/students"
            )
        ).resolve()

    @classmethod
    def save_photo(cls, photo: FileStorage):
        content, extension = cls.validate_photo(photo)

        upload_dir = cls._upload_directory()
        upload_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{uuid.uuid4().hex}{extension}"
        file_path = upload_dir / filename

        try:
            with file_path.open("xb") as file:
                file.write(content)

        except OSError:
            file_path.unlink(missing_ok=True)
            raise

        return filename

    @classmethod
    def delete_photo(cls, filename: str):
        if not filename:
            return

        upload_dir = cls._upload_directory()
        file_path = (upload_dir / filename).resolve()

        if file_path.parent != upload_dir:
            raise PhotoValidationError(
                "Đường dẫn ảnh không hợp lệ."
            )

        file_path.unlink(missing_ok=True)

    @classmethod
    def normalize_avatar(cls, content: bytes) -> bytes:
        if not isinstance(content, bytes) or not content:
            raise PhotoValidationError("Dữ liệu ảnh không hợp lệ.")

        if len(content) > cls.MAX_FILE_SIZE:
            raise PhotoValidationError("Ảnh vượt quá 5MB.")

        try:
            with Image.open(io.BytesIO(content)) as image:
                if image.format not in cls.ALLOWED_FORMATS:
                    raise PhotoValidationError(
                        "Chỉ hỗ trợ ảnh JPEG và PNG."
                    )

                if image.width * image.height > cls.MAX_PIXELS:
                    raise PhotoValidationError(
                        "Kích thước ảnh quá lớn."
                    )

                image.load()
                image = ImageOps.exif_transpose(image)
                image = image.convert("RGB")

                image.thumbnail(
                    (
                        cls.MAX_AVATAR_DIMENSION,
                        cls.MAX_AVATAR_DIMENSION,
                    ),
                    Image.Resampling.LANCZOS,
                )

                while True:
                    for quality in (90, 80, 70, 60, 50, 40, 30):
                        buffer = io.BytesIO()

                        image.save(
                            buffer,
                            format="JPEG",
                            quality=quality,
                            optimize=True,
                        )

                        result = buffer.getvalue()

                        if len(result) <= cls.MAX_AVATAR_SIZE:
                            return result

                    if max(image.size) <= 64:
                        break

                    image = image.resize(
                        (
                            max(1, int(image.width * 0.8)),
                            max(1, int(image.height * 0.8)),
                        ),
                        Image.Resampling.LANCZOS,
                    )

        except (
            UnidentifiedImageError,
            OSError,
            SyntaxError,
            Image.DecompressionBombError,
        ) as exc:
            raise PhotoValidationError(
                "File ảnh không hợp lệ hoặc đã bị hỏng."
            ) from exc

        raise PhotoValidationError(
            "Không thể chuẩn hóa avatar xuống 256KB."
        )

    @classmethod
    def save_photo_from_bytes(cls, content: bytes) -> str:
        normalized = cls.normalize_avatar(content)

        upload_dir = cls._upload_directory()
        upload_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{uuid.uuid4().hex}.jpg"
        file_path = upload_dir / filename

        with file_path.open("xb") as file:
            try:
                file.write(normalized)
            except OSError:
                file_path.unlink(missing_ok=True)
                raise

        return filename

    @classmethod
    def save_photo_from_base64(cls, content: str) -> str:
        if not isinstance(content, str) or not content:
            raise PhotoValidationError(
                "Dữ liệu Base64 không hợp lệ."
            )

        max_encoded_size = 4 * ((cls.MAX_FILE_SIZE + 2) // 3)

        if len(content) > max_encoded_size:
            raise PhotoValidationError(
                "Dữ liệu ảnh Base64 quá lớn."
            )

        try:
            decoded = base64.b64decode(
                content,
                validate=True,
            )

        except (binascii.Error, ValueError) as exc:
            raise PhotoValidationError(
                "Không thể giải mã ảnh Base64."
            ) from exc

        return cls.save_photo_from_bytes(decoded)

    @classmethod
    def read_photo(cls, filename: str) -> bytes:
        if not filename:
            raise PhotoValidationError(
                "Tên file ảnh không hợp lệ."
            )

        upload_dir = cls._upload_directory()
        file_path = (upload_dir / filename).resolve()

        if file_path.parent != upload_dir:
            raise PhotoValidationError(
                "Đường dẫn ảnh không hợp lệ."
            )

        if not file_path.is_file():
            raise FileNotFoundError(
                "Không tìm thấy file ảnh sinh viên."
            )

        with file_path.open("rb") as file:
            content = file.read(cls.MAX_FILE_SIZE + 1)

        if len(content) > cls.MAX_FILE_SIZE:
            raise PhotoValidationError(
                "Dung lượng ảnh vượt quá giới hạn."
            )

        return content

    @classmethod
    def read_photo_as_base64(cls, filename: str) -> str:
        content = cls.read_photo(filename)
        normalized = cls.normalize_avatar(content)

        return base64.b64encode(normalized).decode("ascii")

    @staticmethod
    def compute_sha256(content: bytes) -> str:
        if not isinstance(content, bytes) or not content:
            raise PhotoValidationError(
                "Dữ liệu ảnh không hợp lệ."
            )

        return hashlib.sha256(content).hexdigest()