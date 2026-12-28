import pytest


API = "/api/v1"
ME = API + "/student/me"
ACCOUNT = API + "/students/A/account"
EMAIL = "a@example.test"
PASSWORD = "student-pass"
NEW_PASSWORD = "changed-pass"


def success(response, status=200):
    assert response.status_code == status, response.get_data(as_text=True)
    return response.get_json()


def login(client, email=EMAIL, password=PASSWORD):
    return client.post(API + "/auth/login", json={"email": email, "password": password})


def bearer(tokens):
    return {"Authorization": "Bearer " + tokens["access_token"]}


@pytest.fixture
def admin(client):
    return bearer(success(login(client, "root@example.test", "staff-pass")))


@pytest.fixture
def tokens(client, admin):
    created = success(client.post(
        ACCOUNT, headers=admin, json={"email": EMAIL, "password": PASSWORD},
    ), 201)
    assert created["account"] == {"student_id": "A", "email": EMAIL, "status": "ACTIVE"}
    return success(login(client))


@pytest.fixture
def student(tokens):
    return bearer(tokens)


def test_create_login_and_profile(client, student):
    profile = success(client.get(ME, headers=student))["student"]
    assert profile["student_id"] == "A"
    assert profile["full_name"] == "Student A"
    assert profile["login_email"] == EMAIL


def test_password_validation(client, student):
    path = ME + "/change-password"
    body = {"old_password": "incorrect", "new_password": NEW_PASSWORD}
    response = client.post(path, headers=student, json=body)
    assert response.status_code == 400
    assert response.json["error"]["code"] == "INVALID_OLD_PASSWORD"
    body.update(old_password=PASSWORD, student_id="B")
    assert client.post(path, headers=student, json=body).status_code == 422
    success(login(client))


@pytest.mark.parametrize("password", [" leading", "trailing\t"])
def test_reject_password_edge_whitespace(client, admin, student, password):
    for path, headers, body in (
        (API + "/students/B/account", admin, {"email": "b@example.test", "password": password}),
        (ACCOUNT + "/reset-password", admin, {"password": password}),
        (ME + "/change-password", student, {"old_password": PASSWORD, "new_password": password}),
    ):
        response = client.post(path, headers=headers, json=body)
        assert response.status_code == 422
        assert response.json["error"]["code"] == "VALIDATION_ERROR"
        assert "không có khoảng trắng ở đầu hoặc cuối" in response.json["error"]["message"]
    success(login(client))


def test_admin_email_conflicts_with_student(app, client, admin, tokens):
    from app import db
    from app.models import StudentAccount

    with app.app_context():
        StudentAccount.query.filter_by(student_id="A").one().email = EMAIL.upper()
        db.session.commit()

    response = client.post(API + "/auth/register", headers=admin, json={
        "email": EMAIL, "password": PASSWORD, "confirm_password": PASSWORD,
        "full_name": "New admin", "admin_code": "NEW01",
    })
    assert response.status_code == 409
    assert response.json["error"]["code"] == "EMAIL_EXISTS"

    response = client.put(API + "/admins/lecturer", headers=admin, json={"email": EMAIL})
    assert response.status_code == 409
    assert response.json["error"]["code"] == "EMAIL_CONFLICT"
    assert "tài khoản sinh viên" in response.json["error"]["message"]


def test_admin_keeps_email_already_shared_with_student(app, client, admin, tokens):
    from app import db
    from app.models import StudentAccount

    with app.app_context():
        StudentAccount.query.filter_by(student_id="A").one().email = "lecturer@example.test"
        db.session.commit()

    updated = success(client.put(API + "/admins/lecturer", headers=admin, json={
        "email": " LECTURER@example.test ", "full_name": "Updated Lecturer",
    }))
    assert updated["admin"]["email"] == "lecturer@example.test"
    assert updated["admin"]["full_name"] == "Updated Lecturer"


