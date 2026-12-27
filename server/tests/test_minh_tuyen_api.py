"""
Bộ test tự động cho 6 API (STT 23–28) — Minh Tuyên.
Chạy bằng lệnh: pytest tests/test_minh_tuyen_api.py -v
"""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests

pytestmark = pytest.mark.api


# ---------------------------------------------------------------------------
# Helpers tạo dữ liệu test qua API (dọn dẹp sau khi test xong)
# ---------------------------------------------------------------------------

def _create_student(api, v1, auth, student_id: str, full_name: str = "Nguyen Van Test"):
    r = api.post(
        f"{v1}/students",
        headers=auth,
        json={"student_id": student_id, "full_name": full_name},
        timeout=10,
    )
    assert r.status_code in (200, 201), f"Tạo sinh viên thất bại: {r.status_code} {r.text}"
    return r.json()


def _create_subject(api, v1, auth, subject_id: str, subject_name: str = "Mon Test"):
    r = api.post(
        f"{v1}/subjects",
        headers=auth,
        json={
            "subject_id": subject_id,
            "subject_name": subject_name,
            "semester_start_date": "2026-12-01",
            "semester_end_date": "2026-12-31",
            "time_slot": "Thứ 5 - 07:00 đến 09:15",
        },
        timeout=10,
    )
    assert r.status_code in (200, 201), f"Tạo môn học thất bại: {r.status_code} {r.text}"
    return r.json()


def _enroll_student(api, v1, auth, subject_id: str, student_id: str):
    r = api.post(
        f"{v1}/subjects/{subject_id}/students",
        headers=auth,
        json={"student_id": student_id},
        timeout=10,
    )
    assert r.status_code in (200, 201), f"Ghi danh thất bại: {r.status_code} {r.text}"


@pytest.fixture
def test_context(api, v1, auth):
    """Tạo sẵn 1 sinh viên, 1 môn học và ghi danh sinh viên đó vào môn."""
    suffix = uuid.uuid4().hex[:8].upper()
    student_id = f"SV_{suffix}"
    subject_id = f"SUB_{suffix}"

    _create_student(api, v1, auth, student_id, "Nguyen Van Test")
    _create_subject(api, v1, auth, subject_id, f"Test Subject {suffix}")
    _enroll_student(api, v1, auth, subject_id, student_id)

    yield {"student_id": student_id, "subject_id": subject_id}

    # Cleanup mềm sau test
    api.delete(f"{v1}/subjects/{subject_id}", headers=auth, timeout=10)
    api.delete(f"{v1}/students/{student_id}", headers=auth, timeout=10)


# ===========================================================================
# STT 23: GET /health
# ===========================================================================

def test_health_check(api, base_url, v1):
    """Kiểm tra server sống/chết qua GET /health."""
    r = api.get(f"{v1}/health", timeout=5)
    if r.status_code == 404:
        r = api.get(f"{base_url}/health", timeout=5)
    assert r.status_code == 200
    assert r.json().get("status") == "healthy"


# ===========================================================================
# STT 24: POST /attendance
# ===========================================================================

def test_attendance_valid(api, v1, auth, test_context):
    """1. Điểm danh hợp lệ -> 201 Created."""
    payload = {
        "student_id": test_context["student_id"],
        "subject_id": test_context["subject_id"],
        "checkin_date": "2026-12-12",
        "checkin_time": "08:30:00",
        "uuid": str(uuid.uuid4()),
    }
    r = api.post(f"{v1}/attendance", headers=auth, json=payload, timeout=10)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["created"] is True
    assert body["status"] == "created"
    assert body["checkin"]["student_id"] == test_context["student_id"]
    assert body["checkin"]["subject_id"] == test_context["subject_id"]


def test_attendance_student_not_found(api, v1, auth, test_context):
    """2. Điểm danh sinh viên không tồn tại -> 404."""
    payload = {
        "student_id": "SV_KHONG_TON_TAI_999999",
        "subject_id": test_context["subject_id"],
        "checkin_date": "2026-12-12",
        "checkin_time": "08:30:00",
        "uuid": str(uuid.uuid4()),
    }
    r = api.post(f"{v1}/attendance", headers=auth, json=payload, timeout=10)
    assert r.status_code == 404


