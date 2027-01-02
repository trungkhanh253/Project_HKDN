"""Isolated Web feedback regression tests; never use a shared demo database."""
from collections import Counter
from datetime import date, datetime
from itertools import count

import fakeredis
import pytest
from sqlalchemy import ColumnDefault, event

from app import create_app, db, routes
from app.auth import hash_password
from app.models import Admin, AuditEvent, CheckinHistory, Enrollment, Student, StudentAccount, Subject
from app.services import token_revocation_service
from scripts.seed_web_demo import make_plan

API = "/api/v1"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "test.db"))
    monkeypatch.setenv("SECRET_KEY", "test-secret-only-web5-audit-photo")
    monkeypatch.setenv("REQUIRE_ADMIN_FACE_ENROLLED", "false")
    cache = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(token_revocation_service, "_get_redis_client", lambda: cache)
    monkeypatch.setattr(routes, "_get_redis_conn", lambda: cache)
    app = create_app()
    app.testing = True
    seq = count(1)
    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def _advisory(connection, _):
            connection.create_function("pg_advisory_xact_lock", 1, lambda _: 1)

        for model in (Admin, Student, Subject, Enrollment, StudentAccount, AuditEvent, CheckinHistory):
            if "seq" in model.__table__.c:
                col = model.__table__.c.seq
                monkeypatch.setattr(col, "server_default", None)
                monkeypatch.setattr(col, "default", ColumnDefault(lambda: next(seq)))
            model.__table__.create(db.engine)
        db.session.add_all([
            Admin(admin_id="root", role="SUPER_ADMIN", email="root@example.test", full_name="Root",
                  password=hash_password("staff-pass")),
            Admin(admin_id="teacher", role="ADMIN", email="teacher@example.test", full_name="Teacher",
                  password=hash_password("staff-pass")),
            Student(student_id="A", full_name="Student A", photo_path="photos/a.jpg", class_name="L1"),
            Student(student_id="B", full_name="Student B", photo_path=None, class_name="L1"),
            Student(student_id="C", full_name="Student C", photo_path=" \t\r\n ", class_name="L2"),
            Student(student_id="D", full_name="Student D", photo_path="photos/d.jpg", class_name="L2"),
            Student(student_id="E", full_name="Student E", photo_path="", class_name="L1"),
            Student(student_id="F", full_name="Deleted", photo_path="photos/f.jpg", deleted_at=datetime.utcnow()),
            Subject(subject_id="M1", subject_name="Teacher course", instructor_id="teacher"),
            Subject(subject_id="M2", subject_name="Other course", instructor_id="root"),
        ])
        db.session.flush()
        db.session.add_all([Enrollment(student_id=sid, subject_id="M1", enrollment_status="Enrolled")
                            for sid in ("A", "B", "C", "E", "F")])
        db.session.add(Enrollment(student_id="D", subject_id="M2", enrollment_status="Enrolled"))
        db.session.commit()

    client = app.test_client()

    def login(uid):
        r = client.post(API + "/auth/login", json=dict(email=f"{uid}@example.test", password="staff-pass"))
        assert r.status_code == 200, r.get_json()
        return {"Authorization": "Bearer " + r.get_json()["access_token"]}

    yield app, client, login("root"), login("teacher")
    cache.close()


@pytest.mark.parametrize("query,expected", [
    ("has_photo=true", ["A", "D"]),
    ("has_photo=false", ["B", "C", "E"]),
    ("has_photo=TRUE", ["A", "D"]),
    ("", ["A", "B", "C", "D", "E"]),
])
def test_photo_filter(env, query, expected):
    _, client, root, _ = env
    r = client.get(API + "/students?" + query, headers=root)
    assert r.status_code == 200, r.get_json()
    data = r.get_json()
    assert data["items"] == data["students"]
    assert data["total"] == len(expected)
    assert [s["student_id"] for s in data["items"]] == expected
    for s in data["items"]:
        assert s["has_photo"] == (s["student_id"] in ("A", "D"))
        assert "face_embedding" not in s and "checkin_password" not in s


