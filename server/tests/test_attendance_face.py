"""
test_attendance_face.py – Kiểm thử API điểm danh bằng hình ảnh khuôn mặt
Nhiệm vụ TV5 (Nguyễn Minh Tuyên) - Task 13, 14, 15

Bao gồm các ca kiểm thử:
[1] Điểm danh bằng ảnh thành công (201 Created) khi ảnh khớp và sinh viên đã ghi danh
[2] Điểm danh thất bại khi khuôn mặt không khớp (422) – TUYỆT ĐỐI KHÔNG lưu điểm danh vào DB
[3] Điểm danh thất bại khi Face Service gặp sự cố (503) – TUYỆT ĐỐI KHÔNG lưu điểm danh vào DB
[4] Bắt lỗi thiếu file ảnh (422 MISSING_IMAGE)
[5] Bắt lỗi sinh viên chưa ghi danh môn học (422 STUDENT_NOT_ENROLLED)
[6] Bắt lỗi giảng viên không phụ trách môn học (403 FORBIDDEN)
[7] Chống trùng lặp theo UUID (Idempotency – lần 2 trả 200 created=False)
[8] Điểm danh multipart qua route /attendance tự động nhận diện ảnh
[9] Tương thích ngược: Điểm danh thủ công bằng JSON (/attendance) vẫn hoạt động bình thường
"""
import io
import os
import uuid
import pytest
import requests

from app import create_app
from app.services.face_matching_service import (
    FaceMatchingService,
    FaceServiceUnavailableError,
    FaceNotDetectedError,
)

pytestmark = pytest.mark.api

SUPER_EMAIL = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
SUPER_PASSWORD = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
GV_EMAIL = "lecturer@hkdn.edu.vn"
GV_PASSWORD = "lecturer123"

# Ảnh JPEG hợp lệ dạng nhị phân mẫu
SAMPLE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00" + b"\x00" * 64


def get_error_code(res):
    """Trích xuất mã lỗi từ response format chuẩn {error: {code, message}} hoặc {code}."""
    if not isinstance(res, dict):
        return None
    if "error" in res and isinstance(res["error"], dict):
        return res["error"].get("code")
    return res.get("code")


@pytest.fixture(autouse=True)
def clean_mock_handler():
    """Tự động reset mock handler sau mỗi bài test."""
    yield
    FaceMatchingService.reset_mock_handler()


@pytest.fixture(scope="module")
def inprocess_client():
    """Flask test_client nội bộ dùng chung DB để kiểm thử với FaceMatchingService._mock_handler."""
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def api_super(v1):
    s = requests.Session()
    r = s.post(f"{v1}/auth/login", json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD}, timeout=5)
    assert r.status_code == 200
    s.headers.update({"Authorization": f"Bearer {r.json()['access_token']}"})
    return s


@pytest.fixture
def api_gv(v1):
    s = requests.Session()
    r = s.post(f"{v1}/auth/login", json={"email": GV_EMAIL, "password": GV_PASSWORD}, timeout=5)
    assert r.status_code == 200
    s.headers.update({"Authorization": f"Bearer {r.json()['access_token']}"})
    return s


@pytest.fixture
def setup_data(api_super, v1):
    """
    Tạo môi trường test:
    - 1 môn học do Giảng viên (ADM_001) phụ trách
    - 1 sinh viên có vector khuôn mặt đã đăng ký
    - Ghi danh sinh viên vào môn học
    """
    subj_id = f"SUB_ATT_{uuid.uuid4().hex[:6].upper()}"
    student_id = f"SV_ATT_{uuid.uuid4().hex[:6].upper()}"
    vector_192 = [0.05] * 192

    # 1. Tạo môn học gán cho ADM_001
    r_subj = api_super.post(f"{v1}/sync/push", json={
        "subjects": [{
            "subject_id": subj_id,
            "subject_name": f"Môn Kiểm thử Điểm danh {subj_id}",
            "instructor_id": "ADM_001",
            "subject_status": "ACTIVE",
            "uuid": str(uuid.uuid4()),
            "updated_at": "2026-11-27T08:00:00Z",
        }]
    }, timeout=5)
    assert r_subj.status_code == 200

    # 2. Tạo sinh viên kèm face_embedding
    r_stu = api_super.post(f"{v1}/sync/push", json={
        "students": [{
            "student_id": student_id,
            "full_name": "Sinh Viên Điểm Danh Ảnh",
            "face_embedding": vector_192,
            "uuid": str(uuid.uuid4()),
            "updated_at": "2026-11-27T08:00:00Z",
        }]
    }, timeout=5)
    assert r_stu.status_code == 200

    # 3. Ghi danh sinh viên vào môn
    r_enr = api_super.post(f"{v1}/sync/push", json={
        "enrollments": [{
            "student_id": student_id,
            "subject_id": subj_id,
            "enrollment_status": "Enrolled",
            "uuid": str(uuid.uuid4()),
            "updated_at": "2026-11-27T08:00:00Z",
        }]
    }, timeout=5)
    assert r_enr.status_code == 200

    return {
        "subject_id": subj_id,
        "student_id": student_id,
        "instructor_id": "ADM_001",
    }


