import os
from uuid import uuid4

import pytest
import requests
from flask import Flask

from app import qr_service


@pytest.fixture
def qr_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "qr-unit-test-secret"

    with app.app_context():
        yield app


@pytest.fixture
def ticket_data():
    session_id = str(uuid4())

    return {
        "subject_id": "QR_TEST_SUBJECT",
        "session_id": session_id,
        "session_version": 1,
        "instructor_id": "QR_TEST_ADMIN",
        "policy_key": "SESSION:" + session_id,
        "policy_version": 1,
    }


@pytest.fixture
def qr_base_url():
    return (
        os.getenv(
            "TEST_BASE_URL",
            "http://localhost:5000",
        ).rstrip("/") + "/api/v1"
    )


# ==========================================
# 1. QR TICKET UNIT TESTS
# ==========================================

def test_qr_ticket_create_and_verify(qr_app, ticket_data):
    ticket, payload = qr_service.create_qr_ticket(
        **ticket_data
    )

    verified = qr_service.verify_qr_ticket(ticket)

    assert verified == payload
    assert verified["contract"] == "IRIAEGIS_QR_V1"

    for key, value in ticket_data.items():
        assert verified[key] == value


def test_qr_ticket_ttl(qr_app, ticket_data):
    _, payload = qr_service.create_qr_ticket(
        **ticket_data
    )

    assert qr_service.QR_TICKET_TTL_SECONDS == 30

    assert (
        payload["expires_at_ms"]
        - payload["issued_at_ms"]
    ) == 30000


def test_qr_ticket_unique_id(qr_app, ticket_data):
    ticket1, payload1 = qr_service.create_qr_ticket(
        **ticket_data
    )

    ticket2, payload2 = qr_service.create_qr_ticket(
        **ticket_data
    )

    assert ticket1 != ticket2
    assert payload1["ticket_id"] != payload2["ticket_id"]


def test_qr_ticket_tampered_signature(qr_app, ticket_data):
    ticket, _ = qr_service.create_qr_ticket(
        **ticket_data
    )

    encoded, signature = ticket.split(".")

    replacement = "A" if signature[0] != "A" else "B"

    tampered = (
        encoded + "." + replacement + signature[1:]
    )

    with pytest.raises(ValueError, match="Invalid QR ticket"):
        qr_service.verify_qr_ticket(tampered)


def test_qr_ticket_tampered_payload(qr_app, ticket_data):
    ticket, _ = qr_service.create_qr_ticket(
        **ticket_data
    )

    encoded, signature = ticket.split(".")

    replacement = "A" if encoded[0] != "A" else "B"

    tampered = (
        replacement + encoded[1:] + "." + signature
    )

    with pytest.raises(ValueError, match="Invalid QR ticket"):
        qr_service.verify_qr_ticket(tampered)


def test_qr_ticket_expired(
    qr_app,
    ticket_data,
    monkeypatch,
):
    monkeypatch.setattr(
        qr_service.time,
        "time",
        lambda: 1000.0,
    )

    ticket, _ = qr_service.create_qr_ticket(
        **ticket_data
    )

    monkeypatch.setattr(
        qr_service.time,
        "time",
        lambda: 1030.0,
    )

    with pytest.raises(ValueError, match="QR ticket expired"):
        qr_service.verify_qr_ticket(ticket)


def test_qr_ticket_before_expiration(
    qr_app,
    ticket_data,
    monkeypatch,
):
    monkeypatch.setattr(
        qr_service.time,
        "time",
        lambda: 1000.0,
    )

    ticket, payload = qr_service.create_qr_ticket(
        **ticket_data
    )

    monkeypatch.setattr(
        qr_service.time,
        "time",
        lambda: 1029.0,
    )

    assert qr_service.verify_qr_ticket(ticket) == payload


def test_qr_ticket_wrong_secret(qr_app, ticket_data):
    ticket, _ = qr_service.create_qr_ticket(
        **ticket_data
    )

    qr_app.config["SECRET_KEY"] = "different-secret"

    with pytest.raises(ValueError, match="Invalid QR ticket"):
        qr_service.verify_qr_ticket(ticket)


@pytest.mark.parametrize(
    "invalid_ticket",
    [
        None,
        123,
        "",
        "invalid-ticket",
        "a.b.c",
        "a" * 4097,
    ],
)
def test_qr_ticket_invalid_format(qr_app, invalid_ticket):
    with pytest.raises(ValueError):
        qr_service.verify_qr_ticket(invalid_ticket)


# ==========================================
# 2. QR API TESTS
# ==========================================

@pytest.mark.api
def test_qr_capabilities(qr_base_url):
    response = requests.get(
        f"{qr_base_url}/attendance/qr/capabilities",
        timeout=10,
    )

    assert response.status_code == 200, response.text

    data = response.json()

    assert data["qr_supported"] is True
    assert data["online_required"] is True
    assert data["prepare_required"] is True

    assert data["context_contract"] == (
        "IRIAEGIS_CONTEXT_V1"
    )

    assert set(data["context_modes"]) == {
        "OFF",
        "GPS",
        "WIFI",
        "BOTH",
        "ANY",
    }


@pytest.mark.api
def test_qr_ticket_requires_auth(qr_base_url):
    response = requests.post(
        f"{qr_base_url}/subjects/test"
        f"/sessions/{uuid4()}/qr/tickets",
        timeout=10,
    )

    assert response.status_code == 401, response.text


@pytest.mark.api
def test_qr_prepare_requires_auth(qr_base_url):
    response = requests.post(
        f"{qr_base_url}/student/me/qr-check-ins/prepare",
        json={
            "ticket": "invalid-ticket",
            "client_event_id": str(uuid4()),
        },
        timeout=10,
    )

    assert response.status_code == 401, response.text


@pytest.mark.api
def test_qr_commit_requires_auth(qr_base_url):
    response = requests.post(
        f"{qr_base_url}/student/me/qr-check-ins",
        timeout=10,
    )

    assert response.status_code == 401, response.text