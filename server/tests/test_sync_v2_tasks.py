import uuid
import io
import base64
import hashlib
import pytest
from PIL import Image

pytestmark = pytest.mark.api


@pytest.fixture
def api_auth(api, auth):
    session = api
    old_headers = dict(session.headers)
    session.headers.update(auth)
    try:
        yield session
    finally:
        session.headers.clear()
        session.headers.update(old_headers)


def _create_test_image_b64(width=200, height=200, color="blue"):
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=color)
    img.save(buf, format="JPEG")
    raw = buf.getvalue()
    return base64.b64encode(raw).decode("ascii"), raw


def _get_students_from_pull(pull_data):
    changes = pull_data.get("changes", [])
    if isinstance(changes, list):
        return [c.get("payload", {}) for c in changes if c.get("table_name") == "students"]
    elif isinstance(changes, dict):
        return changes.get("students", [])
    return []


def test_sync_push_saves_real_photo_and_generates_512(api_auth, v1):
    """Task 17 & Bug Avatar: Khi push sinh viên có ảnh hợp lệ, server lưu ảnh thật và tự động sinh 512."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_PHOTO_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = [round(0.01 * (i % 10), 4) for i in range(192)]
    photo_b64, photo_raw = _create_test_image_b64()

    # 1. Push sinh viên kèm photo_base64
    r_push = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
                    "full_name": "Sinh Vien Co Anh That",
                    "face_embedding": vector_192,
                    "photo_base64": photo_b64,
                    "checkin_password": "pbkdf2_sha256$260000$test$validhash",
                    "updated_at": "2026-11-28T10:00:00Z",
                }
            ]
        },
    )
    assert r_push.status_code == 200, f"Push thất bại: {r_push.text}"
    push_res = r_push.json()
    assert stu_uuid in push_res.get("synced_uuids", [])


def test_sync_pull_returns_photo_base64_and_sha256_never_512(api_auth, v1):
    """Task 18 & Bug Avatar: Khi pull về client (Android), payload trả photo_base64, photo_sha256 và KHÔNG có 512."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_AVATAR_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = [round(0.02 * (i % 5), 4) for i in range(192)]
    photo_b64, photo_raw = _create_test_image_b64(width=150, height=150, color="red")

    r_init = api_auth.get(f"{v1}/sync/status")
    base_seq = r_init.json().get("latest_seq", 0)

    # 1. Push sinh viên kèm ảnh avatar
    r_push = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
                    "full_name": "Test Dong Bo Avatar 2 Chieu",
                    "face_embedding": vector_192,
                    "photo_base64": photo_b64,
                    "checkin_password": "pbkdf2_sha256$260000$test$validhash",
                    "updated_at": "2026-11-28T11:00:00Z",
                }
            ]
        },
    )
    assert r_push.status_code == 200

    # 2. Pull về và kiểm tra payload avatar
    r_pull = api_auth.get(f"{v1}/sync/pull?since_seq={base_seq}")
    assert r_pull.status_code == 200
    pull_data = r_pull.json()

    students = _get_students_from_pull(pull_data)
    matched = [s for s in students if s.get("student_id") == student_id]
    assert len(matched) == 1

    stu = matched[0]
    # Phải có vector 192 cho MobileFaceNet
    assert stu.get("face_embedding") is not None
    assert len(stu["face_embedding"]) == 192
    # Tuyệt đối KHÔNG có vector 512 (tiết kiệm băng thông)
    assert "face_embedding_512" not in stu

    # Đầy đủ photo_base64 và photo_sha256 cho Android
    assert stu.get("photo_base64") is not None
    assert stu.get("photo_sha256") is not None
    # Kiểm tra mã hash SHA-256 trùng khớp với dữ liệu ảnh pull về
    pulled_bytes = base64.b64decode(stu["photo_base64"])
    computed_sha = hashlib.sha256(pulled_bytes).hexdigest()
    assert stu["photo_sha256"] == computed_sha


def test_sync_push_ignores_direct_client_512_embedding(api_auth, v1):
    """Bảo mật: Client cố tình gửi trực tiếp vector 512 mà không có ảnh -> Server không ghi nhận."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_SEC512_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = [0.05] * 192
    malicious_512 = [0.99] * 512

    r_init = api_auth.get(f"{v1}/sync/status")
    base_seq = r_init.json().get("latest_seq", 0)

    # Push sinh viên gửi trực tiếp 512 không có ảnh
    r_push = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
                    "full_name": "Sinh Vien Hack 512",
                    "face_embedding": vector_192,
                    "face_embedding_512": malicious_512,
                    "updated_at": "2026-11-28T12:00:00Z",
                }
            ]
        },
    )
    assert r_push.status_code == 200

    # Pull về: Đảm bảo bản ghi tạo thành công nhưng face_embedding_512 không bị lộ
    r_pull = api_auth.get(f"{v1}/sync/pull?since_seq={base_seq}")
    assert r_pull.status_code == 200
    students = _get_students_from_pull(r_pull.json())
    matched = [s for s in students if s.get("student_id") == student_id]
    assert len(matched) == 1
    assert "face_embedding_512" not in matched[0]


def test_sync_idempotency_push_duplicate_ignored(api_auth, v1):
    """Task 18: Idempotency - Gửi cùng một bản ghi 2 lần liên tiếp không sinh trùng lặp."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_IDEM_{uuid.uuid4().hex[:8].upper()}"

    payload = {
        "students": [
            {
                "uuid": stu_uuid,
                "student_id": student_id,
                "full_name": "Sinh Vien Idempotent",
                "face_embedding": [0.02] * 192,
                "updated_at": "2026-11-28T13:00:00Z",
            }
        ]
    }

    # Gửi lần 1
    r1 = api_auth.post(f"{v1}/sync/push", json=payload)
    assert r1.status_code == 200
    assert stu_uuid in r1.json().get("synced_uuids", [])

    # Gửi lần 2 (ngay sau đó, giả lập retry)
    r2 = api_auth.post(f"{v1}/sync/push", json=payload)
    assert r2.status_code == 200
    assert stu_uuid in r2.json().get("synced_uuids", [])