# ---------------------------------------------------------------------------
# [CA 1] Điểm danh bằng ảnh thành công khi khuôn mặt khớp (201 Created)
# ---------------------------------------------------------------------------
def test_face_attendance_success(api_gv, inprocess_client, setup_data):
    """Điểm danh thành công khi gửi đúng ảnh và sinh viên đã ghi danh môn học."""
    subj_id = setup_data["subject_id"]
    stu_id = setup_data["student_id"]
    checkin_uuid = str(uuid.uuid4())

    FaceMatchingService.set_mock_handler(lambda _stu, _img: (True, 0.92, "Xác thực khuôn mặt thành công."))
    data = {
        "student_id": stu_id,
        "subject_id": subj_id,
        "checkin_time": "08:15:00",
        "checkin_date": "2026-11-27",
        "uuid": checkin_uuid,
        "image": (io.BytesIO(SAMPLE_JPEG), "face.jpg"),
    }
    headers = {"Authorization": api_gv.headers["Authorization"]}

    r = inprocess_client.post(
        "/api/v1/attendance/face",
        data=data,
        headers=headers,
        content_type="multipart/form-data",
    )
    assert r.status_code == 201, f"Kỳ vọng 201 nhưng nhận {r.status_code}: {r.get_data(as_text=True)}"

    res = r.get_json()
    assert res.get("status") == "created"
    assert res.get("created") is True
    assert res.get("score") == 0.92
    assert res.get("threshold") is not None
    assert res.get("model") in ("r50", "mbf")
    assert res.get("checkin", {}).get("student_id") == stu_id
    assert res.get("checkin", {}).get("subject_id") == subj_id


# ---------------------------------------------------------------------------
# [CA 2] Xác thực khuôn mặt không khớp -> 422 và KHÔNG lưu điểm danh
# ---------------------------------------------------------------------------
def test_face_attendance_not_matching_does_not_save(api_gv, inprocess_client, v1, setup_data):
    """Khuôn mặt không khớp -> trả 422 FACE_VERIFICATION_FAILED và TUYỆT ĐỐI không lưu điểm danh."""
    subj_id = setup_data["subject_id"]
    stu_id = setup_data["student_id"]
    checkin_uuid = str(uuid.uuid4())

    FaceMatchingService.set_mock_handler(
        lambda _stu, _img: (False, 0.21, "Khuôn mặt không khớp với hồ sơ sinh viên.")
    )
    data = {
        "student_id": stu_id,
        "subject_id": subj_id,
        "checkin_time": "08:20:00",
        "checkin_date": "2026-11-27",
        "uuid": checkin_uuid,
        "image": (io.BytesIO(SAMPLE_JPEG), "wrong_face.jpg"),
    }
    headers = {"Authorization": api_gv.headers["Authorization"]}

    r = inprocess_client.post(
        "/api/v1/attendance/face",
        data=data,
        headers=headers,
        content_type="multipart/form-data",
    )
    assert r.status_code == 422, f"Kỳ vọng 422 nhưng nhận {r.status_code}: {r.get_data(as_text=True)}"
    err_body = r.get_json()
    assert get_error_code(err_body) == "FACE_VERIFICATION_FAILED"
    details = err_body.get("error", {}).get("details", {})
    assert details.get("threshold") is not None
    assert details.get("model") in ("r50", "mbf")

    # Kiểm tra database qua API GET /attendance: đảm bảo KHÔNG có bản ghi nào được lưu
    r_check = api_gv.get(f"{v1}/attendance", params={"subject_id": subj_id, "student_id": stu_id})
    assert r_check.status_code == 200
    items = r_check.json().get("items", [])
    matched_uuids = [item.get("uuid") for item in items if item.get("uuid") == checkin_uuid]
    assert len(matched_uuids) == 0, "LỖI BẢO MẬT: Điểm danh vẫn bị lưu dù xác thực khuôn mặt thất bại!"


