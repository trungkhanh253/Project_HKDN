
import io
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
from flask import Flask
from werkzeug.datastructures import FileStorage

from app.services.student_registration_service import (
    StudentRegistrationService,
    StudentRepository,
    FaceAlreadyRegisteredError,
    DuplicateFaceError,
    DuplicatePhotoError,
<<<<<<< HEAD
=======
    StudentRegistrationError,
>>>>>>> origin/dtk
)

from app import routes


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
def embedding_512():
    return [0.1] * 512


@pytest.fixture
def mock_repository(monkeypatch):
    mocks = SimpleNamespace(
        get_student=Mock(return_value=None),
        find_hash=Mock(return_value=None),
        find_face=Mock(return_value=None),
<<<<<<< HEAD
=======
        has_face_embeddings=Mock(return_value=False),
>>>>>>> origin/dtk
        extract=Mock(
            return_value=(
                [0.1] * 192,
                [0.1] * 512,
<<<<<<< HEAD
=======
                "mbf",
>>>>>>> origin/dtk
            )
        ),
        create=Mock(),
        update=Mock(),
    )

    monkeypatch.setattr(
        StudentRepository,
        "get_by_id",
        mocks.get_student,
    )

    monkeypatch.setattr(
        StudentRepository,
        "find_by_photo_sha256",
        mocks.find_hash,
    )

    monkeypatch.setattr(
        StudentRepository,
        "find_duplicate_face",
        mocks.find_face,
    )

    monkeypatch.setattr(
        StudentRepository,
        "create_student",
        mocks.create,
    )

    monkeypatch.setattr(
        StudentRepository,
        "update_student",
        mocks.update,
    )

    monkeypatch.setattr(
        StudentRegistrationService,
        "extract_face_embeddings",
        mocks.extract,
    )
<<<<<<< HEAD
=======
    monkeypatch.setattr(
        StudentRepository,
        "has_face_embeddings",
        mocks.has_face_embeddings,
    )
>>>>>>> origin/dtk

    return mocks


def test_duplicate_face_exception():
    error = DuplicateFaceError(
        student_id="SV001"
    )

    assert isinstance(
        error, FaceAlreadyRegisteredError
    )

    assert error.code == "FACE_ALREADY_REGISTERED"
    assert error.student_id == "SV001"


def test_duplicate_face_detected(
    embedding_512,
    mock_repository,
):
    mock_repository.find_face.return_value = (
        SimpleNamespace(student_id="SV001")
    )

    with pytest.raises(DuplicateFaceError) as exc:
        StudentRegistrationService \
            ._ensure_face_not_duplicate(
<<<<<<< HEAD
                embedding_512
=======
                embedding_512,
                model="mbf",
>>>>>>> origin/dtk
            )

    assert exc.value.student_id == "SV001"


def test_non_duplicate_face(
    embedding_512,
    mock_repository,
):
    StudentRegistrationService \
        ._ensure_face_not_duplicate(
<<<<<<< HEAD
            embedding_512
=======
            embedding_512,
            model="mbf",
>>>>>>> origin/dtk
        )

    mock_repository.find_face.assert_called_once()


def test_exclude_current_student(
    embedding_512,
    mock_repository,
<<<<<<< HEAD
):
    StudentRegistrationService \
        ._ensure_face_not_duplicate(
            embedding_512,
=======
    monkeypatch,
):
    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(
            return_value=SimpleNamespace(
                get_threshold=Mock(return_value=0.40)
            )
        ),
    )

    StudentRegistrationService \
        ._ensure_face_not_duplicate(
            embedding_512,
            model="mbf",
>>>>>>> origin/dtk
            exclude_student_id="SV001",
        )

    mock_repository.find_face.assert_called_once_with(
        embedding_512,
<<<<<<< HEAD
        StudentRegistrationService.face_duplicate_threshold(),
        exclude_student_id="SV001",
=======
        0.40,
        exclude_student_id="SV001",
        model="mbf",
>>>>>>> origin/dtk
    )


def test_face_duplicate_threshold(monkeypatch):
    monkeypatch.setenv(
        "FACE_DUPLICATE_THRESHOLD",
        "0.40",
    )

    assert (
        StudentRegistrationService
        .face_duplicate_threshold()
        == pytest.approx(0.40)
    )


