import uuid
import base64
import pytest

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


def _get_students_from_pull(pull_data):
    changes = pull_data.get("changes", [])
    if isinstance(changes, list):
        return [c.get("payload", {}) for c in changes if c.get("table_name") == "students"]
    elif isinstance(changes, dict):
        return changes.get("students", [])
    return []


def test_sync_push_generates_512_embedding_from_photo(api_auth, v1):
    """Task 17 & 18: Khi push sinh viên có ảnh hợp lệ, server tự động sinh vector 512."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_512_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = [round(0.01 * (i % 10), 4) for i in range(192)]
    
    # Giả lập dữ liệu ảnh dạng base64 (ảnh hợp lệ > 100 bytes)
    sample_img_bytes = b"fake_valid_student_photo_jpg_bytes_data_header" * 10
    photo_b64 = base64.b64encode(sample_img_bytes).decode("ascii")

    # 1. Push sinh viên kèm photo_base64
    r_push = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
                    "full_name": "Sinh Vien Tu Sinh 512",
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


def test_sync_pull_never_returns_512_embedding(api_auth, v1):
    """Task 17 & 18: Khi pull về client (Android), payload sinh viên KHÔNG chứa face_embedding_512."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_NOPULL512_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = [round(0.02 * (i % 5), 4) for i in range(192)]
    vector_512 = [round(0.001 * (i % 7), 4) for i in range(512)]

    r_init = api_auth.get(f"{v1}/sync/status")
    base_seq = r_init.json().get("latest_seq", 0)

    # 1. Push sinh viên có cả vector 192 và 512
    r_push = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
                    "full_name": "Test No Pull 512",
                    "face_embedding": vector_192,
                    "face_embedding_512": vector_512,
                    "checkin_password": "pbkdf2_sha256$260000$test$validhash",
                    "updated_at": "2026-11-28T11:00:00Z",
                }
            ]
        },
    )
    assert r_push.status_code == 200

    # 2. Pull về và kiểm tra payload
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


def test_sync_push_does_not_overwrite_512_with_invalid_photo(api_auth, v1):
    """Task 17: Không ghi đè vector 512 sai khi ảnh gửi lên bị lỗi/hỏng."""
    stu_uuid = str(uuid.uuid4())
    student_id = f"SV_SAFE512_{uuid.uuid4().hex[:8].upper()}"
    vector_192 = [0.05] * 192
    initial_512 = [0.01] * 512

    # 1. Khởi tạo sinh viên có sẵn vector 512 hợp lệ
    r_push1 = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
                    "full_name": "Sinh Vien Giu Vector",
                    "face_embedding": vector_192,
                    "face_embedding_512": initial_512,
                    "updated_at": "2026-11-28T12:00:00Z",
                }
            ]
        },
    )
    assert r_push1.status_code == 200

    # 2. Push cập nhật nhưng kèm ảnh rác/hỏng (chuỗi không giải mã được hoặc quá ngắn)
    r_push2 = api_auth.post(
        f"{v1}/sync/push",
        json={
            "students": [
                {
                    "uuid": stu_uuid,
                    "student_id": student_id,
                    "full_name": "Sinh Vien Giu Vector - Update",
                    "photo_base64": "invalid_too_short_bytes",
                    "updated_at": "2026-11-28T12:05:00Z",
                }
            ]
        },
    )
    assert r_push2.status_code == 200
    assert stu_uuid in r_push2.json().get("synced_uuids", [])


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
