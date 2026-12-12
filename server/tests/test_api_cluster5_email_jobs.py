"""
Bộ kiểm thử tự động (pytest) tổng hợp Cụm 5 – Phạm Trọng Linh (STT 29–34):
  29. GET    /api/v1/subjects/{subject_id}/email-recipients
  30. POST   /api/v1/subjects/{subject_id}/email-recipients
  31. PUT    /api/v1/subjects/{subject_id}/email-recipients/{email_id}
  32. DELETE /api/v1/subjects/{subject_id}/email-recipients/{email_id}
  33. POST   /api/v1/subjects/{subject_id}/send-report
  34. GET    /api/v1/jobs/{job_id}

Cấu trúc file:
- PHẦN 1 (Unit / Mock Tests): Kiểm thử sâu task gửi báo cáo qua SMTP (nhiều người nhận,
  không có dữ liệu, sai user/pass SMTP, timeout/mất kết nối SMTP, vòng đời job
  queued/started/finished/failed).
- PHẦN 2 (API Integration Tests – đánh dấu @pytest.mark.api): Chạy trực tiếp trên Server
  Docker (http://localhost:5000/api/v1) + PostgreSQL + Redis + Worker thật, tự tạo và tự
  dọn dữ liệu sau khi chạy.
- PHẦN 3 (Phát hiện Bug mở rộng): 4 ca test phát hiện lỗi/lỗ hổng thực tế trên source
  hiện tại (IDOR GET /jobs/{id}, SMTP lỗi vẫn báo finished, thiếu file CSV đính kèm,
  Redis mất kết nối trả nhầm 404).

Cách chạy trong Docker:
  docker.exe exec -e TEST_ADMIN_EMAIL=admin@hkdn.edu.vn -e TEST_ADMIN_PASSWORD=admin123 \
      hkdn_api python -m pytest tests/test_api_cluster5_email_jobs.py -v
"""
import os
import smtplib
import time
import uuid
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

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


def _new_email(prefix: str = "cl5") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


def _poll_job_terminal(api, v1: str, headers: Dict[str, str], job_id: str, max_wait_s: int = 30) -> Dict[str, Any]:
    """Theo dõi trạng thái job cho tới khi đạt finished hoặc failed."""
    last_body: Dict[str, Any] = {}
    for _ in range(max_wait_s * 2):
        r = api.get(f"{v1}/jobs/{job_id}", headers=headers, timeout=10)
        assert r.status_code == 200, f"GET /jobs/{job_id} lỗi: HTTP {r.status_code} {r.text}"
        last_body = r.json()
        if last_body.get("status") in ("finished", "failed"):
            return last_body
        time.sleep(0.5)
    return last_body


# ============================================================================
# PHẦN 1: UNIT & MOCK TESTS (SMTP THÀNH CÔNG / LỖI / TIMEOUT, VÒNG ĐỜI JOB)
# ============================================================================

class _DummyAppCtx:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _DummyColumn:
    """Giả lập cột SQLAlchemy để biểu thức CheckinHistory.checkin_date >= date_from không lỗi khi unit test."""

    def __ge__(self, other):
        return True

    def __le__(self, other):
        return True


def _build_mock_report_env(
    monkeypatch,
    subject_name: str = "An toàn thông tin",
    recipients: Optional[List[str]] = None,
    enrollments_count: int = 2,
    checkins_count: int = 3,
):
    """Giả lập dữ liệu ORM cho send_attendance_report_task không phụ thuộc DB/app context."""
    from app import tasks

    dummy_app = SimpleNamespace(app_context=lambda: _DummyAppCtx())
    monkeypatch.setattr(tasks, "create_app", lambda: dummy_app)

    fake_subject = SimpleNamespace(subject_id="MH_UNIT_01", subject_name=subject_name)
    rec_objs = [SimpleNamespace(email_address=e) for e in (recipients or [])]
    checkin_objs = [SimpleNamespace(checkin_id=i + 1) for i in range(checkins_count)]

    subj_query = MagicMock()
    subj_query.filter_by.return_value.first.return_value = fake_subject
    monkeypatch.setattr(tasks, "Subject", SimpleNamespace(query=subj_query))

    rec_query = MagicMock()
    rec_query.filter_by.return_value.order_by.return_value.all.return_value = rec_objs
    monkeypatch.setattr(
        tasks,
        "EmailRecipient",
        SimpleNamespace(query=rec_query, email_id=SimpleNamespace(asc=lambda: None)),
    )

    chk_query = MagicMock()
    chk_chain = chk_query.filter_by.return_value
    chk_chain.filter.return_value = chk_chain
    chk_chain.all.return_value = checkin_objs
    monkeypatch.setattr(
        tasks,
        "CheckinHistory",
        SimpleNamespace(query=chk_query, checkin_date=_DummyColumn()),
    )

    enr_query = MagicMock()
    enr_query.filter_by.return_value.count.return_value = enrollments_count
    monkeypatch.setattr(tasks, "Enrollment", SimpleNamespace(query=enr_query))

    return tasks