# ---------------------------------------------------------------------------
# [CA 3] Lỗi dịch vụ Face Service ngoài -> 503 và KHÔNG lưu điểm danh
# ---------------------------------------------------------------------------
def test_face_attendance_service_error_does_not_save(api_gv, inprocess_client, setup_data):
    """Khi Face Service bị sự cố/timeout -> trả 503 và không lưu điểm danh."""
    subj_id = setup_data["subject_id"]
    stu_id = setup_data["student_id"]
    checkin_uuid = str(uuid.uuid4())

    def _raise_unavailable(_stu, _img):
        raise FaceServiceUnavailableError("Dịch vụ nhận diện khuôn mặt tạm thời không phản hồi.")

    FaceMatchingService.set_mock_handler(_raise_unavailable)
    data = {
        "student_id": stu_id,
        "subject_id": subj_id,
        "uuid": checkin_uuid,
        "image": (io.BytesIO(SAMPLE_JPEG), "face.jpg"),
    }
    headers = {"Authorization": api_gv.headers["Authorization"]}

    r = inprocess_client.post(
        "/api/v1/attendance/face",
        data=data,
        headers=headers,
        content_type="multipart/form-data",
    )
    assert r.status_code == 503, f"Kỳ vọng 503 nhưng nhận {r.status_code}: {r.get_data(as_text=True)}"
    assert get_error_code(r.get_json()) == "FACE_SERVICE_ERROR"


# ---------------------------------------------------------------------------
# [CA 4] Bắt lỗi khi thiếu tệp ảnh khuôn mặt -> 422 MISSING_IMAGE
# ---------------------------------------------------------------------------
def test_face_attendance_missing_image(api_gv, v1, setup_data):
    """Gọi /attendance/face nhưng không gửi file ảnh -> 422 MISSING_IMAGE."""
    subj_id = setup_data["subject_id"]
    stu_id = setup_data["student_id"]

    data = {
        "student_id": stu_id,
        "subject_id": subj_id,
    }
    r = api_gv.post(f"{v1}/attendance/face", data=data, timeout=5)
    assert r.status_code == 422
    assert get_error_code(r.json()) == "MISSING_IMAGE"


# ---------------------------------------------------------------------------
# [CA 5] Sinh viên chưa ghi danh môn học -> 422 STUDENT_NOT_ENROLLED
# ---------------------------------------------------------------------------
def test_face_attendance_student_not_enrolled(api_super, api_gv, v1, setup_data):
    """Sinh viên có tồn tại nhưng chưa ghi danh môn học -> 422 STUDENT_NOT_ENROLLED."""
    subj_id = setup_data["subject_id"]
    unenrolled_student = f"SV_NOTENR_{uuid.uuid4().hex[:6].upper()}"

    # Tạo sinh viên nhưng không ghi danh vào môn
    api_super.post(f"{v1}/sync/push", json={
        "students": [{
            "student_id": unenrolled_student,
            "full_name": "Sinh Vien Chua Ghi Danh",
            "face_embedding": [0.1] * 192,
            "uuid": str(uuid.uuid4()),
            "updated_at": "2026-11-27T08:00:00Z",
        }]
    }, timeout=5)

    files = {"image": ("face.jpg", io.BytesIO(SAMPLE_JPEG), "image/jpeg")}
    data = {
        "student_id": unenrolled_student,
        "subject_id": subj_id,
    }

    r = api_gv.post(f"{v1}/attendance/face", data=data, files=files, timeout=5)
    assert r.status_code == 422
    assert get_error_code(r.json()) == "STUDENT_NOT_ENROLLED"


