"""Real HTTP handlers, disposable PostgreSQL, no calls to the public server."""
from uuid import uuid4
import pytest

BASE = "/api/v1"
DASH = BASE + "/dashboard/session-summary"
CLASS = BASE + "/subjects/shared"
JOIN = CLASS + "/students/A/join-date"


def login(client, user, password="staff-pass"):
    r = client.post(BASE + "/auth/login", json={"email": user+"@example.test", "password": password})
    assert r.status_code == 200, r.json
    return {"Authorization": "Bearer " + r.json["access_token"]}


@pytest.fixture
def teacher(client):
    return login(client, "lecturer")


def start(client, headers, course=CLASS, hour=2, status=200):
    sid = str(uuid4())
    url = course + "/sessions"
    data = dict(session_id=sid, title="Lesson", starts_at=f"2024-01-01T{hour:02}:00:00Z",
                ends_at=f"2024-01-01T{hour+1:02}:00:00Z")
    r = client.post(url, json=data, headers=headers)
    assert r.status_code == 201, r.json
    path = url + "/" + sid
    r = client.post(path+"/state", headers=headers, json=dict(state="OPEN", expected_version=0))
    assert r.status_code == status, r.json
    return path


def correction(status="EXCUSED"):
    return dict(status=status, expected_version=0, reason="Approved absence",
                expected_session_version=1, event_id=str(uuid4()))


def test_dashboard_scope_states_and_first_roster(client, teacher, app):
    from app import db
    from app.models import Subject
    root = login(client, "root")
    assert client.get(DASH).status_code == 401
    assert client.get(DASH+"?scope=GLOBAL", headers=teacher).status_code == 422
    empty = client.get(DASH, headers=teacher)
    assert empty.status_code == 200 and empty.json["present_percent"] is None
    assert empty.headers["Cache-Control"] == "no-store"
    with app.app_context():
        db.session.get(Subject, "private").instructor_id = "root"
        db.session.commit()
    start(client, root, BASE+"/subjects/private")
    assert client.get(BASE+"/subjects/private/students/B/join-date", headers=teacher).status_code == 403
    path = start(client, teacher)
    other = start(client, teacher, hour=6)
    for sid, status in (("A","ON_TIME"), ("B","EXCUSED")):
        url = path+"/results/"+sid
        data = correction(status)
        r = client.put(url, headers=teacher, json=data)
        assert r.status_code == 200, r.json
        assert client.put(url, headers=teacher, json=data).json == r.json
        assert client.put(url, headers=teacher, json=correction()).status_code == 409
    assert client.put(other+"/results/A", headers=teacher, json=correction("LATE")).status_code == 200
    assert client.post(path+"/state", headers=teacher, json=dict(state="CLOSED", expected_version=1)).status_code == 200
    assert client.put(path+"/results/B", headers=teacher, json=correction()).status_code == 409
    assert client.get(DASH, headers=teacher).json == dict(
        scope="OWNED", actor_id="lecturer", denominator="FIRST_OPEN_ROSTER_ALL_STATUSES",
        total_sessions=2, opened_sessions=2, eligible_entries=4, present_entries=2,
        present_percent=50, states={"DRAFT":0,"OPEN":1,"CLOSED":1},
        counts={"ON_TIME":1,"LATE":1,"UNRECORDED":1,"EXCUSED":1,"ABSENT":0})
    all_rows = client.get(DASH, headers=root).json
    assert all_rows["scope"] == "GLOBAL" and all_rows["eligible_entries"] == 5
    assert client.post(path+"/state", headers=teacher, json=dict(state="OPEN", expected_version=2)).status_code == 200
    assert client.get(DASH, headers=teacher).json["eligible_entries"] == 4


def test_join_date_version_and_empty_class(client, teacher):
    path = start(client, teacher)
    for sid in ("A", "B"):
        url = CLASS + "/students/" + sid + "/join-date"
        row = client.get(url, headers=teacher).json
        data = dict(joined_on="2024-01-02", expected_version=0, enrollment_uuid=row["enrollment_uuid"])
        assert client.put(url, headers=teacher, json=dict(data, joined_on="2099-01-01")).status_code == 422
        assert client.put(url, headers=teacher, json=dict(data, enrollment_uuid="wrong")).status_code == 409
        assert client.put(url, headers=teacher, json=data).status_code == 200
        assert client.put(url, headers=teacher, json=data).status_code == 409
    start(client, teacher, hour=6, status=409)
    assert len(client.get(path+"/roster", headers=teacher).json["roster"]) == 2
    assert client.get(DASH, headers=teacher).json["states"]["DRAFT"] == 1
    assert client.put(url, headers=teacher, json=dict(data, joined_on=None, expected_version=1)).status_code == 200
    first = start(client, teacher, hour=8)
    assert [r["student_id"] for r in client.get(first+"/roster", headers=teacher).json["roster"]] == ["B"]


