"""Semester setup via Flask, disposable PostgreSQL, Redis and photo storage."""
from datetime import datetime, timezone
from io import BytesIO
import json

import fakeredis
from PIL import Image
import pytest


API = "/api/v1"
ME = API + "/student/me"
FACE = ME + "/face"
CLASS = API + "/subjects/shared"
ACCOUNTS = CLASS + "/student-accounts"
QUEUE = CLASS + "/face-requests"
VECTOR = [0.8732165] + [0.0] * 511
OTHER = [0.0, 0.8732165] + [0.0] * 510


def result(response, status=200):
    assert response.headers["Cache-Control"] == "no-store"
    assert response.status_code == status, response.json
    assert response.is_json
    for marker in ("0.8732165", "similarity", '"score"', '"face_embedding_512"'):
        assert marker not in response.get_data(as_text=True).lower()
    if status >= 400:
        assert response.json["error"]["code"]
    return response.json


@pytest.fixture(autouse=True)
def cache(app, monkeypatch, tmp_path):
    from app import routes

    monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path))
    with fakeredis.FakeStrictRedis(decode_responses=True) as redis:
        monkeypatch.setattr(routes, "_get_redis_conn", lambda: redis)
        yield redis


def login(client, email, password="staff-pass"):
    response = client.post(API + "/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json["access_token"]}


@pytest.fixture
def root(client):
    return login(client, "root@example.test")


@pytest.fixture
def lecturer(client):
    return login(client, "lecturer@example.test")


def provision(client, root, sid):
    body = result(client.post(ACCOUNTS, headers=root, json={"student_ids": [sid]}), 201)
    created, = body["created"]
    assert created["student_id"] == sid
    return login(client, created["email"], created["temporary_password"])


@pytest.fixture
def student(client, root):
    return provision(client, root, "A")


def jpeg(color="red"):
    buffer = BytesIO()
    Image.new("RGB", (64, 64), color).save(buffer, "JPEG")
    return buffer.getvalue()


def submit(client, headers, photo=None, vector=VECTOR, model="mbf"):
    return client.post(FACE + "-request", headers=headers, data={
        "photo": (BytesIO(photo if photo is not None else jpeg()), "face.jpg"),
        "face_embedding_512": json.dumps(vector),
        "face_embedding_512_model": model,
    })


def items(client, headers):
    return result(client.get(QUEUE, headers=headers))["items"]


def pending(client, student, lecturer):
    assert result(submit(client, student), 202) == {"pending": True}
    item, = items(client, lecturer)
    return item["request_id"]


def decide(client, headers, approve=(), reject=(), queue=QUEUE):
    return result(client.post(queue + "/decision", headers=headers,
                              json={"approve": approve, "reject": reject}))


def test_route_permissions(app, client, student, root, lecturer):
    from app import db
    from app.auth import hash_password
    from app.models import Admin

    with app.app_context():
        db.session.add(Admin(admin_id="other", role="ADMIN", full_name="Other",
                             email="other@example.test", password=hash_password("staff-pass"),
                             is_first_login=0))
        db.session.commit()
    other = login(client, "other@example.test")
    rid = pending(client, student, lecturer)
    for headers in ({}, student, lecturer):
        status = 403 if headers else 401
        result(client.get(ACCOUNTS, headers=headers), status)
        result(client.post(ACCOUNTS, headers=headers, json={}), status)
    for headers in ({}, root, lecturer):
        status = 403 if headers else 401
        result(client.get(FACE, headers=headers), status)
        result(submit(client, headers), status)
    for headers in ({}, student, other):
        status = 403 if headers else 401
        result(client.get(QUEUE, headers=headers), status)
        result(client.get(f"{QUEUE}/{rid}/photo", headers=headers), status)
        result(client.post(QUEUE + "/decision", headers=headers,
                           json={"approve": [rid], "reject": []}), status)
    assert items(client, root)[0]["request_id"] == rid
    assert client.get(f"{QUEUE}/{rid}/photo", headers=root).data == jpeg()
    assert decide(client, root, reject=[rid])["rejected"] == ["A"]


def test_batch_passwords_login_and_retry(app, client, root, caplog, capsys):
    from app.auth import verify_password
    from app.models import AuditEvent, StudentAccount

    caplog.set_level("INFO")
    preview = result(client.get(ACCOUNTS, headers=root))
    assert preview["total"] == 2 and preview["with_account"] == 0
    assert [x["problem"] for x in preview["missing"]] == [None, None]
    response = result(client.post(ACCOUNTS, headers=root, json={}), 201)
    assert not response["skipped"]
    assert {x["student_id"] for x in response["created"]} == {"A", "B"}
    assert len({x["temporary_password"] for x in response["created"]}) == 2
    retry = result(client.post(ACCOUNTS, headers=root, json={}), 201)
    assert retry["created"] == [] and len(retry["skipped"]) == 2
    summary = result(client.get(ACCOUNTS, headers=root))
    assert summary == {"total": 2, "with_account": 2, "missing": []}
    with app.app_context():
        events = AuditEvent.query.all()
        assert sorted(e.target_id for e in events if e.action == "STUDENT_ACCOUNT_CREATE") == ["A", "B"]
        audit = str([vars(event) for event in events])
        hashes = {row.student_id: row.password for row in StudentAccount.query.all()}
    for item in response["created"]:
        sid, password = item["student_id"], item["temporary_password"]
        assert item["full_name"] == f"Student {sid}"
        assert item["email"].lower() == f"{sid.lower()}@contact.test"
        assert len(password) == 10 and not set("IlOo10").intersection(password)
        assert hashes[sid] != password and verify_password(password, hashes[sid])
        auth = login(client, item["email"], password)
        profile = client.get(ME, headers=auth).json
        assert profile["student"]["student_id"] == sid
        account = client.get(f"{API}/students/{sid}/account", headers=root).json
        captured = capsys.readouterr()
        assert password not in audit + caplog.text + captured.out + captured.err
        assert password not in str([retry, summary, profile, account])


def test_shared_email_blocks_even_subset(app, client, root):
    from app import db
    from app.models import Student

    with app.app_context():
        db.session.get(Student, "B").email = "a@contact.test"
        db.session.commit()
    missing = result(client.get(ACCOUNTS, headers=root))["missing"]
    assert [x["problem"] for x in missing] == ["EMAIL_TAKEN"] * 2
    subset = result(client.post(ACCOUNTS, headers=root, json={"student_ids": ["A"]}), 201)
    assert subset == {"created": [], "skipped": [{"student_id": "A", "reason": "EMAIL_TAKEN"}]}


def test_failed_insert_rolls_back_only_one_student(app, client, root):
    from sqlalchemy import event
    from app.models import AuditEvent, StudentAccount

    def fail_first(mapper, connection, row):
        if row.student_id == "A":
            raise RuntimeError("simulated failed insert")

    event.listen(StudentAccount, "before_insert", fail_first)
    try:
        batch = result(client.post(ACCOUNTS, headers=root, json={"student_ids": ["A", "B"]}), 201)
    finally:
        event.remove(StudentAccount, "before_insert", fail_first)
    assert batch["skipped"] == [{"student_id": "A", "reason": "PROVISION_FAILED"}]
    assert [item["student_id"] for item in batch["created"]] == ["B"]
    with app.app_context():
        assert StudentAccount.query.one().student_id == "B"
        assert AuditEvent.query.filter_by(action="STUDENT_ACCOUNT_CREATE").one().target_id == "B"


def test_partial_failure_and_disabled_account(app, client, root):
    from app import db
    from app.models import Student, StudentAccount

    with app.app_context():
        db.session.get(Student, "A").email = None
        db.session.commit()
    preview = result(client.get(ACCOUNTS, headers=root))
    assert {x["student_id"]: x["problem"] for x in preview["missing"]} == {"A": "NO_EMAIL", "B": None}
    ids = {"student_ids": [str(i) for i in range(201)]}
    result(client.post(ACCOUNTS, headers=root, json=ids), 422)
    batch = result(client.post(ACCOUNTS, headers=root, json={}), 201)
    assert batch["skipped"] == [{"student_id": "A", "reason": "NO_EMAIL"}]
    created, = batch["created"]
    assert created["student_id"] == "B"
    client.patch(API + "/students/B/account", headers=root, json={"status": "DISABLED"})
    with app.app_context():
        original = StudentAccount.query.one().password
        db.session.get(Student, "A").email = "ROOT@example.test"
        db.session.commit()
    assert result(client.get(ACCOUNTS, headers=root))["with_account"] == 1
    retry = result(client.post(ACCOUNTS, headers=root, json={}), 201)
    assert retry["created"] == []
    assert {x["student_id"]: x["reason"] for x in retry["skipped"]} == {
        "A": "EMAIL_TAKEN", "B": "ACCOUNT_EXISTS",
    }
    with app.app_context():
        row = StudentAccount.query.one()
        assert row.deleted_at and row.password == original


def seed_mbf(app, tmp_path, sid="A"):
    from app import db
    from app.models import Student
    from app.services.student_photo_service import StudentPhotoService

    old = tmp_path / ("a" * 32 + ".jpg")
    old.write_bytes(jpeg("green"))
    with app.app_context():
        row = db.session.get(Student, sid)
        row.face_embedding_512 = OTHER
        row.face_embedding_512_model = "mbf"
        row.face_embedding = [1.0] * 192
        row.photo_path = old.name
        row.photo_sha256 = StudentPhotoService.compute_sha256(old.read_bytes())
        db.session.commit()
    return old


@pytest.mark.parametrize("update", [False, True], ids=["first", "mbf-to-r50"])
def test_approval_sync_and_qr(app, client, student, lecturer, monkeypatch, caplog, tmp_path, update):
    old = seed_mbf(app, tmp_path) if update else None
    from app import qr_routes

    caplog.set_level("INFO")
    now = datetime(2024, 1, 8, 2, 5, tzinfo=timezone.utc)
    monkeypatch.setattr(qr_routes, "_now", lambda: now)
    pull = API + "/sync/pull"
    before = client.get(pull, headers=lecturer).json["latest_seq"]
    assert result(client.get(FACE, headers=student)) == {"registered": False, "pending": False, "needs_update": update}
    rid = pending(client, student, lecturer)
    assert result(client.get(FACE, headers=student)) == {"registered": False, "pending": True, "needs_update": update}
    assert list(tmp_path.iterdir()) == ([old] if update else [])
    item, = items(client, lecturer)
    assert item == {"student_id": "A", "full_name": "Student A", "request_id": rid,
                    "has_reference_photo": update, "replaces_existing": update, "requested_at": item["requested_at"]}
    datetime.fromisoformat(item["requested_at"].replace("Z", "+00:00"))
    photo = client.get(f"{QUEUE}/{rid}/photo", headers=lecturer)
    assert photo.mimetype == "image/jpeg" and photo.data == jpeg()
    assert photo.headers["Cache-Control"] == "no-store"
    assert decide(client, lecturer, [rid]) == {"approved": ["A"], "rejected": [], "failed": []}
    assert result(client.get(FACE, headers=student)) == {"registered": True, "pending": False, "needs_update": False}
    assert items(client, lecturer) == []
    assert result(submit(client, student), 409)["error"]["code"] == "FACE_ALREADY_REGISTERED"
    delta = client.get(pull, headers=lecturer, query_string={"since_seq": before}).json
    change, = delta["changes"]
    assert change["table_name"] == "students" and change["seq"] > before
    payload = change["payload"]
    assert payload["student_id"] == "A" and payload["photo_base64"]
    assert payload["face_embedding_512_model"] == "r50" and len(payload["face_embedding_512"]) == 512
    if update:
        assert not old.exists()
        assert len(payload["face_embedding"]) == 192
        assert (tmp_path / payload["photo_path"]).read_bytes() == jpeg()
    qr = result(client.post(API + "/attendance/qr/sessions", headers=lecturer,
                            json={"subject_id": "shared"}), 201)
    scan = result(client.post(ME + "/qr-scan", headers=student, json={"code": qr["code"]}))
    checked = result(client.post(ME + "/qr-checkin", headers=student, data={
        "ticket": scan["ticket"], "image": (BytesIO(jpeg()), "face.jpg"),
    }), 201)
    assert checked["status"] == "created"
    assert "0.8732165" not in caplog.text and "similarity" not in caplog.text


def test_replacement_rejection_expiry_and_limit(client, student, lecturer, cache):
    first = pending(client, student, lecturer)
    second = pending(client, student, lecturer)
    assert first != second
    result(client.get(f"{QUEUE}/{first}/photo", headers=lecturer), 404)
    assert decide(client, lecturer, [first])["failed"]
    assert decide(client, lecturer, reject=[second]) == {"approved": [], "rejected": ["A"], "failed": []}
    key = "face:pending:A"
    assert not cache.exists(key)
    third = pending(client, student, lecturer)
    assert 86390 <= cache.ttl(key) <= 86400
    cache.expire(key, 0)
    assert items(client, lecturer) == []
    assert decide(client, lecturer, [third])["failed"]
    assert result(client.get(FACE, headers=student)) == {"registered": False, "pending": False, "needs_update": False}
    pending(client, student, lecturer)
    fifth = pending(client, student, lecturer)
    result(submit(client, student), 429)
    assert items(client, lecturer)[0]["request_id"] == fifth


@pytest.mark.parametrize("same_photo", [True, False], ids=["duplicate-photo", "duplicate-vector"])
def test_duplicate_does_not_store_second_face(app, client, student, lecturer, root, tmp_path, same_photo):
    from app.models import Student

    other = provision(client, root, "B")
    first = pending(client, student, lecturer)
    result(submit(client, other, jpeg() if same_photo else jpeg("blue"),
                  OTHER if same_photo else VECTOR), 202)
    ids = {item["student_id"]: item["request_id"] for item in items(client, lecturer)}
    assert decide(client, lecturer, [first, ids["B"]]) == {
        "approved": ["A"], "rejected": [], "failed": [{"student_id": "B", "reason": "FACE_DUPLICATE"}],
    }
    assert items(client, lecturer) == []
    with app.app_context():
        row = Student.query.filter_by(student_id="B").one()
        assert row.face_embedding_512 is None and row.photo_path is None and row.photo_sha256 is None
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize("model", ["mbf", "r50"])
def test_registration_in_meantime(app, client, student, lecturer, model):
    from app import db
    from app.models import Student

    rid = pending(client, student, lecturer)
    with app.app_context():
        row = db.session.get(Student, "A")
        row.face_embedding_512 = OTHER
        row.face_embedding_512_model = model
        db.session.commit()
    assert decide(client, lecturer, [rid])["failed"] == [
        {"student_id": "A", "reason": "FACE_ALREADY_REGISTERED"},
    ]
    with app.app_context():
        row = db.session.get(Student, "A")
        assert row.face_embedding_512[1] == pytest.approx(OTHER[1]) and row.photo_path is None


def test_unenrolled_cannot_be_reviewed(client, student, lecturer):
    rid = pending(client, student, lecturer)
    private = QUEUE.replace("shared", "private")
    assert result(client.get(private, headers=lecturer)) == {"items": []}
    result(client.get(f"{private}/{rid}/photo", headers=lecturer), 404)
    assert decide(client, lecturer, [rid], queue=private)["failed"]
    assert items(client, lecturer)[0]["request_id"] == rid


@pytest.mark.parametrize("disable", [True, False], ids=["disable-account", "delete-student"])
def test_removal_clears_pending(client, student, lecturer, root, cache, disable):
    pending(client, student, lecturer)
    if disable:
        response = client.patch(API + "/students/A/account", headers=root, json={"status": "DISABLED"})
    else:
        response = client.delete(API + "/students/A", headers=root)
    assert response.status_code == 200
    assert not cache.exists("face:pending:A") and items(client, lecturer) == []


def test_invalid_face_inputs(client, student, lecturer):
    result(submit(client, student, photo=b"invalid"), 422)
    assert items(client, lecturer) == []
    # Compatibility: old app's model/vector are ignored, not saved.
    result(submit(client, student, vector=[0] * 512, model="mbf"), 202)
    assert len(items(client, lecturer)) == 1


def test_r50_lecturer_matching(app, client, student, lecturer, tmp_path):
    from unittest.mock import Mock
    from app import db
    from app.models import Admin, Student
    from app.services import face_matching_service as face

    seed_mbf(app, tmp_path)
    rid = pending(client, student, lecturer)
    assert decide(client, lecturer, [rid])["approved"] == ["A"]
    with app.app_context():
        row = db.session.get(Student, "A")
        admin = db.session.get(Admin, "lecturer")
        service = Mock()
        service.extract_embeddings.return_value = {"model": "r50", "embedding": VECTOR, "dim": 512}
        assert face.FaceMatchingService.verify_face_with_model(
            row, jpeg(), face_service_client=service
        ).matched
        assert service.extract_embeddings.call_args.kwargs["model"] == "r50"
        assert face.verify_student_face_512(VECTOR, "A", "shared", admin, query_model="r50").matched
        match = face.identify_student_face_512(VECTOR, "shared", admin, query_model="r50")
        assert match.matched and match.student_id == "A"


@pytest.mark.parametrize("action", ["reject", "duplicate", "changed"])
def test_old_photo_preserved_until_approved(app, client, student, lecturer, tmp_path, action):
    from app import db
    from app.models import Student

    old = seed_mbf(app, tmp_path)
    rid = pending(client, student, lecturer)
    if action == "reject":
        assert decide(client, lecturer, reject=[rid])["rejected"] == ["A"]
    else:
        with app.app_context():
            row = db.session.get(Student, "B" if action == "duplicate" else "A")
            row.face_embedding_512 = VECTOR
            row.face_embedding_512_model = "r50"
            db.session.commit()
        reason = "FACE_DUPLICATE" if action == "duplicate" else "FACE_ALREADY_REGISTERED"
        assert decide(client, lecturer, [rid])["failed"] == [{"student_id": "A", "reason": reason}]
    assert old.read_bytes() == jpeg("green") and list(tmp_path.iterdir()) == [old]
    with app.app_context():
        row = db.session.get(Student, "A")
        assert row.face_embedding_512_model == ("r50" if action == "changed" else "mbf") and row.photo_path == old.name
        assert row.face_embedding_512.tolist() == pytest.approx(VECTOR if action == "changed" else OTHER)
