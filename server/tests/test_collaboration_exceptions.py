"""
Kiểm thử tích hợp PostgreSQL thật cho 5 API Remote Attendance Exceptions (TV6 – Phạm Trọng Linh):
  1. GET  /api/v1/student/me/exceptions
  2. POST /api/v1/student/me/exceptions
  3. GET  /api/v1/subjects/{subject}/exceptions
  4. GET  /api/v1/subjects/{subject}/exceptions/{request}/evidence
  5. POST /api/v1/subjects/{subject}/exceptions/{request}/decision

Cách chạy trên Docker (nhớ chạy `flask db upgrade` lên `20261210_collaboration` và restart `hkdn_api` trước):
  docker.exe exec hkdn_api flask db upgrade
  docker.exe exec hkdn_api flask db current
  docker.exe restart hkdn_api
  docker.exe exec -e TEST_ADMIN_EMAIL=admin@hkdn.edu.vn -e TEST_ADMIN_PASSWORD=admin123 \
      hkdn_api python -m pytest tests/test_collaboration_exceptions.py -v
"""
import io
import os
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import pytest
from PIL import Image

pytestmark = pytest.mark.api

SUPER_EMAIL = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
SUPER_PASSWORD = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
GV_EMAIL = os.getenv("TEST_LECTURER_EMAIL", "lecturer@hkdn.edu.vn")
GV_PASSWORD = os.getenv("TEST_LECTURER_PASSWORD", "lecturer123")


def _error_code(body: Any) -> Optional[str]:
    if not isinstance(body, dict):
        return None
    err = body.get("error")
    if isinstance(err, dict):
        return err.get("code")
    return body.get("code")


def _make_jpeg(size=(64, 64), color="gray") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="JPEG")
    return out.getvalue()


