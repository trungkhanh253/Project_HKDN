"""
Bộ kiểm thử hồi quy cho 5 bug QA Tuần 10 đợt 2 (ngày 30/12/2026):
- BUG-API-01: Chặn lưu lịch qua đêm ngoài khung 18:00..06:00 khi tạo/sửa môn học, giữ nguyên lịch cũ.
- BUG-API-02: Khi khóa tài khoản giảng viên (is_active=false), token cũ mất hiệu lực ngay (401 ACCOUNT_DISABLED) ở GET /auth/me, GET /subjects, PUT /admins/{id}, POST /auth/refresh, GET /checkins.
- BUG-API-03: POST /auth/forgot-password và POST /auth/password-reset/request từ chối email sai định dạng (422 VALIDATION_ERROR), email đúng định dạng nhưng không tồn tại vẫn trả 200.
- BUG-API-04: GET /sync/pull?limit=501 trả 400 và GET /audit-events?limit=501 trả 422.
- BUG-API-05: POST /subjects/{id}/sessions/{sid}/local-imports với source_kind lạ trả 422 (nêu rõ source_kind không hợp lệ), sai source_actor vẫn trả 403 SOURCE_FORBIDDEN.
"""
from datetime import datetime, timedelta
from itertools import count
from uuid import uuid4

import fakeredis
import pytest
from sqlalchemy import ColumnDefault, event

from app import create_app, db, routes
from app.auth import hash_password
from app.collaboration_models import (
    CollaborationReceipt,
    LocalAttendanceImport,
)
from app.models import (
    Admin,
    AttendanceSession,
    AuditEvent,
    CheckinHistory,
    EmailRecipient,
    Enrollment,
    SessionResult,
    SessionResultEvent,
    SessionRoster,
    SessionStateEvent,
    Student,
    StudentAccount,
    Subject,
)
from app.services import token_revocation_service

API = "/api/v1"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "qa_round2.db"))
    monkeypatch.setenv("SECRET_KEY", "test-secret-week10-qa-round2-32chars")
    monkeypatch.setenv("REQUIRE_ADMIN_FACE_ENROLLED", "false")
    cache = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(token_revocation_service, "_get_redis_client", lambda: cache)
    monkeypatch.setattr(routes, "_get_redis_conn", lambda: cache)

    app = create_app()
    app.testing = True
    seq = count(1)

    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def _advisory(connection, _):
            connection.create_function("pg_advisory_xact_lock", 1, lambda _: 1)
            connection.create_function("hashtextextended", 2, lambda k, s: 1)

        tables = (
            Admin,
            Student,
            Subject,
            Enrollment,
            EmailRecipient,
            StudentAccount,
            AuditEvent,
            CheckinHistory,
            AttendanceSession,
            SessionRoster,
            SessionStateEvent,
            SessionResult,
            SessionResultEvent,
            CollaborationReceipt,
            LocalAttendanceImport,
        )
        for model in tables:
            if "seq" in model.__table__.c:
                col = model.__table__.c.seq
                monkeypatch.setattr(col, "server_default", None)
                monkeypatch.setattr(col, "default", ColumnDefault(lambda: next(seq)))
            model.__table__.create(db.engine)

        db.session.add_all([
            Admin(
                admin_id="SUPER_QA",
                role="SUPER_ADMIN",
                email="super@qa.example",
                full_name="Super QA",
                password=hash_password("pass123456"),
                is_active=True,
            ),
            Admin(
                admin_id="GV_QA",
                role="ADMIN",
                email="gv@qa.example",
                full_name="Giang Vien QA",
                password=hash_password("pass123456"),
                is_active=True,
            ),
            Student(
                student_id="SV_QA_01",
                full_name="Nguyen Van QA",
                email="sv01@qa.example",
            ),
            Subject(
                subject_id="MH_QA_01",
                subject_name="Mon Hoc QA",
                instructor_id="GV_QA",
                time_slot="Thứ 3 - 08:00 đến 10:00",
                semester_start_date="2026-09-01",
                semester_end_date="2027-01-31",
            ),
        ])
        db.session.flush()
        db.session.add(
            Enrollment(
                student_id="SV_QA_01",
                subject_id="MH_QA_01",
                enrollment_status="Enrolled",
            )
        )
        db.session.commit()

    client = app.test_client()

    def login(email):
        r = client.post(f"{API}/auth/login", json={"email": email, "password": "pass123456"})
        assert r.status_code == 200, r.get_json()
        body = r.get_json()
        return {"Authorization": f"Bearer {body['access_token']}"}, body["refresh_token"]

    super_hdr, super_refresh = login("super@qa.example")
    gv_hdr, gv_refresh = login("gv@qa.example")

    yield {
        "app": app,
        "client": client,
        "super_hdr": super_hdr,
        "super_refresh": super_refresh,
        "gv_hdr": gv_hdr,
        "gv_refresh": gv_refresh,
    }
    cache.close()


