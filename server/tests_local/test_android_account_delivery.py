"""Exercise recovery, login and notification through the production app factory."""
from unittest.mock import MagicMock


def test_android_account_delivery(client, monkeypatch):
    from app import routes, account_notifications
    email = "root@example.test"
    reset = MagicMock()
    monkeypatch.setattr(routes, "send_password_reset_email", reset)
    base = "/api/v1/auth/"
    response = client.post(base+"password-reset/request", json=dict(email=email))
    assert response.status_code == 200, response.json
    code = reset.call_args.args[1]
    assert code not in response.text
    body = dict(email=email, password="changed-staff-pass", code=code)
    assert client.post(base+"password-reset/confirm", json=body).status_code == 200
    assert client.post(base+"password-reset/confirm", json=body).status_code == 400
    response = client.post(base+"login", json=dict(email=email, password=body["password"]))
    assert response.status_code == 200, response.json
    auth = {"Authorization": "Bearer " + response.json["access_token"]}
    smtp = MagicMock()
    monkeypatch.setattr(account_notifications.smtplib, "SMTP", smtp)
    for key in ("SMTP_USERNAME", "SMTP_PASSWORD", "MAIL_FROM"):
        monkeypatch.setenv(key, "test@example.invalid")
    path = "/api/v1/email/account-notification"
    message = dict(event="account_created", name="QA", recipient="missing@example.test")
    assert client.post(path, headers=auth, json=message).status_code == 409
    smtp.assert_not_called()
    message["recipient"] = "lecturer@example.test"
    response = client.post(path, headers=auth, json=message)
    assert response.status_code == 200 and response.json["sent"]
    smtp.return_value.__enter__.return_value.send_message.assert_called_once()