def test_photo_scope_pagination_and_search(env):
    _, client, root, teacher = env
    result = client.get(API + "/students?has_photo=true", headers=teacher).get_json()
    assert result["total"] == 1 and result["items"][0]["student_id"] == "A"
    result = client.get(API + "/students?has_photo=false&class_name=L1&q=Student&limit=1&offset=1",
                        headers=teacher).get_json()
    assert result["total"] == 2 and result["count"] == 1 and result["items"][0]["student_id"] == "E"
    assert client.get(API + "/students?has_photo=bad", headers=root).status_code == 422


def test_audit_rbac_filters_and_pagination(env):
    app, client, root, teacher = env
    with app.app_context():
        db.session.add_all([
            AuditEvent(request_id=f"req-{i}", actor_type="ADMIN", actor_id="teacher",
                       action="SUBJECT_UPDATE", target_type="SUBJECT", target_id=f"M{i}",
                       result="SUCCESS" if i < 3 else "FAILURE", occurred_at=datetime(2026, 12, i, 10))
            for i in (1, 2, 3)
        ])
        db.session.commit()
    assert client.get(API + "/audit-events").status_code == 401
    assert client.get(API + "/audit-events", headers=teacher).status_code == 403
    r = client.get(API + "/audit-events?actor_id=teacher&action=SUBJECT_UPDATE&limit=1&offset=1", headers=root)
    assert r.status_code == 200, r.get_json()
    data = r.get_json()
    assert data["total"] == 3 and data["count"] == 1
    assert data["items"][0]["target_id"] == "M2"
    assert r.headers["Cache-Control"] == "no-store"
    result = client.get(API + "/audit-events?result=success&date_from=2026-12-01&date_to=2026-12-01",
                        headers=root).get_json()
    assert result["total"] == 1 and result["items"][0]["target_id"] == "M1"
    assert result["items"][0]["occurred_at"].endswith("Z")
    for query in ("limit=bad", "offset=-1", "result=bad", "date_from=2026-02-30",
                  "date_from=2026-02-01&date_to=2026-01-01"):
        assert client.get(API + "/audit-events?" + query, headers=root).status_code == 422


def test_audit_legacy_success_and_failure(env):
    _, client, root, teacher = env
    r = client.put(API + "/subjects/M1", headers=teacher, json={"subject_name": "New name"})
    assert r.status_code == 200, r.get_json()
    r = client.delete(API + "/subjects/NOT_FOUND", headers=teacher)
    assert r.status_code == 404
    r = client.post(API + "/attendance/face/identify", headers=teacher, data={"subject_id": "M1"})
    assert r.status_code == 422
    r = client.delete(API + "/subjects/M2", headers=teacher)
    assert r.status_code == 403
    data = client.get(API + "/audit-events?actor_id=teacher", headers=root).get_json()
    assert data["total"] == 4
    lookup = {(x["action"], x["target_id"]): x["result"] for x in data["items"]}
    assert lookup[("SUBJECT_UPDATE", "M1")] == "SUCCESS"
    assert lookup[("SUBJECT_DELETE", "NOT_FOUND")] == "FAILURE"
    assert lookup[("ATTENDANCE_IDENTIFY", "M1")] == "FAILURE"
    assert lookup[("SUBJECT_DELETE", "M2")] == "FAILURE"
    # Invalid/anonymous requests are not attributed to an authenticated actor.
    assert client.delete(API + "/subjects/M2").status_code == 401
    assert client.get(API + "/audit-events?actor_id=teacher", headers=root).get_json()["total"] == 4


