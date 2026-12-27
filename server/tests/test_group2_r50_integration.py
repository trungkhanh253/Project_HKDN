"""Isolated SQLite smoke tests; PostgreSQL concurrency is covered by tests_local.

Face-service and Redis are simulated, and only pgvector/advisory locks are
substituted in SQLite. No demo database or real face image is used.
"""
from datetime import datetime, timedelta, timezone
from io import BytesIO
from itertools import count
from unittest.mock import Mock

import fakeredis
import pytest
from PIL import Image
from sqlalchemy import ColumnDefault, event

from app import create_app, db, routes, qr_routes
from app.auth import hash_password
from app.models import Admin, AuditEvent, CheckinHistory, Enrollment, Student, StudentAccount, Subject
from app.services import student_face_verification as verification
from app.services import student_registration_service as registration
from app.services import token_revocation_service
from app.services.face_service_client import FaceQualityError, FaceServiceUnavailableError

API = "/api/v1"
ME = API + "/student/me"
CLASS = API + "/subjects/M1"
QR = API + "/attendance/qr/sessions"
VN = timezone(timedelta(hours=7))
VECTOR = [1.0] + [0.0] * 511
OTHER = [0.0, 1.0] + [0.0] * 510


def jpeg(color="red"):
    data = BytesIO()
    Image.new("RGB", (80, 80), color).save(data, "JPEG")
    data.seek(0)
    return data


def login(client, email, password="password1"):
    response = client.post(API + "/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.json
    return {"Authorization": "Bearer " + response.json["access_token"]}


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("SECRET_KEY", "test-only-group2-integration-secret")
    monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path))
    monkeypatch.setenv("REQUIRE_ADMIN_FACE_ENROLLED", "false")
    cache = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(routes, "_get_redis_conn", lambda: cache)
    monkeypatch.setattr(token_revocation_service, "_get_redis_client", lambda: cache)

    service = Mock()
    service.mock = False
    service.get_threshold.return_value = .4

    def extract(image, *, model, include_192=False, **extras):
        assert model == "r50"
        with Image.open(BytesIO(image)) as img:
            r, g, b = img.convert("RGB").getpixel((0, 0))
        return dict(model="r50", dim=512, embedding=OTHER if g > r and g > b else VECTOR,
                    embedding_192=[1.0] * 192 if include_192 else None)

    service.extract_embeddings.side_effect = extract
    monkeypatch.setattr(verification, "get_face_service_client", lambda: service)
    monkeypatch.setattr(registration, "get_face_service_client", lambda: service)
    # The advisory lock and pgvector cosine SQL are PostgreSQL-specific.
    monkeypatch.setattr(registration.StudentRepository, "find_duplicate_face", staticmethod(lambda *a, **k: None))
    app = create_app()
    app.config["TESTING"] = True
    tables = [Admin, Student, Subject, Enrollment, StudentAccount, AuditEvent, CheckinHistory]
    seq = count(1)
    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def sqlite_advisory(connection, _):
            connection.create_function("pg_advisory_xact_lock", 1, lambda _: 1)

        for model in tables:
            if "seq" in model.__table__.c:
                col = model.__table__.c.seq
                monkeypatch.setattr(col, "server_default", None)
                monkeypatch.setattr(col, "default", ColumnDefault(lambda: next(seq)))
            model.__table__.create(db.engine)
        db.session.add_all([
            Admin(admin_id="root", email="root@example.test", password=hash_password("password1"), full_name="Root", role="SUPER_ADMIN"),
            Admin(admin_id="teacher", email="teacher@example.test", password=hash_password("password1"), full_name="Teacher", role="ADMIN"),
            Admin(admin_id="other", email="other@example.test", password=hash_password("password1"), full_name="Other", role="ADMIN"),
            Student(student_id="A", full_name="Student A", email="a@example.test", face_embedding_512=VECTOR, face_embedding_512_model="r50"),
            Student(student_id="B", full_name="Student B", email="b@example.test"),
        ])
        db.session.commit()
        # Schedule around the current VN clock; freeze QR at deterministic class time.
        db.session.add(Subject(subject_id="M1", subject_name="English", instructor_id="teacher",
                               semester_start_date="2026-01-01", semester_end_date="2026-12-31",
                               time_slot="Thứ 2 - 09:00 đến 10:00"))
        db.session.commit()
        db.session.add_all([Enrollment(student_id=sid, subject_id="M1", enrollment_status="Enrolled")
                            for sid in ["A", "B"]])
        db.session.commit()

    now = [datetime(2026, 12, 21, 9, 5, tzinfo=VN)]
    monkeypatch.setattr(qr_routes, "_now", lambda: now[0])
    client = app.test_client()
    root = login(client, "root@example.test")
    teacher = login(client, "teacher@example.test")
    batch = client.post(CLASS + "/student-accounts", headers=root, json={})
    assert batch.status_code == 201, batch.json
    assert len(batch.json["created"]) == 2, batch.json
    accounts = {r["student_id"]: r for r in batch.json["created"]}
    students = {sid: login(client, a["email"], a["temporary_password"]) for sid, a in accounts.items()}
    yield app, client, root, teacher, students, service, now, accounts
    cache.close()


