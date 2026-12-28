from unittest.mock import MagicMock
from uuid import uuid4

import pytest


def test_report_delivery(client, app, monkeypatch):
    from app import db, routes, tasks
    from app.class_slots import ClassSlots
    from app.models import CheckinHistory, EmailRecipient, Enrollment, Subject

    recipients = ["a@example.test", "b@example.test"]
    with app.app_context():
        course = Subject.query.filter_by(subject_id="shared").one()
        db.session.add(ClassSlots(course=course.uuid, data={"sessions": ["20240101 13:00"]}, version=1))
        db.session.add(CheckinHistory(student_id="B", subject_id="shared",
                                     checkin_date="01/01/2024", checkin_time="14:00"))
        Enrollment.query.filter_by(subject_id="shared", student_id="B").one().enrollment_status = "Dropped"
        for address in recipients:
            db.session.add(EmailRecipient(subject_id="shared", email_address=address, is_selected=True))
        db.session.commit()

    response = client.post("/api/v1/auth/login", json={"email":"root@example.test", "password":"staff-pass"})
    headers = {"Authorization": "Bearer " + response.json["access_token"]}
    queue = MagicMock()
    monkeypatch.setattr(routes, "_get_redis_conn", MagicMock())
    monkeypatch.setattr(routes, "Queue", lambda *args, **kwargs: queue)
    queue.fetch_job.return_value = None
    queue.enqueue.return_value.id = "job"
    path = "/api/v1/subjects/shared/send-report"
    body = dict(expected_recipients=recipients[:1], date_from="2024-01-01", date_to="2024-01-01",
                session_key="20240101 13:00", session_boundaries=["20240101 13:00"], delivery_id=str(uuid4()))
    assert client.post(path, headers=headers, json=body).status_code == 409
    queue.enqueue.assert_not_called()
    body["expected_recipients"] = recipients
    result = client.post(path, headers=headers, json=body)
    assert result.status_code == 202, result.json
    args = queue.enqueue.call_args.args[1:]
    queue.fetch_job.return_value = queue.enqueue.return_value
    queue.fetch_job.return_value.args = args
    assert client.post(path, headers=headers, json=body).status_code == 202
    queue.enqueue.assert_called_once()

    monkeypatch.setattr(tasks, "create_app", lambda: app)
    smtp = MagicMock()
    monkeypatch.setattr(tasks.smtplib, "SMTP", smtp)
    with pytest.raises(ValueError, match="chia ca"):
        tasks.send_attendance_report_task(*args[:-1], boundaries=[])
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="SMTP"):
        tasks.send_attendance_report_task(*args)
    smtp.assert_not_called()
    for key in ("SMTP_USERNAME", "SMTP_PASSWORD", "MAIL_FROM"):
        monkeypatch.setenv(key, "test@example.invalid")
    send = smtp.return_value.__enter__.return_value.send_message
    send.return_value = {recipients[1]: (550, b"invalid")}
    report = tasks.send_attendance_report_task(*args)
    assert report["smtp_status"] == "partial" and report["sent_count"] == 1
    assert report["total_enrollments"] == report["total_checkins"] == 1
    csv = next(send.call_args.args[0].iter_attachments()).get_payload(decode=True)
    assert b"14:00" in csv and b"09:05" not in csv
    with app.app_context():
        EmailRecipient.query.filter_by(email_address=recipients[1]).one().is_selected = False
        db.session.commit()
    with pytest.raises(ValueError, match="người nhận"):
        tasks.send_attendance_report_task(*args)
    send.assert_called_once()
