"""Unit & E2E tests cho quên mật khẩu sinh viên và cờ must_change_password."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import time
import uuid

import pytest

from app.auth import create_jwt_token, hash_password, hash_password_sha256, verify_password
from app.models import Admin, Student, StudentAccount
from app.services import password_reset_service as prs


# ---------------------------------------------------------------------------
# Unit tests (chạy độc lập không cần DB)
# ---------------------------------------------------------------------------

def test_find_active_reset_target_handles_conflict_and_locked(monkeypatch):
    active_admin = SimpleNamespace(admin_id="adm-1", email="a@edu.vn", is_active=True, deleted_at=None)
    active_student = SimpleNamespace(account_id="acc-1", email="s@edu.vn", deleted_at=None)

    def mock_queries(admin_obj, student_obj):
        admin_q = MagicMock()
        admin_q.filter.return_value.first.return_value = admin_obj
        monkeypatch.setattr(
            prs,
            "Admin",
            SimpleNamespace(
                email=Admin.email,
                deleted_at=Admin.deleted_at,
                is_active=Admin.is_active,
                query=admin_q,
            ),
        )

        student_q = MagicMock()
        student_q.join.return_value.filter.return_value.first.return_value = student_obj
        monkeypatch.setattr(
            prs,
            "StudentAccount",
            SimpleNamespace(
                student_id=StudentAccount.student_id,
                email=StudentAccount.email,
                deleted_at=StudentAccount.deleted_at,
                query=student_q,
            ),
        )

    mock_queries(None, active_student)
    assert prs._find_active_reset_target("S@EDU.VN") == ("student", active_student)

    mock_queries(active_admin, None)
    assert prs._find_active_reset_target("a@edu.vn") == ("admin", active_admin)

    mock_queries(active_admin, active_student)
    assert prs._find_active_reset_target("dup@edu.vn") is None

    mock_queries(None, None)
    assert prs._find_active_reset_target("locked@edu.vn") is None


def test_student_password_reset_token_lifecycle(monkeypatch):
    student_acc = SimpleNamespace(
        account_id="acc-1",
        student_id="SV001",
        email="sv001@edu.vn",
        password=hash_password("oldpass123"),
        reset_token=None,
        expire_at=None,
        must_change_password=True,
        deleted_at=None,
    )

    monkeypatch.setattr(
        prs,
        "_find_active_reset_target",
        lambda email: ("student", student_acc) if email.strip().lower() == "sv001@edu.vn" else None,
    )
    commit_mock = MagicMock()
    monkeypatch.setattr(prs.db.session, "commit", commit_mock)

    token = prs.create_password_reset_token("sv001@edu.vn")
    assert token is not None
    assert student_acc.reset_token == prs._hash_token(token)
    assert student_acc.expire_at > int(time.time() * 1000)

    assert prs.is_reset_token_valid("sv001@edu.vn", token) is True
    assert prs.is_reset_token_valid("sv001@edu.vn", "wrong-token") is False

    saved_expire = student_acc.expire_at
    student_acc.expire_at = int(time.time() * 1000) - 1000
    assert prs.is_reset_token_valid("sv001@edu.vn", token) is False
    student_acc.expire_at = saved_expire

    def fake_query(model):
        assert model is StudentAccount
        q = MagicMock()

        def fake_update(values, synchronize_session=False):
            if not student_acc.reset_token or student_acc.expire_at is None:
                return 0
            if student_acc.expire_at < int(time.time() * 1000):
                return 0
            student_acc.password = values[StudentAccount.password]
            student_acc.must_change_password = values[StudentAccount.must_change_password]
            student_acc.reset_token = values[StudentAccount.reset_token]
            student_acc.expire_at = values[StudentAccount.expire_at]
            return 1

        q.filter.return_value.update.side_effect = fake_update
        return q

    monkeypatch.setattr(prs.db.session, "query", fake_query)

    assert prs.reset_password("sv001@edu.vn", token, "NewPass@2026") is True
    assert verify_password("NewPass@2026", student_acc.password) is True
    assert student_acc.password.startswith("pbkdf2_sha256$")
    assert student_acc.must_change_password is False
    assert student_acc.reset_token is None
    assert student_acc.expire_at is None

    assert prs.reset_password("sv001@edu.vn", token, "AnotherPass@2026") is False


def test_student_account_to_dict_includes_must_change_password():
    student = SimpleNamespace(full_name="Nguyen Van A")
    acc_default = StudentAccount(
        account_id="a1",
        student_id="SV01",
        email="sv01@edu.vn",
        password="h",
        must_change_password=False,
        student=student,
    )
    assert acc_default.to_dict()["must_change_password"] is False

    acc_temp = StudentAccount(
        account_id="a2",
        student_id="SV02",
        email="sv02@edu.vn",
        password="h",
        must_change_password=True,
        student=student,
    )
    assert acc_temp.to_dict()["must_change_password"] is True


# ---------------------------------------------------------------------------
# E2E tests trên Flask app + PostgreSQL thật (chạy trong Docker)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def e2e_app():
    pytest.importorskip("cv2")
    from app import create_app

    app = create_app()
    app.config["TESTING"] = True
    return app


def _new_suffix() -> str:
    return uuid.uuid4().hex[:8].upper()


def test_e2e_student_password_reset_success_wrong_code_and_reuse_blocked(e2e_app):
    from app import db, routes

    sid = f"SV_RST_{_new_suffix()}"
    email = f"{sid.lower()}@ut.edu.vn"

    with e2e_app.app_context():
        db.session.add(Student(student_id=sid, full_name="SV Reset Test", email=email))
        db.session.add(
            StudentAccount(
                student_id=sid,
                email=email,
                password=hash_password("01012000"),
                must_change_password=True,
            )
        )
        db.session.commit()

        client = e2e_app.test_client()
        try:
            captured = {}
            with patch.object(
                routes,
                "send_password_reset_email",
                side_effect=lambda e, t: captured.update(email=e, token=t),
            ):
                req_res = client.post("/api/v1/auth/password-reset/request", json={"email": email})
                assert req_res.status_code == 200
                assert "message" in req_res.get_json()

            token = captured.get("token")
            assert token and token not in req_res.get_data(as_text=True)

            bad_res = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": email, "code": "wrong-code-123", "password": "NewPass@2026"},
            )
            assert bad_res.status_code == 400
            assert bad_res.get_json()["error"]["code"] == "INVALID_RESET_TOKEN"

            ok_res = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": email, "code": token, "password": "NewPass@2026"},
            )
            assert ok_res.status_code == 200

            old_login = client.post("/api/v1/auth/login", json={"email": email, "password": "01012000"})
            assert old_login.status_code == 401

            new_login = client.post("/api/v1/auth/login", json={"email": email, "password": "NewPass@2026"})
            assert new_login.status_code == 200
            assert new_login.get_json()["student"]["must_change_password"] is False

            reuse_res = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": email, "code": token, "password": "AnotherPass@2026"},
            )
            assert reuse_res.status_code == 400
            assert reuse_res.get_json()["error"]["code"] == "INVALID_RESET_TOKEN"
        finally:
            StudentAccount.query.filter_by(student_id=sid).delete()
            Student.query.filter_by(student_id=sid).delete()
            db.session.commit()


def test_e2e_student_password_reset_expired_token(e2e_app):
    from app import db, routes

    sid = f"SV_EXP_{_new_suffix()}"
    email = f"{sid.lower()}@ut.edu.vn"

    with e2e_app.app_context():
        db.session.add(Student(student_id=sid, full_name="SV Expired Test", email=email))
        db.session.add(
            StudentAccount(
                student_id=sid,
                email=email,
                password=hash_password("01012000"),
                must_change_password=False,
            )
        )
        db.session.commit()

        client = e2e_app.test_client()
        try:
            captured = {}
            with patch.object(
                routes,
                "send_password_reset_email",
                side_effect=lambda e, t: captured.update(email=e, token=t),
            ):
                assert client.post("/api/v1/auth/password-reset/request", json={"email": email}).status_code == 200

            acc = StudentAccount.query.filter_by(student_id=sid).first()
            acc.expire_at = int(time.time() * 1000) - 5000
            db.session.commit()

            res = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": email, "code": captured["token"], "password": "NewPass@2026"},
            )
            assert res.status_code == 400
            assert res.get_json()["error"]["code"] == "INVALID_RESET_TOKEN"
        finally:
            StudentAccount.query.filter_by(student_id=sid).delete()
            Student.query.filter_by(student_id=sid).delete()
            db.session.commit()


def test_e2e_locked_student_and_locked_admin_cannot_reset(e2e_app):
    from app import db, routes

    suf = _new_suffix()
    sid = f"SV_LOCK_{suf}"
    sv_email = f"{sid.lower()}@ut.edu.vn"
    adm_id = f"ADM_LOCK_{suf}"
    adm_email = f"{adm_id.lower()}@ut.edu.vn"

    with e2e_app.app_context():
        db.session.add(Student(student_id=sid, full_name="SV Locked", email=sv_email))
        db.session.add(
            StudentAccount(
                student_id=sid,
                email=sv_email,
                password=hash_password("01012000"),
                reset_token=prs._hash_token("stale-token"),
                expire_at=int(time.time() * 1000) + 60000,
                deleted_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        db.session.add(
            Admin(
                admin_id=adm_id,
                email=adm_email,
                password=hash_password_sha256("admin123"),
                full_name="Admin Locked",
                role="ADMIN",
                is_active=False,
                reset_token=prs._hash_token("stale-admin-token"),
                expire_at=int(time.time() * 1000) + 60000,
            )
        )
        db.session.commit()

        client = e2e_app.test_client()
        try:
            with patch.object(routes, "send_password_reset_email") as send_mock:
                r_sv = client.post("/api/v1/auth/password-reset/request", json={"email": sv_email})
                r_adm = client.post("/api/v1/auth/password-reset/request", json={"email": adm_email})
                assert r_sv.status_code == 200
                assert r_adm.status_code == 200
                send_mock.assert_not_called()

            c_sv = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": sv_email, "code": "stale-token", "password": "NewPass@2026"},
            )
            assert c_sv.status_code == 400 and c_sv.get_json()["error"]["code"] == "INVALID_RESET_TOKEN"

            c_adm = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": adm_email, "code": "stale-admin-token", "password": "NewPass@2026"},
            )
            assert c_adm.status_code == 400 and c_adm.get_json()["error"]["code"] == "INVALID_RESET_TOKEN"
        finally:
            StudentAccount.query.filter_by(student_id=sid).delete()
            Student.query.filter_by(student_id=sid).delete()
            Admin.query.filter_by(admin_id=adm_id).delete()
            db.session.commit()


def test_e2e_duplicate_email_between_admin_and_student_not_auto_selected(e2e_app):
    from app import db, routes

    suf = _new_suffix()
    sid = f"SV_DUP_{suf}"
    adm_id = f"ADM_DUP_{suf}"
    shared_email = f"dup_{suf.lower()}@ut.edu.vn"

    with e2e_app.app_context():
        db.session.add(Student(student_id=sid, full_name="SV Dup", email=shared_email))
        db.session.add(
            StudentAccount(
                student_id=sid,
                email=shared_email,
                password=hash_password("01012000"),
                reset_token=prs._hash_token("dup-token"),
                expire_at=int(time.time() * 1000) + 60000,
            )
        )
        db.session.add(
            Admin(
                admin_id=adm_id,
                email=shared_email,
                password=hash_password_sha256("admin123"),
                full_name="Admin Dup",
                role="ADMIN",
                is_active=True,
            )
        )
        db.session.commit()

        client = e2e_app.test_client()
        try:
            with patch.object(routes, "send_password_reset_email") as send_mock:
                res = client.post("/api/v1/auth/password-reset/request", json={"email": shared_email})
                assert res.status_code == 200
                send_mock.assert_not_called()

            conf = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": shared_email, "code": "dup-token", "password": "NewPass@2026"},
            )
            assert conf.status_code == 400
            assert conf.get_json()["error"]["code"] == "INVALID_RESET_TOKEN"
        finally:
            StudentAccount.query.filter_by(student_id=sid).delete()
            Student.query.filter_by(student_id=sid).delete()
            Admin.query.filter_by(admin_id=adm_id).delete()
            db.session.commit()


def test_e2e_must_change_password_flow_login_me_and_change_password(e2e_app):
    from app import db

    sid = f"SV_MCP_{_new_suffix()}"
    email = f"{sid.lower()}@ut.edu.vn"

    with e2e_app.app_context():
        db.session.add(Student(student_id=sid, full_name="SV First Login", email=email))
        db.session.add(
            StudentAccount(
                student_id=sid,
                email=email,
                password=hash_password("TempPass@1"),
                must_change_password=True,
            )
        )
        db.session.commit()

        client = e2e_app.test_client()
        try:
            login_res = client.post("/api/v1/auth/login", json={"email": email, "password": "TempPass@1"})
            assert login_res.status_code == 200
            assert login_res.get_json()["student"]["must_change_password"] is True
            token = login_res.get_json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            me_res = client.get("/api/v1/student/me", headers=headers)
            assert me_res.status_code == 200
            assert me_res.get_json()["student"]["must_change_password"] is True

            wrong_old = client.post(
                "/api/v1/student/me/change-password",
                headers=headers,
                json={"old_password": "WrongOld@1", "new_password": "NewPass@2026"},
            )
            assert wrong_old.status_code == 400
            assert wrong_old.get_json()["error"]["code"] == "INVALID_OLD_PASSWORD"
            assert client.get("/api/v1/student/me", headers=headers).get_json()["student"]["must_change_password"] is True

            same_pw = client.post(
                "/api/v1/student/me/change-password",
                headers=headers,
                json={"old_password": "TempPass@1", "new_password": "TempPass@1"},
            )
            assert same_pw.status_code == 422
            assert same_pw.get_json()["error"]["code"] == "SAME_PASSWORD"
            assert client.get("/api/v1/student/me", headers=headers).get_json()["student"]["must_change_password"] is True

            ok_pw = client.post(
                "/api/v1/student/me/change-password",
                headers=headers,
                json={"old_password": "TempPass@1", "new_password": "NewPass@2026"},
            )
            assert ok_pw.status_code == 200
            assert client.get("/api/v1/student/me", headers=headers).status_code == 401

            relogin = client.post("/api/v1/auth/login", json={"email": email, "password": "NewPass@2026"})
            assert relogin.status_code == 200
            assert relogin.get_json()["student"]["must_change_password"] is False
            new_headers = {"Authorization": f"Bearer {relogin.get_json()['access_token']}"}
            assert client.get("/api/v1/student/me", headers=new_headers).get_json()["student"]["must_change_password"] is False
        finally:
            StudentAccount.query.filter_by(student_id=sid).delete()
            Student.query.filter_by(student_id=sid).delete()
            db.session.commit()


def test_e2e_admin_password_reset_still_works_and_reuse_blocked(e2e_app):
    from app import db, routes

    suf = _new_suffix()
    adm_id = f"ADM_RST_{suf}"
    adm_email = f"{adm_id.lower()}@ut.edu.vn"

    with e2e_app.app_context():
        db.session.add(
            Admin(
                admin_id=adm_id,
                email=adm_email,
                password=hash_password_sha256("admin123"),
                full_name="Admin Reset Test",
                role="SUPER_ADMIN",
                is_active=True,
            )
        )
        db.session.commit()

        client = e2e_app.test_client()
        try:
            captured = {}
            with patch.object(
                routes,
                "send_password_reset_email",
                side_effect=lambda e, t: captured.update(email=e, token=t),
            ):
                req_res = client.post("/api/v1/auth/password-reset/request", json={"email": adm_email})
                assert req_res.status_code == 200

            token = captured["token"]
            ok_res = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": adm_email, "code": token, "password": "AdminNew@2026"},
            )
            assert ok_res.status_code == 200

            login_res = client.post("/api/v1/auth/login", json={"email": adm_email, "password": "AdminNew@2026"})
            assert login_res.status_code == 200

            reuse_res = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": adm_email, "code": token, "password": "AdminOther@2026"},
            )
            assert reuse_res.status_code == 400
            assert reuse_res.get_json()["error"]["code"] == "INVALID_RESET_TOKEN"
        finally:
            Admin.query.filter_by(admin_id=adm_id).delete()
            db.session.commit()


def test_e2e_provision_and_admin_reset_set_must_change_password(e2e_app):
    from app import db

    suf = _new_suffix()
    sid = f"SV_PRV_{suf}"
    email = f"{sid.lower()}@ut.edu.vn"
    adm_id = f"SUP_ADM_{suf}"

    with e2e_app.app_context():
        db.session.add(
            Admin(
                admin_id=adm_id,
                email=f"{adm_id.lower()}@ut.edu.vn",
                password=hash_password_sha256("admin123"),
                full_name="Super Admin Test",
                role="SUPER_ADMIN",
                is_active=True,
            )
        )
        db.session.add(Student(student_id=sid, full_name="SV Provision", email=email))
        db.session.commit()

        admin_tok = create_jwt_token(
            admin_id=adm_id,
            email=f"{adm_id.lower()}@ut.edu.vn",
            role="SUPER_ADMIN",
            token_type="access",
        )
        admin_headers = {"Authorization": f"Bearer {admin_tok}"}
        client = e2e_app.test_client()

        try:
            prv = client.post(
                f"/api/v1/students/{sid}/account",
                headers=admin_headers,
                json={"email": email, "password": "InitPass@1"},
            )
            assert prv.status_code == 201, prv.get_json()

            sv_login = client.post("/api/v1/auth/login", json={"email": email, "password": "InitPass@1"})
            assert sv_login.status_code == 200
            assert sv_login.get_json()["student"]["must_change_password"] is True

            sv_tok = sv_login.get_json()["access_token"]
            chg = client.post(
                "/api/v1/student/me/change-password",
                headers={"Authorization": f"Bearer {sv_tok}"},
                json={"old_password": "InitPass@1", "new_password": "Changed@2026"},
            )
            assert chg.status_code == 200

            adm_rst = client.post(
                f"/api/v1/students/{sid}/account/reset-password",
                headers=admin_headers,
                json={"password": "TempReset@2"},
            )
            assert adm_rst.status_code == 200

            relogin = client.post("/api/v1/auth/login", json={"email": email, "password": "TempReset@2"})
            assert relogin.status_code == 200
            assert relogin.get_json()["student"]["must_change_password"] is True
        finally:
            StudentAccount.query.filter_by(student_id=sid).delete()
            Student.query.filter_by(student_id=sid).delete()
            Admin.query.filter_by(admin_id=adm_id).delete()
            db.session.commit()


def test_e2e_password_reset_validation_and_unknown_email(e2e_app):
    from app import routes

    client = e2e_app.test_client()
    with patch.object(routes, "send_password_reset_email") as send_mock:
        res_unknown = client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "khongtontai@ut.edu.vn"},
        )
        assert res_unknown.status_code == 200
        assert "message" in res_unknown.get_json()
        send_mock.assert_not_called()

    short_pw = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"email": "sv@ut.edu.vn", "code": "abc", "password": "123"},
    )
    assert short_pw.status_code == 422
    assert short_pw.get_json()["error"]["code"] == "INVALID_PASSWORD"

    missing_fields = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"email": "sv@ut.edu.vn"},
    )
    assert missing_fields.status_code == 422


def test_e2e_soft_deleted_student_cannot_reset_password(e2e_app):
    from app import db, routes

    sid = f"SV_DEL_{_new_suffix()}"
    email = f"{sid.lower()}@ut.edu.vn"

    with e2e_app.app_context():
        db.session.add(
            Student(
                student_id=sid,
                full_name="SV Deleted",
                email=email,
                deleted_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        db.session.add(
            StudentAccount(
                student_id=sid,
                email=email,
                password=hash_password("01012000"),
                reset_token=prs._hash_token("deleted-sv-token"),
                expire_at=int(time.time() * 1000) + 60000,
            )
        )
        db.session.commit()

        client = e2e_app.test_client()
        try:
            with patch.object(routes, "send_password_reset_email") as send_mock:
                res = client.post("/api/v1/auth/password-reset/request", json={"email": email})
                assert res.status_code == 200
                send_mock.assert_not_called()

            conf = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"email": email, "code": "deleted-sv-token", "password": "NewPass@2026"},
            )
            assert conf.status_code == 400
            assert conf.get_json()["error"]["code"] == "INVALID_RESET_TOKEN"
        finally:
            StudentAccount.query.filter_by(student_id=sid).delete()
            Student.query.filter_by(student_id=sid).delete()
            db.session.commit()


def test_e2e_student_cannot_access_admin_account_endpoints(e2e_app):
    from app import db

    sid = f"SV_RBAC_{_new_suffix()}"
    email = f"{sid.lower()}@ut.edu.vn"

    with e2e_app.app_context():
        db.session.add(Student(student_id=sid, full_name="SV RBAC", email=email))
        db.session.add(
            StudentAccount(
                student_id=sid,
                email=email,
                password=hash_password("01012000"),
            )
        )
        db.session.commit()

        client = e2e_app.test_client()
        try:
            login_res = client.post("/api/v1/auth/login", json={"email": email, "password": "01012000"})
            assert login_res.status_code == 200
            sv_headers = {"Authorization": f"Bearer {login_res.get_json()['access_token']}"}

            assert client.get(f"/api/v1/students/{sid}/account", headers=sv_headers).status_code in (401, 403)
            assert client.post(
                f"/api/v1/students/{sid}/account",
                headers=sv_headers,
                json={"email": email, "password": "HackPass@1"},
            ).status_code in (401, 403)
            assert client.post(
                f"/api/v1/students/{sid}/account/reset-password",
                headers=sv_headers,
                json={"password": "HackPass@1"},
            ).status_code in (401, 403)
            assert client.patch(
                f"/api/v1/students/{sid}/account",
                headers=sv_headers,
                json={"status": "DISABLED"},
            ).status_code in (401, 403)
        finally:
            StudentAccount.query.filter_by(student_id=sid).delete()
            Student.query.filter_by(student_id=sid).delete()
            db.session.commit()
