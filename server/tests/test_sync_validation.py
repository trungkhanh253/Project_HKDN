import pytest

from types import SimpleNamespace

from app.repositories.sync_repository import SyncRepository

from app.repositories.sync_repository import _validate_embedding


def test_valid_embedding():
    result = _validate_embedding([0.1] * 192)

    assert len(result) == 192
    assert all(value == 0.1 for value in result)


@pytest.mark.parametrize("embedding", [
    [0.1] * 191,
    [0.1] * 193,
    [float("nan")] * 192,
    [float("inf")] * 192,
    [float("-inf")] * 192,
    [True] * 192,
    ["invalid"] * 192,
    "invalid",
])
def test_invalid_embedding(embedding):
    with pytest.raises(ValueError):
        _validate_embedding(embedding)


def test_nullable_embedding():
    assert _validate_embedding(None) is None

@pytest.mark.parametrize("value", [
    "",
    "   ",
    123456,
    True,
    [],
    {},
    "$checkin$1$600000$salt$hashvalue12345",
    "pbkdf2_sha256$260000$salt$hashvalue",
])
def test_checkin_password_rejects_invalid_input(value):
    student = SimpleNamespace(student_id="TEST001", deleted_at=None)

    with pytest.raises(ValueError, match="checkin_password"):
        SyncRepository._apply_fields(
            "students",
            student,
            {
                "student_id": "TEST001",
                "checkin_password": value,
            },
            incoming_updated_at=None,
            incoming_deleted_at=None,
            is_new=False,
        )

@pytest.mark.parametrize("value", [
    "123456",
    "password123",
])
def test_checkin_password_hashes_plaintext(value):
    student = SimpleNamespace(student_id="TEST001", deleted_at=None)

    SyncRepository._apply_fields(
        "students",
        student,
        {
            "student_id": "TEST001",
            "checkin_password": value,
        },
        incoming_updated_at=None,
        incoming_deleted_at=None,
        is_new=False,
    )

    assert student.checkin_password != value
    assert student.checkin_password.startswith("$checkin$1$600000$")

@pytest.mark.parametrize("value", [
    '$checkin$1$600000$00112233445566778899aabbccddeeff$b6579bd51794353d1c7e3ddad2e44147ca2e049455c4813a62acc57c100565ec',
    None,
])
def test_checkin_password_preserves_existing_value(value):
    student = SimpleNamespace(student_id="TEST001", deleted_at=None)

    SyncRepository._apply_fields(
        "students",
        student,
        {
            "student_id": "TEST001",
            "checkin_password": value,
        },
        incoming_updated_at=None,
        incoming_deleted_at=None,
        is_new=False,
    )

    assert student.checkin_password == value
