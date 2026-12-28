"""QR attendance through the real Flask routes, local PostgreSQL and fake Redis."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from io import BytesIO
from PIL import Image

import fakeredis
import pytest
from redis.exceptions import ConnectionError


API = "/api/v1"
SESSIONS = API + "/attendance/qr/sessions"
ME = API + "/student/me"
SCAN = ME + "/qr-scan"
CHECKIN = ME + "/qr-checkin"
FACE = [0.8732165] + [0.0] * 511
OTHER = [0.0, 0.8732165] + [0.0] * 510


def assert_private(text):
    for marker in ("0.8732165", "face_embedding", "similarity", "score"):
        assert marker not in text.lower()


def result(response, status=200, code=None):
    assert response.headers["Cache-Control"] == "no-store"
    assert_private(response.get_data(as_text=True))
    assert response.status_code == status, response.json
    if code:
        assert response.json["error"]["code"] == code
    return response.json


def login(client, name, password="staff-pass"):
    response = client.post(API + "/auth/login", json={
        "email": f"{name}@example.test", "password": password,
    })
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json["access_token"]}


@pytest.fixture(autouse=True)
def clock(app, monkeypatch):
    from app import qr_routes, routes

    # Jan 8 is a Monday, 09:05 in Vietnam. Only freeze the QR clock, not JWTs.
    now = [datetime(2024, 1, 8, 2, 5, tzinfo=timezone.utc)]
    monkeypatch.setattr(qr_routes, "_now", lambda: now[0])
    with fakeredis.FakeStrictRedis(decode_responses=True) as cache:
        monkeypatch.setattr(routes, "_get_redis_conn", lambda: cache)
        yield now


@pytest.fixture
def lecturer(client):
    return login(client, "lecturer")


def register(app, client, sid):
    from app import db
    from app.models import Student

    with app.app_context():
        row = db.session.get(Student, sid)
        row.face_embedding_512 = FACE
        row.face_embedding_512_model = "r50"
        db.session.commit()
    response = client.post(f"{API}/students/{sid}/account", headers=login(client, "root"),
                           json={"email": f"{sid.lower()}@example.test", "password": "student-pass"})
    assert response.status_code == 201
    return login(client, sid.lower(), "student-pass")


@pytest.fixture
def student(app, client):
    return register(app, client, "A")


@pytest.fixture
def qr(client, lecturer):
    return result(client.post(SESSIONS, headers=lecturer, json={"subject_id": "shared"}), 201)


def scan(client, student, code):
    return client.post(SCAN, headers=student, json={"code": code})


@pytest.fixture
def ticket(client, student, qr):
    return result(scan(client, student, qr["code"]))["ticket"]


def submit(client, student, ticket, face=FACE):
    photo = BytesIO()
    if face == FACE or face == OTHER:
        Image.new("RGB", (64, 64), "red" if face == FACE else "green").save(photo, "JPEG")
        photo.seek(0)
    else:
        photo.write(b"invalid")
        photo.seek(0)
    return client.post(CHECKIN, headers=student, data={
        "ticket": ticket, "image": (photo, "face.jpg"),
    })


def test_attendance_sync_and_history(client, student, lecturer, qr, clock, caplog):
    caplog.set_level("INFO")
    assert result(client.get(API + "/attendance/qr/capabilities", headers=student))["enabled"]
    assert qr["code"].startswith("IRIQR1." + qr["qr_session_id"] + ".")
    assert 0 < qr["refresh_in"] <= qr["rotate_seconds"] == 15
    expires = datetime.fromisoformat(qr["expires_at"].replace("Z", "+00:00"))
    assert expires.utcoffset() == timedelta(0)
    assert clock[0] < expires <= clock[0] + timedelta(minutes=10, seconds=1)
    assert qr["enrolled"] == 2
    again = result(client.post(SESSIONS, headers=lecturer, json={"subject_id": "shared"}), 201)
    assert again["qr_session_id"] == qr["qr_session_id"]
    body = result(scan(client, student, qr["code"]))
    assert body == {
        "ticket": body["ticket"], "ticket_seconds": 120, "subject_id": "shared",
        "subject_name": "Course shared", "already_checked_in": False,
    }
    pull = API + "/sync/pull"
    before = client.get(pull, headers=lecturer).json["latest_seq"]
    created = result(submit(client, student, body["ticket"]), 201)
    assert created == {
        "status": "created", "subject_id": "shared", "subject_name": "Course shared",
        "checkin_date": "2024-01-08", "checkin_time": "09:05:00",
    }
    retry = result(submit(client, student, body["ticket"]))
    assert retry == dict(created, status="already_exists")
    assert result(scan(client, student, qr["code"]))["already_checked_in"] is True
    report = result(client.get(SESSIONS + "/" + qr["qr_session_id"], headers=lecturer))
    assert report["checked_in"] == qr["checked_in"] + 1
    assert {
        "student_id": "A", "full_name": "Student A", "checkin_time": created["checkin_time"],
    } in report["recent"]
    delta = client.get(pull, headers=lecturer, query_string={"since_seq": before}).json
    change, = delta["changes"]
    assert change["table_name"] == "checkin_history" and change["operation"] == "INSERT"
    assert change["seq"] > before and change["uuid"] and change["updated_at"]
    latest = client.get(ME + "/history", headers=student).json["items"][0]
    for row in (latest, change["payload"]):
        assert row["subject_id"] == "shared"
        assert row["checkin_date"] == created["checkin_date"]
        assert row["checkin_time"] == created["checkin_time"]
    assert change["payload"]["student_id"] == "A"
    assert_private(caplog.text)


def test_code_integrity_and_rotation(client, student, qr, clock):
    code = qr["code"]
    forged = code[:-1] + ("a" if code[-1] != "a" else "b")
    for invalid in ("wrong", "IRIQR1.bad", forged):
        result(scan(client, student, invalid), 400, "QR_INVALID")
    clock[0] += timedelta(seconds=15)
    result(scan(client, student, code))
    clock[0] += timedelta(seconds=15)
    result(scan(client, student, code), 410, "QR_EXPIRED")


def test_ticket_owner_retry_and_expiry(app, client, student, ticket, clock):
    other = register(app, client, "B")
    result(submit(client, other, ticket), 410, "TICKET_EXPIRED")
    result(submit(client, student, ticket, OTHER), 422, "FACE_NOT_MATCHED")
    result(submit(client, student, ticket), 201)
    clock[0] += timedelta(seconds=121)
    result(submit(client, student, ticket), 410, "TICKET_EXPIRED")


def test_limit_shared_across_tickets(client, student, qr, ticket, caplog):
    caplog.set_level("INFO")
    other = result(scan(client, student, qr["code"]))["ticket"]
    for left in reversed(range(5)):
        response = submit(client, student, ticket if left % 2 else other, OTHER)
        body = result(response, 422, "FACE_NOT_MATCHED")
        assert body["error"]["details"] == {"attempts_left": left}
    result(submit(client, student, ticket), 429, "TOO_MANY_ATTEMPTS")
    result(scan(client, student, qr["code"]), 429, "TOO_MANY_ATTEMPTS")
    assert_private(caplog.text)


def test_concurrent_mismatches_stop_at_five(app, student, ticket):
    start = Barrier(6)

    def mismatch(_):
        worker = app.test_client()
        start.wait(timeout=10)
        response = submit(worker, student, ticket, OTHER)
        if response.status_code == 429:
            result(response, 429, "TOO_MANY_ATTEMPTS")
            return -1
        body = result(response, 422, "FACE_NOT_MATCHED")
        return body["error"]["details"]["attempts_left"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sorted(pool.map(mismatch, range(6))) == [-1, 0, 1, 2, 3, 4]


def test_changed_schedule_checked_at_scan_and_submit(app, client, student, qr, ticket):
    from app import db
    from app.models import Subject

    with app.app_context():
        db.session.get(Subject, "shared").time_slot = "TBD"
        db.session.commit()
    result(scan(client, student, qr["code"]), 409, "NOT_CLASS_TIME")
    result(submit(client, student, ticket), 409, "NOT_CLASS_TIME")


def test_enrollment_required_at_both_steps(app, client, lecturer, student, ticket):
    from app import db
    from app.models import Enrollment

    private = result(client.post(SESSIONS, headers=lecturer, json={"subject_id": "private"}), 201)
    result(scan(client, student, private["code"]), 403, "NOT_ENROLLED")
    with app.app_context():
        db.session.get(Enrollment, ("A", "shared")).deleted_at = datetime(2024, 1, 8)
        db.session.commit()
    result(submit(client, student, ticket), 403, "NOT_ENROLLED")


@pytest.mark.parametrize("model", [None, "mbf"])
def test_missing_or_incompatible_face(app, client, student, qr, ticket, model):
    from app import db
    from app.models import Student

    with app.app_context():
        row = db.session.get(Student, "A")
        row.face_embedding_512_model = model
        if model is None:
            row.face_embedding_512 = None
        db.session.commit()
    result(scan(client, student, qr["code"]), 409, "FACE_NOT_REGISTERED")
    result(submit(client, student, ticket), 409, "FACE_NOT_REGISTERED")


def test_invalid_photos_and_vector_only(client, student, ticket):
    result(client.post(CHECKIN, headers=student, json={
        "ticket": ticket, "face_embedding_512": FACE, "face_embedding_512_model": "r50",
    }), 422, "INVALID_FACE")
    for face in (None, [0] * 512, FACE[:-1], [float("nan")] + FACE[1:]):
        result(submit(client, student, ticket, face), 422, "INVALID_FACE")
    result(submit(client, student, ticket), 201)


def test_parallel_tickets_create_one_row(app, client, student, qr, ticket):
    from app.models import CheckinHistory

    tickets = [ticket, result(scan(client, student, qr["code"]))["ticket"]]
    start = Barrier(2)

    def checkin(value):
        worker = app.test_client()
        start.wait(timeout=10)
        return submit(worker, student, value).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(checkin, tickets)) == [200, 201]
    with app.app_context():
        rows = CheckinHistory.query.filter_by(student_id="A", subject_id="shared",
                                              checkin_date="2024-01-08")
        assert rows.count() == 1


def test_cancelled_attendance(app, client, student, ticket):
    from app import db
    from app.models import CheckinHistory

    created = result(submit(client, student, ticket), 201)
    with app.app_context():
        row = CheckinHistory.query.filter_by(student_id="A", subject_id="shared",
                                            checkin_date=created["checkin_date"]).one()
        row.deleted_at = datetime(2024, 1, 8)
        db.session.commit()
    result(submit(client, student, ticket), 409, "CHECKIN_CANCELLED")
    # Giảng viên điểm danh lại sau khi hủy: bản ghi còn hiệu lực được ưu tiên.
    with app.app_context():
        db.session.add(CheckinHistory(student_id="A", subject_id="shared",
                                      checkin_date=created["checkin_date"], checkin_time="09:05:00"))
        db.session.commit()
    assert result(submit(client, student, ticket))["status"] == "already_exists"


def test_close_revokes_codes_and_tickets(client, lecturer, student, qr, ticket):
    url = SESSIONS + "/" + qr["qr_session_id"]
    for _ in range(2):
        assert result(client.post(url + "/close", headers=lecturer)) == {"closed": True}
    result(client.get(url, headers=lecturer), 404, "QR_CLOSED")
    result(scan(client, student, qr["code"]), 410, "QR_EXPIRED")
    result(submit(client, student, ticket), 410, "TICKET_EXPIRED")


def test_wrong_token_roles(client, student, lecturer, qr, ticket):
    url = SESSIONS + "/" + qr["qr_session_id"]
    for response in (
        client.post(SESSIONS, headers=student, json={"subject_id": "shared"}),
        client.get(url, headers=student),
        client.post(url + "/close", headers=student),
        scan(client, lecturer, qr["code"]),
        submit(client, lecturer, ticket),
    ):
        assert response.status_code in (401, 403)


def test_only_instructor_or_super_admin(app, client, lecturer):
    from app import db
    from app.models import Subject

    with app.app_context():
        db.session.get(Subject, "shared").instructor_id = "root"
        db.session.commit()
    data = {"subject_id": "shared"}
    assert client.post(SESSIONS, headers=lecturer, json=data).status_code == 403
    qr = result(client.post(SESSIONS, headers=login(client, "root"), json=data), 201)
    url = SESSIONS + "/" + qr["qr_session_id"]
    assert client.get(url, headers=lecturer).status_code == 403
    assert client.post(url + "/close", headers=lecturer).status_code == 403


def test_class_window(client, lecturer, clock):
    result(client.post(SESSIONS, headers=lecturer, json={"subject_id": "unscheduled"}),
           409, "NOT_CLASS_TIME")
    monday = clock[0]
    for delta in (timedelta(minutes=-6), timedelta(minutes=30), timedelta(minutes=71),
                  timedelta(days=1), timedelta(days=7)):
        clock[0] = monday + delta
        result(client.post(SESSIONS, headers=lecturer, json={"subject_id": "shared"}),
               409, "NOT_CLASS_TIME")
    clock[0] = monday + timedelta(hours=1)
    result(client.post(SESSIONS, headers=lecturer, json={"subject_id": "shared"}), 201)


def test_overnight_slot(app, client, lecturer, clock, student):
    from app import db
    from app.models import CheckinHistory, Subject

    with app.app_context():
        db.session.get(Subject, "shared").time_slot = "Thứ 2 - 23:00 - 00:10"
        CheckinHistory.query.filter_by(student_id="B", subject_id="shared").one().checkin_time = "23:05:00"
        db.session.commit()
    clock[0] = datetime(2024, 1, 8, 17, 15, tzinfo=timezone.utc)  # Tuesday 00:15
    qr = result(client.post(SESSIONS, headers=lecturer, json={"subject_id": "shared"}), 201)
    ticket = result(scan(client, student, qr["code"]))["ticket"]
    created = result(submit(client, student, ticket), 201)
    assert created["checkin_date"] == "2024-01-08"
    assert created["checkin_time"] == "00:15:00"
    report = result(client.get(SESSIONS + "/" + qr["qr_session_id"], headers=lecturer))
    assert [row["student_id"] for row in report["recent"]] == ["A", "B"]


def test_deleted_subject_after_scan(app, client, student, ticket):
    from app import db
    from app.models import Subject

    with app.app_context():
        db.session.get(Subject, "shared").deleted_at = datetime(2024, 1, 8)
        db.session.commit()
    result(submit(client, student, ticket), 403, "NOT_ENROLLED")


def test_legacy_date_is_not_duplicated(app, client, student, qr):
    from app import db
    from app.models import CheckinHistory

    with app.app_context():
        db.session.add(CheckinHistory(student_id="A", subject_id="shared",
                                      checkin_date="08/01/2024", checkin_time="09:02"))
        db.session.commit()
    body = result(scan(client, student, qr["code"]))
    assert body["already_checked_in"] is True
    assert result(submit(client, student, body["ticket"]))["status"] == "already_exists"
    with app.app_context():
        assert CheckinHistory.query.filter_by(student_id="A", checkin_date="2024-01-08").count() == 0


def test_unavailable_redis_fails_closed(client, student, qr, ticket, monkeypatch):
    from app import routes

    def unavailable():
        raise ConnectionError()

    monkeypatch.setattr(routes, "_get_redis_conn", unavailable)
    result(scan(client, student, qr["code"]), 503)
    result(submit(client, student, ticket), 503)


def test_second_shift_qr_uses_separate_receipt(app, client, lecturer, student, qr, clock):
    from app import db
    from app.models import Subject
    with app.app_context():
        course = db.session.get(Subject, "shared").uuid
    ticket = result(scan(client, student, qr["code"]))["ticket"]
    result(submit(client, student, ticket), 201)
    clock[0] += timedelta(hours=4)
    payload = dict(course=course, version=0, data=dict(
        sessions=["20240108", "20240108 13:00"], joined={}, excused={"A": ["20240101"]}, ignored=[]))
    assert client.post(API + "/subjects/shared/attendance-calendar", headers=lecturer, json=payload).status_code == 200
    extra = result(client.post(SESSIONS, headers=lecturer, json={"subject_id":"shared"}), 201)
    assert extra["checked_in"] == 0
    second = result(scan(client, student, extra["code"]))
    assert not second["already_checked_in"]
    result(submit(client, student, second["ticket"]), 201)
    summary = client.get(ME + "/attendance-summary", headers=student).json
    assert next(row for row in summary["items"] if row["subject_id"] == "shared")["present_count"] == 4