def _iso_utc(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture(scope="module")
def super_headers(api, v1):
    r = api.post(f"{v1}/auth/login", json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD}, timeout=10)
    if r.status_code != 200:
        pytest.skip(f"Không đăng nhập được Super Admin: HTTP {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def gv_headers(api, v1):
    r = api.post(f"{v1}/auth/login", json={"email": GV_EMAIL, "password": GV_PASSWORD}, timeout=10)
    if r.status_code != 200:
        pytest.skip(f"Không đăng nhập được Giảng viên: HTTP {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def exc_env(api, v1, super_headers, gv_headers):
    """
    Khởi tạo môi trường PostgreSQL thật cho 5 API Exceptions:
    - subject_gv: môn do Giảng viên phụ trách (học kỳ bao trùm hôm nay)
    - subject_other: môn do Super Admin phụ trách (ngoài phạm vi Giảng viên)
    - student_in: SV đã ghi danh 'Enrolled' vào subject_gv + có StudentAccount + token đăng nhập
    - student_out: SV KHÔNG ghi danh vào subject_gv + có StudentAccount + token đăng nhập
    - other_gv: tài khoản Giảng viên thứ 2 (không phụ trách subject_gv) để test RBAC 403
    """
    cap = api.get(f"{v1}/sync/revision-capabilities", headers=super_headers, timeout=10)
    if cap.status_code != 200 or not cap.json().get("enabled"):
        pytest.skip("Bảng 20261210_collaboration chưa được migrate (chạy flask db upgrade trước).")

    suffix = uuid.uuid4().hex[:6].upper()
    now_utc = datetime.utcnow()
    sem_start = (now_utc - timedelta(days=30)).strftime("%Y-%m-%d")
    sem_end = (now_utc + timedelta(days=90)).strftime("%Y-%m-%d")

    subject_gv = f"MH_EXC_GV_{suffix}"
    subject_other = f"MH_EXC_OT_{suffix}"
    student_in = f"SV_EXC_IN_{suffix}"
    student_out = f"SV_EXC_OUT_{suffix}"

    # 1. Giảng viên tạo môn subject_gv
    r_s1 = api.post(
        f"{v1}/subjects",
        headers=gv_headers,
        json={
            "subject_id": subject_gv,
            "subject_name": f"Môn Exceptions GV {suffix}",
            "semester_start_date": sem_start,
            "semester_end_date": sem_end,
        },
        timeout=10,
    )
    assert r_s1.status_code == 201, f"Tạo subject_gv lỗi: {r_s1.status_code} {r_s1.text}"

    # 2. Super Admin tạo môn subject_other
    r_s2 = api.post(
        f"{v1}/subjects",
        headers=super_headers,
        json={
            "subject_id": subject_other,
            "subject_name": f"Môn Exceptions Other {suffix}",
            "semester_start_date": sem_start,
            "semester_end_date": sem_end,
        },
        timeout=10,
    )
    assert r_s2.status_code == 201, f"Tạo subject_other lỗi: {r_s2.status_code} {r_s2.text}"

    # 3. Tạo 2 sinh viên: student_in (Enrolled trong subject_gv) & student_out (không thuộc subject_gv)
    r_st1 = api.post(
        f"{v1}/students",
        headers=gv_headers,
        json={
            "student_id": student_in,
            "full_name": "Nguyễn Sinh Viên Trong Lớp",
            "subject_id": subject_gv,
        },
        timeout=10,
    )
    assert r_st1.status_code == 201, f"Tạo student_in lỗi: {r_st1.status_code} {r_st1.text}"

    r_st2 = api.post(
        f"{v1}/students",
        headers=super_headers,
        json={
            "student_id": student_out,
            "full_name": "Trần Sinh Viên Ngoài Lớp",
            "subject_id": subject_other,
        },
        timeout=10,
    )
    assert r_st2.status_code == 201, f"Tạo student_out lỗi: {r_st2.status_code} {r_st2.text}"

    # 4. Cấp tài khoản StudentAccount (Super Admin) và đăng nhập lấy Student JWT
    email_in = f"svin-{suffix.lower()}@student.hkdn.edu.vn"
    email_out = f"svout-{suffix.lower()}@student.hkdn.edu.vn"
    pwd_student = "Student@123"

    for stid, em in ((student_in, email_in), (student_out, email_out)):
        r_acc = api.post(
            f"{v1}/students/{stid}/account",
            headers=super_headers,
            json={"email": em, "password": pwd_student},
            timeout=10,
        )
        assert r_acc.status_code == 201, f"Cấp StudentAccount cho {stid} lỗi: {r_acc.status_code} {r_acc.text}"

    r_l1 = api.post(f"{v1}/auth/login", json={"email": email_in, "password": pwd_student}, timeout=10)
    assert r_l1.status_code == 200, f"Login SV 1 lỗi: {r_l1.status_code} {r_l1.text}"
    student_in_headers = {"Authorization": f"Bearer {r_l1.json()['access_token']}"}

    r_l2 = api.post(f"{v1}/auth/login", json={"email": email_out, "password": pwd_student}, timeout=10)
    assert r_l2.status_code == 200, f"Login SV 2 lỗi: {r_l2.status_code} {r_l2.text}"
    student_out_headers = {"Authorization": f"Bearer {r_l2.json()['access_token']}"}

    # 5. Tạo thêm 1 tài khoản Giảng viên khác để kiểm tra RBAC 403 trên subject_gv
    other_gv_email = f"othergv-{suffix.lower()}@hkdn.edu.vn"
    r_reg = api.post(
        f"{v1}/auth/register",
        headers=super_headers,
        json={
            "email": other_gv_email,
            "password": "OtherGv@123",
            "full_name": "Giảng Viên Khác",
            "role": "ADMIN",
        },
        timeout=10,
    )
    other_gv_headers = None
    if r_reg.status_code in (200, 201):
        r_ol = api.post(f"{v1}/auth/login", json={"email": other_gv_email, "password": "OtherGv@123"}, timeout=10)
        if r_ol.status_code == 200:
            other_gv_headers = {"Authorization": f"Bearer {r_ol.json()['access_token']}"}

    def open_new_session(title: str) -> str:
        sid = str(uuid.uuid4())
        now = datetime.utcnow()
        r_cr = api.post(
            f"{v1}/subjects/{subject_gv}/sessions",
            headers=gv_headers,
            json={
                "session_id": sid,
                "title": title,
                "starts_at": _iso_utc(now - timedelta(minutes=5)),
                "ends_at": _iso_utc(now + timedelta(minutes=60)),
            },
            timeout=10,
        )
        assert r_cr.status_code == 201, f"Tạo session lỗi: {r_cr.status_code} {r_cr.text}"
        r_op = api.post(
            f"{v1}/subjects/{subject_gv}/sessions/{sid}/state",
            headers=gv_headers,
            json={"state": "OPEN", "expected_version": 0},
            timeout=10,
        )
        assert r_op.status_code == 200, f"Mở session lỗi: {r_op.status_code} {r_op.text}"
        return sid

    return {
        "subject_gv": subject_gv,
        "subject_other": subject_other,
        "student_in": student_in,
        "student_out": student_out,
        "student_in_headers": student_in_headers,
        "student_out_headers": student_out_headers,
        "other_gv_headers": other_gv_headers,
        "open_new_session": open_new_session,
    }


def _submit_exception(
    api,
    v1: str,
    headers: Dict[str, str],
    subject_id: str,
    session_id: str,
    request_id: Optional[str] = None,
    kind: str = "ATTENDANCE",
    reason: str = "Em bị lỗi camera trên điện thoại nên xin nộp ảnh minh chứng điểm danh.",
    photo_bytes: Optional[bytes] = None,
):
    req_id = request_id or str(uuid.uuid4())
    raw = photo_bytes if photo_bytes is not None else _make_jpeg()
    return (
        api.post(
            f"{v1}/student/me/exceptions",
            headers=headers,
            data={
                "request_id": req_id,
                "subject_id": subject_id,
                "session_id": session_id,
                "kind": kind,
                "reason": reason,
            },
            files={"photo": ("evidence.jpg", io.BytesIO(raw), "image/jpeg")},
            timeout=15,
        ),
        req_id,
    )


# ---------------------------------------------------------------------------
# TEST 1: Capabilities & Auth / RBAC Guards trên cả 5 API
# ---------------------------------------------------------------------------

def test_ex01_capabilities_and_auth_role_isolation(api, v1, super_headers, gv_headers, exc_env):
    subj_gv = exc_env["subject_gv"]
    stu_headers = exc_env["student_in_headers"]
    fake_req_id = str(uuid.uuid4())

    # 1. Capabilities phải enabled=True sau migration 20261210_collaboration
    r_cap = api.get(f"{v1}/sync/revision-capabilities", headers=gv_headers, timeout=10)
    assert r_cap.status_code == 200
    assert r_cap.json()["contract"] == "IRIAEGIS_SYNC_REVISION_V1"
    assert r_cap.json()["enabled"] is True

    # 2. Thiếu token -> 401 trên cả 5 API
    assert api.get(f"{v1}/student/me/exceptions", timeout=10).status_code == 401
    assert api.post(f"{v1}/student/me/exceptions", timeout=10).status_code == 401
    assert api.get(f"{v1}/subjects/{subj_gv}/exceptions", timeout=10).status_code == 401
    assert api.get(f"{v1}/subjects/{subj_gv}/exceptions/{fake_req_id}/evidence", timeout=10).status_code == 401
    assert api.post(f"{v1}/subjects/{subj_gv}/exceptions/{fake_req_id}/decision", json={}, timeout=10).status_code == 401

    # 3. Giảng viên không được gọi endpoint /student/me/exceptions -> 403
    assert api.get(f"{v1}/student/me/exceptions", headers=gv_headers, timeout=10).status_code == 403

    # 4. Sinh viên không được gọi endpoint của Giảng viên -> 401/403
    assert api.get(f"{v1}/subjects/{subj_gv}/exceptions", headers=stu_headers, timeout=10).status_code in (401, 403)
    assert api.get(
        f"{v1}/subjects/{subj_gv}/exceptions/{fake_req_id}/evidence", headers=stu_headers, timeout=10
    ).status_code in (401, 403)
    assert api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{fake_req_id}/decision", headers=stu_headers, json={}, timeout=10
    ).status_code in (401, 403)

    # 5. Giảng viên khác không phụ trách môn -> 403
    if exc_env["other_gv_headers"] is not None:
        other_h = exc_env["other_gv_headers"]
        assert api.get(f"{v1}/subjects/{subj_gv}/exceptions", headers=other_h, timeout=10).status_code == 403
        assert api.get(
            f"{v1}/subjects/{subj_gv}/exceptions/{fake_req_id}/evidence", headers=other_h, timeout=10
        ).status_code == 403


# ---------------------------------------------------------------------------
# TEST 2: Luồng đầy đủ ATTENDANCE (Submit -> Idempotency -> List -> Evidence -> Approve -> Retry/Conflict)
# ---------------------------------------------------------------------------

def test_ex02_attendance_exception_full_flow_idempotency_evidence_and_manual_result(
    api, v1, gv_headers, exc_env
):
    subj_gv = exc_env["subject_gv"]
    stu_in_h = exc_env["student_in_headers"]
    stu_out_h = exc_env["student_out_headers"]
    session_id = exc_env["open_new_session"]("Buổi 1 - Test ATTENDANCE")
    img_bytes = _make_jpeg((80, 80), "blue")

    # 1. SV gửi đơn ATTENDANCE -> 201 PENDING
    r1, req_id = _submit_exception(
        api, v1, stu_in_h, subj_gv, session_id, kind="ATTENDANCE", photo_bytes=img_bytes
    )
    assert r1.status_code == 201, r1.text
    assert r1.headers.get("Cache-Control") == "no-store"
    body1 = r1.json()
    assert body1["request_id"] == req_id
    assert body1["status"] == "PENDING"
    assert body1["face_update_authorized"] is False

    # 2. Retry y nguyên (cùng request_id + cùng body + cùng ảnh) -> 200 idempotent
    r_retry, _ = _submit_exception(
        api, v1, stu_in_h, subj_gv, session_id, request_id=req_id, kind="ATTENDANCE", photo_bytes=img_bytes
    )
    assert r_retry.status_code == 200 and r_retry.json()["request_id"] == req_id

    # 3. Trùng request_id nhưng đổi lý do -> 409 REQUEST_CONFLICT
    r_conf, _ = _submit_exception(
        api,
        v1,
        stu_in_h,
        subj_gv,
        session_id,
        request_id=req_id,
        kind="ATTENDANCE",
        reason="Lý do khác để kiểm tra xung đột request_id!",
        photo_bytes=img_bytes,
    )
    assert r_conf.status_code == 409 and _error_code(r_conf.json()) == "REQUEST_CONFLICT"

    # 4. GET /student/me/exceptions -> SV 1 thấy đơn của mình; SV 2 không thấy
    r_own = api.get(f"{v1}/student/me/exceptions", headers=stu_in_h, params={"offset": 0}, timeout=10)
    assert r_own.status_code == 200
    assert any(i["request_id"] == req_id and i["status"] == "PENDING" for i in r_own.json()["items"])

    r_other_stu = api.get(f"{v1}/student/me/exceptions", headers=stu_out_h, timeout=10)
    assert r_other_stu.status_code == 200
    assert not any(i["request_id"] == req_id for i in r_other_stu.json()["items"])

    # Bộ lọc không hỗ trợ / offset âm -> 422
    assert api.get(f"{v1}/student/me/exceptions", headers=stu_in_h, params={"offset": -1}, timeout=10).status_code == 422
    assert api.get(f"{v1}/student/me/exceptions", headers=stu_in_h, params={"status": "PENDING"}, timeout=10).status_code == 422

    # 5. GET /subjects/{subject}/exceptions (Giảng viên) -> thấy đơn
    r_gv_list = api.get(f"{v1}/subjects/{subj_gv}/exceptions", headers=gv_headers, timeout=10)
    assert r_gv_list.status_code == 200
    assert any(i["request_id"] == req_id for i in r_gv_list.json()["items"])

    # 6. GET .../evidence -> trả ảnh JPEG chuẩn hóa + header bảo mật
    r_ev = api.get(f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/evidence", headers=gv_headers, timeout=10)
    assert r_ev.status_code == 200
    assert r_ev.headers.get("Content-Type", "").startswith("image/jpeg")
    assert r_ev.headers.get("Cache-Control") == "no-store"
    assert r_ev.headers.get("X-Content-Type-Options") == "nosniff"
    assert r_ev.content.startswith(b"\xff\xd8\xff")

    # 7. POST .../decision (APPROVED + ON_TIME) -> 201 & ghi SessionResult MANUAL
    event_id = str(uuid.uuid4())
    dec_body = {
        "event_id": event_id,
        "decision": "APPROVED",
        "note": "Giảng viên đã kiểm tra ảnh minh chứng hợp lệ.",
        "status": "ON_TIME",
        "expected_result_version": 0,
        "expected_session_version": 1,
    }
    r_dec = api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/decision",
        headers=gv_headers,
        json=dec_body,
        timeout=10,
    )
    assert r_dec.status_code == 201, r_dec.text
    assert r_dec.json()["status"] == "APPROVED"
    assert r_dec.json()["note"] == dec_body["note"]

    # 8. Retry cùng event_id + cùng body -> 200 idempotent
    r_dec_retry = api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/decision",
        headers=gv_headers,
        json=dec_body,
        timeout=10,
    )
    assert r_dec_retry.status_code == 200 and r_dec_retry.json()["status"] == "APPROVED"

    # 9. Dùng lại event_id cũ với nội dung khác -> 409 EVENT_CONFLICT
    r_ev_conf = api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/decision",
        headers=gv_headers,
        json={**dec_body, "note": "Thử thay đổi nội dung với cùng event_id cũ."},
        timeout=10,
    )
    assert r_ev_conf.status_code == 409 and _error_code(r_ev_conf.json()) == "EVENT_CONFLICT"

    # 10. Duyệt lại bằng event_id mới -> 409 DECISION_CONFLICT
    r_dec_conf = api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/decision",
        headers=gv_headers,
        json={**dec_body, "event_id": str(uuid.uuid4())},
        timeout=10,
    )
    assert r_dec_conf.status_code == 409 and _error_code(r_dec_conf.json()) == "DECISION_CONFLICT"