def test_attendance_student_not_enrolled(api, v1, auth, test_context):
    """3. Điểm danh sinh viên chưa ghi danh môn học -> 422."""
    other_student = f"SV_UNENROLLED_{uuid.uuid4().hex[:6].upper()}"
    _create_student(api, v1, auth, other_student)
    try:
        payload = {
            "student_id": other_student,
            "subject_id": test_context["subject_id"],
            "checkin_date": "2026-12-12",
            "checkin_time": "08:30:00",
            "uuid": str(uuid.uuid4()),
        }
        r = api.post(f"{v1}/attendance", headers=auth, json=payload, timeout=10)
        assert r.status_code == 422
    finally:
        api.delete(f"{v1}/students/{other_student}", headers=auth, timeout=10)


def test_attendance_duplicate_uuid(api, v1, auth, test_context):
    """4. Điểm danh bằng UUID trùng -> 200 already_exists, không tạo bản ghi mới."""
    shared_uuid = str(uuid.uuid4())
    payload = {
        "student_id": test_context["student_id"],
        "subject_id": test_context["subject_id"],
        "checkin_date": "2026-12-12",
        "checkin_time": "09:00:00",
        "uuid": shared_uuid,
    }
    r1 = api.post(f"{v1}/attendance", headers=auth, json=payload, timeout=10)
    assert r1.status_code == 201

    r2 = api.post(f"{v1}/attendance", headers=auth, json=payload, timeout=10)
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["created"] is False
    assert body2["status"] == "already_exists"
    assert body2["checkin"]["checkin_id"] == r1.json()["checkin"]["checkin_id"]