def test_password_change_invalidates_both_tokens(client, tokens, student):
    success(client.post(ME + "/change-password", headers=student, json={
        "old_password": PASSWORD, "new_password": NEW_PASSWORD,
    }))
    assert client.get(ME, headers=student).status_code == 401
    refresh = client.post(API + "/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refresh.status_code == 401
    assert login(client).status_code == 401
    fresh = success(login(client, password=NEW_PASSWORD))
    success(client.get(ME, headers=bearer(fresh)))


def test_disable_enable_and_idempotent_audit(app, client, admin, tokens, student):
    from app.models import AuditEvent

    for status, action in (("DISABLED", "STUDENT_ACCOUNT_DISABLE"),
                           ("ACTIVE", "STUDENT_ACCOUNT_ENABLE")):
        for _ in range(2):
            result = success(client.patch(ACCOUNT, headers=admin, json={"status": status}))
            assert result["account"]["status"] == status
            with app.app_context():
                assert AuditEvent.query.filter_by(target_id="A", action=action).count() == 1
        if status == "DISABLED":
            assert client.get(ME, headers=student).status_code == 401
            assert login(client).status_code == 401
    assert client.get(ME, headers=student).status_code == 401
    refresh = client.post(API + "/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refresh.status_code == 401
    fresh = success(login(client))
    success(client.get(ME, headers=bearer(fresh)))


def test_only_super_admin_can_change_status(client, student):
    lecturer = bearer(success(login(client, "lecturer@example.test", "staff-pass")))
    for headers in (student, lecturer):
        response = client.patch(ACCOUNT, headers=headers, json={"status": "DISABLED"})
        assert response.status_code == 403
    success(client.get(ME, headers=student))


def test_status_validation_and_missing_targets(client, admin, student):
    for sid in ("missing", "B"):
        path = f"{API}/students/{sid}/account"
        assert client.patch(path, headers=admin, json={"status": "ACTIVE"}).status_code == 404
    for body in ({"status": "INVALID"}, {"status": "DISABLED", "email": EMAIL}):
        assert client.patch(ACCOUNT, headers=admin, json=body).status_code == 422
    success(client.get(ME, headers=student))


def test_student_cannot_list_students(client, student):
    assert client.get(API + "/students", headers=student).status_code in (401, 403)


def test_own_courses_and_history(client, student):
    courses = success(client.get(ME + "/courses", headers=student))
    assert courses["total"] == 2
    assert [(c["subject_id"], c["instructor_name"]) for c in courses["items"]] == [
        ("shared", "Test lecturer"), ("unscheduled", "Test lecturer"),
    ]
    history = success(client.get(ME + "/history", headers=student))
    assert history["total"] == 2
    assert [(h["subject_name"], h["checkin_date"]) for h in history["items"]] == [
        ("Course shared", "2024-01-02"), ("Course shared", "2024-01-01"),
    ]
    private = success(client.get(ME + "/history?subject_id=private", headers=student))
    assert private["items"] == []


def test_history_pages_by_attendance_date_time_and_id(app, client, student):
    from app import db
    from app.models import CheckinHistory

    with app.app_context():
        ids = []
        for date, time in (
            ("01/02/2024", "10:00"),
            ("2024-02-01", "10:00"),
            ("01/02/2024", "08:00"),
            ("31/01/2024", "15:00"),
            ("2023-12-31", "17:00"),
            (None, "18:00"),
        ):
            row = CheckinHistory(student_id="A", subject_id="unscheduled",
                                 checkin_date=date, checkin_time=time)
            db.session.add(row)
            db.session.flush()
            ids.append(row.checkin_id)
        db.session.commit()

    actual = []
    for offset in (0, 2, 4):
        page = success(client.get(ME + "/history", headers=student, query_string={
            "subject_id": "unscheduled", "limit": 2, "offset": offset,
        }))
        assert page["total"] == 6
        actual.extend(item["checkin_id"] for item in page["items"])
    assert actual == [ids[1], ids[0], ids[2], ids[3], ids[4], ids[5]]


def test_summary_uses_only_own_scheduled_checkins(client, student):
    summary = success(client.get(ME + "/attendance-summary", headers=student))
    assert summary["student_id"] == "A"
    assert summary["items"] == [
        {
            "subject_id": "shared", "subject_name": "Course shared",
            "total_sessions": 2, "present_count": 1, "absent_count": 1,
            "attendance_rate": 0.5,
        },
        {
            "subject_id": "unscheduled", "subject_name": "Course unscheduled",
            "total_sessions": None, "present_count": None, "absent_count": None,
            "attendance_rate": None,
        },
    ]


def test_recorded_calendar_handles_excused_absence(client, student, app):
    from app import db
    from app.models import Subject
    from app.class_slots import ClassSlots
    with app.app_context():
        subject = db.session.get(Subject, "shared")
        data = dict(sessions=["20240108", "20240108 13:00"], ignored=[],
                    joined={}, excused={"A": ["20240108 13:00"]})
        db.session.add(ClassSlots(course=subject.uuid, data=data, version=1))
        db.session.commit()
    headers = {**student, "X-Attendance-Basis": "recorded"}
    response = success(client.get(ME + "/attendance-summary", headers=headers))
    item = next(row for row in response["items"] if row["subject_id"] == "shared")
    assert item["total_sessions"] >= 2
    assert item["absent_count"] == item["total_sessions"] - item["present_count"] - 1


def test_contact_update_reaches_incremental_staff_sync(client, admin, student):
    pull = API + "/sync/pull"
    before = success(client.get(pull, headers=admin))["latest_seq"]
    contact = {"email": "new@contact.test", "phone": "0901234567"}
    updated = success(client.patch(ME, headers=student, json=contact))["student"]
    assert updated["login_email"] == EMAIL
    delta = success(client.get(pull, headers=admin, query_string={"after_seq": before}))
    assert delta["next_seq"] > before
    changed, = delta["changes"]["students"]
    assert changed["student_id"] == "A"
    assert {key: changed[key] for key in contact} == contact