# ---------------------------------------------------------------------------
# TEST 3: Luồng FACE_UPDATE (Không ghi attendance, bắt buộc status=None khi APPROVED)
# ---------------------------------------------------------------------------

def test_ex03_face_update_approval_sets_flag_and_rejects_attendance_status(
    api, v1, gv_headers, exc_env
):
    subj_gv = exc_env["subject_gv"]
    stu_in_h = exc_env["student_in_headers"]
    session_id = exc_env["open_new_session"]("Buổi 2 - Test FACE_UPDATE")

    r_sub, req_id = _submit_exception(
        api, v1, stu_in_h, subj_gv, session_id, kind="FACE_UPDATE", reason="Em đổi kiểu tóc nên xin cập nhật lại ảnh khuôn mặt."
    )
    assert r_sub.status_code == 201, r_sub.text

    # Gửi status != None cho FACE_UPDATE -> 422
    r_bad = api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/decision",
        headers=gv_headers,
        json={
            "event_id": str(uuid.uuid4()),
            "decision": "APPROVED",
            "note": "Thử gán status điểm danh cho đơn FACE_UPDATE.",
            "status": "ON_TIME",
            "expected_result_version": 0,
            "expected_session_version": 1,
        },
        timeout=10,
    )
    assert r_bad.status_code == 422

    # Gửi status=None -> 201 và face_update_authorized == True
    r_ok = api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/decision",
        headers=gv_headers,
        json={
            "event_id": str(uuid.uuid4()),
            "decision": "APPROVED",
            "note": "Đồng ý cho sinh viên cập nhật lại ảnh khuôn mặt.",
            "status": None,
            "expected_result_version": 0,
            "expected_session_version": 1,
        },
        timeout=10,
    )
    assert r_ok.status_code == 201, r_ok.text
    assert r_ok.json()["status"] == "APPROVED"
    assert r_ok.json()["face_update_authorized"] is True