def test_demo_plan_counts_and_consistency():
    today = date(2026, 12, 28)
    plan = make_plan(today, "teacher", "root")
    subjects, students, enrollments = plan["subjects"], plan["students"], plan["enrollments"]
    checkins, calendars = plan["checkin_history"], plan["mobile_class_slots"]
    assert (len(subjects), len(students), len(enrollments), len(checkins), len(calendars)) == (12, 120, 360, 962, 12)
    assert set(Counter(x["subject_id"] for x in enrollments).values()) == {30}
    assert set(Counter(x["student_id"] for x in enrollments).values()) == {3}
    assert len({(x["subject_id"], x["student_id"], x["checkin_date"]) for x in checkins}) == 962
    assert {(x["subject_id"], x["student_id"]) for x in checkins} <= {
        (x["subject_id"], x["student_id"]) for x in enrollments
    }
    for row in checkins:
        assert date.fromisoformat(row["checkin_date"]) < today
        subject = next(s for s in subjects if s["subject_id"] == row["subject_id"])
        cal = next(c["data"] for c in calendars if c["course"] == subject["uuid"])
        assert len(cal["sessions"]) == 3 and len(cal["joined"]) == 30
        assert any(key[:8] == row["checkin_date"].replace("-", "") for key in cal["sessions"])
    assert 12 * 30 * 3 - len(checkins) == 118
    assert all("photo_path" not in student and "face_embedding_512" not in student for student in students)


def test_demo_plan_attendance_summary_projection(env):
    """Exercise the current Web reporting logic without a running Postgres."""
    from app.class_slots import ClassSlots
    from app.mobile_routes import JoinDate
    from datetime import timedelta, timezone
    app, client, root, _ = env
    today = datetime.now(timezone(timedelta(hours=7))).date()
    plan = make_plan(today, "teacher", "root")
    with app.app_context():
        ClassSlots.__table__.create(db.engine)
        JoinDate.__table__.create(db.engine)
        for table, rows in plan.items():
            db.session.execute(db.metadata.tables[table].insert(), rows)
        db.session.commit()
    present = absent = 0
    for i in range(1, 13):
        response = client.get(f"{API}/subjects/DEMO-M{i:02d}/attendance-summary", headers=root)
        assert response.status_code == 200, response.get_json()
        data = response.get_json()
        assert data["total_sessions"] == 3 and len(data["items"]) == 30
        present += sum(row["present_count"] for row in data["items"])
        absent += sum(row["absent_count"] for row in data["items"])
    assert (present, absent) == (962, 118)


@pytest.mark.parametrize("upgrade", [False, True], ids=["empty-demo", "upgrade-120"])
def test_demo_600_reports_and_repeat(env, upgrade):
    from app.class_slots import ClassSlots
    from app.mobile_routes import JoinDate
    from scripts.seed_web_demo_600 import expand, VN
    from sqlalchemy import select

    app, client, root, _ = env
    now = datetime.now(VN)
    with app.app_context():
        ClassSlots.__table__.create(db.engine)
        JoinDate.__table__.create(db.engine)
        old = make_plan(now.date(), "teacher", "root") if upgrade else {}
        with db.engine.begin() as conn:
            for key, rows in old.items():
                conn.execute(db.metadata.tables[key].insert(), rows)
            before = set(conn.scalars(select(CheckinHistory.uuid)))
            planned = expand(conn, now, "teacher", "root")
            assert set(conn.scalars(select(CheckinHistory.uuid))) == before
            assert planned["students"] == (480 if upgrade else 600)
            assert planned["subjects"] == (18 if upgrade else 30)
            assert planned["enrollments"] == (1440 if upgrade else 1800)
            assert planned["checkin_history"] == (8038 if upgrade else 9000)
            assert planned == expand(conn, now, "teacher", "root", apply=True)
            assert not any(expand(conn, now, "teacher", "root", apply=True).values())
            assert before <= set(conn.scalars(select(CheckinHistory.uuid)))
            assert conn.scalar(select(Student.full_name).where(Student.student_id == "A")) == "Student A"
            assert conn.scalar(select(AuditEvent.action).where(
                AuditEvent.actor_id == "seed_web_demo_600")) == "DEMO_DATA_SEED"
            courses = conn.execute(select(Subject.subject_id, Subject.time_slot)
                                   .where(Subject.subject_id.like("DEMO-M%"))).all()
            assert len(courses) == len({r.time_slot for r in courses}) == 30
            if not upgrade:
                sizes = Counter(conn.execute(select(CheckinHistory.subject_id, CheckinHistory.checkin_date)
                                .where(CheckinHistory.subject_id.like("DEMO-M%"))))
                assert len(sizes) == 180 and set(sizes.values()) == {50}

    memberships, presence = Counter(), Counter()
    for index in range(1, 31):
        code = f"DEMO-M{index:02d}"
        response = client.get(f"{API}/subjects/{code}/attendance-summary", headers=root)
        assert response.status_code == 200, response.get_json()
        report = response.get_json()
        assert report["total_sessions"] == 6 and len(report["items"]) == 60
        for row in report["items"]:
            assert row["present_count"] + row["absent_count"] == 6
            memberships[row["student_id"]] += 1
            presence[row["present_count"]] += 1
    assert len(memberships) == 600 and set(memberships.values()) == {3}
    assert presence == {4: 600, 5: 600, 6: 600}