# ---------------------------------------------------------------------------
# BUG-API-01: Chặn lưu lịch qua đêm ngoài khung 18:00..06:00
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_slot",
    [
        "Thứ 3 - 17:59 đến 05:00",
        "Thứ 3 - 22:00 đến 06:01",
        "Thứ 2, Thứ 4 - 17:30 đến 02:00",
        "Thứ 3 - 09:00 đến 09:00",
    ],
)
def test_bug_api_01_rejects_out_of_window_overnight_time_slot(env, bad_slot):
    c = env["client"]
    hdr = env["super_hdr"]

    # PUT sửa môn -> 422 và giữ nguyên lịch cũ
    r_put = c.put(f"{API}/subjects/MH_QA_01", headers=hdr, json={"time_slot": bad_slot})
    assert r_put.status_code == 422, r_put.get_json()
    err = r_put.get_json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    if "09:00 đến 09:00" not in bad_slot:
        assert "18:00" in err["message"] and "06:00" in err["message"]

    # Lịch cũ giữ nguyên và attendance-summary vẫn hoạt động 200
    r_get = c.get(f"{API}/subjects/MH_QA_01", headers=hdr)
    assert r_get.status_code == 200
    assert r_get.get_json()["subject"]["time_slot"] == "Thứ 3 - 08:00 đến 10:00"

    r_sum = c.get(f"{API}/subjects/MH_QA_01/attendance-summary", headers=hdr)
    assert r_sum.status_code == 200, r_sum.get_json()

    # POST tạo môn mới với lịch ngoài khung -> cũng bị chặn 422
    r_post = c.post(
        f"{API}/subjects",
        headers=hdr,
        json={
            "subject_id": f"MH_BAD_{uuid4().hex[:6]}",
            "subject_name": "Mon Qua Dem Sai",
            "instructor_id": "GV_QA",
            "time_slot": bad_slot,
            "semester_start_date": "2026-09-01",
            "semester_end_date": "2027-01-31",
        },
    )
    assert r_post.status_code == 422


def test_bug_api_01_allows_valid_overnight_18_to_06_and_summary_works(env):
    c = env["client"]
    hdr = env["super_hdr"]

    r_put = c.put(
        f"{API}/subjects/MH_QA_01",
        headers=hdr,
        json={"time_slot": "Thứ 3 - 18:00 đến 06:00"},
    )
    assert r_put.status_code == 200, r_put.get_json()
    assert r_put.get_json()["time_slot"] == "Thứ 3 - 18:00 đến 06:00"

    r_sum = c.get(f"{API}/subjects/MH_QA_01/attendance-summary", headers=hdr)
    assert r_sum.status_code == 200, r_sum.get_json()


# ---------------------------------------------------------------------------
# BUG-API-02: Khóa tài khoản giảng viên -> token cũ vô hiệu ngay lập tức
# ---------------------------------------------------------------------------

def test_bug_api_02_disabled_admin_old_token_revoked_immediately(env):
    c = env["client"]
    super_hdr = env["super_hdr"]
    gv_hdr = env["gv_hdr"]
    gv_refresh = env["gv_refresh"]

    # Trước khi khóa: token hoạt động bình thường
    assert c.get(f"{API}/auth/me", headers=gv_hdr).status_code == 200
    assert c.get(f"{API}/subjects", headers=gv_hdr).status_code == 200
    assert c.get(f"{API}/checkins", headers=gv_hdr).status_code == 200

    # SUPER_ADMIN khóa tài khoản giảng viên
    r_disable = c.put(f"{API}/admins/GV_QA", headers=super_hdr, json={"is_active": False})
    assert r_disable.status_code == 200, r_disable.get_json()
    assert r_disable.get_json()["admin"]["is_active"] is False

    # Token cũ phải bị chặn 401 ACCOUNT_DISABLED ngay lập tức trên TẤT CẢ các API
    for method, path, body in (
        ("GET", f"{API}/auth/me", None),
        ("GET", f"{API}/subjects", None),
        ("PUT", f"{API}/admins/GV_QA", {"full_name": "Thu Doi Ten"}),
        ("GET", f"{API}/checkins", None),
        ("GET", f"{API}/subjects/MH_QA_01/attendance-summary", None),
        ("GET", f"{API}/students", None),
    ):
        resp = c.open(path, method=method, headers=gv_hdr, json=body)
        assert resp.status_code == 401, f"{method} {path} trả {resp.status_code}: {resp.get_json()}"
        assert resp.get_json()["error"]["code"] == "ACCOUNT_DISABLED"

    # Refresh token cũ cũng không thể đổi sang access token mới
    r_ref = c.post(f"{API}/auth/refresh", json={"refresh_token": gv_refresh})
    assert r_ref.status_code == 401
    assert r_ref.get_json()["error"]["code"] == "ACCOUNT_DISABLED"

    # Đăng nhập lại -> 403 ACCOUNT_DISABLED
    r_login = c.post(f"{API}/auth/login", json={"email": "gv@qa.example", "password": "pass123456"})
    assert r_login.status_code == 403
    assert r_login.get_json()["error"]["code"] == "ACCOUNT_DISABLED"


