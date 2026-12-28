"""Real PostgreSQL checks using the disposable cluster from conftest.py."""
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

API = "/api/v1"


def login(client, uid):
    response = client.post(API + "/auth/login", json={
        "email": f"{uid}@example.test", "password": "staff-pass",
    })
    assert response.status_code == 200, response.get_json()
    return {"Authorization": "Bearer " + response.get_json()["access_token"]}


def test_photo_filter_and_scope(app, client):
    from app import db
    from app.models import Student, Subject, Enrollment
    with app.app_context():
        db.session.get(Student, "A").photo_path = "demo/a.jpg"
        db.session.get(Student, "B").photo_path = " \t\n "
        db.session.add(Student(student_id="C", full_name="Outside teacher", photo_path="demo/c.jpg"))
        db.session.add(Subject(subject_id="other", subject_name="Other course", instructor_id="root"))
        db.session.flush()
        db.session.add(Enrollment(student_id="C", subject_id="other", enrollment_status="Enrolled"))
        db.session.add(Student(student_id="D", full_name="Deleted", photo_path="demo/d.jpg",
                               deleted_at=datetime.utcnow()))
        db.session.commit()

    root, teacher = login(client, "root"), login(client, "lecturer")
    def ids(headers, query):
        response = client.get(API + "/students?" + query, headers=headers)
        assert response.status_code == 200, response.get_json()
        data = response.get_json()
        assert data["items"] == data["students"]
        return data, [row["student_id"] for row in data["items"]]

    data, found = ids(root, "has_photo=true&limit=1&offset=1")
    assert data["total"] == 2 and found == ["C"] and data["items"][0]["has_photo"] is True
    data, found = ids(teacher, "has_photo=true")
    assert found == ["A"]
    data, found = ids(teacher, "has_photo=false&q=Student")
    assert found == ["B"] and data["items"][0]["has_photo"] is False
    assert ids(root, "")[1] == ["A", "B", "C"]
    assert client.get(API + "/students?has_photo=yes", headers=root).status_code == 422


def test_audit_legacy_success_failure_and_read_rbac(app, client):
    from app import db
    from app.models import AuditEvent
    root, teacher = login(client, "root"), login(client, "lecturer")
    # No unexpected auth log additions; this test uses operations with no old audit.
    assert client.get(API + "/audit-events").status_code == 401
    assert client.get(API + "/audit-events", headers=teacher).status_code == 403

    response = client.put(API + "/subjects/shared", headers=teacher,
                          json={"subject_name": "Renamed course"})
    assert response.status_code == 200, response.get_json()
    response = client.delete(API + "/subjects/no-such-course", headers=teacher)
    assert response.status_code == 404
    response = client.post(API + "/attendance", headers=teacher, json={
        "student_id": "A", "subject_id": "shared",
        "checkin_date": "2024-01-08", "checkin_time": "09:02:00",
    })
    assert response.status_code in (200, 201), response.get_json()
    checkin = response.get_json()["checkin"]["checkin_id"]
    # Use an existing audit event from other subsystems; listing must include it.
    with app.app_context():
        db.session.add(AuditEvent(request_id="00000000-0000-0000-0000-000000000001",
                                  actor_type="STUDENT", actor_id="A",
                                  action="EXCEPTION_SUBMIT", target_type="REMOTE_EXCEPTION",
                                  target_id="req-1", result="SUCCESS",
                                  occurred_at=datetime(2024, 1, 3, 10)))
        db.session.commit()

    response = client.get(API + "/audit-events?actor_id=lecturer&limit=2", headers=root)
    assert response.status_code == 200, response.get_json()
    data = response.get_json()
    assert data["total"] == 3 and data["count"] == 2
    assert response.headers["Cache-Control"] == "no-store"
    assert data["items"][0]["action"] == "ATTENDANCE_RECORD"
    assert data["items"][0]["target_id"] == str(checkin)
    assert data["items"][0]["occurred_at"].endswith("Z")
    assert data["items"][1]["result"] == "FAILURE"
    event = client.get(API + "/audit-events?action=SUBJECT_UPDATE&result=success", headers=root).get_json()
    assert event["total"] == 1 and event["items"][0]["target_id"] == "shared"
    event = client.get(API + "/audit-events?actor_type=STUDENT&date_from=2024-01-03&date_to=2024-01-03",
                       headers=root).get_json()
    assert event["total"] == 1
    for query in ("limit=bad", "offset=-1", "result=bad", "date_from=2024-02-30",
                  "date_from=2024-02-01&date_to=2024-01-01"):
        assert client.get(API + "/audit-events?" + query, headers=root).status_code == 422


def test_seed_replace_and_reports(app, client):
    from app import db
    from scripts.seed_web_demo import seed
    root = login(client, "root")
    with app.app_context():
        original_admins = db.session.execute(text("SELECT admin_id, password FROM admin ORDER BY admin_id")).all()
        old_count = db.session.scalar(text("SELECT count(*) FROM students"))
        target = db.session.scalar(text("SELECT current_database()"))
        db.session.remove()
        assert seed(db.engine)["checkin_history"] == 962
        assert db.session.scalar(text("SELECT count(*) FROM students")) == old_count
        db.session.remove()
        with pytest.raises(ValueError, match="--confirm-db"):
            seed(db.engine, apply=True, confirm_db="not-this-db", replace_existing=True)
        with pytest.raises(ValueError, match="--replace-existing"):
            seed(db.engine, apply=True, confirm_db=target)
        previous_seq = db.session.scalar(text("SELECT last_value FROM global_sync_seq"))
        db.session.remove()
        counts = seed(db.engine, apply=True, confirm_db=target, replace_existing=True,
                      instructor_id="lecturer")
        assert (counts["students"], counts["subjects"], counts["enrollments"], counts["checkin_history"]) == (120, 12, 360, 962)
        assert db.session.execute(text("SELECT admin_id, password FROM admin ORDER BY admin_id")).all() == original_admins
        assert db.session.scalar(text("SELECT last_value FROM global_sync_seq")) > previous_seq
        assert db.session.scalar(text("SELECT count(*) FROM (SELECT subject_id, student_id, checkin_date "
                                      "FROM checkin_history GROUP BY subject_id, student_id, checkin_date "
                                      "HAVING count(*) > 1) duplicates")) == 0
        assert db.session.scalar(text("SELECT count(*) FROM students WHERE photo_path IS NOT NULL "
                                      "OR face_embedding_512 IS NOT NULL")) == 0
        per_course = db.session.execute(text(
            "SELECT subject_id, count(*) FROM enrollments GROUP BY subject_id"
        )).all()
        assert len(per_course) == 12 and all(n == 30 for _, n in per_course)
        assert db.session.scalar(text("SELECT count(*) FROM audit_events WHERE action='DEMO_DATA_SEED'")) == 1
    present = absent = 0
    for i in range(1, 13):
        r = client.get(f"{API}/subjects/DEMO-M{i:02d}/attendance-summary", headers=root)
        assert r.status_code == 200, r.get_json()
        data = r.get_json()
        assert data["total_sessions"] == 3 and len(data["items"]) == 30
        present += sum(row["present_count"] for row in data["items"])
        absent += sum(row["absent_count"] for row in data["items"])
    assert (present, absent) == (962, 118)
