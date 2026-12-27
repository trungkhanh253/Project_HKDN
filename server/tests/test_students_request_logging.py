import io
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import _is_students_path, create_app, routes
from app.services.face_service_client import NoFaceDetectedError


@pytest.fixture
def app_client(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-logging")
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def test_is_students_path():
    assert _is_students_path("/students") is True
    assert _is_students_path("/students/") is True
    assert _is_students_path("/students/SV001") is True
    assert _is_students_path("/api/v1/students") is True
    assert _is_students_path("/api/v1/students/SV001") is True

    assert _is_students_path("/api/v1/subjects/MH090/students") is False
    assert _is_students_path("/api/v1/students-other") is False
    assert _is_students_path("/api/v1/health") is False


def test_students_error_is_logged_with_code_and_reason(app_client, monkeypatch, caplog):
    admin = SimpleNamespace(admin_id="AD001", role="SUPER_ADMIN")
    monkeypatch.setattr(routes, "_get_authenticated_admin", lambda: (admin, None))
    monkeypatch.setattr(routes.StudentRepository, "get_by_id", lambda sid: None)
    monkeypatch.setattr(
        routes.StudentRegistrationService,
        "register_student",
        Mock(side_effect=NoFaceDetectedError("Không phát hiện khuôn mặt.")),
    )

    with caplog.at_level(logging.INFO, logger="app.students_request"):
        resp = app_client.post(
            "/api/v1/students",
            data={
                "student_id": "SV_LOG_01",
                "full_name": "Nguyen Van A",
                "photo": (io.BytesIO(b"fake-img"), "face.jpg"),
            },
            content_type="multipart/form-data",
        )

    assert resp.status_code == 422
    assert any(
        "method=POST" in rec.message
        and "path=/api/v1/students" in rec.message
        and "status=422" in rec.message
        and "error_code=INVALID_FACE_IMAGE" in rec.message
        and "Không phát hiện khuôn mặt." in rec.message
        and "student_id=SV_LOG_01" in rec.message
        and "file_keys=['photo']" in rec.message
        for rec in caplog.records
    )


def test_students_success_is_logged_with_vector_flags(app_client, monkeypatch, caplog):
    admin = SimpleNamespace(admin_id="AD001", role="SUPER_ADMIN")
    monkeypatch.setattr(routes, "_get_authenticated_admin", lambda: (admin, None))
    monkeypatch.setattr(routes.StudentRepository, "get_by_id", lambda sid: None)
    fake_student = SimpleNamespace(
        to_dict=lambda: {
            "student_id": "SV_LOG_02",
            "full_name": "Nguyen Van B",
            "photo_path": "abc.jpg",
            "face_embedding": [0.1] * 192,
            "face_embedding_512": [0.2] * 512,
        },
        to_public_dict=lambda: {
            "student_id": "SV_LOG_02",
            "full_name": "Nguyen Van B",
            "photo_path": "abc.jpg",
        },
    )
    monkeypatch.setattr(
        routes.StudentRegistrationService,
        "register_student",
        Mock(return_value=fake_student),
    )

    with caplog.at_level(logging.INFO, logger="app.students_request"):
        resp = app_client.post(
            "/api/v1/students",
            data={
                "student_id": "SV_LOG_02",
                "full_name": "Nguyen Van B",
                "photo": (io.BytesIO(b"fake-img"), "face.jpg"),
            },
            content_type="multipart/form-data",
        )

    assert resp.status_code == 201
    body = resp.get_json()
    student = body["student"]

    assert student["student_id"] == "SV_LOG_02"

    assert "face_embedding" not in student
    assert "face_embedding_512" not in student
    assert "checkin_password" not in student
    assert any(
        "method=POST" in rec.message
        and "status=201" in rec.message
        and "error_code=None" in rec.message
        and "has_192=False" in rec.message
        and "has_512=False" in rec.message
        and "has_photo=True" in rec.message
        for rec in caplog.records
    )


def test_non_students_path_not_logged(app_client, caplog):
    with caplog.at_level(logging.INFO, logger="app.students_request"):
        resp = app_client.get("/health")

    assert resp.status_code == 200
    assert not [r for r in caplog.records if r.name == "app.students_request"]