def test_draw_is_scoped_retry_safe_and_separate_from_attendance(client, teacher):
    session = start(client, teacher)
    url = session + "/spot-checks"
    data = dict(count=5, expected_session_version=1, event_id=str(uuid4()))
    assert client.post(url, headers=teacher, json=dict(data, count=True)).status_code == 422
    assert client.put(session+"/results/A", headers=teacher, json=correction("ON_TIME")).status_code == 200
    first = client.post(url, headers=teacher, json=data)
    assert first.json == {"items":[dict(student_id="A",result="PENDING",version=1)]}
    assert client.post(url, headers=teacher, json=data).json == first.json
    assert client.post(url, headers=teacher, json=dict(data,event_id=str(uuid4()))).json["items"] == []
    mark = dict(expected_version=1,expected_session_version=1,result="MISSING")
    assert client.put(url+"/B",headers=teacher,json=mark).status_code == 409
    assert client.put(url+"/A",headers=teacher,json=mark).status_code == 200
    assert client.put(url+"/A",headers=teacher,json=mark).status_code == 409
    assert client.get(url,headers=teacher).json["items"][0]["result"] == "MISSING"
    assert client.get(DASH,headers=teacher).json["present_entries"] == 1
    assert client.get(start(client,teacher,hour=6)+"/spot-checks",headers=teacher).json["items"] == []


def test_onboarding_is_per_account_and_role(client, teacher):
    root = login(client, "root")
    r = client.post(BASE+"/students/A/account",headers=root,json=dict(email="a@example.test",password="student-pass"))
    assert r.status_code == 201, r.json
    student = login(client,"a","student-pass")
    assert client.get(DASH,headers=student).status_code == 403
    assert client.get(JOIN,headers=student).status_code == 403
    for who, path in [(root,"auth"),(teacher,"auth"),(student,"student")]:
        url = BASE+"/"+path+"/me/onboarding"
        assert client.get(url,headers=who).json == {"completed":False}
        assert client.put(url,headers=who,json={"completed":False}).status_code == 422
        for _ in range(2):
            assert client.put(url,headers=who,json={"completed":True}).status_code == 200
        assert client.get(url,headers=who).json == {"completed":True}


def test_multiple_shifts_and_tombstone(app, client, teacher):
    from app import db
    from app.models import Subject
    from app.repositories.checkin_repository import CheckinRepository, CancelledCheckin
    with app.app_context():
        course = db.session.get(Subject, "shared").uuid
    data = dict(sessions=["20240108", "20240108 13:00"], joined={}, excused={}, ignored=[])
    payload = dict(course=course, version=0, data=data)
    url = CLASS + "/attendance-calendar"
    assert client.post(url, headers=teacher, json=payload).status_code == 200
    assert client.post(url, headers=teacher, json=payload).json["version"] == 1
    with app.app_context():
        from datetime import datetime
        write = CheckinRepository.record_checkin
        uid = str(uuid4())
        first, _ = write("A", "shared", "09:00:00", "2024-01-08")
        second, created = write("A", "shared", "13:05:00", "2024-01-08", uid)
        assert created and first.checkin_id != second.checkin_id
        assert not write("A", "shared", "14:00:00", "2024-01-08")[1]
        second.deleted_at = datetime.utcnow()
        db.session.commit()
        with pytest.raises(CancelledCheckin):
            write("A", "shared", "13:05:00", "2024-01-08", uid)


def test_overnight_multiple_weekdays(app):
    from app.checkins import _get_scheduled_session_dates
    from app.services.group2_attendance_service import class_date
    from types import SimpleNamespace
    from datetime import date, datetime, timedelta, timezone
    now = datetime(2024, 1, 9, 0, 15, tzinfo=timezone(timedelta(hours=7)))
    subject = SimpleNamespace(time_slot="Thứ 2, Thứ 4 - 22:00 đến 01:00",
                              semester_start_date="2024-01-01", semester_end_date="2024-01-30")
    assert class_date(subject, now) == date(2024, 1, 8)
    assert _get_scheduled_session_dates(subject, now=now) == {date(2024, 1, 1), date(2024, 1, 3)}


def test_calendar_read_conflict_and_join_date_round_trip(client, teacher):
    url = CLASS + "/attendance-calendar"
    initial = client.get(url, headers=teacher).json
    assert initial["version"] == 0
    initial["data"]["sessions"] = ["20240108", "20240109"]
    initial["data"]["joined"]["A"] = "20240109"
    initial["data"]["excused"]["A"] = ["20240109"]
    assert client.post(url, headers=teacher, json=initial).json["version"] == 1
    joined = client.get(JOIN, headers=teacher).json
    assert joined["joined_on"] == "2024-01-09"
    report = client.get(CLASS + "/attendance-summary", headers=teacher).json
    row = next(r for r in report["items"] if r["student_id"] == "A")
    assert row["total_sessions"] == row["excused_count"] == 1
    assert row["attendance_rate"] is None and row["absence_rate"] == 0
    assert client.put(JOIN, headers=teacher, json=dict(joined_on="2024-01-08",
        expected_version=joined["version"], enrollment_uuid=joined["enrollment_uuid"])).status_code == 200
    assert client.post(url, headers=teacher, json=initial).status_code == 409
    latest = client.get(url, headers=teacher).json
    assert latest["version"] == 2 and latest["data"]["joined"]["A"] == "20240108"
