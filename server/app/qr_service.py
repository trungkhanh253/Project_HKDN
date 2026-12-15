
import base64
import hashlib
import hmac
import json
import time

from uuid import uuid4
from flask import current_app


QR_TICKET_TTL_SECONDS = 20
QR_TICKET_CONTRACT = "IRIAEGIS_QR_V1"


def _signing_key():
    secret = current_app.config["SECRET_KEY"]

    return hmac.new(
        secret.encode("utf-8"),
        b"attendance-qr-ticket-v1",
        hashlib.sha256,
    ).digest()


def _encode(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _decode(value):
    return base64.urlsafe_b64decode(
        value + "=" * (-len(value) % 4)
    )


def create_qr_ticket(
    subject_id,
    session_id,
    session_version,
    instructor_id,
    policy_key,
    policy_version,
):
    now_ms = int(time.time() * 1000)

    payload = {
        "contract": QR_TICKET_CONTRACT,
        "ticket_id": str(uuid4()),
        "subject_id": subject_id,
        "session_id": session_id,
        "session_version": session_version,
        "instructor_id": instructor_id,
        "policy_key": policy_key,
        "policy_version": policy_version,
        "issued_at_ms": now_ms,
        "expires_at_ms": now_ms + QR_TICKET_TTL_SECONDS * 1000,
    }

    encoded = _encode(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )

    signature = hmac.new(
        _signing_key(),
        encoded.encode("ascii"),
        hashlib.sha256,
    ).digest()

    ticket = encoded + "." + _encode(signature)

    return ticket, payload


def verify_qr_ticket(ticket):
    if not isinstance(ticket, str) or not 32 <= len(ticket) <= 768:
        raise ValueError("Invalid QR ticket")

    try:
        encoded, signature = ticket.split(".")

        expected = hmac.new(
            _signing_key(),
            encoded.encode("ascii"),
            hashlib.sha256,
        ).digest()

        if not hmac.compare_digest(
            _encode(expected), signature
        ):
            raise ValueError("Invalid QR signature")

        payload = json.loads(_decode(encoded))

        if not isinstance(payload, dict):
            raise ValueError("Invalid QR payload")

        if payload.get("contract") != QR_TICKET_CONTRACT:
            raise ValueError("Invalid QR contract")

        if type(payload.get("expires_at_ms")) is not int:
            raise ValueError("Invalid QR expiration")

    except (ValueError, TypeError, UnicodeError):
        raise ValueError("Invalid QR ticket") from None

    if int(time.time() * 1000) >= payload["expires_at_ms"]:
        raise ValueError("QR ticket expired")

    return payload
