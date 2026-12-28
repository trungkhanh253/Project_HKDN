"""Android recovery and notification contracts, without external mail or DB."""
from types import SimpleNamespace
from unittest.mock import MagicMock

from flask import Flask
import pytest

from app import account_notifications as mail, routes


@pytest.fixture
def client():
    app = Flask(__name__)
    app.testing = True
    app.register_blueprint(routes.api_bp, url_prefix="/api/v1")
    app.register_blueprint(mail.notifications, url_prefix="/api/v1")
    return app.test_client()


def test_android_reset_and_original_contracts(client, monkeypatch):
    create = MagicMock(return_value="one-time-code")
    deliver = MagicMock()
    reset = MagicMock(return_value=True)
    monkeypatch.setattr(routes, "create_password_reset_token", create)
    monkeypatch.setattr(routes, "send_password_reset_email", deliver)
    monkeypatch.setattr(routes, "reset_password", reset)
    email = "qa@example.invalid"
    for path in ("forgot-password", "password-reset/request"):
        response = client.post("/api/v1/auth/" + path, json={"email": email})
        assert response.status_code == 200 and response.json["message"]
        deliver.assert_called_with(email, "one-time-code")
        assert "one-time-code" not in response.text
    body = dict(email=email, code="one-time-code", password="sample-new-password")
    response = client.post("/api/v1/auth/password-reset/confirm", json=body)
    assert response.status_code == 200 and response.json["message"]
    reset.assert_called_once_with(email, body["code"], body["password"])
    assert client.post("/api/v1/auth/reset-password", json=body).status_code == 422
    reset.return_value = False
    assert client.post("/api/v1/auth/password-reset/confirm", json=body).json["error"]["code"] == "INVALID_RESET_TOKEN"
    original = dict(email=email, token=body["code"], new_password=body["password"], confirm_password="different")
    assert client.post("/api/v1/auth/reset-password", json=original).status_code == 422


def test_notifications_require_role_and_confirmed_recipient(client, monkeypatch):
    path = "/api/v1/email/account-notification"
    body = dict(event="account_created", recipient="teacher@example.invalid", name="QA")
    assert client.post(path, json=body).status_code == 401
    actor = SimpleNamespace(role="ADMIN", email="self@example.invalid")
    monkeypatch.setattr(mail, "_get_authenticated_admin", lambda: (actor, None))
    smtp = MagicMock()
    monkeypatch.setattr(mail.smtplib, "SMTP", smtp)
    assert client.post(path, json=body).status_code == 403
    actor.role = "SUPER_ADMIN"
    assert client.post(path, json=dict(body, recipient="a@x.org\nBcc: x@y.org")).status_code == 422
    known = MagicMock(return_value=False)
    monkeypatch.setattr(mail, "_known_recipient", known)
    assert client.post(path, json=body).status_code == 409
    known.return_value = True
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    assert client.post(path, json=body).status_code == 503
    smtp.assert_not_called()
    for key in ("SMTP_USERNAME", "SMTP_PASSWORD", "MAIL_FROM"):
        monkeypatch.setenv(key, "test@example.invalid")
    assert client.post(path, json=body).json == {"sent": True}
    sent = smtp.return_value.__enter__.return_value.send_message
    assert sent.call_args.args[0]["To"] == body["recipient"]
    actor.role = "ADMIN"
    assert client.post(path, json=dict(body, event="profile_updated")).status_code == 200
    assert sent.call_args.args[0]["To"] == actor.email
    sent.side_effect = OSError("no service")
    response = client.post(path, json=dict(body, event="profile_updated"))
    assert response.status_code == 503 and response.json["error"]["code"] == "EMAIL_SEND_FAILED"
