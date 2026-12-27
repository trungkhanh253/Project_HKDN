import io
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
from werkzeug.datastructures import FileStorage
from sqlalchemy.exc import IntegrityError
from app.services.student_registration_service import (
    StudentRegistrationError,
)

from app.services.student_registration_service import (
    StudentRegistrationService,
    FaceAlreadyRegisteredError,
    DuplicatePhotoError,
    StudentRepository,
    SHA256_UNIQUE_INDEX,
    db,
)

from app.services.student_photo_service import (
    StudentPhotoService,
)


@pytest.fixture
def photo():
    buffer = io.BytesIO()

    Image.new(
        "RGB", (100, 100), "blue"
    ).save(buffer, format="JPEG")

    buffer.seek(0)

    return FileStorage(
        stream=buffer,
        filename="student.jpg",
        content_type="image/jpeg",
    )


@pytest.fixture
def setup_mocks(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "STUDENT_PHOTO_DIR", str(tmp_path)
    )

    mocks = SimpleNamespace(
        get_student=Mock(return_value=None),
        find_hash=Mock(return_value=None),
        find_face=Mock(return_value=None),
        has_face_embeddings=Mock(return_value=False),
        extract=Mock(
            return_value=(
                [0.1] * 192,
                [0.1] * 512,
                "mbf",
            )
        ),
        create=Mock(),
        update=Mock(),
        rollback=Mock(),
    )

    monkeypatch.setattr(
        StudentRepository,
        "get_by_id",
        mocks.get_student
    )

    monkeypatch.setattr(
        StudentRepository,
        "find_by_photo_sha256",
        mocks.find_hash
    )

    monkeypatch.setattr(
        StudentRepository,
        "find_duplicate_face",
        mocks.find_face
    )

    monkeypatch.setattr(
        StudentRegistrationService,
        "extract_face_embeddings",
        mocks.extract
    )

    monkeypatch.setattr(
        StudentRepository,
        "create_student",
        mocks.create
    )

    monkeypatch.setattr(
        StudentRepository,
        "update_student",
        mocks.update
    )

    monkeypatch.setattr(
        db.session,
        "rollback",
        mocks.rollback
    )

    monkeypatch.setattr(
        StudentRepository,
        "has_face_embeddings",
        mocks.has_face_embeddings,
    )

    return mocks


def test_duplicate_photo_exception():
    error = DuplicatePhotoError(
        student_id="SV001"
    )

    assert isinstance(
        error, FaceAlreadyRegisteredError
    )

    assert error.code == "FACE_ALREADY_REGISTERED"
    assert error.student_id == "SV001"


def test_duplicate_sha256(setup_mocks):
    setup_mocks.find_hash.return_value = (
        SimpleNamespace(student_id="SV001")
    )

    with pytest.raises(DuplicatePhotoError) as exc:
        StudentRegistrationService \
            ._ensure_photo_not_duplicate("a" * 64)

    assert exc.value.student_id == "SV001"


def test_non_duplicate_sha256(setup_mocks):
    StudentRegistrationService \
        ._ensure_photo_not_duplicate("a" * 64)

    setup_mocks.find_hash.assert_called_once()


def test_register_duplicate_photo(
    photo, setup_mocks, tmp_path
):
    setup_mocks.find_hash.return_value = (
        SimpleNamespace(student_id="SV001")
    )

    with pytest.raises(DuplicatePhotoError) as exc:
        StudentRegistrationService.register_student(
            {
                "student_id": "SV002",
                "full_name": "Sinh vien B",
            },
            photo,
        )

    assert exc.value.student_id == "SV001"

    setup_mocks.extract.assert_not_called()
    setup_mocks.create.assert_not_called()

    assert list(tmp_path.iterdir()) == []


def test_update_duplicate_photo(
    photo, setup_mocks, tmp_path
):
    old_photo = "a" * 32 + ".jpg"
    old_path = tmp_path / old_photo
    old_path.write_bytes(b"old-photo")

    setup_mocks.get_student.return_value = (
        SimpleNamespace(
            student_id="SV002",
            photo_path=old_photo,
        )
    )

    setup_mocks.find_hash.return_value = (
        SimpleNamespace(student_id="SV001")
    )

    with pytest.raises(DuplicatePhotoError) as exc:
        StudentRegistrationService.update_student_photo(
            "SV002", photo
        )

    assert exc.value.student_id == "SV001"

    setup_mocks.extract.assert_not_called()
    setup_mocks.update.assert_not_called()

    assert old_path.read_bytes() == b"old-photo"
    assert len(list(tmp_path.iterdir())) == 1


def test_exclude_current_student(setup_mocks):
    digest = "a" * 64

    StudentRegistrationService \
        ._ensure_photo_not_duplicate(
            digest,
            exclude_student_id="SV001"
        )

    setup_mocks.find_hash.assert_called_once_with(
        digest,
        exclude_student_id="SV001"
    )


def test_register_saves_sha256(
    photo, setup_mocks, tmp_path
):
    content = photo.stream.read()
    photo.stream.seek(0)

    expected_hash = (
        StudentPhotoService.compute_sha256(content)
    )

    StudentRegistrationService.register_student(
        {
            "student_id": "SV001",
            "full_name": "Sinh vien A",
        },
        photo,
    )

    saved_data = setup_mocks.create.call_args.args[0]

    assert saved_data["photo_sha256"] == expected_hash

    assert saved_data["face_embedding_512_model"] == "mbf"
    assert len(saved_data["face_embedding"]) == 192
    assert len(saved_data["face_embedding_512"]) == 512

    saved_path = tmp_path / saved_data["photo_path"]

    assert saved_path.exists()

    assert StudentPhotoService.compute_sha256(
        saved_path.read_bytes()
    ) == expected_hash


