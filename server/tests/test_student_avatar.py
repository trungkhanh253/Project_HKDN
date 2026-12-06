import base64
import hashlib
import io

import pytest
from PIL import Image

from app.services.student_photo_service import (
    StudentPhotoService,
    PhotoValidationError,
)


@pytest.fixture
def photo_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path))
    return tmp_path


def create_image():
    buffer = io.BytesIO()

    image = Image.new(
        "RGB",
        (2000, 1500),
        color="blue",
    )

    image.save(buffer, format="PNG")

    return buffer.getvalue()


def test_normalize_avatar():
    content = create_image()

    result = StudentPhotoService.normalize_avatar(content)

    assert len(result) <= 256 * 1024

    with Image.open(io.BytesIO(result)) as image:
        assert image.format == "JPEG"
        assert max(image.size) <= 1024
        assert image.size == (1024, 768)


def test_save_photo_from_bytes(photo_dir):
    content = create_image()

    filename = StudentPhotoService.save_photo_from_bytes(
        content
    )

    file_path = photo_dir / filename

    assert filename.endswith(".jpg")
    assert file_path.is_file()
    assert file_path.stat().st_size <= 256 * 1024

    with Image.open(file_path) as image:
        assert image.format == "JPEG"
        assert max(image.size) <= 1024


def test_save_photo_from_base64(photo_dir):
    content = create_image()
    encoded = base64.b64encode(content).decode("ascii")

    filename = StudentPhotoService.save_photo_from_base64(
        encoded
    )

    file_path = photo_dir / filename

    assert file_path.is_file()
    assert file_path.stat().st_size <= 256 * 1024

    with Image.open(file_path) as image:
        assert image.format == "JPEG"
        assert max(image.size) <= 1024


def test_read_photo(photo_dir):
    filename = StudentPhotoService.save_photo_from_bytes(
        create_image()
    )

    content = StudentPhotoService.read_photo(filename)

    assert isinstance(content, bytes)
    assert content == (photo_dir / filename).read_bytes()


def test_read_photo_as_base64(photo_dir):
    filename = StudentPhotoService.save_photo_from_bytes(
        create_image()
    )

    encoded = StudentPhotoService.read_photo_as_base64(
        filename
    )

    decoded = base64.b64decode(encoded, validate=True)

    assert len(decoded) <= 256 * 1024

    with Image.open(io.BytesIO(decoded)) as image:
        assert image.format == "JPEG"
        assert max(image.size) <= 1024


def test_compute_sha256():
    content = create_image()

    result = StudentPhotoService.compute_sha256(content)

    assert len(result) == 64
    assert result == hashlib.sha256(content).hexdigest()


def test_invalid_base64(photo_dir):
    with pytest.raises(PhotoValidationError):
        StudentPhotoService.save_photo_from_base64(
            "invalid@@base64"
        )

    assert not list(photo_dir.iterdir())


def test_invalid_image(photo_dir):
    with pytest.raises(PhotoValidationError):
        StudentPhotoService.save_photo_from_bytes(
            b"invalid image"
        )

    assert not list(photo_dir.iterdir())


def test_path_traversal(photo_dir):
    with pytest.raises(PhotoValidationError):
        StudentPhotoService.read_photo("../secret.txt")


def test_photo_not_found(photo_dir):
    with pytest.raises(FileNotFoundError):
        StudentPhotoService.read_photo("not_found.jpg")


def test_normalize_large_avatar():
    image = Image.effect_noise((1800, 1400), 100).convert("RGB")

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95)

    result = StudentPhotoService.normalize_avatar(
        buffer.getvalue()
    )

    assert len(result) <= 256 * 1024

    with Image.open(io.BytesIO(result)) as normalized:
        assert normalized.format == "JPEG"
        assert max(normalized.size) <= 1024