# ---------------------------------------------------------------------------
# TEST 4: Xung đột phiên bản (Optimistic Lock) & Từ chối đơn (REJECTED)
# ---------------------------------------------------------------------------

def test_ex04_version_conflicts_and_rejection(api, v1, gv_headers, exc_env):
    subj_gv = exc_env["subject_gv"]
    stu_in_h = exc_env["student_in_headers"]
    session_id = exc_env["open_new_session"]("Buổi 3 - Test Conflict & Reject")

    r_sub, req_id = _submit_exception(api, v1, stu_in_h, subj_gv, session_id, kind="ATTENDANCE")
    assert r_sub.status_code == 201

    # Sai expected_result_version -> 409 RESULT_CONFLICT (đơn vẫn còn PENDING)
    r_rv = api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/decision",
        headers=gv_headers,
        json={
            "event_id": str(uuid.uuid4()),
            "decision": "APPROVED",
            "note": "Sai expected_result_version phải báo 409.",
            "status": "LATE",
            "expected_result_version": 99,
            "expected_session_version": 1,
        },
        timeout=10,
    )
    assert r_rv.status_code == 409 and _error_code(r_rv.json()) == "RESULT_CONFLICT"

    # Sai expected_session_version -> 409 SESSION_CONFLICT
    r_sv = api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/decision",
        headers=gv_headers,
        json={
            "event_id": str(uuid.uuid4()),
            "decision": "APPROVED",
            "note": "Sai expected_session_version phải báo 409.",
            "status": "LATE",
            "expected_result_version": 0,
            "expected_session_version": 99,
        },
        timeout=10,
    )
    assert r_sv.status_code == 409 and _error_code(r_sv.json()) == "SESSION_CONFLICT"

    # Từ chối đơn (REJECTED) -> 201
    r_rej = api.post(
        f"{v1}/subjects/{subj_gv}/exceptions/{req_id}/decision",
        headers=gv_headers,
        json={
            "event_id": str(uuid.uuid4()),
            "decision": "REJECTED",
            "note": "Ảnh minh chứng bị mờ không xác minh được khuôn mặt.",
            "status": None,
            "expected_result_version": 0,
            "expected_session_version": 1,
        },
        timeout=10,
    )
    assert r_rej.status_code == 201, r_rej.text
    assert r_rej.json()["status"] == "REJECTED"