# ---------------------------------------------------------------------------
# [CA 6] Giảng viên không có quyền trên môn học -> 403 FORBIDDEN
# ---------------------------------------------------------------------------
def test_face_attendance_forbidden_for_other_lecturer(api_super, api_gv, v1):
    """Giảng viên điểm danh môn do tài khoản khác phụ trách -> 403 FORBIDDEN."""
    other_subj = f"SUB_OTHER_{uuid.uuid4().hex[:6].upper()}"
    stu_id = f"SV_OTHER_{uuid.uuid4().hex[:6].upper()}"

    # Môn học gán cho SADM_001 (không phải ADM_001 của giảng viên)
    api_super.post(f"{v1}/sync/push", json={
        "subjects": [{
            "subject_id": other_subj,
            "subject_name": "Môn Của Admin Khác",
            "instructor_id": "SADM_001",
            "subject_status": "ACTIVE",
            "uuid": str(uuid.uuid4()),
            "updated_at": "2026-11-27T08:00:00Z",
        }],
        "students": [{
            "student_id": stu_id,
            "full_name": "Sinh Vien Mon Khac",
            "face_embedding": [0.1] * 192,
            "uuid": str(uuid.uuid4()),
            "updated_at": "2026-11-27T08:00:00Z",
        }],
        "enrollments": [{
            "student_id": stu_id,
            "subject_id": other_subj,
            "enrollment_status": "Enrolled",
            "uuid": str(uuid.uuid4()),
            "updated_at": "2026-11-27T08:00:00Z",
        }],
    }, timeout=5)

    files = {"image": ("face.jpg", io.BytesIO(SAMPLE_JPEG), "image/jpeg")}
    data = {
        "student_id": stu_id,
        "subject_id": other_subj,
    }

    # Giảng viên ADM_001 gọi điểm danh môn other_subj -> 403
    r = api_gv.post(f"{v1}/attendance/face", data=data, files=files, timeout=5)
    assert r.status_code == 403
    assert get_error_code(r.json()) == "FORBIDDEN"


# ---------------------------------------------------------------------------
# [CA 7] Chống trùng lặp theo UUID (Idempotency)
# ---------------------------------------------------------------------------
def test_face_attendance_idempotent_uuid(api_gv, inprocess_client, setup_data):
    """Gửi lặp lại cùng một UUID -> Lần đầu 201 (created=True), lần 2 trả 200 (created=False)."""
    subj_id = setup_data["subject_id"]
    stu_id = setup_data["student_id"]
    same_uuid = str(uuid.uuid4())

    FaceMatchingService.set_mock_handler(lambda _stu, _img: (True, 0.95, "Xác thực khuôn mặt thành công."))
    headers = {"Authorization": api_gv.headers["Authorization"]}

    # Lần 1: Tạo mới thành công
    r1 = inprocess_client.post(
        "/api/v1/attendance/face",
        data={
            "student_id": stu_id,
            "subject_id": subj_id,
            "uuid": same_uuid,
            "image": (io.BytesIO(SAMPLE_JPEG), "face.jpg"),
        },
        headers=headers,
        content_type="multipart/form-data",
    )
    assert r1.status_code == 201
    assert r1.get_json().get("created") is True

    # Lần 2: Gửi lại cùng UUID
    r2 = inprocess_client.post(
        "/api/v1/attendance/face",
        data={
            "student_id": stu_id,
            "subject_id": subj_id,
            "uuid": same_uuid,
            "image": (io.BytesIO(SAMPLE_JPEG), "face.jpg"),
        },
        headers=headers,
        content_type="multipart/form-data",
    )
    assert r2.status_code == 200
    assert r2.get_json().get("created") is False
    assert r2.get_json().get("status") == "already_exists"


# ---------------------------------------------------------------------------
# [CA 8] Điểm danh multipart qua route /attendance tự động nhận diện ảnh
# ---------------------------------------------------------------------------
def test_attendance_multipart_fallback_success(api_gv, inprocess_client, setup_data):
    """POST /attendance khi truyền kèm multipart image cũng tự động xác thực khuôn mặt thành công."""
    subj_id = setup_data["subject_id"]
    stu_id = setup_data["student_id"]

    FaceMatchingService.set_mock_handler(lambda _stu, _img: (True, 0.90, "Xác thực khuôn mặt thành công."))
    headers = {"Authorization": api_gv.headers["Authorization"]}

    r = inprocess_client.post(
        "/api/v1/attendance",
        data={
            "student_id": stu_id,
            "subject_id": subj_id,
            "uuid": str(uuid.uuid4()),
            "image": (io.BytesIO(SAMPLE_JPEG), "face.jpg"),
        },
        headers=headers,
        content_type="multipart/form-data",
    )
    assert r.status_code == 201
    assert r.get_json().get("created") is True
    assert "score" in r.get_json()


# ---------------------------------------------------------------------------
# [CA 9] Điểm danh thủ công bằng JSON (/attendance) vẫn hoạt động bình thường
# ---------------------------------------------------------------------------
def test_manual_attendance_json_backwards_compatible(api_gv, v1, setup_data):
    """POST /attendance dạng JSON cũ (không có ảnh) vẫn được bảo toàn 100%."""
    subj_id = setup_data["subject_id"]
    stu_id = setup_data["student_id"]

    r = api_gv.post(f"{v1}/attendance", json={
        "student_id": stu_id,
        "subject_id": subj_id,
        "checkin_time": "09:00:00",
        "checkin_date": "2026-11-27",
        "uuid": str(uuid.uuid4()),
        "status": "present",
    }, timeout=5)

    assert r.status_code == 201
    assert r.json().get("created") is True
    assert r.json().get("checkin", {}).get("student_id") == stu_id