class TestCluster5SmtpAndJobLifecycleUnit:
    """Kiểm thử cô lập logic gửi email SMTP & vòng đời trạng thái job."""

    def test_u01_send_report_task_smtp_success_multiple_recipients_and_real_counts(self, monkeypatch):
        """Gửi báo cáo thành công cho nhiều người nhận, đúng số lượng email & đúng số liệu điểm danh."""
        tasks = _build_mock_report_env(
            monkeypatch,
            recipients=["gv1@example.com", "gv2@example.com"],
            enrollments_count=5,
            checkins_count=8,
        )
        monkeypatch.setenv("SMTP_HOST", "smtp.test.local")
        monkeypatch.setenv("SMTP_PORT", "587")
        monkeypatch.setenv("SMTP_USERNAME", "mailer@test.local")
        monkeypatch.setenv("SMTP_PASSWORD", "secret-pass")
        monkeypatch.setenv("MAIL_FROM", "noreply@test.local")

        sent_messages = []
        fake_smtp = MagicMock()
        fake_smtp.__enter__.return_value = fake_smtp
        fake_smtp.send_message.side_effect = lambda msg: sent_messages.append(msg)

        with patch.object(tasks.smtplib, "SMTP", return_value=fake_smtp) as mock_smtp_cls:
            res = tasks.send_attendance_report_task("MH_UNIT_01", "2026-12-01", "2026-12-12")

        mock_smtp_cls.assert_called_once_with("smtp.test.local", 587, timeout=15)
        fake_smtp.starttls.assert_called_once()
        fake_smtp.login.assert_called_once_with("mailer@test.local", "secret-pass")
        assert len(sent_messages) == 1
        plain_part = sent_messages[0].get_body(preferencelist=("plain",))
        body_text = plain_part.get_content() if plain_part is not None else sent_messages[0].get_content()
        assert "5" in body_text and "8" in body_text
        assert "gv1@example.com" in sent_messages[0]["To"]
        assert "gv2@example.com" in sent_messages[0]["To"]
        attachments = list(sent_messages[0].iter_attachments())
        assert len(attachments) == 1
        assert attachments[0].get_filename() == "attendance_report_MH_UNIT_01.csv"

        assert res["smtp_status"] == "sent"
        assert res["recipient_count"] == 2
        assert res["sent_count"] == 2
        assert res["total_enrollments"] == 5
        assert res["total_checkins"] == 8

    def test_u02_send_report_task_no_checkin_data_sends_zero_counts(self, monkeypatch):
        """Gửi báo cáo khi môn học chưa có dữ liệu điểm danh (total_checkins = 0)."""
        tasks = _build_mock_report_env(
            monkeypatch,
            recipients=["empty@example.com"],
            enrollments_count=3,
            checkins_count=0,
        )
        monkeypatch.setenv("SMTP_USERNAME", "mailer@test.local")
        monkeypatch.setenv("SMTP_PASSWORD", "secret-pass")
        monkeypatch.setenv("MAIL_FROM", "noreply@test.local")

        fake_smtp = MagicMock()
        fake_smtp.__enter__.return_value = fake_smtp
        with patch.object(tasks.smtplib, "SMTP", return_value=fake_smtp):
            res = tasks.send_attendance_report_task("MH_UNIT_01")

        assert res["smtp_status"] == "sent"
        assert res["total_checkins"] == 0
        assert res["sent_count"] == 1

    def test_u03_send_report_task_smtp_wrong_credentials_raises_failed_job(self, monkeypatch):
        """SMTP sai username/password -> ném RuntimeError(smtp_error) để RQ đánh dấu job failed."""
        tasks = _build_mock_report_env(monkeypatch, recipients=["u@example.com"])
        monkeypatch.setenv("SMTP_USERNAME", "wrong_user")
        monkeypatch.setenv("SMTP_PASSWORD", "wrong_pass")
        monkeypatch.setenv("MAIL_FROM", "noreply@test.local")

        fake_smtp = MagicMock()
        fake_smtp.__enter__.return_value = fake_smtp
        fake_smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b"5.7.8 Authentication failed")

        with patch.object(tasks.smtplib, "SMTP", return_value=fake_smtp):
            with pytest.raises(RuntimeError, match="smtp_error:"):
                tasks.send_attendance_report_task("MH_UNIT_01")

    @pytest.mark.parametrize("net_exc", [TimeoutError("SMTP timed out"), ConnectionRefusedError("Connection refused")])
    def test_u04_send_report_task_smtp_timeout_or_connection_loss(self, monkeypatch, net_exc):
        """SMTP timeout hoặc mất kết nối -> ném RuntimeError(smtp_error) để RQ đánh dấu job failed."""
        tasks = _build_mock_report_env(monkeypatch, recipients=["u@example.com"])
        monkeypatch.setenv("SMTP_USERNAME", "mailer@test.local")
        monkeypatch.setenv("SMTP_PASSWORD", "secret-pass")
        monkeypatch.setenv("MAIL_FROM", "noreply@test.local")

        with patch.object(tasks.smtplib, "SMTP", side_effect=net_exc):
            with pytest.raises(RuntimeError, match="smtp_error:"):
                tasks.send_attendance_report_task("MH_UNIT_01")

    def test_u05_send_report_task_missing_subject_raises_for_failed_job(self, monkeypatch):
        """Môn học không tồn tại trong tác vụ nền -> ném ValueError để RQ đánh dấu job failed."""
        from app import tasks

        dummy_app = SimpleNamespace(app_context=lambda: _DummyAppCtx())
        monkeypatch.setattr(tasks, "create_app", lambda: dummy_app)
        subj_query = MagicMock()
        subj_query.filter_by.return_value.first.return_value = None
        monkeypatch.setattr(tasks, "Subject", SimpleNamespace(query=subj_query))

        with pytest.raises(ValueError, match="MH_GHOST"):
            tasks.send_attendance_report_task("MH_GHOST")

    @pytest.mark.parametrize(
        "raw_status,expected_result,expected_error",
        [
            ("queued", None, None),
            ("started", None, None),
            ("finished", {"sent_count": 2, "smtp_status": "sent"}, None),
            ("failed", None, "Traceback: SMTP error"),
        ],
    )
    def test_u06_get_job_status_formats_queued_started_finished_failed(
        self, monkeypatch, raw_status, expected_result, expected_error
    ):
        """Kiểm tra GET /jobs/{job_id} trả đúng định dạng cho đủ 4 trạng thái queued/started/finished/failed."""
        from flask import Flask
        from app import routes

        test_app = Flask(__name__)
        test_app.register_blueprint(routes.api_bp, url_prefix="/api/v1")

        fake_job = SimpleNamespace(
            id=f"job-{raw_status}",
            created_at=datetime(2026, 12, 12, 7, 0, 0),
            ended_at=datetime(2026, 12, 12, 7, 0, 5) if raw_status in ("finished", "failed") else None,
            result={"sent_count": 2, "smtp_status": "sent"},
            exc_info="Traceback: SMTP error",
            get_status=lambda refresh=True: raw_status,
        )

        fake_admin = SimpleNamespace(admin_id="SADM_001", role="SUPER_ADMIN")
        admin_query = MagicMock()
        admin_query.filter_by.return_value.first.return_value = fake_admin

        with (
            patch("app.auth.extract_bearer_token", return_value="fake-token"),
            patch(
                "app.auth.decode_jwt_token",
                return_value={"sub": "SADM_001", "role": "SUPER_ADMIN", "jti": "jti-1"},
            ),
            patch("app.models.Admin", SimpleNamespace(query=admin_query)),
            patch.object(routes, "_get_redis_conn", return_value=object()),
            patch.object(routes.Job, "fetch", return_value=fake_job),
        ):
            client = test_app.test_client()
            resp = client.get(
                f"/api/v1/jobs/job-{raw_status}",
                headers={"Authorization": "Bearer fake-token"},
            )

        assert resp.status_code == 200
        body = resp.get_json()
        assert body["job_id"] == f"job-{raw_status}"
        assert body["status"] == raw_status
        assert body["result"] == expected_result
        assert body["error"] == expected_error


