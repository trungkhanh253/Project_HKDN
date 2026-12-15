import os
from uuid import uuid4
from types import SimpleNamespace
from app import qr_routes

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

    assert qr_service.QR_TICKET_TTL_SECONDS == 20

    assert (
        payload["expires_at_ms"]
        - payload["issued_at_ms"]
    ) == 20000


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
        lambda: 1020.0,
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
        lambda: 1019.0,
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
def test_qr_capabilities_requires_auth(qr_base_url):
    response = requests.get(
        f"{qr_base_url}/attendance/qr/capabilities",
        timeout=10,
    )

    assert response.status_code == 401, response.text

    assert response.json()["error"]["code"] == "MISSING_TOKEN"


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

# ==========================================
# 3. QR CONTRACT UNIT TESTS
# ==========================================

def test_qr_readiness_disabled():
    assert qr_routes._qr_ready() is False


def test_qr_exchange_ttl():
    assert qr_routes.QR_EXCHANGE_TTL_SECONDS == 90


def test_qr_ticket_length(qr_app, ticket_data):
    ticket, _ = qr_service.create_qr_ticket(
        **ticket_data
    )

    assert 32 <= len(ticket) <= 768


def test_qr_prepare_response_contract(qr_app):
    exchange = SimpleNamespace(
        exchange_id="test-exchange",
        client_event_id="test-event",
        subject_id="test-subject",
        session_id="test-session",
        student_id="test-student",
        expires_at_ms=2000000,
    )

    policy = {
        "contract": "IRIAEGIS_CONTEXT_V1",
        "mode": "OFF",
        "version": 1,
    }

    response, status = qr_routes._exchange_response(
        exchange, policy
    )

    assert status == 200

    data = response.get_json()

    assert set(data) == {
        "protocol",
        "verification_contract",
        "exchange_id",
        "client_event_id",
        "subject_id",
        "session_id",
        "student_id",
        "server_time_ms",
        "expires_at_ms",
        "context_policy",
    }

    assert data["protocol"] == "IRIAEGIS_QR_V1"

    assert data["verification_contract"] == (
        "SERVER_FACE512_LIVENESS_V1"
    )

    assert data["exchange_id"] == exchange.exchange_id
    assert data["client_event_id"] == exchange.client_event_id
    assert data["subject_id"] == exchange.subject_id
    assert data["session_id"] == exchange.session_id
    assert data["student_id"] == exchange.student_id
    assert data["expires_at_ms"] == exchange.expires_at_ms
    assert data["context_policy"] == policy
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("http_status", [201, 200])
def test_qr_commit_response_contract(qr_app, http_status):
    commit = SimpleNamespace(
        exchange_id="test-exchange",
        client_event_id="test-event",
        session_id="test-session",
        student_id="test-student",
        status="ON_TIME",
    )

    response, status = qr_routes._commit_response(
        commit, "test-subject", http_status
    )

    assert status == http_status

    data = response.get_json()

    assert set(data) == {
        "protocol",
        "verification_contract",
        "exchange_id",
        "client_event_id",
        "subject_id",
        "session_id",
        "student_id",
        "status",
        "method",
        "recorded",
    }

    assert data["protocol"] == "IRIAEGIS_QR_V1"

    assert data["verification_contract"] == (
        "SERVER_FACE512_LIVENESS_V1"
    )

    assert data["exchange_id"] == commit.exchange_id
    assert data["client_event_id"] == commit.client_event_id
    assert data["subject_id"] == "test-subject"
    assert data["session_id"] == commit.session_id
    assert data["student_id"] == commit.student_id
    assert data["method"] == "QR_FACE"
    assert data["recorded"] is True
    assert data["status"] == "ON_TIME"
    assert response.headers["Cache-Control"] == "no-store"