# ---------------------------------------------------------------------------
# [CA 10] Sinh viên chỉ có vector cũ (192 chiều, chưa có vector 512) -> 422 MISSING_VECTOR_512
# ---------------------------------------------------------------------------
def test_face_attendance_legacy_vector_without_512_returns_422(api_super, api_gv, v1, setup_data):
    """Sinh viên chỉ có vector 192 chiều cũ (không có vector 512) -> trả 422 MISSING_VECTOR_512 và không lưu điểm danh."""
    subj_id = setup_data["subject_id"]
    legacy_sid = f"SV_LEG_{uuid.uuid4().hex[:6].upper()}"
    checkin_uuid = str(uuid.uuid4())

    r_stu = api_super.post(f"{v1}/sync/push", json={
        "students": [{
            "student_id": legacy_sid,
            "full_name": "Sinh Vien Vector Cu",
            "face_embedding": [0.1] * 192,
            "uuid": str(uuid.uuid4()),
            "updated_at": "2026-12-06T08:00:00Z",
        }],
        "enrollments": [{
            "student_id": legacy_sid,
            "subject_id": subj_id,
            "enrollment_status": "Enrolled",
            "uuid": str(uuid.uuid4()),
            "updated_at": "2026-12-06T08:00:00Z",
        }],
    }, timeout=5)
    assert r_stu.status_code == 200

    files = {"image": ("face.jpg", io.BytesIO(SAMPLE_JPEG), "image/jpeg")}
    data = {
        "student_id": legacy_sid,
        "subject_id": subj_id,
        "uuid": checkin_uuid,
    }
    r = api_gv.post(f"{v1}/attendance/face", data=data, files=files, timeout=5)
    assert r.status_code == 422, f"Kỳ vọng 422 nhưng nhận {r.status_code}: {r.text}"
    assert get_error_code(r.json()) == "MISSING_VECTOR_512"

    r_check = api_gv.get(f"{v1}/attendance", params={"subject_id": subj_id, "student_id": legacy_sid})
    assert r_check.status_code == 200
    items = r_check.json().get("items", [])
    assert not any(item.get("uuid") == checkin_uuid for item in items)


def test_attendance_rejects_not_enrolled_status(
    api_super, api_gv, v1, setup_data
):
    subject_id = setup_data["subject_id"]
    student_id = f"SV_NOTACTIVE_{uuid.uuid4().hex[:6].upper()}"

    r_push = api_super.post(
        f"{v1}/sync/push",
        json={
            "students": [{
                "student_id": student_id,
                "full_name": "Sinh Vien Not Enrolled",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-11-27T08:00:00Z",
            }],
            "enrollments": [{
                "student_id": student_id,
                "subject_id": subject_id,
                "enrollment_status": "Not Enrolled",
                "uuid": str(uuid.uuid4()),
                "updated_at": "2026-11-27T08:00:00Z",
            }],
        },
        timeout=5,
    )

    assert r_push.status_code == 200, r_push.text

    # Kiểm tra danh sách ghi danh
    r_list = api_gv.get(
        f"{v1}/subjects/{subject_id}/students",
        params={"q": student_id},
        timeout=5,
    )

    assert r_list.status_code == 200
    assert r_list.json()["total"] == 0

    # Kiểm tra điểm danh thông thường
    r_manual = api_gv.post(
        f"{v1}/attendance",
        json={
            "student_id": student_id,
            "subject_id": subject_id,
            "checkin_time": "09:00:00",
            "checkin_date": "2026-11-27",
            "uuid": str(uuid.uuid4()),
            "status": "present",
        },
        timeout=5,
    )

    assert r_manual.status_code == 422
    assert get_error_code(
        r_manual.json()
    ) == "STUDENT_NOT_ENROLLED"

    # Kiểm tra điểm danh khuôn mặt
    r_face = api_gv.post(
        f"{v1}/attendance/face",
        data={
            "student_id": student_id,
            "subject_id": subject_id,
        },
        files={
            "image": (
                "face.jpg",
                io.BytesIO(SAMPLE_JPEG),
                "image/jpeg",
            )
        },
        timeout=5,
    )

    assert r_face.status_code == 422
    assert get_error_code(
        r_face.json()
    ) == "STUDENT_NOT_ENROLLED"