def open_qr(env):
    _, client, _, teacher, students, _, _, _ = env
    response = client.post(QR, headers=teacher, json={"subject_id": "M1"})
    assert response.status_code == 201, response.json
    body = response.json
    response = client.post(ME + "/qr-scan", headers=students["A"], json={"code": body["code"]})
    assert response.status_code == 200, response.json
    return body, response.json["ticket"]


def checkin(env, ticket, color="red", **headers):
    _, client, _, _, students, _, _, _ = env
    return client.post(ME + "/qr-checkin", headers={**students["A"], **headers},
                       data={"ticket": ticket, "image": (jpeg(color), "face.jpg")})


def test_qr_contract_and_idempotence(env):
    app, client, _, teacher, students, service, _, _ = env
    cap = client.get(API + "/attendance/qr/capabilities", headers=students["A"])
    assert cap.json["verification_contract"] == "SERVER_R50_PHOTO_V1"
    qr, ticket = open_qr(env)
    first = checkin(env, ticket)
    assert first.status_code == 201, first.json
    second = checkin(env, ticket)
    assert second.status_code == 200, second.json
    assert second.json["checkin_time"] == first.json["checkin_time"]
    assert service.extract_embeddings.call_args.kwargs["model"] == "r50"
    assert client.get(QR + "/" + qr["qr_session_id"], headers=teacher).json["checked_in"] == 1
    with app.app_context():
        assert CheckinHistory.query.count() == 1


@pytest.mark.parametrize("failure,code,status", [
    (FaceQualityError("mask", "MASK_DETECTED"), "FACE_QUALITY_FAILED", 422),
    (FaceServiceUnavailableError("down"), "FACE_SERVICE_ERROR", 503),
])
def test_qr_face_failure_and_no_write(env, failure, code, status):
    app, _, _, _, _, service, _, _ = env
    _, ticket = open_qr(env)
    service.extract_embeddings.side_effect = failure
    response = checkin(env, ticket, **{"X-Mock-Face-Matching": "score:1.0"})
    assert response.status_code == status, response.json
    assert response.json["error"]["code"] == code
    if code == "FACE_QUALITY_FAILED":
        assert response.json["error"]["details"]["reason"] == "MASK_DETECTED"
    with app.app_context():
        assert CheckinHistory.query.count() == 0


def test_qr_rejects_vector_only_wrong_face_and_expired_ticket(env):
    _, client, _, _, students, _, now, _ = env
    _, ticket = open_qr(env)
    old = client.post(ME + "/qr-checkin", headers=students["A"],
                      json={"ticket": ticket, "face_embedding_512": VECTOR, "face_embedding_512_model": "r50"})
    assert old.status_code == 422 and old.json["error"]["code"] == "INVALID_FACE"
    for remaining in range(4, -1, -1):
        reply = checkin(env, ticket, "green")
        assert reply.status_code == 422, reply.json
        assert reply.json["error"]["details"]["attempts_left"] == remaining
    assert checkin(env, ticket).status_code == 429
    now[0] += timedelta(seconds=121)
    assert checkin(env, ticket).status_code == 410


def test_qr_reuses_web_checkin_and_close(env):
    app, client, _, teacher, _, _, _, _ = env
    from app.repositories.checkin_repository import CheckinRepository
    with app.app_context():
        CheckinRepository.record_checkin("A", "M1", "09:02:00", "21/12/2026")
    qr, ticket = open_qr(env)
    response = checkin(env, ticket)
    assert response.status_code == 200, response.json
    assert response.json["checkin_date"] == "21/12/2026"
    assert client.post(QR + "/" + qr["qr_session_id"] + "/close", headers=teacher).status_code == 200
    assert checkin(env, ticket).status_code == 410
    with app.app_context():
        assert CheckinHistory.query.count() == 1


def test_r50_registration_ignores_phone_vector_and_preserves_existing(env):
    app, client, _, teacher, students, _, _, _ = env
    assert client.get(ME+"/face", headers=students["A"]).json["registered"] is True
    assert client.post(ME+"/face-request", headers=students["A"],
                       data={"photo": (jpeg(), "face.jpg")}).status_code == 409
    response = client.post(ME+"/face-request", headers=students["B"], data={
        "photo": (jpeg(), "face.jpg"), "face_embedding_512": "[0,1]",
        "face_embedding_512_model": "mbf",
    })
    assert response.status_code == 202, response.json
    items = client.get(CLASS+"/face-requests", headers=teacher).json["items"]
    rid = items[0]["request_id"]
    assert client.get(CLASS+"/face-requests/"+rid+"/photo", headers=teacher).mimetype == "image/jpeg"
    approved = client.post(CLASS+"/face-requests/decision", headers=teacher, json={"approve":[rid]})
    assert approved.json["approved"] == ["B"], approved.json
    with app.app_context():
        row = db.session.get(Student, "B")
        assert row.face_embedding_512_model == "r50"
        assert list(row.face_embedding_512) == VECTOR  # not the phone's vector
        assert len(row.face_embedding) == 192