def test_threshold_passed_to_repository(
    monkeypatch,
    embedding_512,
    mock_repository,
):
<<<<<<< HEAD
    monkeypatch.setenv(
        "FACE_DUPLICATE_THRESHOLD",
        "0.40",
=======
    mock_client = Mock()
    mock_client.get_threshold.return_value = 0.40

    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(return_value=mock_client),
>>>>>>> origin/dtk
    )

    StudentRegistrationService \
        ._ensure_face_not_duplicate(
<<<<<<< HEAD
            embedding_512
        )

=======
            embedding_512,
            model="mbf",
        )

    mock_client.get_threshold.assert_called_once_with(
        "mbf"
    )

>>>>>>> origin/dtk
    mock_repository.find_face.assert_called_once_with(
        embedding_512,
        0.40,
        exclude_student_id=None,
<<<<<<< HEAD
    )


=======
        model="mbf",
    )

>>>>>>> origin/dtk
def test_register_duplicate_face(
    photo,
    mock_repository,
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv(
        "STUDENT_PHOTO_DIR",
        str(tmp_path),
    )

    mock_repository.find_face.return_value = (
        SimpleNamespace(student_id="SV001")
    )

    with pytest.raises(DuplicateFaceError) as exc:
        StudentRegistrationService.register_student(
            {
                "student_id": "SV002",
                "full_name": "Sinh vien B",
            },
            photo,
        )

    assert exc.value.student_id == "SV001"

    mock_repository.extract.assert_called_once()
    mock_repository.create.assert_not_called()

    assert list(tmp_path.iterdir()) == []


def test_update_duplicate_face(
    photo,
    mock_repository,
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv(
        "STUDENT_PHOTO_DIR",
        str(tmp_path),
    )

    old_photo = "a" * 32 + ".jpg"
    old_path = tmp_path / old_photo
    old_path.write_bytes(b"old-photo")

    mock_repository.get_student.return_value = (
        SimpleNamespace(
            student_id="SV002",
            photo_path=old_photo,
        )
    )

    mock_repository.find_face.return_value = (
        SimpleNamespace(student_id="SV001")
    )

    with pytest.raises(DuplicateFaceError) as exc:
        StudentRegistrationService \
            .update_student_photo(
                "SV002", photo
            )

    assert exc.value.student_id == "SV001"

    mock_repository.update.assert_not_called()

    assert old_path.read_bytes() == b"old-photo"
    assert len(list(tmp_path.iterdir())) == 1


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.config["TESTING"] = True

    app.register_blueprint(
        routes.api_bp,
        url_prefix="/api/v1",
    )

    admin = SimpleNamespace(
        admin_id="ADM001",
        role="SUPER_ADMIN",
    )

    monkeypatch.setattr(
        routes,
        "_get_authenticated_admin",
        Mock(return_value=(admin, None)),
    )

    monkeypatch.setattr(
        routes.db.session,
        "rollback",
        Mock(),
    )

    return app.test_client()


def multipart_data():
    return {
        "student_id": "SV002",
        "full_name": "Sinh vien B",
        "photo": (
            io.BytesIO(b"mock-image"),
            "student.jpg",
        ),
    }


@pytest.mark.parametrize(
    "exception_class",
    [DuplicateFaceError, DuplicatePhotoError],
)
def test_post_duplicate_returns_409(
    client,
    monkeypatch,
    exception_class,
):
    monkeypatch.setattr(
        StudentRepository,
        "get_by_id",
        Mock(return_value=None),
    )

    monkeypatch.setattr(
        StudentRegistrationService,
        "register_student",
        Mock(
            side_effect=exception_class(
                student_id="SV001"
            )
        ),
    )

    response = client.post(
        "/api/v1/students",
        data=multipart_data(),
        content_type="multipart/form-data",
    )

    assert response.status_code == 409

    error = response.get_json()["error"]

    assert error["code"] == "FACE_ALREADY_REGISTERED"
    assert error["details"]["student_id"] == "SV001"


@pytest.mark.parametrize(
    "exception_class",
    [DuplicateFaceError, DuplicatePhotoError],
)
def test_put_duplicate_returns_409(
    client,
    monkeypatch,
    exception_class,
):
    monkeypatch.setattr(
        StudentRepository,
        "get_by_id",
        Mock(
            return_value=SimpleNamespace(
                student_id="SV002"
            )
        ),
    )

    monkeypatch.setattr(
        StudentRegistrationService,
        "update_student_photo",
        Mock(
            side_effect=exception_class(
                student_id="SV001"
            )
        ),
    )

    response = client.put(
        "/api/v1/students/SV002",
        data={
            "photo": (
                io.BytesIO(b"mock-image"),
                "student.jpg",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 409

    error = response.get_json()["error"]

    assert error["code"] == "FACE_ALREADY_REGISTERED"
    assert error["details"]["student_id"] == "SV001"


def test_duplicate_student_id_hidden(
    monkeypatch,
):
    app = Flask(__name__)

    admin = SimpleNamespace(
        admin_id="ADM002",
        role="ADMIN",
    )

    monkeypatch.setattr(
        routes.db.session,
        "rollback",
        Mock(),
    )

    query = Mock()

    query.join.return_value = query
    query.filter.return_value = query
    query.first.return_value = None

    monkeypatch.setattr(
        routes.db.session,
        "query",
        Mock(return_value=query),
    )

    with app.test_request_context():
        response, status = (
            routes._face_already_registered_response(
                DuplicateFaceError(
                    student_id="SV001"
                ),
                admin,
            )
        )

        assert status == 409

        error = response.get_json()["error"]

        assert error["code"] == "FACE_ALREADY_REGISTERED"
        assert error["details"]["student_id"] is None
<<<<<<< HEAD
=======

def test_extract_mbf_with_192(monkeypatch):
    mock_client = Mock()
    mock_client.mock = False

    mock_client.extract_embeddings.return_value = {
        "embedding": [0.1] * 512,
        "embedding_192": [0.2] * 192,
        "model": "mbf",
    }

    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(return_value=mock_client),
    )

    emb192, emb512, model = (
        StudentRegistrationService.extract_face_embeddings(
            b"test-image", ".jpg"
        )
    )

    assert len(emb192) == 192
    assert len(emb512) == 512
    assert model == "mbf"

    mock_client.extract_embeddings.assert_called_once_with(
        b"test-image",
        filename="student.jpg",
        model="mbf",
        include_192=True,
    )        

@pytest.mark.parametrize(
    "model, include_192, include_512",
    [
        ("r50", True, True),
        (None, True, True),
        ("mbf", False, True),
        ("mbf", True, False),
    ],
)
def test_extract_rejects_invalid_result(
    monkeypatch, model, include_192, include_512
):
    mock_client = Mock()
    mock_client.mock = False

    mock_client.extract_embeddings.return_value = {
        "embedding": [0.1] * 512 if include_512 else None,
        "embedding_192": [0.2] * 192 if include_192 else None,
        "model": model,
    }

    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(return_value=mock_client),
    )

    with pytest.raises(StudentRegistrationError):
        StudentRegistrationService.extract_face_embeddings(
            b"test-image", ".jpg"
        )

def test_skip_r50_when_no_legacy_students(
    monkeypatch, mock_repository
):
    mock_client = Mock()

    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(return_value=mock_client),
    )

    mock_repository.has_face_embeddings.return_value = False

    StudentRegistrationService._ensure_legacy_face_not_duplicate(
        b"test-image", ".jpg"
    )

    mock_repository.has_face_embeddings.assert_called_once_with(
        model="r50",
        exclude_student_id=None,
    )

    mock_client.extract_embeddings.assert_not_called()
    mock_repository.find_face.assert_not_called()

def test_check_legacy_r50(
    monkeypatch, mock_repository
):
    mock_repository.has_face_embeddings.return_value = True

    mock_client = Mock()
    mock_client.get_threshold.return_value = 0.45

    mock_client.extract_embeddings.return_value = {
        "embedding": [0.3] * 512,
        "model": "r50",
    }

    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(return_value=mock_client),
    )

    StudentRegistrationService._ensure_legacy_face_not_duplicate(
        b"test-image", ".jpg"
    )

    mock_client.extract_embeddings.assert_called_once_with(
        b"test-image",
        filename="student.jpg",
        model="r50",
        include_192=False,
    )

    mock_client.get_threshold.assert_called_once_with("r50")

    mock_repository.find_face.assert_called_once_with(
        [0.3] * 512,
        0.45,
        exclude_student_id=None,
        model="r50",
    )

def test_duplicate_r50_detected(
    monkeypatch, mock_repository
):
    mock_repository.has_face_embeddings.return_value = True

    mock_repository.find_face.return_value = (
        SimpleNamespace(student_id="SV_R50")
    )

    mock_client = Mock()
    mock_client.get_threshold.return_value = 0.45

    mock_client.extract_embeddings.return_value = {
        "embedding": [0.3] * 512,
        "model": "r50",
    }

    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(return_value=mock_client),
    )

    with pytest.raises(DuplicateFaceError) as exc:
        StudentRegistrationService._ensure_legacy_face_not_duplicate(
            b"test-image", ".jpg"
        )

    assert exc.value.student_id == "SV_R50"
    assert exc.value.code == "FACE_ALREADY_REGISTERED"