# ============================================================================
# PHẦN 2: API INTEGRATION TESTS TRÊN SERVER DOCKER THẬT (STT 29–34)
# ============================================================================

@pytest.fixture(scope="module")
def super_headers(api, v1):
    r = api.post(f"{v1}/auth/login", json={"email": SUPER_EMAIL, "password": SUPER_PASSWORD}, timeout=10)
    if r.status_code != 200:
        pytest.skip(f"Không đăng nhập được Super Admin {SUPER_EMAIL}: HTTP {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def gv_headers(api, v1):
    r = api.post(f"{v1}/auth/login", json={"email": GV_EMAIL, "password": GV_PASSWORD}, timeout=10)
    if r.status_code != 200:
        pytest.skip(f"Không đăng nhập được Giảng viên {GV_EMAIL}: HTTP {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def cluster5_env(api, v1, super_headers, gv_headers):
    """
    Khởi tạo môi trường test cô lập cho Cụm 5:
    - subject_gv: môn do Giảng viên tạo (có 1 SV ghi danh và 2 lượt điểm danh thật)
    - subject_empty: môn thứ 2 của Giảng viên (KHÔNG có lượt điểm danh nào)
    - subject_other: môn của Super Admin (ngoài phạm vi Giảng viên để test RBAC 403 & IDOR Job)
    """
    suffix = uuid.uuid4().hex[:6].upper()
    subject_gv = f"MH_CL5_GV_{suffix}"
    subject_empty = f"MH_CL5_EM_{suffix}"
    subject_other = f"MH_CL5_OT_{suffix}"
    student_id = f"SV_CL5_{suffix}"

    # 1. Giảng viên tự tạo 2 môn của mình -> server tự gán instructor_id = Giảng viên
    for sid, name in (
        (subject_gv, f"Môn Cụm 5 Có Điểm Danh {suffix}"),
        (subject_empty, f"Môn Cụm 5 Rỗng {suffix}"),
    ):
        r = api.post(
            f"{v1}/subjects",
            headers=gv_headers,
            json={"subject_id": sid, "subject_name": name},
            timeout=10,
        )
        assert r.status_code == 201, f"Tạo môn GV {sid} thất bại: {r.status_code} {r.text}"

    # 2. Super Admin tạo 1 môn riêng (không thuộc Giảng viên)
    r_ot = api.post(
        f"{v1}/subjects",
        headers=super_headers,
        json={"subject_id": subject_other, "subject_name": f"Môn Cụm 5 SuperAdmin {suffix}"},
        timeout=10,
    )
    assert r_ot.status_code == 201, f"Tạo môn SuperAdmin thất bại: {r_ot.status_code} {r_ot.text}"

    # 3. Tạo 1 sinh viên ghi danh vào subject_gv và ghi 2 lượt điểm danh thật
    r_stu = api.post(
        f"{v1}/students",
        headers=gv_headers,
        json={
            "student_id": student_id,
            "full_name": "Phạm Trọng Linh Test",
            "subject_id": subject_gv,
        },
        timeout=10,
    )
    assert r_stu.status_code == 201, f"Tạo SV test thất bại: {r_stu.status_code} {r_stu.text}"

    for c_date, c_time in (("2026-12-10", "08:00:00"), ("2026-12-11", "08:05:00")):
        r_att = api.post(
            f"{v1}/attendance",
            headers=gv_headers,
            json={
                "student_id": student_id,
                "subject_id": subject_gv,
                "checkin_date": c_date,
                "checkin_time": c_time,
                "uuid": str(uuid.uuid4()),
            },
            timeout=10,
        )
        assert r_att.status_code in (200, 201), f"Ghi điểm danh mẫu lỗi: {r_att.status_code} {r_att.text}"

    env = {
        "subject_gv": subject_gv,
        "subject_empty": subject_empty,
        "subject_other": subject_other,
        "student_id": student_id,
    }
    yield env

    # Dọn sạch dữ liệu sau khi chạy xong
    api.delete(f"{v1}/students/{student_id}", headers=super_headers, timeout=10)
    for sid in (subject_gv, subject_empty, subject_other):
        api.delete(f"{v1}/subjects/{sid}", headers=super_headers, timeout=10)


def _rec_url(v1: str, subject_id: str, email_id: Optional[int] = None) -> str:
    base = f"{v1}/subjects/{subject_id}/email-recipients"
    return f"{base}/{email_id}" if email_id is not None else base


# ---------------------------------------------------------------------------
# API 29: GET /api/v1/subjects/{subject_id}/email-recipients
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api29_list_recipients_auth_rbac_and_not_found(api, v1, super_headers, gv_headers, cluster5_env):
    subj_gv = cluster5_env["subject_gv"]
    subj_other = cluster5_env["subject_other"]

    # Không token & token sai -> 401
    assert api.get(_rec_url(v1, subj_gv), timeout=10).status_code == 401
    assert api.get(
        _rec_url(v1, subj_gv), headers={"Authorization": "Bearer invalid.token"}, timeout=10
    ).status_code == 401

    # Môn không tồn tại -> 404
    assert api.get(_rec_url(v1, "MH_KHONG_TON_TAI_CL5"), headers=super_headers, timeout=10).status_code == 404

    # Giảng viên xem môn người khác -> 403
    assert api.get(_rec_url(v1, subj_other), headers=gv_headers, timeout=10).status_code == 403

    # Giảng viên xem môn của mình & Super Admin xem mọi môn -> 200
    assert api.get(_rec_url(v1, subj_gv), headers=gv_headers, timeout=10).status_code == 200
    assert api.get(_rec_url(v1, subj_other), headers=super_headers, timeout=10).status_code == 200


@pytest.mark.api
def test_api29_list_recipients_pagination_boundaries_and_no_sensitive_fields(
    api, v1, gv_headers, cluster5_env
):
    subj_gv = cluster5_env["subject_gv"]
    created_ids = []
    try:
        for idx in range(2):
            r = api.post(
                _rec_url(v1, subj_gv),
                headers=gv_headers,
                json={"email_address": _new_email(f"pg{idx}"), "recipient_name": f"Người nhận {idx}"},
                timeout=10,
            )
            assert r.status_code == 201
            created_ids.append(r.json()["email_id"])

        # Phân trang biên sai -> 422
        for bad_params in (
            {"limit": 0},
            {"limit": -1},
            {"limit": 501},
            {"limit": "abc"},
            {"offset": -1},
            {"offset": "xyz"},
        ):
            r_bad = api.get(_rec_url(v1, subj_gv), headers=gv_headers, params=bad_params, timeout=10)
            assert r_bad.status_code == 422, f"params={bad_params} trả {r_bad.status_code}"

        # Phân trang đúng 2 trang: không trùng, đủ tổng
        p1 = api.get(_rec_url(v1, subj_gv), headers=gv_headers, params={"limit": 1, "offset": 0}, timeout=10)
        p2 = api.get(_rec_url(v1, subj_gv), headers=gv_headers, params={"limit": 1, "offset": 1}, timeout=10)
        assert p1.status_code == 200 and p2.status_code == 200
        assert p1.json()["total"] >= 2
        id1 = p1.json()["items"][0]["email_id"]
        id2 = p2.json()["items"][0]["email_id"]
        assert id1 != id2

        # Không lộ trường nhạy cảm
        raw_lower = p1.text.lower()
        for bad_field in ("password", "reset_token", "face_embedding", "checkin_password"):
            assert bad_field not in raw_lower
    finally:
        for eid in created_ids:
            api.delete(_rec_url(v1, subj_gv, eid), headers=gv_headers, timeout=10)


# ---------------------------------------------------------------------------
# API 30: POST /api/v1/subjects/{subject_id}/email-recipients
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api30_create_recipient_valid_normalization_cross_subject_and_readd(
    api, v1, gv_headers, cluster5_env
):
    subj_gv = cluster5_env["subject_gv"]
    subj_empty = cluster5_env["subject_empty"]
    raw_email = f"  MixedCase-{uuid.uuid4().hex[:6]}@Example.COM  "
    norm_email = raw_email.strip().lower()
    eid_1 = None
    eid_2 = None

    try:
        # 1. Thêm email có khoảng trắng & chữ hoa -> chuẩn hóa lowercase + 201
        r1 = api.post(
            _rec_url(v1, subj_gv),
            headers=gv_headers,
            json={"email_address": raw_email, "recipient_name": "  Khoa CNTT  ", "is_selected": True},
            timeout=10,
        )
        assert r1.status_code == 201, r1.text
        rec1 = r1.json()
        eid_1 = rec1["email_id"]
        assert rec1["email_address"] == norm_email
        assert rec1["recipient_name"] == "Khoa CNTT"
        assert rec1["is_selected"] is True

        # 2. Thêm trùng email (khác hoa thường) trong cùng môn -> 409 EMAIL_RECIPIENT_CONFLICT
        r_dup = api.post(
            _rec_url(v1, subj_gv),
            headers=gv_headers,
            json={"email_address": norm_email.upper(), "recipient_name": "Trùng"},
            timeout=10,
        )
        assert r_dup.status_code == 409 and _error_code(r_dup.json()) == "EMAIL_RECIPIENT_CONFLICT"

        # 3. Thêm CÙNG email đó sang môn khác -> phải cho phép 201
        r2 = api.post(
            _rec_url(v1, subj_empty),
            headers=gv_headers,
            json={"email_address": norm_email, "recipient_name": "Môn 2"},
            timeout=10,
        )
        assert r2.status_code == 201, r2.text
        eid_2 = r2.json()["email_id"]

        # 4. Xóa mềm rồi thêm lại chính email đó -> khôi phục sạch 201
        assert api.delete(_rec_url(v1, subj_gv, eid_1), headers=gv_headers, timeout=10).status_code == 204
        r_readd = api.post(
            _rec_url(v1, subj_gv),
            headers=gv_headers,
            json={"email_address": norm_email, "recipient_name": "Đã Khôi Phục", "is_selected": False},
            timeout=10,
        )
        assert r_readd.status_code == 201, r_readd.text
        assert r_readd.json()["recipient_name"] == "Đã Khôi Phục"
        assert r_readd.json()["is_selected"] is False
        eid_1 = r_readd.json()["email_id"]
    finally:
        if eid_1 is not None:
            api.delete(_rec_url(v1, subj_gv, eid_1), headers=gv_headers, timeout=10)
        if eid_2 is not None:
            api.delete(_rec_url(v1, subj_empty, eid_2), headers=gv_headers, timeout=10)


@pytest.mark.api
def test_api30_create_recipient_invalid_inputs_and_rbac(api, v1, gv_headers, cluster5_env):
    subj_gv = cluster5_env["subject_gv"]
    subj_other = cluster5_env["subject_other"]

    # Không token -> 401
    assert api.post(_rec_url(v1, subj_gv), json={"email_address": _new_email()}, timeout=10).status_code == 401

    # Giảng viên thêm vào môn người khác -> 403
    assert api.post(
        _rec_url(v1, subj_other),
        headers=gv_headers,
        json={"email_address": _new_email()},
        timeout=10,
    ).status_code == 403

    # JSON hỏng / không phải object -> 400
    r_bad_json = api.post(
        _rec_url(v1, subj_gv),
        headers={**gv_headers, "Content-Type": "application/json"},
        data="{invalid-json",
        timeout=10,
    )
    assert r_bad_json.status_code == 400

    # Các trường sai định dạng / sai kiểu -> 422
    for bad_payload in (
        {},
        {"email_address": ""},
        {"email_address": "   "},
        {"email_address": "khong-phai-email"},
        {"email_address": "abc@"},
        {"email_address": "@domain.com"},
        {"email_address": 12345},
        {"email_address": _new_email(), "recipient_name": 999},
        {"email_address": _new_email(), "is_selected": "true"},
        {"email_address": _new_email(), "is_selected": 1},
    ):
        r = api.post(_rec_url(v1, subj_gv), headers=gv_headers, json=bad_payload, timeout=10)
        assert r.status_code == 422, f"payload={bad_payload} trả {r.status_code}: {r.text}"


# ---------------------------------------------------------------------------
# API 31: PUT /api/v1/subjects/{subject_id}/email-recipients/{email_id}
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api31_update_recipient_valid_conflict_cross_subject_and_rbac(
    api, v1, gv_headers, cluster5_env
):
    subj_gv = cluster5_env["subject_gv"]
    subj_empty = cluster5_env["subject_empty"]
    subj_other = cluster5_env["subject_other"]

    r1 = api.post(_rec_url(v1, subj_gv), headers=gv_headers, json={"email_address": _new_email("u1")}, timeout=10)
    r2 = api.post(_rec_url(v1, subj_gv), headers=gv_headers, json={"email_address": _new_email("u2")}, timeout=10)
    assert r1.status_code == 201 and r2.status_code == 201
    rec1, rec2 = r1.json(), r2.json()

    try:
        # Không token -> 401
        assert api.put(_rec_url(v1, subj_gv, rec1["email_id"]), json={"recipient_name": "X"}, timeout=10).status_code == 401

        # Giảng viên sửa môn người khác -> 403
        assert api.put(
            _rec_url(v1, subj_other, rec1["email_id"]),
            headers=gv_headers,
            json={"recipient_name": "Hack"},
            timeout=10,
        ).status_code == 403

        # email_id có thật nhưng gọi qua môn khác của cùng GV -> 404
        assert api.put(
            _rec_url(v1, subj_empty, rec1["email_id"]),
            headers=gv_headers,
            json={"recipient_name": "Chéo môn"},
            timeout=10,
        ).status_code == 404

        # Sửa email trùng với bản ghi khác đang hoạt động cùng môn -> 409
        r_dup = api.put(
            _rec_url(v1, subj_gv, rec1["email_id"]),
            headers=gv_headers,
            json={"email_address": rec2["email_address"]},
            timeout=10,
        )
        assert r_dup.status_code == 409

        # Email sai định dạng / is_selected sai kiểu -> 422
        assert api.put(
            _rec_url(v1, subj_gv, rec1["email_id"]),
            headers=gv_headers,
            json={"email_address": "bad-email"},
            timeout=10,
        ).status_code == 422
        assert api.put(
            _rec_url(v1, subj_gv, rec1["email_id"]),
            headers=gv_headers,
            json={"is_selected": "false"},
            timeout=10,
        ).status_code == 422

        # Sửa hợp lệ + cố nhét subject_id khác trong body (không được đổi môn)
        new_mail = _new_email("updated")
        r_ok = api.put(
            _rec_url(v1, subj_gv, rec1["email_id"]),
            headers=gv_headers,
            json={
                "email_address": new_mail,
                "recipient_name": "Tên Đã Cập Nhật",
                "is_selected": False,
                "subject_id": subj_empty,
            },
            timeout=10,
        )
        assert r_ok.status_code == 200, r_ok.text
        updated = r_ok.json()
        assert updated["email_address"] == new_mail
        assert updated["recipient_name"] == "Tên Đã Cập Nhật"
        assert updated["is_selected"] is False
        assert updated["subject_id"] == subj_gv
    finally:
        api.delete(_rec_url(v1, subj_gv, rec1["email_id"]), headers=gv_headers, timeout=10)
        api.delete(_rec_url(v1, subj_gv, rec2["email_id"]), headers=gv_headers, timeout=10)


# ---------------------------------------------------------------------------
# API 32: DELETE /api/v1/subjects/{subject_id}/email-recipients/{email_id}
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api32_delete_recipient_soft_delete_twice_cross_subject_and_sync_pull(
    api, v1, super_headers, gv_headers, cluster5_env
):
    subj_gv = cluster5_env["subject_gv"]
    subj_empty = cluster5_env["subject_empty"]
    subj_other = cluster5_env["subject_other"]

    # Lấy mốc latest_seq để kiểm tra xóa mềm đồng bộ sang /sync/pull
    r_status = api.get(f"{v1}/sync/status", headers=super_headers, timeout=10)
    assert r_status.status_code == 200
    cursor = r_status.json()["latest_seq"]

    email = _new_email("del")
    r_add = api.post(_rec_url(v1, subj_gv), headers=gv_headers, json={"email_address": email}, timeout=10)
    assert r_add.status_code == 201
    eid = r_add.json()["email_id"]

    # Không token -> 401
    assert api.delete(_rec_url(v1, subj_gv, eid), timeout=10).status_code == 401

    # Giảng viên xóa trên môn người khác -> 403
    assert api.delete(_rec_url(v1, subj_other, eid), headers=gv_headers, timeout=10).status_code == 403

    # Xóa chéo môn (email thuộc subj_gv nhưng gọi qua subj_empty) -> 404
    assert api.delete(_rec_url(v1, subj_empty, eid), headers=gv_headers, timeout=10).status_code == 404

    # Xóa hợp lệ -> 204
    r_del = api.delete(_rec_url(v1, subj_gv, eid), headers=gv_headers, timeout=10)
    assert r_del.status_code == 204

    # Xóa lần 2 & PUT lên bản ghi đã xóa -> 404
    assert api.delete(_rec_url(v1, subj_gv, eid), headers=gv_headers, timeout=10).status_code == 404
    assert api.put(
        _rec_url(v1, subj_gv, eid), headers=gv_headers, json={"recipient_name": "Sau xóa"}, timeout=10
    ).status_code == 404

    # Kiểm tra xóa mềm có đồng bộ deleted_at qua /sync/pull
    r_pull = api.get(
        f"{v1}/sync/pull", headers=super_headers, params={"after_seq": cursor, "limit": 500}, timeout=15
    )
    assert r_pull.status_code == 200
    rows = (r_pull.json().get("changes") or {}).get("email_recipients", [])
    matched = [row for row in rows if row.get("email_address") == email]
    assert matched and matched[-1].get("deleted_at") is not None


# ---------------------------------------------------------------------------
# API 33: POST /api/v1/subjects/{subject_id}/send-report
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api33_send_report_auth_rbac_no_recipients_and_date_validation(
    api, v1, super_headers, gv_headers, cluster5_env
):
    subj_empty = cluster5_env["subject_empty"]
    subj_other = cluster5_env["subject_other"]

    # Không token -> 401
    assert api.post(f"{v1}/subjects/{subj_empty}/send-report", json={}, timeout=10).status_code == 401

    # Môn không tồn tại -> 404
    assert api.post(
        f"{v1}/subjects/MH_NO_SUCH_SUBJECT/send-report", headers=super_headers, json={}, timeout=10
    ).status_code == 404

    # Giảng viên gửi báo cáo môn người khác -> 403
    assert api.post(
        f"{v1}/subjects/{subj_other}/send-report", headers=gv_headers, json={}, timeout=10
    ).status_code == 403

    # Môn chưa có người nhận nào được chọn -> 409 NO_RECIPIENTS
    r_norec = api.post(f"{v1}/subjects/{subj_empty}/send-report", headers=gv_headers, json={}, timeout=10)
    assert r_norec.status_code == 409 and _error_code(r_norec.json()) == "NO_RECIPIENTS"

    # Có email nhưng is_selected=False -> vẫn phải 409 NO_RECIPIENTS
    r_add = api.post(
        _rec_url(v1, subj_empty),
        headers=gv_headers,
        json={"email_address": _new_email("unsel"), "is_selected": False},
        timeout=10,
    )
    assert r_add.status_code == 201
    eid = r_add.json()["email_id"]
    try:
        r_still_norec = api.post(f"{v1}/subjects/{subj_empty}/send-report", headers=gv_headers, json={}, timeout=10)
        assert r_still_norec.status_code == 409 and _error_code(r_still_norec.json()) == "NO_RECIPIENTS"

        # Bật is_selected=True để test validate ngày & JSON hỏng
        assert api.put(
            _rec_url(v1, subj_empty, eid), headers=gv_headers, json={"is_selected": True}, timeout=10
        ).status_code == 200

        r_bad_json = api.post(
            f"{v1}/subjects/{subj_empty}/send-report",
            headers={**gv_headers, "Content-Type": "application/json"},
            data="{broken-json",
            timeout=10,
        )
        assert r_bad_json.status_code == 400
    finally:
        api.delete(_rec_url(v1, subj_empty, eid), headers=gv_headers, timeout=10)


@pytest.mark.api
def test_api33_send_report_multiple_recipients_and_verify_real_db_counts(
    api, v1, gv_headers, cluster5_env
):
    """
    Gửi báo cáo cho nhiều người nhận (2 selected, 1 unselected) và đối chiếu kết quả
    từ GET /jobs/{job_id} khớp 100% với dữ liệu thực tế (1 SV ghi danh, 2 lượt điểm danh).
    """
    subj_gv = cluster5_env["subject_gv"]
    created_ids = []
    try:
        sel_emails = [_new_email("multi1"), _new_email("multi2")]
        unsel_email = _new_email("multi_off")

        for em in sel_emails:
            r = api.post(
                _rec_url(v1, subj_gv),
                headers=gv_headers,
                json={"email_address": em, "is_selected": True},
                timeout=10,
            )
            assert r.status_code == 201
            created_ids.append(r.json()["email_id"])

        r_off = api.post(
            _rec_url(v1, subj_gv),
            headers=gv_headers,
            json={"email_address": unsel_email, "is_selected": False},
            timeout=10,
        )
        assert r_off.status_code == 201
        created_ids.append(r_off.json()["email_id"])

        # Gửi báo cáo toàn kỳ (không truyền date_from/date_to để tách riêng khỏi BUG-CL5-05)
        r_send = api.post(
            f"{v1}/subjects/{subj_gv}/send-report",
            headers=gv_headers,
            json={},
            timeout=15,
        )
        assert r_send.status_code == 202, r_send.text
        body = r_send.json()
        assert body.get("job_id") and body.get("status") == "queued"

        job_body = _poll_job_terminal(api, v1, gv_headers, body["job_id"])
        assert job_body.get("status") == "finished", f"Job không hoàn tất như kỳ vọng: {job_body}"

        res = job_body.get("result") or {}
        assert res.get("subject_id") == subj_gv
        assert res.get("recipient_count") == 2
        assert set(res.get("recipients") or []) == set(sel_emails)
        assert unsel_email not in (res.get("recipients") or [])
        assert res.get("total_enrollments") == 1
        assert res.get("total_checkins") == 2
    finally:
        for eid in created_ids:
            api.delete(_rec_url(v1, subj_gv, eid), headers=gv_headers, timeout=10)


@pytest.mark.api
def test_api33_send_report_when_subject_has_no_checkin_data(api, v1, gv_headers, cluster5_env):
    """Gửi báo cáo cho môn không có dữ liệu điểm danh -> 202, job finished với total_checkins == 0."""
    subj_empty = cluster5_env["subject_empty"]
    r_add = api.post(
        _rec_url(v1, subj_empty),
        headers=gv_headers,
        json={"email_address": _new_email("nodata"), "is_selected": True},
        timeout=10,
    )
    assert r_add.status_code == 201
    eid = r_add.json()["email_id"]

    try:
        # Gửi với body rỗng (không truyền date_from/date_to)
        r_send = api.post(f"{v1}/subjects/{subj_empty}/send-report", headers=gv_headers, timeout=15)
        assert r_send.status_code == 202, r_send.text
        job_id = r_send.json()["job_id"]

        job_body = _poll_job_terminal(api, v1, gv_headers, job_id)
        assert job_body.get("status") == "finished", f"Job lỗi: {job_body}"
        res = job_body.get("result") or {}
        assert res.get("total_checkins") == 0
        assert res.get("recipient_count") == 1
    finally:
        api.delete(_rec_url(v1, subj_empty, eid), headers=gv_headers, timeout=10)


# ---------------------------------------------------------------------------
# API 34: GET /api/v1/jobs/{job_id}
# ---------------------------------------------------------------------------

@pytest.mark.api
def test_api34_get_job_requires_auth_and_rejects_unknown_job_id(api, v1, gv_headers):
    # Không token & token sai -> 401
    assert api.get(f"{v1}/jobs/non-existent-job-cl5", timeout=10).status_code == 401
    assert api.get(
        f"{v1}/jobs/non-existent-job-cl5",
        headers={"Authorization": "Bearer bad.token.here"},
        timeout=10,
    ).status_code == 401

    # Job ID không tồn tại -> 404 chuẩn JSON JOB_NOT_FOUND
    r_404 = api.get(f"{v1}/jobs/job-khong-ton-tai-{uuid.uuid4().hex[:8]}", headers=gv_headers, timeout=10)
    assert r_404.status_code == 404
    assert _error_code(r_404.json()) == "JOB_NOT_FOUND"


# ============================================================================
# PHẦN 3: PHÁT HIỆN BUG THẬT TRÊN SOURCE HIỆN TẠI (CỤM 5 – MỞ RỘNG)
# ============================================================================

@pytest.mark.api
def test_bug_cl5_01_lecturer_cannot_access_other_users_job_idor(
    api, v1, super_headers, gv_headers, cluster5_env
):
    """
    [BUG-CL5-01] Bảo mật phân quyền Job (IDOR):
    Super Admin gửi báo cáo trên môn KHÔNG thuộc Giảng viên; Giảng viên dùng job_id đó
    gọi GET /api/v1/jobs/{job_id} PHẢI bị chặn 403/404, không được xem kết quả & email môn người khác.
    """
    subj_other = cluster5_env["subject_other"]
    r_add = api.post(
        _rec_url(v1, subj_other),
        headers=super_headers,
        json={"email_address": _new_email("secret"), "is_selected": True},
        timeout=10,
    )
    assert r_add.status_code == 201
    eid = r_add.json()["email_id"]

    try:
        r_send = api.post(f"{v1}/subjects/{subj_other}/send-report", headers=super_headers, json={}, timeout=15)
        assert r_send.status_code == 202
        foreign_job_id = r_send.json()["job_id"]
        _poll_job_terminal(api, v1, super_headers, foreign_job_id)

        r_idor = api.get(f"{v1}/jobs/{foreign_job_id}", headers=gv_headers, timeout=10)
        assert r_idor.status_code in (403, 404), (
            f"[BUG-CL5-01 PHÁT HIỆN - IDOR] Giảng viên truy cập được GET /jobs/{foreign_job_id} "
            f"của Super Admin (môn '{subj_other}'), trả HTTP {r_idor.status_code} và lộ kết quả: {r_idor.text[:200]}"
        )
    finally:
        api.delete(_rec_url(v1, subj_other, eid), headers=super_headers, timeout=10)


def test_bug_cl5_02_smtp_auth_failure_should_fail_job_not_swallow_exception(monkeypatch):
    """
    [BUG-CL5-02] Khi SMTP sai username/password hoặc timeout, send_attendance_report_task
    nên ném exception để RQ chuyển job sang trạng thái 'failed' thay vì nuốt lỗi rồi báo 'finished'.
    """
    tasks = _build_mock_report_env(monkeypatch, recipients=["u@example.com"])
    monkeypatch.setenv("SMTP_USERNAME", "bad_user")
    monkeypatch.setenv("SMTP_PASSWORD", "bad_pass")
    monkeypatch.setenv("MAIL_FROM", "noreply@test.local")

    fake_smtp = MagicMock()
    fake_smtp.__enter__.return_value = fake_smtp
    fake_smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Auth failed")

    with patch.object(tasks.smtplib, "SMTP", return_value=fake_smtp):
        raised = False
        res = None
        try:
            res = tasks.send_attendance_report_task("MH_UNIT_01")
        except Exception:
            raised = True

    assert raised, (
        f"[BUG-CL5-02 PHÁT HIỆN] send_attendance_report_task nuốt lỗi SMTP và return dict ({res}), "
        "khiến RQ đánh dấu Job là 'finished' thay vì 'failed'!"
    )


def test_bug_cl5_03_report_email_should_include_csv_attachment(monkeypatch):
    """
    [BUG-CL5-03] Nội dung email báo cáo hiện chỉ gửi 3 dòng text tóm tắt,
    CHƯA đính kèm file báo cáo CSV chi tiết từng sinh viên.
    """
    tasks = _build_mock_report_env(monkeypatch, recipients=["report@example.com"])
    monkeypatch.setenv("SMTP_USERNAME", "mailer@test.local")
    monkeypatch.setenv("SMTP_PASSWORD", "secret-pass")
    monkeypatch.setenv("MAIL_FROM", "noreply@test.local")

    sent_messages = []
    fake_smtp = MagicMock()
    fake_smtp.__enter__.return_value = fake_smtp
    fake_smtp.send_message.side_effect = lambda msg: sent_messages.append(msg)

    with patch.object(tasks.smtplib, "SMTP", return_value=fake_smtp):
        tasks.send_attendance_report_task("MH_UNIT_01")

    assert len(sent_messages) == 1
    attachments = list(sent_messages[0].iter_attachments())
    assert len(attachments) >= 1, (
        "[BUG-CL5-03 PHÁT HIỆN] Email báo cáo điểm danh không có file đính kèm (CSV/Excel); "
        "hiện chỉ gửi 3 dòng văn bản tóm tắt."
    )


def test_bug_cl5_04_redis_down_on_get_job_should_return_503_not_404():
    """
    [BUG-CL5-04] Khi Redis ngừng hoạt động (ConnectionError), GET /api/v1/jobs/{job_id}
    phải trả 503 Service Unavailable thay vì trả nhầm 404 JOB_FETCH_ERROR.
    """
    from flask import Flask
    from app import routes

    test_app = Flask(__name__)
    test_app.register_blueprint(routes.api_bp, url_prefix="/api/v1")

    fake_admin = SimpleNamespace(admin_id="SADM_001", role="SUPER_ADMIN")
    admin_query = MagicMock()
    admin_query.filter_by.return_value.first.return_value = fake_admin

    with (
        patch("app.auth.extract_bearer_token", return_value="fake-token"),
        patch(
            "app.auth.decode_jwt_token",
            return_value={"sub": "SADM_001", "role": "SUPER_ADMIN", "jti": "jti-1"},
        ),
        patch("app.models.Admin", SimpleNamespace(query=admin_query)),
        patch.object(routes, "_get_redis_conn", return_value=object()),
        patch.object(routes.Job, "fetch", side_effect=ConnectionError("Redis connection refused")),
    ):
        resp = test_app.test_client().get(
            "/api/v1/jobs/any-job-id",
            headers={"Authorization": "Bearer fake-token"},
        )

    assert resp.status_code == 503, (
        f"[BUG-CL5-04 PHÁT HIỆN] Khi Redis mất kết nối, GET /jobs/{{job_id}} trả nhầm HTTP {resp.status_code} "
        f"({resp.get_json()}) thay vì 503 Service Unavailable!"
    )


@pytest.mark.api
def test_bug_cl5_05_send_report_with_date_filter_should_not_crash_500(api, v1, gv_headers, cluster5_env):
    """
    [BUG-CL5-05 - CRITICAL] POST /subjects/{id}/send-report khi truyền date_from / date_to
    (dù hợp lệ hay sai định dạng) đều bị crash 500 INTERNAL_SERVER_ERROR vì server/app/routes.py
    quên import `date` (from datetime import date) nhưng dòng 2245 gọi `date.fromisoformat(...)`!
    """
    subj_gv = cluster5_env["subject_gv"]
    r_add = api.post(
        _rec_url(v1, subj_gv),
        headers=gv_headers,
        json={"email_address": _new_email("datebug"), "is_selected": True},
        timeout=10,
    )
    assert r_add.status_code == 201
    eid = r_add.json()["email_id"]

    try:
        r_valid_dates = api.post(
            f"{v1}/subjects/{subj_gv}/send-report",
            headers=gv_headers,
            json={"date_from": "2026-12-10", "date_to": "2026-12-11"},
            timeout=10,
        )
        r_invalid_date = api.post(
            f"{v1}/subjects/{subj_gv}/send-report",
            headers=gv_headers,
            json={"date_from": "2026/12/01"},
            timeout=10,
        )
        assert r_valid_dates.status_code == 202 and r_invalid_date.status_code == 422, (
            f"[BUG-CL5-05 PHÁT HIỆN - CRITICAL] Truyền date_from/date_to vào POST /send-report bị crash 500 "
            f"(valid_dates={r_valid_dates.status_code}, invalid_date={r_invalid_date.status_code}) "
            f"do routes.py thiếu `from datetime import date`!"
        )
    finally:
        api.delete(_rec_url(v1, subj_gv, eid), headers=gv_headers, timeout=10)