# ---------------------------------------------------------------------------
# BUG-API-03: Quên mật khẩu từ chối email sai định dạng (422)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/auth/forgot-password", "/auth/password-reset/request"])
def test_bug_api_03_forgot_password_validates_email_format(env, path, monkeypatch):
    c = env["client"]
    monkeypatch.setattr(routes, "create_password_reset_token", lambda email: None)

    for bad_email in ("sai-dinh-dang", "abc@", "@domain.com", "a..b@domain.com"):
        r_bad = c.post(f"{API}{path}", json={"email": bad_email})
        assert r_bad.status_code == 422, f"{path} với {bad_email} trả {r_bad.status_code}"
        assert r_bad.get_json()["error"]["code"] == "VALIDATION_ERROR"

    # Email đúng định dạng nhưng không tồn tại -> vẫn trả 200 (không lộ tồn tại email)
    r_ok = c.post(f"{API}{path}", json={"email": "khong-ton-tai@example.com"})
    assert r_ok.status_code == 200


# ---------------------------------------------------------------------------
# BUG-API-04: limit > 500 bị từ chối (400 cho /sync/pull, 422 cho /audit-events)
# ---------------------------------------------------------------------------

def test_bug_api_04_limit_over_500_rejected(env):
    c = env["client"]
    super_hdr = env["super_hdr"]

    # GET & POST /sync/pull với limit=501 -> 400
    r_sync_get = c.get(f"{API}/sync/pull?limit=501", headers=super_hdr)
    assert r_sync_get.status_code == 400, r_sync_get.get_json()
    assert r_sync_get.get_json()["error"]["code"] == "INVALID_PARAMS"

    r_sync_post = c.post(f"{API}/sync/pull", headers=super_hdr, json={"after_seq": 0, "limit": 501})
    assert r_sync_post.status_code == 400
    assert r_sync_post.get_json()["error"]["code"] == "INVALID_PARAMS"

    # limit=500 hợp lệ -> 200
    r_sync_ok = c.get(f"{API}/sync/pull?limit=500", headers=super_hdr)
    assert r_sync_ok.status_code == 200

    # GET /audit-events với limit=501 -> 422
    r_audit_bad = c.get(f"{API}/audit-events?limit=501", headers=super_hdr)
    assert r_audit_bad.status_code == 422, r_audit_bad.get_json()
    assert r_audit_bad.get_json()["error"]["code"] == "VALIDATION_ERROR"

    # limit=500 hợp lệ -> 200
    r_audit_ok = c.get(f"{API}/audit-events?limit=500", headers=super_hdr)
    assert r_audit_ok.status_code == 200


# ---------------------------------------------------------------------------
# BUG-API-05: local-imports với source_kind lạ -> 422 nêu rõ source_kind
# ---------------------------------------------------------------------------

def test_bug_api_05_local_imports_invalid_source_kind_returns_422(env):
    app = env["app"]
    c = env["client"]
    gv_hdr = env["gv_hdr"]

    now = datetime.utcnow()
    sid = str(uuid4())
    with app.app_context():
        db.session.add(
            AttendanceSession(
                session_id=sid,
                subject_id="MH_QA_01",
                title="Buoi Hoc QA",
                starts_at=now - timedelta(minutes=10),
                ends_at=now + timedelta(minutes=50),
                state="OPEN",
                version=1,
                created_by="GV_QA",
                opened_at=now - timedelta(minutes=10),
            )
        )
        db.session.add(SessionRoster(session_id=sid, student_id="SV_QA_01"))
        db.session.commit()

    captured_iso = (now - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # source_actor đúng email giảng viên nhưng source_kind="QA" -> 422 VALIDATION_ERROR nêu rõ source_kind
    r_bad_kind = c.post(
        f"{API}/subjects/MH_QA_01/sessions/{sid}/local-imports",
        headers=gv_hdr,
        json={
            "event_id": str(uuid4()),
            "expected_session_version": 1,
            "records": [
                {
                    "source_event_id": str(uuid4()),
                    "student_id": "SV_QA_01",
                    "source_actor": "gv@qa.example",
                    "source_kind": "QA",
                    "captured_at": captured_iso,
                }
            ],
        },
    )
    assert r_bad_kind.status_code == 422, r_bad_kind.get_json()
    err = r_bad_kind.get_json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert "source_kind" in err["message"]

    # Không lưu dữ liệu nào
    with app.app_context():
        assert LocalAttendanceImport.query.count() == 0
        assert SessionResult.query.count() == 0

    # source_kind hợp lệ nhưng source_actor khác giảng viên -> vẫn 403 SOURCE_FORBIDDEN
    r_wrong_actor = c.post(
        f"{API}/subjects/MH_QA_01/sessions/{sid}/local-imports",
        headers=gv_hdr,
        json={
            "event_id": str(uuid4()),
            "expected_session_version": 1,
            "records": [
                {
                    "source_event_id": str(uuid4()),
                    "student_id": "SV_QA_01",
                    "source_actor": "nguoi-khac@qa.example",
                    "source_kind": "GROUP_FACE",
                    "captured_at": captured_iso,
                }
            ],
        },
    )
    assert r_wrong_actor.status_code == 403
    assert r_wrong_actor.get_json()["error"]["code"] == "SOURCE_FORBIDDEN"