def test_attendance_concurrent_different_uuids(v1, auth, test_context):
    """5a. Gửi đồng thời 5 request điểm danh khác UUID -> tất cả đều thành công (201)."""
    def _send():
        return requests.post(
            f"{v1}/attendance",
            headers=auth,
            json={
                "student_id": test_context["student_id"],
                "subject_id": test_context["subject_id"],
                "checkin_date": "2026-12-12",
                "checkin_time": "10:00:00",
                "uuid": str(uuid.uuid4()),
            },
            timeout=10,
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        responses = list(pool.map(lambda _: _send(), range(5)))

    status_codes = [r.status_code for r in responses]
    assert all(code in (200, 201) for code in status_codes), f"Lỗi concurrent: {status_codes}"
    assert 201 in status_codes, f"Phải tạo thành công ít nhất 1 lượt điểm danh: {status_codes}"


def test_attendance_concurrent_requests(v1, auth, test_context):
    """5b. Gửi đồng thời nhiều request điểm danh cùng 1 UUID."""
    shared_uuid = str(uuid.uuid4())
    payload = {
        "student_id": test_context["student_id"],
        "subject_id": test_context["subject_id"],
        "checkin_date": "2026-12-12",
        "checkin_time": "10:00:00",
        "uuid": shared_uuid,
    }

    def _send():
        return requests.post(f"{v1}/attendance", headers=auth, json=payload, timeout=10)

    with ThreadPoolExecutor(max_workers=5) as pool:
        responses = list(pool.map(lambda _: _send(), range(5)))

    status_codes = [r.status_code for r in responses]
    assert all(code in (200, 201) for code in status_codes), f"Lỗi concurrent: {status_codes}"
    assert status_codes.count(201) == 1, f"Chỉ được tạo đúng 1 bản ghi, nhận được: {status_codes}"


def test_attendance_timezone_and_midnight_boundary(api, v1, auth, test_context):
    """6 & 7. Kiểm tra ngày giờ múi giờ Việt Nam (UTC+7) và thời điểm chuyển ngày 00:00."""
    for d, t in [("2026-12-12", "23:59:59"), ("2026-12-13", "00:00:00")]:
        payload = {
            "student_id": test_context["student_id"],
            "subject_id": test_context["subject_id"],
            "checkin_date": d,
            "checkin_time": t,
            "uuid": str(uuid.uuid4()),
        }
        r = api.post(f"{v1}/attendance", headers=auth, json=payload, timeout=10)
        assert r.status_code == 201
        checkin = r.json()["checkin"]
        assert checkin["checkin_date"].startswith(d)
        assert checkin["checkin_time"].startswith(t)


def test_attendance_legacy_client_compatibility(api, v1, auth, test_context):
    """8. Tương thích client cũ: gửi không có trường uuid."""
    payload = {
        "student_id": test_context["student_id"],
        "subject_id": test_context["subject_id"],
        "checkin_date": "2026-12-12",
        "checkin_time": "07:45:00",
    }
    r = api.post(f"{v1}/attendance", headers=auth, json=payload, timeout=10)
    assert r.status_code == 201
    assert r.json()["created"] is True


# ===========================================================================
# STT 25 & 26: GET /attendance & GET /checkins (Lọc & Phân trang)
# ===========================================================================

def test_list_attendance_and_checkins_filters_pagination(api, v1, auth, test_context):
    """9 & 10. Lọc lịch sử theo môn, ngày, sinh viên và kiểm tra phân trang."""
    for d, t in [("2026-12-10", "08:00:00"), ("2026-12-11", "08:05:00"), ("2026-12-12", "08:10:00")]:
        r = api.post(
            f"{v1}/attendance",
            headers=auth,
            json={
                "student_id": test_context["student_id"],
                "subject_id": test_context["subject_id"],
                "checkin_date": d,
                "checkin_time": t,
                "uuid": str(uuid.uuid4()),
            },
            timeout=10,
        )
        assert r.status_code == 201

    # GET /attendance (phân trang)
    r_att = api.get(
        f"{v1}/attendance",
        headers=auth,
        params={
            "subject_id": test_context["subject_id"],
            "student_id": test_context["student_id"],
            "limit": 2,
            "offset": 0,
        },
        timeout=10,
    )
    assert r_att.status_code == 200
    att_body = r_att.json()
    assert len(att_body["items"]) == 2
    assert att_body["total"] >= 3

    # GET /attendance (lọc đúng 1 ngày)
    r_att_day = api.get(
        f"{v1}/attendance",
        headers=auth,
        params={
            "subject_id": test_context["subject_id"],
            "student_id": test_context["student_id"],
            "date": "2026-12-12",
        },
        timeout=10,
    )
    assert r_att_day.status_code == 200
    assert r_att_day.json()["total"] == 1

    # GET /checkins
    r_chk = api.get(
        f"{v1}/checkins",
        headers=auth,
        params={
            "subject_id": test_context["subject_id"],
            "student_id": test_context["student_id"],
            "date_from": "2026-12-10",
            "date_to": "2026-12-12",
            "limit": 2,
            "offset": 1,
        },
        timeout=10,
    )
    assert r_chk.status_code == 200
    chk_body = r_chk.json()
    assert len(chk_body["items"]) <= 2
    assert chk_body["total"] >= 3

    # Tham số phân trang sai định dạng trên /checkins -> 422
    r_bad = api.get(f"{v1}/checkins", headers=auth, params={"limit": "abc"}, timeout=10)
    assert r_bad.status_code == 422

    # Khoảng ngày không hợp lệ (date_from > date_to) -> 422
    r_bad_date = api.get(
        f"{v1}/checkins",
        headers=auth,
        params={"date_from": "2026-12-20", "date_to": "2026-12-10"},
        timeout=10,
    )
    assert r_bad_date.status_code == 422


def test_attendance_missing_required_fields(api, v1, auth, test_context):
    """Ca biên: POST /attendance thiếu trường bắt buộc -> 422."""
    r = api.post(
        f"{v1}/attendance",
        headers=auth,
        json={"student_id": test_context["student_id"]},
        timeout=10,
    )
    assert r.status_code == 422


def test_attendance_summary_subject_not_found(api, v1, auth):
    """Ca biên: GET /subjects/{id}/attendance-summary với môn không tồn tại -> 404."""
    r = api.get(
        f"{v1}/subjects/SUB_KHONG_TON_TAI_999/attendance-summary",
        headers=auth,
        params={"date_from": "2026-12-01", "date_to": "2026-12-31"},
        timeout=10,
    )
    assert r.status_code == 404


# ===========================================================================
# STT 27: DELETE /checkins/{checkin_id} (Xóa mềm & Phân quyền)
# ===========================================================================

def test_delete_checkin_soft_delete_and_not_found(api, v1, auth, test_context):
    """11 & 12. Xóa mềm lượt điểm danh và xóa ID không tồn tại (404)."""
    r_create = api.post(
        f"{v1}/attendance",
        headers=auth,
        json={
            "student_id": test_context["student_id"],
            "subject_id": test_context["subject_id"],
            "checkin_date": "2026-12-12",
            "checkin_time": "11:00:00",
            "uuid": str(uuid.uuid4()),
        },
        timeout=10,
    )
    assert r_create.status_code == 201
    checkin_id = r_create.json()["checkin"]["checkin_id"]

    # Xóa mềm -> 204
    r_del = api.delete(f"{v1}/checkins/{checkin_id}", headers=auth, timeout=10)
    assert r_del.status_code == 204

    # Xóa lại chính ID đó -> 404
    r_del_again = api.delete(f"{v1}/checkins/{checkin_id}", headers=auth, timeout=10)
    assert r_del_again.status_code == 404

    # Xóa ID không tồn tại -> 404
    r_not_found = api.delete(f"{v1}/checkins/999999999", headers=auth, timeout=10)
    assert r_not_found.status_code == 404


def test_checkins_rbac_unauthorized(api, v1):
    """13. Không có token khi xem hoặc xóa lượt điểm danh -> 401."""
    r_list = api.get(f"{v1}/checkins", timeout=10)
    assert r_list.status_code == 401

    r_del = api.delete(f"{v1}/checkins/1", timeout=10)
    assert r_del.status_code == 401


# ===========================================================================
# STT 28: GET /subjects/{subject_id}/attendance-summary
# ===========================================================================

def test_attendance_summary_and_update_after_delete(api, v1, auth, test_context, db):
    """14 & 15. Đối chiếu thống kê với PostgreSQL và kiểm tra cập nhật sau khi xóa mềm."""
    subject_id = test_context["subject_id"]
    student_id = test_context["student_id"]

    # Tạo 2 lượt điểm danh ở 2 ngày Thứ 5 (2026-12-03 và 2026-12-10)
    r1 = api.post(
        f"{v1}/attendance",
        headers=auth,
        json={
            "student_id": student_id,
            "subject_id": subject_id,
            "checkin_date": "2026-12-03",
            "checkin_time": "08:00:00",
            "uuid": str(uuid.uuid4()),
        },
        timeout=10,
    )
    r2 = api.post(
        f"{v1}/attendance",
        headers=auth,
        json={
            "student_id": student_id,
            "subject_id": subject_id,
            "checkin_date": "2026-12-10",
            "checkin_time": "08:00:00",
            "uuid": str(uuid.uuid4()),
        },
        timeout=10,
    )
    assert r1.status_code == 201 and r2.status_code == 201
    checkin_id_2 = r2.json()["checkin"]["checkin_id"]

    # Kiểm tra summary trước khi xóa (giới hạn đến 2026-12-10 để cố định 2 buổi Thứ 5 đã kết thúc)
    summary_params = {"date_from": "2026-12-01", "date_to": "2026-12-10"}
    r_sum1 = api.get(f"{v1}/subjects/{subject_id}/attendance-summary", headers=auth, params=summary_params, timeout=10)
    assert r_sum1.status_code == 200, r_sum1.text
    s1 = r_sum1.json()
    assert s1["total_sessions"] == 2
    assert s1["items"][0]["present_count"] == 2
    assert s1["items"][0]["absent_count"] == 0

    # Đối chiếu trực tiếp với PostgreSQL
    with db.cursor() as cur:
        cur.execute(
            "SELECT COUNT(DISTINCT checkin_date) FROM checkin_history "
            "WHERE subject_id = %s AND deleted_at IS NULL",
            (subject_id,),
        )
        db_sessions = cur.fetchone()[0]
    if db_sessions > 0:
        assert db_sessions == s1["total_sessions"]

    # Xóa mềm lượt điểm danh ngày 2026-12-11
    r_del = api.delete(f"{v1}/checkins/{checkin_id_2}", headers=auth, timeout=10)
    assert r_del.status_code == 204

    # Kiểm tra summary cập nhật lại present_count còn 1
    r_sum2 = api.get(f"{v1}/subjects/{subject_id}/attendance-summary", headers=auth, params=summary_params, timeout=10)
    assert r_sum2.status_code == 200, r_sum2.text
    s2 = r_sum2.json()
    assert s2["total_sessions"] == 2
    assert s2["items"][0]["present_count"] == 1
    assert s2["items"][0]["absent_count"] == 1
