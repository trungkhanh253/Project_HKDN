"""Session policy without database/Flask dependencies; times are UTC instants."""
from datetime import datetime, timedelta, timezone


def parse_instant(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Timestamp must include a UTC offset.")
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Invalid timestamp.") from None
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("Timestamp must include a UTC offset.")
    # SQLAlchemy DateTime stores naive UTC, matching the rest of this backend.
    return instant.astimezone(timezone.utc).replace(tzinfo=None)


def validate_interval(start, end):
    if end <= start or end - start > timedelta(days=1):
        raise ValueError("Session end must follow start within 24 hours.")


def checkin_window(now, start, end):
    """Same inclusive boundaries as Android AttendanceTimeUtils."""
    if now < start:
        return "CLOSED"
    if now <= start + timedelta(minutes=15):
        return "ON_TIME"
    if now <= end:
        return "WAIT_END"
    if now <= end + timedelta(minutes=15):
        return "LATE"
    return "CLOSED"


def transition(current, target, version, expected_version):
    if target not in {"OPEN", "CLOSED"}:
        raise ValueError("Target state must be OPEN or CLOSED.")
    if current not in {"DRAFT", "OPEN", "CLOSED"}:
        raise ValueError("Invalid current state.")
    if current == target:
        return False  # retry of an already committed state, no new audit/snapshot
    if expected_version != version:
        raise RuntimeError("Session changed; reload before retrying.")
    if current == "DRAFT" and target != "OPEN":
        raise ValueError("A draft must be opened before closing.")
    return True


def validate_correction(data):
    """Manual changes cannot assert a successful biometric verification."""
    if data["status"] not in ("ON_TIME", "LATE", "ABSENT", "EXCUSED"):
        raise ValueError("Invalid attendance status.")
    reason = data["reason"]
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000 or any(ord(c) < 32 and c not in "\n\t" for c in reason):
        raise ValueError("A correction reason of 1-1000 characters is required.")
    if type(data["expected_version"]) is not int or data["expected_version"] < 0:
        raise ValueError("Invalid result version.")
    return reason.strip()
