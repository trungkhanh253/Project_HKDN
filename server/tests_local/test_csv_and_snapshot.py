from datetime import date, datetime, timedelta

import pytest


def test_csv_isolates_foreign_keys_and_validation_errors(app, client, monkeypatch):
    from app import db, tasks
    from app.models import Student, Subject
    monkeypatch.setattr(tasks, "create_app", lambda: app)
    with app.app_context():
        db.session.get(Student, 'A').photo_path = "original.jpg"
        db.session.get(Student, 'B').deleted_at = datetime.utcnow()
        db.session.commit()
    result = tasks.process_csv_import(
        "student_id,full_name,photo_path,subject_id,uuid\n"
        "A,An Nguyen,,shared,\n"
        "B,Binh Phan,,shared,\n"
        "C,Chu Van,,missing,\n"
        "D,Du Nguyen,,shared,dupe\n"
        "E,Em Nguyen,,shared,dupe\n"
        "F,Phan Van,,shared,\n"
    )
    assert (result["imported"], result["updated"], result["skipped"]) == (2, 1, 3), result
    result = tasks.process_csv_import(
        "subject_id,subject_name,semester_start_date,semester_end_date\n"
        "shared,Wrong name,2026-09-01,2026-07-01\n"
        "private,Renamed course,,\n"
    )
    assert (result["updated"], result["skipped"]) == (1, 1), result
    with app.app_context():
        assert db.session.get(Student, "A").photo_path == "original.jpg"
        assert db.session.get(Student, "B").deleted_at is not None
        assert db.session.get(Student, "C") is None
        assert db.session.get(Student, "E") is None
        assert db.session.get(Student, "F")
        assert db.session.get(Subject, "shared").subject_name == "Course shared"
        assert db.session.get(Subject, "private").subject_name == "Renamed course"


def test_snapshot_attendance_round_trip(app, client, tmp_path, monkeypatch):
    from app import db
    from app.class_slots import ClassSlots
    from app.mobile_routes import JoinDate
    from app.models import AttendanceSession, Enrollment, StudentAccount
    from app.collaboration_models import RemoteException
    from app.services.backup_service import BackupService, BackupValidationError
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    with app.app_context():
        started = datetime(2026, 9, 21, 8, 3, 7, 81114)
        db.session.add(AttendanceSession(session_id="session", subject_id="shared", title="Morning",
                                         starts_at=started, ends_at=started + timedelta(hours=1), created_by="root"))
        db.session.add(StudentAccount(account_id="account", student_id="A", email="a@example.edu", password="test"))
        enrollment = Enrollment.query.filter_by(student_id="A", subject_id="shared").one()
        db.session.add(JoinDate(enrollment_uuid=enrollment.uuid, joined_on=date(2024, 1, 2), version=1))
        db.session.flush()
        db.session.add(RemoteException(request_id="exc", account_id="account", student_id="A",
                                       subject_id="shared", session_id="session", kind="ABSENCE",
                                       reason="Medical", evidence=b"\x00\xff", evidence_sha256="a"*64, body_sha256="b"*64))
        db.session.commit()
        meta = BackupService.create_backup("root")
        snapshot, _ = BackupService.load_backup_snapshot(meta["backup_id"])
        enrollment_uuid = enrollment.uuid
        db.session.get(JoinDate, enrollment_uuid).joined_on = None
        db.session.add(ClassSlots(course="new", data={}, version=1))
        db.session.commit()
        with pytest.raises(BackupValidationError, match="mode=merge"):
            BackupService.restore_snapshot(snapshot)
        result = BackupService.restore_snapshot(snapshot, mode="merge")
        assert result["retained_counts"]["mobile_class_slots"] == 1
        assert db.session.get(JoinDate, enrollment_uuid).joined_on == date(2024, 1, 2)
        assert db.session.get(AttendanceSession, "session").starts_at == started
        assert db.session.get(RemoteException, "exc").evidence == b"\x00\xff"
        db.session.delete(db.session.get(ClassSlots, "new"))
        db.session.delete(db.session.get(JoinDate, enrollment_uuid))
        db.session.commit()
        assert BackupService.restore_snapshot(snapshot)["mode"] == "strict"
        assert db.session.get(JoinDate, enrollment_uuid).joined_on == date(2024, 1, 2)
        db.session.delete(db.session.get(JoinDate, enrollment_uuid))
        db.session.commit()


def test_routes_csv_job_and_restore_modes(app, client, tmp_path, monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace
    from app import db, routes, tasks
    from app.models import Student

    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    monkeypatch.setattr(tasks, "create_app", lambda: app)
    jobs = []

    class LocalQueue:
        def __init__(self, *args, **kwargs):
            pass

        def enqueue(self, func, *args, **kwargs):
            jobs.append(func(*args))
            return SimpleNamespace(id="test-csv-job")

    monkeypatch.setattr(routes, "Queue", LocalQueue)
    base = "/api/v1"
    token = client.post(base + "/auth/login", json={
        "email": "root@example.test", "password": "staff-pass",
    }).json["access_token"]
    headers = {"Authorization": "Bearer " + token}
    backups = base + "/system/backups"
    initial = client.post(backups, headers=headers)
    assert initial.status_code == 201, initial.json
    path = backups + "/" + initial.json["backup"]["backup_id"]
    csv_file = b"student_id,full_name,subject_id,class_name\nC,An Nguyen,shared,K21\nD,Binh Le,bad,K21\n"
    queued = client.post(base + "/import/csv", headers=headers,
                         data={"file": (BytesIO(csv_file), "test.csv")})
    assert queued.status_code == 202, queued.json
    assert jobs[0]["imported"] == jobs[0]["skipped"] == 1
    assert client.post(path + "/restore", headers=headers).status_code == 422
    merged = client.post(path + "/restore?mode=merge", headers=headers)
    assert merged.status_code == 200, merged.json
    assert merged.json["result"]["retained_counts"]["students"] == 1
    with app.app_context():
        assert db.session.get(Student, "C").class_name == "K21"
        assert db.session.get(Student, "D") is None
