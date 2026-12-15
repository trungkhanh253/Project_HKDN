import hashlib
import time

from dataclasses import dataclass
from flask import current_app


CAPTURE = "LOCAL_ACTIVE_PASSIVE_PHOTO_V1"
VERIFICATION = "SERVER_FACE512_LIVENESS_V1"

LIVENESS_TTL_MS = 30000


class LivenessUnavailable(Exception):
    pass


class InvalidLiveness(Exception):
    pass


@dataclass(frozen=True)
class BoundLiveness:
    account_id: str
    exchange_id: str
    client_event_id: str
    photo_sha256: str
    verified_at_ms: int


def available():
    adapter = current_app.extensions.get(
        "qr_liveness_verifier"
    )

    if (
        adapter is None
        or getattr(adapter, "capture_contract", None) != CAPTURE
        or getattr(adapter, "verification_contract", None) != VERIFICATION
        or not callable(getattr(adapter, "verify", None))
    ):
        return False

    try:
        return adapter.is_available() is True
    except Exception:
        return False


def ensure_fresh(proof):
    if not isinstance(proof, BoundLiveness):
        raise InvalidLiveness(
            "Invalid trusted liveness evidence."
        )

    if type(proof.verified_at_ms) is not int:
        raise InvalidLiveness(
            "Invalid liveness timestamp."
        )

    now_ms = int(time.time() * 1000)

    if not 0 <= now_ms - proof.verified_at_ms <= LIVENESS_TTL_MS:
        raise InvalidLiveness(
            "Liveness evidence is expired or invalid."
        )


def verify(exchange, photo):
    if not available():
        raise LivenessUnavailable(
            "Trusted server liveness verifier is not installed."
        )

    digest = hashlib.sha256(photo).hexdigest()

    try:
        proof = current_app.extensions[
            "qr_liveness_verifier"
        ].verify(
            account_id=exchange.account_id,
            exchange_id=exchange.exchange_id,
            client_event_id=exchange.client_event_id,
            photo_sha256=digest,
        )
    except Exception as exc:
        raise LivenessUnavailable(
            "Trusted liveness verification unavailable."
        ) from exc

    ensure_fresh(proof)

    if (
        proof.account_id,
        proof.exchange_id,
        proof.client_event_id,
        proof.photo_sha256,
    ) != (
        exchange.account_id,
        exchange.exchange_id,
        exchange.client_event_id,
        digest,
    ):
        raise InvalidLiveness(
            "Liveness evidence does not match QR exchange."
        )

    return proof