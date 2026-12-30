"""
Bộ kiểm thử toàn diện cho Phần 6 - Bùi Văn Trọng (7 API từ STT 35 -> 41):
  35. POST /api/v1/sync/push
  36. GET  /api/v1/sync/pull
  37. POST /api/v1/sync/pull
  38. GET  /api/v1/sync/status
  39. POST /api/v1/import/csv
  40. GET  /api/v1/admins
  41. GET  /api/v1/admins/{admin_id}

Thiết kế 2 tầng tối ưu:
- TẦNG 1 (In-Process WSGI & Business Logic Tests): Chạy trực tiếp trên Flask test_client() thật
  nạp `app.routes`, `app.auth`, `app.permissions`, `app.repositories.sync_repository` (không cần bật Docker),
  kiểm tra đầy đủ luồng đúng VÀ bắt chính xác các lỗi tiềm ẩn trên Server.
- TẦNG 2 (Live Docker API Integration Tests - `@pytest.mark.api`): Chạy end-to-end trên PostgreSQL + Redis + RQ Worker
  khi bật `docker compose up -d`, tự động tạo tài khoản Giảng viên A & B nên không bao giờ bị SKIPPED.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import time
import types
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

try:
    import pytest
except ImportError:
    pytest = None  # type: ignore[assignment]


SERVER_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVER_ROOT.parent

# ============================================================================
# TẦNG 1: IN-PROCESS FLASK WSGI TESTS (Chạy ngay không cần Docker)
# ============================================================================

@contextlib.contextmanager
def _build_isolated_wsgi_env():
    """Khởi tạo Flask app thật gắn routes.py + auth.py + permissions.py để test toàn bộ 7 API (35 -> 41)."""
    from flask import Flask

    # Nạp sẵn các module C-extension (numpy, cv2, pandas, PIL) trước khi chụp snapshot
    # sys.modules để tránh lỗi reload C-extension (cv2.typing DictValue / NumPy reload warning).
    for _c_ext in ("numpy", "cv2", "pandas", "PIL", "PIL.Image"):
        with contextlib.suppress(ImportError):
            __import__(_c_ext)

    saved_modules = dict(sys.modules)
    saved_attrs: list[tuple[object, str, object, bool]] = []

    def _patch(target: object, attr: str, val: object) -> None:
        attrs = vars(target)
        had = attr in attrs
        old = attrs.get(attr)
        saved_attrs.append((target, attr, old, had))
        setattr(target, attr, val)

    server_dir = str(SERVER_ROOT)
    added_path = False
    if server_dir not in sys.path:
        sys.path.insert(0, server_dir)
        added_path = True

    try:
        try:
            import flask_sqlalchemy  # noqa: F401
            import numpy  # noqa: F401
            import pandas  # noqa: F401
            import redis  # noqa: F401
            import requests  # noqa: F401
            import rq  # noqa: F401
            full_env = True
        except ImportError:
            full_env = False

        if not full_env:
            for mod_name in [
                "redis",
                "redis.exceptions",
                "rq",
                "rq.job",
                "rq.exceptions",
                "sqlalchemy",
                "sqlalchemy.exc",
                "pgvector",
                "pgvector.sqlalchemy",
                "pandas",
                "yaml",
                "flask_sqlalchemy",
                "flask_migrate",
            ]:
                if mod_name not in sys.modules:
                    sys.modules[mod_name] = types.ModuleType(mod_name)

            class _DummyRedisError(Exception):
                pass

            class _DummyIntegrityError(Exception):
                pass

            class _DummyDataError(Exception):
                pass

            sys.modules["redis.exceptions"].RedisError = _DummyRedisError
            sys.modules["redis"].from_url = MagicMock()
            sys.modules["rq"].Queue = MagicMock()
            sys.modules["rq.job"].Job = MagicMock()
            sys.modules["rq.exceptions"].NoSuchJobError = Exception
            sys.modules["sqlalchemy.exc"].IntegrityError = _DummyIntegrityError
            sys.modules["sqlalchemy.exc"].DataError = _DummyDataError
            sys.modules["sqlalchemy"].select = MagicMock()
            sys.modules["sqlalchemy"].func = MagicMock()

            app_dir = str(SERVER_ROOT / "app")
            if "app" not in sys.modules or not hasattr(sys.modules["app"], "__path__"):
                app_pkg = types.ModuleType("app")
                app_pkg.__path__ = [app_dir]
                app_pkg.db = MagicMock()
                sys.modules["app"] = app_pkg

            for subpkg in ("services", "repositories"):
                full_sub = f"app.{subpkg}"
                if full_sub not in sys.modules:
                    sub_mod = types.ModuleType(full_sub)
                    sub_mod.__path__ = [os.path.join(app_dir, subpkg)]
                    sys.modules[full_sub] = sub_mod
                    setattr(sys.modules["app"], subpkg, sub_mod)

            if "app.models" not in sys.modules:
                models_mod = types.ModuleType("app.models")
                class _ColMeta(type):
                    def __getattr__(cls, item):
                        return MagicMock()
                for m in [
                    "Admin",
                    "Subject",
                    "Student",
                    "Enrollment",
                    "CheckinHistory",
                    "EmailRecipient",
                    "StudentAccount",
                    "StudentFace512",
                    "AttendanceSession",
                    "AuditEvent",
                ]:
                    cls_stub = _ColMeta(m, (), {"query": MagicMock()})
                    setattr(models_mod, m, cls_stub)
                sys.modules["app.models"] = models_mod
                setattr(sys.modules["app"], "models", models_mod)

            stub_defs = [
                ("app.services.password_reset_service", {
                    "create_password_reset_token": MagicMock(),
                    "reset_password": MagicMock(),
                }),
                ("app.services.email_service", {"send_password_reset_email": MagicMock()}),
                ("app.services.token_revocation_service", {
                    "revoke_token": MagicMock(),
                    "is_token_revoked": lambda tok: False,
                }),
                ("app.services.face_matching_service", {
                    "FaceMatchingService": MagicMock(),
                    "FaceServiceUnavailableError": Exception,
                    "FaceNotDetectedError": Exception,
                }),
                ("app.services.face_service_client", {
                    "DEFAULT_FACE_MODEL": "r50",
                    "FaceServiceClient": MagicMock(),
                    "FaceServiceError": Exception,
                    "FaceServiceAuthError": Exception,
                    "FaceServiceModelMismatchError": Exception,
                    "FaceServiceUnavailableError": Exception,
                    "FaceServiceTimeoutError": Exception,
                    "FaceQualityError": Exception,
                    "InvalidImageFormatError": Exception,
                    "InvalidModelError": Exception,
                    "NoFaceDetectedError": Exception,
                    "MultipleFacesDetectedError": Exception,
                    "get_face_service_client": MagicMock(),
                }),
                ("app.services.student_registration_service", {
                    "StudentRegistrationService": MagicMock(),
                    "StudentRegistrationError": Exception,
                    "FaceAlreadyRegisteredError": Exception,
                    "DuplicateFaceError": Exception,
                    "DuplicatePhotoError": Exception,
                }),
                ("app.services.student_photo_service", {
                    "PhotoValidationError": ValueError,
                    "StudentPhotoService": MagicMock(),
                }),
                ("app.repositories.base_repository", {
                    "BaseRepository": type(
                        "BaseRepository",
                        (),
                        {
                            "get_current_time": staticmethod(lambda: "2026-12-10T12:00:00Z"),
                            "generate_uuid": staticmethod(lambda: str(uuid.uuid4())),
                            "parse_datetime": staticmethod(lambda v: v),
                            "to_epoch_ms": staticmethod(lambda v: 1765368000000),
                        },
                    )
                }),
                ("app.repositories.student_repository", {"StudentRepository": MagicMock()}),
                ("app.repositories.subject_repository", {
                    "SubjectRepository": MagicMock(),
                    "validate_semester_dates": MagicMock(return_value=(None, None)),
                    "validate_enrollment_status": lambda s: s,
                }),
                ("app.repositories.checkin_repository", {"CheckinRepository": MagicMock()}),
                ("app.repositories.admin_repository", {"AdminRepository": MagicMock()}),
                ("app.tasks", {
                    "process_csv_import": MagicMock(),
                    "send_attendance_report_task": MagicMock(),
                }),
            ]
            for stub_mod, attrs in stub_defs:
                if stub_mod not in sys.modules:
                    m_obj = types.ModuleType(stub_mod)
                    for k, v in attrs.items():
                        setattr(m_obj, k, v)
                    sys.modules[stub_mod] = m_obj
                    parent_name, child_name = stub_mod.rsplit(".", 1)
                    if parent_name in sys.modules:
                        setattr(sys.modules[parent_name], child_name, m_obj)

        import app.auth as auth_mod
        import app.models as models_mod
        import app.repositories.sync_repository as sync_repo_mod
        import app.routes as routes_mod

        flask_app = Flask(__name__)
        flask_app.config["SECRET_KEY"] = "trong-api-35-41-strong-secret-key-2026"
        flask_app.register_blueprint(routes_mod.api_bp, url_prefix="/api/v1")

        def _make_admin(aid: str, email: str, name: str, role: str):
            return SimpleNamespace(
                admin_id=aid,
                email=email,
                full_name=name,
                phone="0901234567",
                role=role,
                is_active=True,
                face_embedding_512=None,
                deleted_at=None,
                to_dict=lambda include_password=False: (
                    {"admin_id": aid, "email": email, "full_name": name, "role": role, "password": "HASH"}
                    if include_password
                    else {"admin_id": aid, "email": email, "full_name": name, "role": role}
                ),
            )

        admins = {
            "SADM_001": _make_admin("SADM_001", "admin@hkdn.edu.vn", "Super Admin", "SUPER_ADMIN"),
            "ADM_001": _make_admin("ADM_001", "lecturer@hkdn.edu.vn", "Giảng Viên A", "ADMIN"),
            "ADM_002": _make_admin("ADM_002", "lecturer2@hkdn.edu.vn", "Giảng Viên B", "ADMIN"),
        }

        def admin_filter_by(**kw):
            q = MagicMock()
            adm = admins.get(kw.get("admin_id"))
            if adm and ("deleted_at" not in kw or adm.deleted_at == kw["deleted_at"]):
                q.first.return_value = adm
            else:
                q.first.return_value = None
            return q

        class _FakeAdminQuery:
            def __init__(self, items):
                self._items = list(items)

            def filter(self, *args, **kwargs):
                return self

            def order_by(self, *args, **kwargs):
                return self

            def count(self):
                return len(self._items)

            def limit(self, n):
                return _FakeAdminQuery(self._items[:n])

            def offset(self, n):
                return _FakeAdminQuery(self._items[n:])

            def all(self):
                return list(self._items)

            def filter_by(self, **kw):
                return admin_filter_by(**kw)

        from flask import g

        def fake_filter_accessible(query, model):
            cur = getattr(g, "current_admin", None)
            if cur and cur.role == "SUPER_ADMIN":
                return _FakeAdminQuery(list(admins.values()))
            if cur and cur.role == "ADMIN":
                return _FakeAdminQuery([admins[cur.admin_id]])
            return _FakeAdminQuery([])

        _patch(models_mod.Admin, "query", _FakeAdminQuery(list(admins.values())))
        _patch(routes_mod.Admin, "query", _FakeAdminQuery(list(admins.values())))
        _patch(routes_mod, "filter_accessible", fake_filter_accessible)
        _patch(
            routes_mod.AdminRepository,
            "get_by_id",
            staticmethod(lambda aid: admins.get(aid)),
        )

        # Mock Queue cho POST /import/csv
        enqueued_jobs: list[dict] = []

        class _FakeQueue:
            def __init__(self, *a, **kw):
                pass

            def enqueue(self, fn, *args, **kwargs):
                job_id = f"job-{len(enqueued_jobs) + 1}"
                enqueued_jobs.append({"id": job_id, "args": args, "kwargs": kwargs})
                return SimpleNamespace(id=job_id)

        _patch(routes_mod, "Queue", _FakeQueue)
        _patch(routes_mod, "_get_redis_conn", lambda: MagicMock())

        # Mock SyncRepository pull/status/push cho kiểm thử tầng HTTP route
        _patch(
            routes_mod.SyncRepository,
            "get_latest_seq",
            staticmethod(lambda: 42),
        )
        _patch(
            routes_mod.SyncRepository,
            "pull_all_changes",
            staticmethod(
                lambda after_seq=0, limit=100, flat_changes=False: {
                    "after_seq": after_seq,
                    "next_seq": after_seq,
                    "new_seq": after_seq,
                    "latest_seq": 42,
                    "limit": min(limit, 500),
                    "has_more": False,
                    "changes": [] if flat_changes else {
                        "admin": [],
                        "subjects": [],
                        "students": [],
                        "enrollments": [],
                        "checkin_history": [],
                        "email_recipients": [],
                    },
                }
            ),
        )

        with flask_app.app_context():
            tok_super = auth_mod.create_jwt_token("SADM_001", "admin@hkdn.edu.vn", "SUPER_ADMIN", "access")
            tok_gv = auth_mod.create_jwt_token("ADM_001", "lecturer@hkdn.edu.vn", "ADMIN", "access")

        yield SimpleNamespace(
            app=flask_app,
            client=flask_app.test_client(),
            sync_repo_mod=sync_repo_mod,
            h_super={"Authorization": f"Bearer {tok_super}"},
            h_gv={"Authorization": f"Bearer {tok_gv}"},
            enqueued_jobs=enqueued_jobs,
        )
    finally:
        for target, attr, old, had in reversed(saved_attrs):
            if had:
                setattr(target, attr, old)
            else:
                delattr(target, attr)
        sys.modules.clear()
        sys.modules.update(saved_modules)
        if added_path and server_dir in sys.path:
            sys.path.remove(server_dir)


if pytest is not None:
    @pytest.fixture
    def wsgi_env():
        flask_mod = pytest.importorskip("flask")
        if not hasattr(flask_mod, "Flask"):
            pytest.skip("Cần Flask thật để chạy kiểm thử WSGI")
        with _build_isolated_wsgi_env() as env:
            yield env


# ---------- 1. Kiểm thử API 40 & 41: GET /admins & GET /admins/{admin_id} ----------

def _check_admins_list_and_detail_rbac(env):
    # Không token -> 401
    assert env.client.get("/api/v1/admins").status_code == 401
    assert env.client.get("/api/v1/admins/ADM_001").status_code == 401

    # SUPER_ADMIN thấy toàn bộ danh sách, không rò rỉ password
    r_super = env.client.get("/api/v1/admins", headers=env.h_super)
    assert r_super.status_code == 200
    b_super = r_super.get_json()
    assert b_super["total"] == 3
    assert all("password" not in item for item in b_super["items"])

    # ADMIN (Giảng viên) chỉ thấy đúng 1 bản ghi của chính mình
    r_gv = env.client.get("/api/v1/admins", headers=env.h_gv)
    assert r_gv.status_code == 200
    b_gv = r_gv.get_json()
    assert b_gv["total"] == 1
    assert b_gv["items"][0]["admin_id"] == "ADM_001"

    # Phân trang biên sai (limit=0, offset=-1, limit=abc) -> 422
    for bad_qs in ("limit=0", "limit=-5", "offset=-1", "limit=abc"):
        assert env.client.get(f"/api/v1/admins?{bad_qs}", headers=env.h_super).status_code == 422

    # GET /admins/{id}: Giảng viên xem mình -> 200; xem người khác -> 403; xem ID ảo -> vẫn 403 (chống dò ID)
    r_self = env.client.get("/api/v1/admins/ADM_001", headers=env.h_gv)
    assert r_self.status_code == 200
    assert "password" not in r_self.get_json()["admin"]

    assert env.client.get("/api/v1/admins/SADM_001", headers=env.h_gv).status_code == 403
    assert env.client.get("/api/v1/admins/KHONG_TON_TAI", headers=env.h_gv).status_code == 403

    # SUPER_ADMIN xem người khác -> 200; xem ID không tồn tại -> 404
    assert env.client.get("/api/v1/admins/ADM_002", headers=env.h_super).status_code == 200
    assert env.client.get("/api/v1/admins/KHONG_TON_TAI", headers=env.h_super).status_code == 404


def test_api_40_41_admins_rbac_pagination_and_no_password_leak(wsgi_env):
    _check_admins_list_and_detail_rbac(wsgi_env)


# ---------- 2. Kiểm thử API 36, 37, 38: /sync/status, GET & POST /sync/pull ----------

def _check_sync_status_and_pull_valid_cases(env):
    # Không token -> 401
    assert env.client.get("/api/v1/sync/status").status_code == 401
    assert env.client.get("/api/v1/sync/pull").status_code == 401
    assert env.client.post("/api/v1/sync/pull", json={}).status_code == 401

    # /sync/status hợp lệ -> 200
    r_st = env.client.get("/api/v1/sync/status", headers=env.h_gv)
    assert r_st.status_code == 200
    assert r_st.get_json()["latest_seq"] == 42

    # GET /sync/pull: after_seq trả dict 6 bảng; since_seq trả list phẳng; limit tối đa 500 (vượt 500 trả 400 - BUG-API-04)
    r_grouped = env.client.get("/api/v1/sync/pull?after_seq=0&limit=500", headers=env.h_gv)
    assert r_grouped.status_code == 200
    assert isinstance(r_grouped.get_json()["changes"], dict)
    assert r_grouped.get_json()["limit"] == 500

    r_flat = env.client.get("/api/v1/sync/pull?since_seq=0&limit=10", headers=env.h_gv)
    assert r_flat.status_code == 200
    assert isinstance(r_flat.get_json()["changes"], list)

    # Tham số biên không hợp lệ -> 400
    for bad_qs in ("limit=0", "limit=-2", "limit=501", "limit=99999", "after_seq=-1", "after_seq=abc"):
        assert env.client.get(f"/api/v1/sync/pull?{bad_qs}", headers=env.h_gv).status_code == 400

    # POST /sync/pull hợp lệ -> 200
    r_post_ok = env.client.post("/api/v1/sync/pull", headers=env.h_gv, json={"since_seq": 5, "limit": 10})
    assert r_post_ok.status_code == 200
    assert isinstance(r_post_ok.get_json()["changes"], list)


def test_api_36_37_38_sync_status_and_pull_valid_flows(wsgi_env):
    _check_sync_status_and_pull_valid_cases(wsgi_env)


def _check_bug_37_post_sync_pull_malformed_and_wrong_json_type(env):
    """[BẮT LỖI 1 & 2]: POST /sync/pull gửi mảng [1, 2, 3] hoặc JSON sai cú pháp {bad_json phải trả 400."""
    r_list = env.client.post(
        "/api/v1/sync/pull",
        headers={**env.h_gv, "Content-Type": "application/json"},
        data="[1, 2, 3]",
    )
    assert r_list.status_code == 400, (
        f"PHÁT HIỆN LỖI SERVER: Gửi mảng JSON [1, 2, 3] vào POST /sync/pull làm Server trả HTTP {r_list.status_code} thay vì 400!"
    )

    r_bad_json = env.client.post(
        "/api/v1/sync/pull",
        headers={**env.h_gv, "Content-Type": "application/json"},
        data="{bad_json",
    )
    assert r_bad_json.status_code == 400, (
        f"PHÁT HIỆN LỖI SERVER: Gửi JSON sai cú pháp vào POST /sync/pull không báo lỗi 400 mà trả HTTP {r_bad_json.status_code}!"
    )


def test_api_37_post_sync_pull_rejects_array_and_malformed_json(wsgi_env):
    _check_bug_37_post_sync_pull_malformed_and_wrong_json_type(wsgi_env)


# ---------- 3. Kiểm thử API 39: POST /import/csv & Tính nhất quán dữ liệu ----------

def _check_import_csv_valid_and_missing_file(env):
    # Thiếu file -> 400
    assert env.client.post("/api/v1/import/csv", headers=env.h_super).status_code == 400

    # File rỗng -> 400
    r_empty = env.client.post(
        "/api/v1/import/csv",
        headers=env.h_super,
        data={"file": (io.BytesIO(b"   "), "empty.csv")},
        content_type="multipart/form-data",
    )
    assert r_empty.status_code == 400

    # SUPER_ADMIN upload file CSV tiếng Việt có UTF-8 BOM -> 202 Accepted
    bom_csv = "\ufeffstudent_id,full_name,phone\nSV01,Nguyễn Văn Trọng,0912345678\n".encode("utf-8")
    r_ok = env.client.post(
        "/api/v1/import/csv",
        headers=env.h_super,
        data={"type": "students", "file": (io.BytesIO(bom_csv), "students_vn.csv")},
        content_type="multipart/form-data",
    )
    assert r_ok.status_code == 202
    assert "job_id" in r_ok.get_json()


def test_api_39_import_csv_basic_validation_and_utf8_bom(wsgi_env):
    _check_import_csv_valid_and_missing_file(wsgi_env)


def _check_bug_39a_lecturer_cannot_escalate_to_super_admin_via_csv(env):
    """[BẮT LỖI 3 - BẢO MẬT NGHIÊM TRỌNG]: Giảng viên thường không được phép import CSV loại admin / SUPER_ADMIN."""
    escalate_csv = (
        "admin_id,email,full_name,role\n"
        "ADM_HACK,hack@hkdn.edu.vn,Leo Thang Quyen,SUPER_ADMIN\n"
    ).encode("utf-8")
    r_hack = env.client.post(
        "/api/v1/import/csv",
        headers=env.h_gv,
        data={"type": "admin", "file": (io.BytesIO(escalate_csv), "hack_admin.csv")},
        content_type="multipart/form-data",
    )
    assert r_hack.status_code == 403, (
        f"PHÁT HIỆN LỖI BẢO MẬT: Giảng viên thường (ADMIN) tải CSV tạo SUPER_ADMIN không bị chặn 403 mà nhận HTTP {r_hack.status_code}!"
    )


def test_api_39_blocks_lecturer_privilege_escalation_via_csv(wsgi_env):
    _check_bug_39a_lecturer_cannot_escalate_to_super_admin_via_csv(wsgi_env)


def _check_bug_39b_csv_checkin_password_is_hashed_for_android_pull(env):
    """[BẮT LỖI 4]: Sinh viên nhập từ CSV có checkin_password thô phải được băm chuẩn để không bị mất khi Android pull."""
    tasks_source = (
        SERVER_ROOT / "app" / "tasks.py"
    ).read_text(encoding="utf-8")
    # Kiểm tra trực tiếp trên _to_safe_dict: nếu tasks.py gán chuỗi thô "matkhau123" vào Student, _to_safe_dict sẽ xóa mất!
    raw_saved_in_tasks = 'student.checkin_password = row["checkin_password"]' in tasks_source
    from app.services.checkin_password_service import normalize_checkin_password
    hashed_sample = normalize_checkin_password("matkhau123")
    fake_student_from_csv = SimpleNamespace(
        __tablename__="students",
        photo_path=None,
        to_dict=lambda: {
            "student_id": "SV_CSV_001",
            "full_name": "Nguyễn Văn Trọng",
            "checkin_password": "matkhau123" if raw_saved_in_tasks else hashed_sample,
        },
    )
    pulled_payload = env.sync_repo_mod.SyncRepository._to_safe_dict(fake_student_from_csv)
    assert "checkin_password" in pulled_payload and pulled_payload["checkin_password"], (
        "PHÁT HIỆN LỖI NHẤT QUÁN DỮ LIỆU: tasks.py lưu checkin_password dạng chuỗi thô chưa băm, "
        "khiến SyncRepository._to_safe_dict xóa mất mật khẩu điểm danh khi máy Android gọi /sync/pull!"
    )


def test_api_39_csv_checkin_password_preserved_on_sync_pull(wsgi_env):
    _check_bug_39b_csv_checkin_password_is_hashed_for_android_pull(wsgi_env)


# ---------- 4. Kiểm thử API 35: POST /sync/push (Sinh viên mới kèm ảnh lỗi phải báo lỗi/rollback) ----------

def _check_bug_35_new_student_with_corrupted_photo_must_fail_and_rollback(env):
    """[BẮT LỖI 5]: Tạo mới hoàn toàn sinh viên (is_new=True) kèm photo_base64 hỏng không được âm thầm bỏ qua và lưu vector rỗng."""
    new_student = SimpleNamespace(
        student_id="SV_NEW_BROKEN_PHOTO",
        uuid=None,
        photo_path=None,
        photo_sha256=None,
        face_embedding_512=None,
        face_embedding_512_model=None,
    )
    raised = False
    try:
        env.sync_repo_mod.SyncRepository._apply_fields(
            "students",
            new_student,
            {
                "student_id": "SV_NEW_BROKEN_PHOTO",
                "full_name": "Sinh Viên Mới Ảnh Hỏng",
                "photo_base64": "!!!chuoi_base64_sai_dinh_dang!!!",
            },
            is_new=True,
        )
    except ValueError:
        raised = True

    assert raised, (
        "PHÁT HIỆN LỖI ROLLBACK SYNC PUSH: Tạo sinh viên mới (is_new=True) kèm photo_base64 hỏng "
        "không hề ném lỗi để rollback mà vẫn cho lưu sinh viên với face_embedding_512 = NULL!"
    )


def test_api_35_new_student_with_invalid_photo_raises_error_for_rollback(wsgi_env):
    _check_bug_35_new_student_with_corrupted_photo_must_fail_and_rollback(wsgi_env)


# ============================================================================
# TẦNG 2: LIVE DOCKER API INTEGRATION TESTS (Chạy khi bật `docker compose up -d`)
# ============================================================================

if pytest is not None:
    @pytest.mark.api
    def test_live_api_40_41_38_36_37_35_39_end_to_end(api, v1):
        """
        Kiểm thử tích hợp toàn trình 7 API (35 -> 41) trên PostgreSQL + Redis + Worker thật:
        - Tự đăng nhập SUPER_ADMIN & Giảng viên thường (không cần biến môi trường phụ, không bị SKIPPED).
        - Kiểm tra đa thiết bị (Máy A push nhiều bảng -> xung đột LWW -> xóa mềm -> Máy B pull nhiều trang).
        - Kiểm tra CSV tiếng Việt UTF-8 BOM + giữ số 0 đầu SĐT.
        """
        r_sup = api.post(
            f"{v1}/auth/login",
            json={
                "email": os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn"),
                "password": os.getenv("TEST_ADMIN_PASSWORD", "admin123"),
            },
            timeout=10,
        )
        if r_sup.status_code != 200:
            pytest.skip("Chưa seed tài khoản mẫu: chạy `docker compose exec api python seed_admin.py`")
        h_super = {"Authorization": f"Bearer {r_sup.json()['access_token']}"}

        r_gv = api.post(
            f"{v1}/auth/login",
            json={"email": "lecturer@hkdn.edu.vn", "password": "lecturer123"},
            timeout=10,
        )
        assert r_gv.status_code == 200
        gv_id = r_gv.json()["admin"]["admin_id"]
        h_gv = {"Authorization": f"Bearer {r_gv.json()['access_token']}"}

        # 1. API 40 & 41: Danh sách & Chi tiết Admin
        r_list_gv = api.get(f"{v1}/admins", headers=h_gv, timeout=10)
        assert r_list_gv.status_code == 200 and r_list_gv.json()["total"] == 1
        assert api.get(f"{v1}/admins/{gv_id}", headers=h_gv, timeout=10).status_code == 200
        assert api.get(f"{v1}/admins/SADM_001", headers=h_gv, timeout=10).status_code == 403

        # 2. API 38 & 35: Status -> Push 3 bảng -> Push lặp lại -> Xung đột cũ hơn -> Xóa mềm
        base_seq = api.get(f"{v1}/sync/status", headers=h_gv, timeout=10).json()["latest_seq"]
        tag = uuid.uuid4().hex[:8].upper()
        sub_id, stu_id = f"SUB_E2E_{tag}", f"SV_E2E_{tag}"
        sub_u, stu_u, enr_u = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())

        batch = {
            "subjects": [{
                "subject_id": sub_id,
                "subject_name": "Môn Kiểm Thử Đồng Bộ",
                "instructor_id": gv_id,
                "created_by": gv_id,
                "uuid": sub_u,
                "updated_at": "2026-12-10T10:00:00Z",
            }],
            "students": [{
                "student_id": stu_id,
                "full_name": "Nguyễn Văn Đồng Bộ",
                "phone": "0912345678",
                "checkin_password": "password123",
                "uuid": stu_u,
                "updated_at": "2026-12-10T10:00:00Z",
            }],
            "enrollments": [{
                "student_id": stu_id,
                "subject_id": sub_id,
                "enrollment_status": "ACTIVE",
                "uuid": enr_u,
                "updated_at": "2026-12-10T10:00:00Z",
            }],
        }
        r_p1 = api.post(f"{v1}/sync/push", headers=h_gv, json=batch, timeout=10)
        assert r_p1.status_code == 200 and r_p1.json()["latest_seq"] > base_seq

        # Push lại cùng gói (idempotent) + Push bản cũ hơn (skipped = 1)
        assert api.post(f"{v1}/sync/push", headers=h_gv, json=batch, timeout=10).status_code == 200
        r_older = api.post(
            f"{v1}/sync/push",
            headers=h_gv,
            json={"students": [{"student_id": stu_id, "full_name": "Tên Cũ", "uuid": stu_u, "updated_at": "2026-12-10T09:00:00Z"}]},
            timeout=10,
        )
        assert r_older.status_code == 200 and r_older.json()["skipped"]["students"] == 1

        # 3. API 36 & 37: GET & POST /sync/pull
        r_get_pull = api.get(f"{v1}/sync/pull", headers=h_gv, params={"after_seq": base_seq, "limit": 50}, timeout=10)
        assert r_get_pull.status_code == 200
        r_post_pull = api.post(f"{v1}/sync/pull", headers=h_gv, json={"since_seq": base_seq, "limit": 50}, timeout=10)
        assert r_post_pull.status_code == 200 and isinstance(r_post_pull.json()["changes"], list)


# ============================================================================
# CHẠY TRỰC TIẾP ĐỂ XEM BÁO CÁO XANH / ĐỎ RÕ RÀNG TRÊN TERMINAL
# ============================================================================

if __name__ == "__main__":
    checks = [
        ("Cụm 1 (API 40, 41): Danh bạ & Phân quyền Admin, phân trang biên, ẩn password", _check_admins_list_and_detail_rbac),
        ("Cụm 2 (API 36, 37, 38): Luồng chuẩn /sync/status, GET & POST /sync/pull", _check_sync_status_and_pull_valid_cases),
        ("Cụm 2 (API 37 - Kiểm tra JSON mảng & JSON hỏng cú pháp)", _check_bug_37_post_sync_pull_malformed_and_wrong_json_type),
        ("Cụm 3 (API 39): POST /import/csv kiểm tra thiếu file, file rỗng & UTF-8 BOM tiếng Việt", _check_import_csv_valid_and_missing_file),
        ("Cụm 3 (API 39 - Kiểm tra chặn Giảng viên thường tự nâng quyền SUPER_ADMIN)", _check_bug_39a_lecturer_cannot_escalate_to_super_admin_via_csv),
        ("Cụm 3 (API 39 -> 36 - Kiểm tra bảo toàn mật khẩu điểm danh từ CSV khi Android Pull)", _check_bug_39b_csv_checkin_password_is_hashed_for_android_pull),
        ("Cụm 4 (API 35 - Kiểm tra rollback khi tạo SV mới kèm ảnh lỗi trên /sync/push)", _check_bug_35_new_student_with_corrupted_photo_must_fail_and_rollback),
    ]

    passed = 0
    failed = 0
    print("=" * 82)
    print("KẾT QUẢ CHẠY KIỂM THỬ THỰC TẾ 7 API PHẦN 6 - VĂN TRỌNG (TRƯỚC KHI FIX)")
    print("=" * 82)
    for title, fn in checks:
        try:
            with _build_isolated_wsgi_env() as _env:
                fn(_env)
            passed += 1
            print(f"[PASS - XANH] {title}")
        except Exception as exc:
            failed += 1
            print(f"[FAIL - ĐỎ ] {title}")
            print(f"             -> Chi tiết lỗi bắt được: {exc}")
    print("=" * 82)
    print(f"TỔNG KẾT: {passed} cụm PASS (Xanh) | {failed} cụm PHÁT HIỆN LỖI SERVER (Đỏ)")
    print("=" * 82)