def test_student_account_permissions_and_old_tokens_invalid(env):
    _, client, root, teacher, students, _, _, accounts = env
    assert client.get(CLASS+"/student-accounts", headers=teacher).status_code == 403
    assert client.get(CLASS+"/student-accounts", headers=root).json["with_account"] == 2
    response = client.post(ME+"/change-password", headers=students["A"], json={
        "old_password": accounts["A"]["temporary_password"], "new_password":"new-password1",
    })
    assert response.status_code == 200, response.json
    assert client.get(ME, headers=students["A"]).status_code == 401
    new = login(client, accounts["A"]["email"], "new-password1")
    assert client.patch(API+"/students/A/account", headers=root, json={"status":"DISABLED"}).status_code == 200
    assert client.get(ME, headers=new).status_code == 401
    assert client.patch(API+"/students/A/account", headers=root, json={"status":"ACTIVE"}).status_code == 200
    assert client.get(ME, headers=new).status_code == 401


def test_present_immediately_and_absent_only_after_end():
    from datetime import date
    from types import SimpleNamespace
    from app.checkins import _get_scheduled_session_dates
    from app.services.group2_attendance_service import _attendance_counts
    subject = SimpleNamespace(time_slot="Thứ 2 - 09:00 - 10:00",
                              semester_start_date="2026-12-21", semester_end_date="2026-12-21")
    now = datetime(2026, 12, 21, 9, 5, tzinfo=VN)
    started = _get_scheduled_session_dates(subject, now=now, include_ongoing=True)
    completed = _get_scheduled_session_dates(subject, now=now)
    assert _attendance_counts({date(2026,12,21)}, started, completed) == (1,0,1)
    assert _attendance_counts(set(), started, completed) == (0,0,0)
    completed = _get_scheduled_session_dates(subject, now=now+timedelta(hours=1))
    assert _attendance_counts(set(), started, completed) == (0,1,1)


def test_summary_keeps_finished_total_and_counts_ongoing_presence(env, monkeypatch):
    from app import checkins, student_routes
    from app.repositories.checkin_repository import CheckinRepository

    app, client, _, teacher, students, _, _, _ = env
    clock = datetime(2026, 12, 21, 9, 5, tzinfo=VN)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.astimezone(tz) if tz else clock.replace(tzinfo=None)

    # Isolate the calendar to the one scheduled day under test.
    with app.app_context():
        subject = db.session.get(Subject, "M1")
        subject.semester_start_date = subject.semester_end_date = "2026-12-21"
        db.session.commit()
        CheckinRepository.record_checkin("A", "M1", "09:05:00", "2026-12-21")
    monkeypatch.setattr(checkins, "datetime", FrozenDatetime)
    monkeypatch.setattr(student_routes, "datetime", FrozenDatetime)

    web = client.get(CLASS + "/attendance-summary", headers=teacher)
    assert web.status_code == 200, web.json
    assert web.json["total_sessions"] == 0  # Preserve latest source's completed-only total.
    rows = {r["student_id"]: r for r in web.json["items"]}
    assert rows["A"]["present_count"] == 1 and rows["A"]["absent_count"] == 0
    assert rows["B"]["present_count"] == 0 and rows["B"]["absent_count"] == 0
    for sid in ("A", "B"):
        own = client.get(ME + "/attendance-summary", headers=students[sid])
        assert own.status_code == 200, own.json
        item = own.json["items"][0]
        assert item["total_sessions"] == 0
        assert item["present_count"] == rows[sid]["present_count"]
        assert item["absent_count"] == rows[sid]["absent_count"]
    clock += timedelta(hours=1)
    web = client.get(CLASS + "/attendance-summary", headers=teacher).json
    assert web["total_sessions"] == 1
    assert {r["student_id"]: r["absent_count"] for r in web["items"]} == {"A": 0, "B": 1}


def test_web_summary_preserves_original_overnight_validation(env):
    """Return the same legacy error, without changing Group 2 QR's window policy."""
    app, client, _, teacher, students, _, _, _ = env
    with app.app_context():
        db.session.get(Subject, "M1").time_slot = "Thứ 2 - 23:00 - 00:10"
        db.session.commit()
    web = client.get(CLASS + "/attendance-summary", headers=teacher)
    assert web.status_code == 422, web.json
    assert web.json["error"]["code"] == "VALIDATION_ERROR"
    own = client.get(ME + "/attendance-summary", headers=students["A"])
    assert own.status_code == 200, own.json
    assert own.json["items"][0]["total_sessions"] is None
