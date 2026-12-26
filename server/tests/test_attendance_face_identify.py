"""Regression tests for automatic face attendance and quality error propagation.

Real Flask routes and SQLite test data; only Face Service and Redis revocation
are mocked. PostgreSQL row locking must additionally be tested on PostgreSQL.
"""
from datetime import datetime, timedelta, timezone
from io import BytesIO
from itertools import count
from unittest.mock import Mock

import pytest
from flask import Flask
from PIL import Image
from sqlalchemy import ColumnDefault

from app import db
from app.auth import create_jwt_token
from app.models import Admin, CheckinHistory, Enrollment, Student, Subject
from app.routes import api_bp
from app.admin_face_routes import admin_face_bp
from app.services.face_matching_service import FaceMatchingService
from app.services.face_service_client import (
    FaceQualityError, FaceServiceUnavailableError, InvalidImageFormatError,
    MultipleFacesDetectedError, NoFaceDetectedError,
)
from app.services import token_revocation_service


PATH = "/api/v1/attendance/face/identify"


def vec(index):
    result = [0.0] * 512
    result[index] = 1.0
    return result


def embedding(model, index):
    return {"model": model, "dim": 512, "embedding": vec(index)}


@pytest.fixture
def env(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-only-face-identify",
                      SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    db.init_app(app)
    app.register_blueprint(api_bp, url_prefix="/api/v1")
    app.register_blueprint(admin_face_bp, url_prefix="/api/v1")
    monkeypatch.setattr(token_revocation_service, "is_token_revoked", lambda _: False)
    monkeypatch.setenv("DISABLE_MOCK_FACE_HEADER", "true")
    monkeypatch.setattr(FaceMatchingService, "_mock_handler", None)
    # SQLite does not implement the PostgreSQL nextval() sequence.
    # Substitute only this metadata default in the transient test DB.
    seq = count(1)
    tables = [Admin, Subject, Student, Enrollment, CheckinHistory]
    for model in tables:
        col = model.__table__.c.seq
        monkeypatch.setattr(col, "server_default", None)
        monkeypatch.setattr(col, "default", ColumnDefault(lambda: next(seq)))

    service = Mock()
    service.extract_embeddings.side_effect = lambda *a, **kw: embedding(kw["model"], 0)
    monkeypatch.setattr(FaceMatchingService, "_resolve_default_client", staticmethod(lambda: service))

    with app.app_context():
        for model in tables:
            model.__table__.create(db.engine)
        owner = Admin(admin_id="GV1", email="gv1@test.local", password="unused",
                      full_name="Teacher", role="ADMIN", face_embedding_512=vec(0),
                      face_embedding_512_model="mbf")
        other = Admin(admin_id="GV2", email="gv2@test.local", password="unused",
                      full_name="Other", role="ADMIN")
        db.session.add_all([owner, other])
        db.session.commit()
        db.session.add_all([
            Subject(subject_id="MH1", subject_name="Subject", instructor_id="GV1"),
            Subject(subject_id="MH2", subject_name="Other subject", instructor_id="GV2"),
            Student(student_id="SV1", full_name="Nguyễn Văn A",
                    face_embedding_512=vec(0), face_embedding_512_model="mbf"),
            Student(student_id="SV2", full_name="Trần Văn B",
                    face_embedding_512=vec(1), face_embedding_512_model="mbf"),
            Student(student_id="SV_OUT", full_name="Outside class",
                    face_embedding_512=vec(2), face_embedding_512_model="mbf"),
            Student(student_id="SV_DELETED", full_name="Deleted",
                    face_embedding_512=vec(2), face_embedding_512_model="mbf",
                    deleted_at=datetime.utcnow()),
        ])
        db.session.commit()
        db.session.add_all([
            Enrollment(student_id="SV1", subject_id="MH1", enrollment_status="Enrolled"),
            Enrollment(student_id="SV2", subject_id="MH1", enrollment_status="Enrolled"),
            Enrollment(student_id="SV_OUT", subject_id="MH2", enrollment_status="Enrolled"),
            Enrollment(student_id="SV_DELETED", subject_id="MH1", enrollment_status="Enrolled"),
        ])
        db.session.commit()
        headers = {"Authorization": "Bearer " + create_jwt_token(
            "GV1", "gv1@test.local", "ADMIN")}
    yield app, app.test_client(), headers, service


def upload(env, path=PATH, subject="MH1", include_image=True, auth=True, **extra):
    _, client, headers, _ = env
    data = {"subject_id": subject, **extra}
    if include_image:
        image = BytesIO()
        Image.new("RGB", (64, 64), (128, 128, 128)).save(image, format="JPEG")
        image.seek(0)
        data["image"] = (image, "face.jpg")
    return client.post(path, data=data, headers=headers if auth else {},
                       content_type="multipart/form-data")


def count_checkins(env):
    with env[0].app_context():
        return CheckinHistory.query.count()


def test_auto_identify_creates_then_returns_existing(env):
    response = upload(env)
    assert response.status_code == 201, response.get_json()
    first = response.get_json()
    assert first["student_id"] == "SV1"
    assert first["full_name"] == "Nguyễn Văn A"
    assert first["created"] is True and first["already_checked_in"] is False
    assert first["model"] == "mbf"
    assert first["checkin_date"] == datetime.now(timezone(timedelta(hours=7))).date().isoformat()
    assert first["checkin_time"] == first["checkin"]["checkin_time"]

    # Ignore client student/date/UUID: always use the recognized identity and server time.
    response = upload(env, student_id="SV2", checkin_date="2000-01-01", uuid="other")
    assert response.status_code == 200, response.get_json()
    second = response.get_json()
    assert second["student_id"] == "SV1"
    assert second["already_checked_in"] is True and second["created"] is False
    assert second["checkin"] == first["checkin"]
    assert count_checkins(env) == 1


@pytest.mark.parametrize("path", [PATH, "/api/v1/attendance/face", "/api/v1/attendance"])
@pytest.mark.parametrize("reason", ["MASK_DETECTED", "SUNGLASSES_DETECTED", "FACE_OCCLUDED", "BLURRY", "TOO_DARK", "SPOOF_DETECTED"])
def test_quality_reason_survives_service_to_route(env, path, reason):
    env[3].extract_embeddings.side_effect = FaceQualityError("Ảnh không đạt yêu cầu.", reason)
    response = upload(env, path=path, student_id="SV1")
    assert response.status_code == 422, response.get_json()
    assert response.get_json()["error"] == {
        "code": "FACE_QUALITY_FAILED", "message": "Ảnh không đạt yêu cầu.",
        "details": {"reason": reason},
    }
    assert count_checkins(env) == 0


@pytest.mark.parametrize("path", [PATH, "/api/v1/attendance/face"])
@pytest.mark.parametrize("exc,code,status", [
    (NoFaceDetectedError("no face"), "FACE_NOT_DETECTED", 422),
    (MultipleFacesDetectedError("two faces"), "MULTIPLE_FACES", 422),
    (InvalidImageFormatError("invalid file"), "INVALID_IMAGE", 422),
    (FaceServiceUnavailableError("service unavailable"), "FACE_SERVICE_ERROR", 503),
])
def test_distinct_service_errors_do_not_record(env, path, exc, code, status):
    env[3].extract_embeddings.side_effect = exc
    response = upload(env, path=path, student_id="SV1")
    assert response.status_code == status, response.get_json()
    assert response.get_json()["error"]["code"] == code
    assert count_checkins(env) == 0


def test_outside_class_and_deleted_student_not_matched(env):
    env[3].extract_embeddings.side_effect = lambda *a, **kw: embedding(kw["model"], 2)
    response = upload(env)
    assert response.status_code == 422
    assert response.get_json()["error"]["code"] == "FACE_MISMATCH"
    assert count_checkins(env) == 0


@pytest.mark.parametrize("kwargs,code,status", [
    ({"subject": "MH2"}, "FORBIDDEN", 403),
    ({"subject": "UNKNOWN"}, "SUBJECT_NOT_FOUND", 404),
    ({"subject": ""}, "VALIDATION_ERROR", 422),
    ({"include_image": False}, "MISSING_IMAGE", 422),
    ({"auth": False}, "MISSING_TOKEN", 401),
])
def test_invalid_request_never_calls_face_service(env, kwargs, code, status):
    response = upload(env, **kwargs)
    assert response.status_code == status, response.get_json()
    assert response.get_json()["error"]["code"] == code
    env[3].extract_embeddings.assert_not_called()
    assert count_checkins(env) == 0


def test_model_groups_match_only_within_model(env):
    with env[0].app_context():
        Student.query.filter_by(student_id="SV2").first().face_embedding_512_model = "r50"
        db.session.commit()

    env[3].extract_embeddings.side_effect = lambda *a, **kw: embedding(
        kw["model"], 2 if kw["model"] == "mbf" else 1
    )
    response = upload(env)
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["student_id"] == "SV2"
    assert response.get_json()["model"] == "r50"
    assert [call.kwargs["model"] for call in env[3].extract_embeddings.call_args_list] == ["mbf", "r50"]


@pytest.mark.parametrize("mixed_models", [False, True])
def test_ambiguous_results_never_record(env, mixed_models):
    with env[0].app_context():
        student = Student.query.filter_by(student_id="SV2").first()
        student.face_embedding_512 = vec(0)
        if mixed_models:
            student.face_embedding_512_model = "r50"
        db.session.commit()

    response = upload(env)
    assert response.status_code == 422
    assert response.get_json()["error"]["code"] == "AMBIGUOUS_MATCH"
    assert count_checkins(env) == 0


def test_legacy_existing_checkin_is_reused(env):
    today = datetime.now(timezone(timedelta(hours=7))).strftime("%d/%m/%Y")
    with env[0].app_context():
        db.session.add(CheckinHistory(student_id="SV1", subject_id="MH1",
                                      checkin_date=today, checkin_time="07:30:00"))
        db.session.commit()
    response = upload(env)
    assert response.status_code == 200
    assert response.get_json()["checkin_time"] == "07:30:00"
    assert count_checkins(env) == 1


def test_admin_verify_preserves_quality_reason(env):
    env[3].extract_embeddings.side_effect = FaceQualityError("poor quality", "BLURRY")
    response = upload(env, path="/api/v1/admins/GV1/face/verify")
    assert response.status_code == 422, response.get_json()
    assert response.get_json()["error"]["code"] == "FACE_QUALITY_FAILED"
    assert response.get_json()["error"]["details"]["reason"] == "BLURRY"


def test_face_service_structured_quality_code_has_priority_over_message():
    from app.services.face_service_client import FaceServiceClient
    # Future quality reasons must not be classified by wording of the message.
    with pytest.raises(FaceQualityError) as error:
        FaceServiceClient._raise_for_http_error(
            422, '{"error":{"code":"NEW_QUALITY_REASON","message":"no face alignment"}}'
        )
    assert error.value.reason_code == "NEW_QUALITY_REASON"


def test_face_quality_without_reason_uses_defined_fallback(env):
    env[3].extract_embeddings.side_effect = FaceQualityError("quality")
    response = upload(env)
    assert response.status_code == 422
    assert response.get_json()["error"]["details"]["reason"] == "QUALITY_REJECTED"
    assert count_checkins(env) == 0


def test_empty_class_does_not_call_face_service(env):
    with env[0].app_context():
        db.session.add(Subject(subject_id="EMPTY", subject_name="Empty class", instructor_id="GV1"))
        db.session.commit()
    response = upload(env, subject="EMPTY")
    assert response.status_code == 422
    assert response.get_json()["error"]["code"] == "NOT_ENROLLED"
    env[3].extract_embeddings.assert_not_called()
    assert count_checkins(env) == 0


def test_wrong_model_response_does_not_record(env):
    env[3].extract_embeddings.side_effect = lambda *a, **kw: embedding("r50", 0)
    response = upload(env)
    assert response.status_code == 503
    assert response.get_json()["error"]["code"] == "FACE_SERVICE_ERROR"
    assert count_checkins(env) == 0