def test_r50_excludes_current_student(
    monkeypatch, mock_repository
):
    mock_repository.has_face_embeddings.return_value = True

    mock_client = Mock()
    mock_client.get_threshold.return_value = 0.45

    mock_client.extract_embeddings.return_value = {
        "embedding": [0.3] * 512,
        "model": "r50",
    }

    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(return_value=mock_client),
    )

    StudentRegistrationService._ensure_legacy_face_not_duplicate(
        b"test-image",
        ".jpg",
        exclude_student_id="SV001",
    )

    mock_repository.has_face_embeddings.assert_called_once_with(
        model="r50",
        exclude_student_id="SV001",
    )

    mock_repository.find_face.assert_called_once_with(
        [0.3] * 512,
        0.45,
        exclude_student_id="SV001",
        model="r50",
    )

@pytest.mark.parametrize(
    "model, embedding",
    [
        ("mbf", [0.3] * 512),
        (None, [0.3] * 512),
        ("r50", None),
    ],
)
def test_r50_rejects_invalid_result(
    monkeypatch, mock_repository, model, embedding
):
    mock_repository.has_face_embeddings.return_value = True

    mock_client = Mock()

    mock_client.extract_embeddings.return_value = {
        "embedding": embedding,
        "model": model,
    }

    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(return_value=mock_client),
    )

    with pytest.raises(StudentRegistrationError):
        StudentRegistrationService._ensure_legacy_face_not_duplicate(
            b"test-image", ".jpg"
        )

    mock_repository.find_face.assert_not_called()