# ---------------------------------------------------------------------------
# TEST 5: Validate ảnh/form, SV ngoài lớp, Giới hạn 3 đơn PENDING (429), Buổi đã CLOSED (409)
# ---------------------------------------------------------------------------

def test_ex05_validation_roster_guard_pending_limit_and_closed_session(
    api, v1, gv_headers, exc_env
):
    subj_gv = exc_env["subject_gv"]
    stu_in_h = exc_env["student_in_headers"]
    stu_out_h = exc_env["student_out_headers"]
    session_id = exc_env["open_new_session"]("Buổi 4 - Test Bounds & Closed")

    # 1. SV ngoài lớp gửi đơn -> 409 NOT_ENROLLED
    r_out, _ = _submit_exception(api, v1, stu_out_h, subj_gv, session_id)
    assert r_out.status_code == 409

    # 2. Validate form/ảnh lỗi -> 422
    r_short, _ = _submit_exception(api, v1, stu_in_h, subj_gv, session_id, reason="ngan")
    assert r_short.status_code == 422

    r_corrupt, _ = _submit_exception(api, v1, stu_in_h, subj_gv, session_id, photo_bytes=b"x" * 200)
    assert r_corrupt.status_code == 422

    r_tiny, _ = _submit_exception(api, v1, stu_in_h, subj_gv, session_id, photo_bytes=_make_jpeg((16, 16)))
    assert r_tiny.status_code == 422

    r_bad_kind, _ = _submit_exception(api, v1, stu_in_h, subj_gv, session_id, kind="UNKNOWN")
    assert r_bad_kind.status_code == 422

    # 3. Giới hạn tối đa 3 đơn PENDING/buổi -> đơn thứ 4 trả 429 TOO_MANY_PENDING
    for idx in range(3):
        r_ok, _ = _submit_exception(
            api, v1, stu_in_h, subj_gv, session_id, reason=f"Đơn ngoại lệ hợp lệ số {idx + 1} trong buổi học."
        )
        assert r_ok.status_code == 201, f"Đơn {idx + 1} lỗi: {r_ok.status_code} {r_ok.text}"

    r_4th, _ = _submit_exception(
        api, v1, stu_in_h, subj_gv, session_id, reason="Đơn ngoại lệ thứ 4 vượt quá giới hạn 3 đơn pending."
    )
    assert r_4th.status_code == 429 and _error_code(r_4th.json()) == "TOO_MANY_PENDING"

    # 4. Đóng buổi học (CLOSED) -> gửi đơn mới trả 409 SESSION_CONFLICT
    r_close = api.post(
        f"{v1}/subjects/{subj_gv}/sessions/{session_id}/state",
        headers=gv_headers,
        json={"state": "CLOSED", "expected_version": 1},
        timeout=10,
    )
    assert r_close.status_code == 200

    r_closed, _ = _submit_exception(
        api, v1, stu_in_h, subj_gv, session_id, reason="Thử gửi đơn khi buổi học đã đóng trạng thái CLOSED."
    )
    assert r_closed.status_code == 409 and _error_code(r_closed.json()) == "SESSION_CONFLICT"
