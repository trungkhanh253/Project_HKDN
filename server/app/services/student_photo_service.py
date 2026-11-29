import io
import os
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from werkzeug.datastructures import FileStorage


class PhotoValidationError(ValueError):
    pass


class StudentPhotoService:

    MAX_FILE_SIZE = 5 * 1024 * 1024
    MAX_PIXELS = 20_000_000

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