@pytest.mark.parametrize(
    "legacy_result, expected_error",
    [
        (
            {
                "embedding": [0.3] * 512,
                "model": "r50",
            },
            DuplicateFaceError,
        ),
        (
            {
                "embedding": None,
                "model": "r50",
            },
            StudentRegistrationError,
        ),
    ],
)
def test_register_rejects_r50_failure(
    photo,
    mock_repository,
    monkeypatch,
    tmp_path,
    legacy_result,
    expected_error,
):
    monkeypatch.setenv(
        "STUDENT_PHOTO_DIR",
        str(tmp_path),
    )

    mock_repository.has_face_embeddings.return_value = True

    mock_repository.find_face.side_effect = [
        None,
        SimpleNamespace(student_id="SV_R50"),
    ]

    mock_client = Mock()
    mock_client.get_threshold.return_value = 0.45
    mock_client.extract_embeddings.return_value = legacy_result

    monkeypatch.setattr(
        "app.services.student_registration_service."
        "get_face_service_client",
        Mock(return_value=mock_client),
    )

    with pytest.raises(expected_error):
        StudentRegistrationService.register_student(
            {
                "student_id": "SV_NEW",
                "full_name": "Sinh vien moi",
            },
            photo,
        )

    mock_repository.create.assert_not_called()

    assert list(tmp_path.iterdir()) == []
>>>>>>> origin/dtk