def test_update_saves_sha256(
    photo, setup_mocks, tmp_path
):
    setup_mocks.get_student.return_value = (
        SimpleNamespace(
            student_id="SV001",
            photo_path=None,
        )
    )

    content = photo.stream.read()
    photo.stream.seek(0)

    expected_hash = (
        StudentPhotoService.compute_sha256(content)
    )

    StudentRegistrationService.update_student_photo(
        "SV001", photo
    )

    saved_data = setup_mocks.update.call_args.args[1]

    assert saved_data["photo_sha256"] == expected_hash
    assert saved_data["face_embedding_512_model"] == "mbf"
    assert len(saved_data["face_embedding"]) == 192
    assert len(saved_data["face_embedding_512"]) == 512

    saved_path = tmp_path / saved_data["photo_path"]

    assert saved_path.exists()

    assert StudentPhotoService.compute_sha256(
        saved_path.read_bytes()
    ) == expected_hash


def test_register_sha256_integrity_error(
    photo, setup_mocks, tmp_path
):
    setup_mocks.find_hash.side_effect = [
        None,
        SimpleNamespace(student_id="SV001"),
    ]

    setup_mocks.create.side_effect = IntegrityError(
        "INSERT",
        {},
        Exception(SHA256_UNIQUE_INDEX),
    )

    with pytest.raises(DuplicatePhotoError) as exc:
        StudentRegistrationService.register_student(
            {
                "student_id": "SV002",
                "full_name": "Sinh vien B",
            },
            photo,
        )

    assert exc.value.student_id == "SV001"

    setup_mocks.rollback.assert_called_once()

    assert list(tmp_path.iterdir()) == []


def test_update_sha256_integrity_error(
    photo, setup_mocks, tmp_path
):
    old_photo = "a" * 32 + ".jpg"
    old_path = tmp_path / old_photo
    old_path.write_bytes(b"old-photo")

    setup_mocks.get_student.return_value = (
        SimpleNamespace(
            student_id="SV002",
            photo_path=old_photo,
        )
    )

    setup_mocks.find_hash.side_effect = [
        None,
        SimpleNamespace(student_id="SV001"),
    ]

    setup_mocks.update.side_effect = IntegrityError(
        "UPDATE",
        {},
        Exception(SHA256_UNIQUE_INDEX),
    )

    with pytest.raises(DuplicatePhotoError) as exc:
        StudentRegistrationService.update_student_photo(
            "SV002", photo
        )

    assert exc.value.student_id == "SV001"

    setup_mocks.rollback.assert_called_once()

    assert old_path.read_bytes() == b"old-photo"
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize(
    "password_hash",
    [
        '$checkin$1$600000$00112233445566778899aabbccddeeff$b6579bd51794353d1c7e3ddad2e44147ca2e049455c4813a62acc57c100565ec',
    ],
)
def test_validate_checkin_password(password_hash):
    data = {
        "student_id": "SV001",
        "full_name": "Sinh vien A",
        "checkin_password": password_hash,
    }

    result = StudentRegistrationService.validate_student_data(data)

    assert result["checkin_password"] == password_hash


@pytest.mark.parametrize(
    "password_hash",
    [
        "$checkin$test",
        "pbkdf2_sha256$test",
        "",
        123456,
        "pbkdf2:test",
    ],
)
def test_reject_invalid_checkin_password(password_hash):
    data = {
        "student_id": "SV001",
        "full_name": "Sinh vien A",
        "checkin_password": password_hash,
    }

    with pytest.raises(
        StudentRegistrationError,
        match="checkin_password"
    ):
        StudentRegistrationService.validate_student_data(data)


def test_optional_checkin_password():
    data = {
        "student_id": "SV001",
        "full_name": "Sinh vien A",
    }

    result = StudentRegistrationService.validate_student_data(data)

    assert "checkin_password" not in result


def test_null_checkin_password():
    data = {
        "student_id": "SV001",
        "full_name": "Sinh vien A",
        "checkin_password": None,
    }

    result = StudentRegistrationService.validate_student_data(data)

    assert result["checkin_password"] is None


def test_register_saves_checkin_password(photo, setup_mocks):
    password_hash = '$checkin$1$600000$00112233445566778899aabbccddeeff$b6579bd51794353d1c7e3ddad2e44147ca2e049455c4813a62acc57c100565ec'

    StudentRegistrationService.register_student(
        {
            "student_id": "SV001",
            "full_name": "Sinh vien A",
            "checkin_password": password_hash,
        },
        photo,
    )

    saved_data = setup_mocks.create.call_args.args[0]

    assert saved_data["checkin_password"] == password_hash

    setup_mocks.create.assert_called_once()


def test_register_rejects_malformed_hash(
    photo, setup_mocks, tmp_path
):
    with pytest.raises(StudentRegistrationError):
        StudentRegistrationService.register_student(
            {
                "student_id": "SV001",
                "full_name": "Sinh vien A",
                "checkin_password": "$checkin$test",
            },
            photo,
        )

    setup_mocks.create.assert_not_called()
    setup_mocks.extract.assert_not_called()

    assert list(tmp_path.iterdir()) == []

def test_validate_plaintext_checkin_password_is_hashed():
    from app.services.checkin_password_service import is_checkin_password_hash

    result = StudentRegistrationService.validate_student_data({
        "student_id": "SV001", "full_name": "Sinh vien A",
        "checkin_password": "123456",
    })
    assert result["checkin_password"] != "123456"
    assert result["checkin_password"].startswith("$checkin$1$600000$")
    assert is_checkin_password_hash(result["checkin_password"])