def test_demo_600_avoids_taken_and_deleted_ids(env):
    from app.class_slots import ClassSlots
    from app.mobile_routes import JoinDate
    from scripts.seed_web_demo_600 import expand, VN
    from sqlalchemy import select

    app, _, _, _ = env
    now = datetime.now(VN)
    with app.app_context():
        ClassSlots.__table__.create(db.engine)
        JoinDate.__table__.create(db.engine)
        with db.engine.begin() as conn:
            for key, rows in make_plan(now.date(), "teacher", "root").items():
                conn.execute(db.metadata.tables[key].insert(), rows)
            for sid, email, deleted in [
                ("DEMO-SV121", "outside@example.test", None),
                ("DEMO-SV121-R1", "test@example.test", None),
                ("DEMO-SV122", "demo-sv122@example.test", datetime.utcnow()),
                ("Z", "DEMO-SV123@EXAMPLE.TEST", None),
            ]:
                conn.execute(Student.__table__.insert().values(
                    student_id=sid, full_name="Existing", email=email, deleted_at=deleted))
            old = select(Student.student_id, Student.full_name, Student.deleted_at, Student.email).where(
                Student.full_name == "Existing").order_by(Student.student_id)
            before = conn.execute(old).all()
            assert expand(conn, now, "teacher", "root")["students"] == 480
            assert conn.scalar(select(db.func.count()).select_from(CheckinHistory)) == 962
            assert expand(conn, now, "teacher", "root", apply=True)["students"] == 480
            assert conn.execute(old).all() == before
            members = set(conn.scalars(select(Enrollment.student_id).where(
                Enrollment.subject_id.like("DEMO-M%"))))
            assert len(members) == 600
            assert {"DEMO-SV121-R2", "DEMO-SV122-R1", "DEMO-SV123-R1"} <= members
            assert members.isdisjoint(r.student_id for r in before)
            assert not any(expand(conn, now, "teacher", "root", apply=True).values())


def test_demo_600_keeps_unrelated_enrollment_and_can_seed_separately(env):
    from app.class_slots import ClassSlots
    from app.mobile_routes import JoinDate
    from scripts.seed_web_demo_600 import expand, VN
    from sqlalchemy import select

    app, _, _, _ = env
    now = datetime.now(VN)
    with app.app_context():
        ClassSlots.__table__.create(db.engine)
        JoinDate.__table__.create(db.engine)
        with db.engine.begin() as conn:
            for key, rows in make_plan(now.date(), "teacher", "root").items():
                conn.execute(db.metadata.tables[key].insert(), rows)
            conn.execute(Enrollment.__table__.insert().values(
                student_id="A", subject_id="DEMO-M01", enrollment_status="Enrolled"))
            with pytest.raises(ValueError, match="Ghi danh khác mẫu"):
                expand(conn, now, "teacher", "root", apply=True)
            assert expand(conn, now, "teacher", "root", apply=True, separate=True)["students"] == 600
            assert not any(expand(conn, now, "teacher", "root", apply=True, separate=True).values())
            assert conn.scalar(select(db.func.count()).select_from(Enrollment).where(
                Enrollment.subject_id == "DEMO-M01")) == 31
            assert conn.scalar(select(db.func.count()).select_from(CheckinHistory).where(
                CheckinHistory.subject_id.like("DEMO-M%"))) == 962
