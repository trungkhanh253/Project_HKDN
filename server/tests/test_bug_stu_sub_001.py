"""
Bộ kiểm thử chuyên sâu cho BUG-STU-SUB-001 (TV4 - Bùi Văn Trọng):
"API GET /api/v1/subjects/{subject_id} cho phép truy cập thông tin chi tiết môn học khi không có token xác thực."

Gồm 3 tầng bảo vệ độc lập để đảm bảo bug không bao giờ tái phát:
- PHẦN 1 (Static AST & OpenAPI Contract Tests): Chạy trên mọi môi trường Python (0 phụ thuộc ngoài),
  kiểm tra cấu trúc AST của `get_subject_detail` trong `server/app/routes.py` và đồng bộ OpenAPI spec
  (`docs/openapi.yml` + `server/app/openapi.yml`).
- PHẦN 2 (Flask WSGI End-to-End Tests): Khởi tạo Flask `test_client()` nạp trực tiếp `app.auth` thật
  và `app.routes.api_bp` thật trên cả 2 prefix (`/api/v1/subjects/<id>` và `/subjects/<id>`),
  kiểm tra toàn bộ 12 kịch bản xác thực & fail-closed:
    1. Không truyền header `Authorization` -> HTTP 401, tuyệt đối không rò rỉ `subject`.
    2. Header `Authorization` rỗng hoặc chỉ chứa khoảng trắng -> HTTP 401.
    3. Sai scheme xác thực (`Basic ...`, `Token ...`, thiếu khoảng trắng sau `Bearer`) -> HTTP 401.
    4. `Authorization: Bearer` không kèm token (`"Bearer "` / `"Bearer   "`) -> HTTP 401.
    5. Chuỗi JWT sai cấu trúc (không đủ 3 phần `header.payload.sig` hoặc base64 lỗi) -> HTTP 401.
    6. Chuỗi JWT bị giả mạo chữ ký (ký bằng secret khác hoặc secret mặc định cũ) -> HTTP 401.
    7. Access Token đã hết hạn (`exp <= now`) -> HTTP 401.
    8. Dùng `refresh_token` thay vì `access_token` để gọi endpoint dữ liệu -> HTTP 401.
    9. Access Token đã bị thu hồi / đã logout trong Redis (`is_token_revoked=True`) -> HTTP 401.
    10. Redis gặp sự cố (`RedisError`) -> Fail-closed trả HTTP 503 (`AUTH_SERVICE_UNAVAILABLE`), không lộ dữ liệu.
    11. Tài khoản Admin trong token không tồn tại, đã bị xóa mềm (`deleted_at != None`), hoặc role lạ -> HTTP 401/403.
    12. Access Token hợp lệ -> HTTP 200 OK trả đúng `{"subject": {...}}` (và HTTP 404 nếu mã môn không tồn tại).
"""
from __future__ import annotations

import ast
import contextlib
import os
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

try:
    import pytest
except ImportError:  # Cho phép chạy trực tiếp bằng `python test_bug_stu_sub_001.py` nếu môi trường chưa cài pytest
    pytest = None  # type: ignore[assignment]


SERVER_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVER_ROOT.parent

ROUTES_PATH = SERVER_ROOT / "app" / "routes.py"
DOCS_OPENAPI_PATH = REPO_ROOT / "docs" / "openapi.yml"
APP_OPENAPI_PATH = SERVER_ROOT / "app" / "openapi.yml"


# ============================================================================
# PHẦN 1: STATIC AST & OPENAPI CONTRACT TESTS (0 external dependencies)
# ============================================================================

def test_ast_get_subject_detail_enforces_require_auth_before_db_lookup():
    """Đảm bảo hàm `get_subject_detail` luôn gắn `@require_auth` và xác thực admin trước khi đọc DB."""
    source = ROUTES_PATH.read_text(encoding="utf-8-sig")
    tree = ast.parse(source, filename=str(ROUTES_PATH))

    func_node = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "get_subject_detail":
            func_node = node
            break

    assert func_node is not None, "Không tìm thấy hàm `get_subject_detail` trong server/app/routes.py"

    # 1. Phải có cả decorator route("/subjects/<string:subject_id>", methods=["GET"]) và @require_auth
    has_require_auth = False
    route_idx = None
    auth_idx = None
    for idx, dec in enumerate(func_node.decorator_list):
        if isinstance(dec, ast.Name) and dec.id == "require_auth":
            has_require_auth = True
            auth_idx = idx
        elif isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr == "route":
            route_idx = idx

    assert has_require_auth, "`get_subject_detail` bắt buộc phải có decorator `@require_auth`"
    assert route_idx is not None and auth_idx is not None
    assert route_idx < auth_idx, "`@api_bp.route(...)` phải đặt phía trên `@require_auth` trong Flask"

    # 2. Bên trong thân hàm, `_get_authenticated_admin()` phải được gọi TRƯỚC `SubjectRepository.get_by_id`
    call_order: list[str] = []
    for stmt in ast.walk(func_node):
        if isinstance(stmt, ast.Call):
            if isinstance(stmt.func, ast.Name) and stmt.func.id == "_get_authenticated_admin":
                call_order.append("_get_authenticated_admin")
            elif isinstance(stmt.func, ast.Attribute) and stmt.func.attr == "get_by_id":
                call_order.append("get_by_id")

    assert "_get_authenticated_admin" in call_order, (
        "`get_subject_detail` phải gọi `_get_authenticated_admin()` để đồng bộ với PUT/DELETE và chuẩn bị cho phân quyền"
    )
    assert call_order.index("_get_authenticated_admin") < call_order.index("get_by_id"), (
        "Phải kiểm tra `_get_authenticated_admin()` trước khi truy vấn `SubjectRepository.get_by_id`"
    )


def _extract_subject_id_get_block(yaml_text: str) -> str:
    """Trích xuất khối `get:` dưới `/subjects/{subject_id}:` để kiểm tra cấu hình security & responses."""
    m_path = re.search(r"^\s{2}/subjects/\{subject_id\}:\s*$", yaml_text, flags=re.MULTILINE)
    assert m_path is not None, "Không tìm thấy path `/subjects/{subject_id}:` trong file OpenAPI"
    after_path = yaml_text[m_path.end():]
    m_get = re.search(r"^\s{4}get:\s*$", after_path, flags=re.MULTILINE)
    assert m_get is not None, "Không tìm thấy method `get:` dưới `/subjects/{subject_id}:`"
    after_get = after_path[m_get.start():]
    m_next_method = re.search(r"^\s{4}(put|post|delete|patch):\s*$", after_get[10:], flags=re.MULTILINE)
    assert m_next_method is not None
    return after_get[: 10 + m_next_method.start()]


def test_openapi_specs_require_bearer_auth_on_get_subject_detail():
    """Đảm bảo file đặc tả OpenAPI chuẩn yêu cầu BearerAuth và khai báo response 401 cho GET /subjects/{subject_id}."""
    assert DOCS_OPENAPI_PATH.is_file(), "Thiếu tệp docs/openapi.yml"
    spec_paths = [DOCS_OPENAPI_PATH] + ([APP_OPENAPI_PATH] if APP_OPENAPI_PATH.is_file() else [])
    for spec_path in spec_paths:
        text = spec_path.read_text(encoding="utf-8")
        assert "\t" not in text, f"File YAML {spec_path.name} không được chứa ký tự tab"
        get_block = _extract_subject_id_get_block(text)
        assert "security: []" not in get_block, (
            f"{spec_path.name}: GET /subjects/{{subject_id}} không được để `security: []`"
        )
        assert ("BearerAuth" in get_block) or ("*id012" in get_block), (
            f"{spec_path.name}: GET /subjects/{{subject_id}} phải khai báo BearerAuth security"
        )
        assert "'401':" in get_block, (
            f"{spec_path.name}: GET /subjects/{{subject_id}} phải khai báo mã phản hồi '401'"
        )


# ============================================================================
# PHẦN 2: FLASK WSGI END-TO-END TESTS (Real Flask + Real app.auth + Real app.routes)
# ============================================================================

@contextlib.contextmanager
def _isolated_flask_subject_env():
    """
    Khởi tạo Flask test_client gắn `app.auth` thật và `app.routes.api_bp` thật.
    - Trong Docker (đã cài đầy đủ `flask_sqlalchemy`, `numpy`, `redis`, ...): nạp module thật, không stub.
    - Ngoài Docker (chỉ có `flask` độc lập): chỉ stub tạm thời các module C/DB còn thiếu và khôi phục
      nguyên trạng `sys.modules` ngay khi kết thúc context (0 ô nhiễm sang test khác).
    """
    from flask import Flask

    # Nạp sẵn các module C-extension (numpy, cv2, pandas, PIL) trước khi chụp snapshot
    # sys.modules để tránh lỗi reload C-extension (cv2.typing DictValue / NumPy reload warning).
    for _c_ext in ("numpy", "cv2", "pandas", "PIL", "PIL.Image"):
        with contextlib.suppress(ImportError):
            __import__(_c_ext)

    saved_modules = dict(sys.modules)
    saved_attrs: list[tuple[object, str, object, bool]] = []

    def _patch_attr(target: object, name: str, value: object) -> None:
        attrs = vars(target)
        had_attr = name in attrs
        old_val = attrs.get(name)

        saved_attrs.append((target, name, old_val, had_attr))
        setattr(target, name, value)

    server_dir = str(SERVER_ROOT)
    added_path = False
    if server_dir not in sys.path:
        sys.path.insert(0, server_dir)
        added_path = True

    try:
        try:
            import flask_sqlalchemy  # noqa: F401
            import numpy  # noqa: F401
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

            if not hasattr(sys.modules["redis.exceptions"], "RedisError"):
                sys.modules["redis.exceptions"].RedisError = _DummyRedisError
            if not hasattr(sys.modules["redis"], "from_url"):
                sys.modules["redis"].from_url = MagicMock()
            if not hasattr(sys.modules["rq"], "Queue"):
                sys.modules["rq"].Queue = MagicMock()
            if not hasattr(sys.modules["rq.job"], "Job"):
                sys.modules["rq.job"].Job = MagicMock()
            if not hasattr(sys.modules["rq.exceptions"], "NoSuchJobError"):
                sys.modules["rq.exceptions"].NoSuchJobError = Exception
            if not hasattr(sys.modules["sqlalchemy.exc"], "IntegrityError"):
                sys.modules["sqlalchemy.exc"].IntegrityError = Exception
                sys.modules["sqlalchemy.exc"].DataError = Exception
            if not hasattr(sys.modules["sqlalchemy"], "select"):
                sys.modules["sqlalchemy"].select = MagicMock()

            app_dir = str(REPO_ROOT / "server" / "app")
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
                for m in ["Admin", "Subject", "Student", "Enrollment", "CheckinHistory", "EmailRecipient"]:
                    setattr(models_mod, m, MagicMock())
                sys.modules["app.models"] = models_mod
                setattr(sys.modules["app"], "models", models_mod)

            stub_defs = [
                ("app.permissions", {
                    "can_access_subject": MagicMock(return_value=True),
                    "filter_accessible": lambda q, m: q,
                    "PermissionDenied": Exception,
                }),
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
                }),
                ("app.services.student_registration_service", {
                    "StudentRegistrationService": MagicMock(),
                    "StudentRegistrationError": Exception,
                    "FaceAlreadyRegisteredError": Exception,
                }),
                ("app.services.student_photo_service", {"PhotoValidationError": Exception}),
                ("app.repositories.student_repository", {"StudentRepository": MagicMock()}),
                ("app.repositories.subject_repository", {
                    "SubjectRepository": MagicMock(),
                    "validate_semester_dates": MagicMock(return_value=(None, None)),
                }),
                ("app.repositories.sync_repository", {"SyncRepository": MagicMock()}),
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
        import app.routes as routes_mod
        import app.services.token_revocation_service as rev_mod
        from redis.exceptions import RedisError

        flask_app = Flask(__name__)
        flask_app.config["SECRET_KEY"] = "unit-test-strong-secret-key-bug-stu-sub-001-2026"
        flask_app.register_blueprint(routes_mod.api_bp, url_prefix="/api/v1")
        flask_app.register_blueprint(routes_mod.api_bp, name="api_root", url_prefix="")

        
        admins = {
            "ADM_001": SimpleNamespace(
                admin_id="ADM_001",
                email="lecturer@hkdn.edu.vn",
                role="ADMIN",
                deleted_at=None,
                is_active=True,
            ),
            "SADM_001": SimpleNamespace(
                admin_id="SADM_001",
                email="admin@hkdn.edu.vn",
                role="SUPER_ADMIN",
                deleted_at=None,
                is_active=True,
            ),
            "ADM_SOFT_DELETED": SimpleNamespace(
                admin_id="ADM_SOFT_DELETED",
                email="deleted@hkdn.edu.vn",
                role="ADMIN",
                deleted_at="2026-12-01T00:00:00Z",
                is_active=True,
            ),
            "ADM_UNKNOWN_ROLE": SimpleNamespace(
                admin_id="ADM_UNKNOWN_ROLE",
                email="guest@hkdn.edu.vn",
                role="GUEST",
                deleted_at=None,
                is_active=True,
            ),
        }


        subjects = {
            "SWG_A": SimpleNamespace(
                subject_id="SWG_A",
                subject_name="Nhập môn Trí tuệ Nhân tạo",
                instructor_id="ADM_001",
                created_by="SADM_001",
                subject_status="ASSIGNED",
                deleted_at=None,
                to_dict=lambda: {
                    "subject_id": "SWG_A",
                    "subject_name": "Nhập môn Trí tuệ Nhân tạo",
                    "instructor_id": "ADM_001",
                    "created_by": "SADM_001",
                    "subject_status": "ASSIGNED",
                },
            )
        }

        revoked_tokens: set[str] = set()
        state = {"simulate_redis_down": False}

        def admin_filter_by(**kw):
            q = MagicMock()
            aid = kw.get("admin_id")
            adm = admins.get(aid)
            if adm is not None and ("deleted_at" not in kw or adm.deleted_at == kw["deleted_at"]):
                q.first.return_value = adm
            else:
                q.first.return_value = None
            return q

        def fake_is_token_revoked(tok: str) -> bool:
            if state["simulate_redis_down"]:
                raise RedisError("Simulated Redis outage")
            return tok in revoked_tokens

        _patch_attr(models_mod.Admin, "query", SimpleNamespace(filter_by=admin_filter_by))
        _patch_attr(routes_mod.Admin, "query", SimpleNamespace(filter_by=admin_filter_by))
        _patch_attr(
            routes_mod.SubjectRepository,
            "get_by_id",
            staticmethod(lambda sid, include_deleted=False: subjects.get(sid)),
        )
        _patch_attr(
            routes_mod.SubjectRepository,
            "student_counts",
            staticmethod(
                lambda subject_ids: {
                    sid: 2 if sid == "SWG_A" else 0
                    for sid in subject_ids
                }
            ),
        )
        _patch_attr(rev_mod, "is_token_revoked", fake_is_token_revoked)

        yield SimpleNamespace(
            app=flask_app,
            client=flask_app.test_client(),
            auth=auth_mod,
            admins=admins,
            subjects=subjects,
            revoked_tokens=revoked_tokens,
            state=state,
        )
    finally:
        for target, name, old_val, had_attr in reversed(saved_attrs):
            if had_attr:
                setattr(target, name, old_val)
            else:
                delattr(target, name)
        sys.modules.clear()
        sys.modules.update(saved_modules)
        if added_path and server_dir in sys.path:
            sys.path.remove(server_dir)


if pytest is not None:
    @pytest.fixture
    def subject_auth_env():
        flask_mod = pytest.importorskip("flask")
        if not hasattr(flask_mod, "Flask"):
            pytest.skip("Môi trường hiện tại chỉ có stub flask, bỏ qua bài test WSGI")
        with _isolated_flask_subject_env() as env:
            yield env


def _assert_no_subject_leaked(resp, expected_status: int = 401):
    assert resp.status_code == expected_status, (
        f"Expected HTTP {expected_status} but got {resp.status_code}: {resp.get_data(as_text=True)}"
    )
    body = resp.get_json()
    assert isinstance(body, dict)
    assert "subject" not in body
    raw_text = resp.get_data(as_text=True)
    assert "Nhập môn Trí tuệ Nhân tạo" not in raw_text
    assert "SWG_A" not in raw_text
    assert "instructor_id" not in raw_text


def _run_missing_token_checks(env):
    for prefix in ("/api/v1", ""):
        resp = env.client.get(f"{prefix}/subjects/SWG_A")
        _assert_no_subject_leaked(resp, 401)


def _run_malformed_header_checks(env):
    bad_headers = [
        "",
        "   ",
        "Basic YWRtaW46YWRtaW4xMjM=",
        "Token some-random-token",
        "Bearer",
        "Bearer   ",
        "bearer",
        "Bearer malformed-jwt",
        "Bearer a.b.c",
    ]
    for prefix in ("/api/v1", ""):
        for bad_auth_header in bad_headers:
            resp = env.client.get(
                f"{prefix}/subjects/SWG_A",
                headers={"Authorization": bad_auth_header},
            )
            _assert_no_subject_leaked(resp, 401)


def _run_token_lifecycle_and_fail_closed_checks(env):
    with env.app.app_context():
        expired_tok = env.auth.create_jwt_token(
            "ADM_001", "lecturer@hkdn.edu.vn", "ADMIN", token_type="access", expires_in=-10
        )
        refresh_tok = env.auth.create_jwt_token(
            "ADM_001", "lecturer@hkdn.edu.vn", "ADMIN", token_type="refresh"
        )
        revoked_tok = env.auth.create_jwt_token(
            "ADM_001", "lecturer@hkdn.edu.vn", "ADMIN", token_type="access"
        )
        missing_adm_tok = env.auth.create_jwt_token(
            "ADM_NOT_FOUND", "gone@hkdn.edu.vn", "ADMIN", token_type="access"
        )
        soft_deleted_adm_tok = env.auth.create_jwt_token(
            "ADM_SOFT_DELETED", "deleted@hkdn.edu.vn", "ADMIN", token_type="access"
        )
        unknown_role_tok = env.auth.create_jwt_token(
            "ADM_UNKNOWN_ROLE", "guest@hkdn.edu.vn", "GUEST", token_type="access"
        )
        valid_tok = env.auth.create_jwt_token(
            "ADM_001", "lecturer@hkdn.edu.vn", "ADMIN", token_type="access"
        )

    forged_parts = valid_tok.split(".")
    forged_tok = f"{forged_parts[0]}.{forged_parts[1]}.forged_signature_value"
    env.revoked_tokens.add(revoked_tok)

    # 1. Token hết hạn, refresh token, token đã logout, admin không tồn tại / đã xóa mềm, chữ ký giả -> 401
    for bad_token in (
        expired_tok,
        refresh_tok,
        revoked_tok,
        missing_adm_tok,
        soft_deleted_adm_tok,
        forged_tok,
    ):
        resp = env.client.get(
            "/api/v1/subjects/SWG_A",
            headers={"Authorization": f"Bearer {bad_token}"},
        )
        _assert_no_subject_leaked(resp, 401)

    # 2. Tài khoản có role không thuộc ("ADMIN", "SUPER_ADMIN") -> 403 FORBIDDEN, không lộ dữ liệu
    resp_role = env.client.get(
        "/api/v1/subjects/SWG_A",
        headers={"Authorization": f"Bearer {unknown_role_tok}"},
    )
    _assert_no_subject_leaked(resp_role, 403)

    # 3. Redis sập tạm thời -> Fail-closed trả 503 AUTH_SERVICE_UNAVAILABLE, tuyệt đối không rò rỉ dữ liệu
    env.state["simulate_redis_down"] = True
    try:
        resp_503 = env.client.get(
            "/api/v1/subjects/SWG_A",
            headers={"Authorization": f"Bearer {valid_tok}"},
        )
        _assert_no_subject_leaked(resp_503, 503)
    finally:
        env.state["simulate_redis_down"] = False


def _run_valid_access_token_checks(env):
    with env.app.app_context():
        valid_tok = env.auth.create_jwt_token(
            "ADM_001", "lecturer@hkdn.edu.vn", "ADMIN", token_type="access"
        )

    headers = {"Authorization": f"Bearer {valid_tok}"}

    for prefix in ("/api/v1", ""):
        r_ok = env.client.get(f"{prefix}/subjects/SWG_A", headers=headers)
        assert r_ok.status_code == 200
        data = r_ok.get_json()
        assert data["subject"]["subject_id"] == "SWG_A"
        assert data["subject"]["instructor_id"] == "ADM_001"
        assert data["subject"]["student_count"] == 2

        r_404 = env.client.get(f"{prefix}/subjects/UNKNOWN_SUB", headers=headers)
        assert r_404.status_code == 404


def test_get_subject_detail_without_token_returns_401(subject_auth_env):
    """Tái hiện chính xác các bước của BUG-STU-SUB-001 trên cả /api/v1 và root prefix."""
    _run_missing_token_checks(subject_auth_env)


def test_get_subject_detail_with_malformed_headers_returns_401(subject_auth_env):
    """Mọi biến thể header Authorization sai định dạng đều phải trả 401 và không lộ dữ liệu."""
    _run_malformed_header_checks(subject_auth_env)


def test_get_subject_detail_rejects_invalid_tokens_and_fails_closed(subject_auth_env):
    """Kiểm tra token hết hạn, refresh token, chữ ký giả, token đã logout, xóa mềm, role lạ và Redis down."""
    _run_token_lifecycle_and_fail_closed_checks(subject_auth_env)


def test_get_subject_detail_with_valid_access_token_succeeds_and_404_when_missing(subject_auth_env):
    """Khi có Bearer Access Token hợp lệ, API trả 200 kèm chi tiết môn học (hoặc 404 nếu mã môn không tồn tại)."""
    _run_valid_access_token_checks(subject_auth_env)


if __name__ == "__main__":
    # Cho phép thực thi trực tiếp bằng Python có cài Flask (kể cả khi môi trường chưa cài pytest)
    test_ast_get_subject_detail_enforces_require_auth_before_db_lookup()
    test_openapi_specs_require_bearer_auth_on_get_subject_detail()
    with _isolated_flask_subject_env() as _env:
        _run_missing_token_checks(_env)
        _run_malformed_header_checks(_env)
        _run_token_lifecycle_and_fail_closed_checks(_env)
        _run_valid_access_token_checks(_env)
    print("ALL BUG-STU-SUB-001 CHECKS PASSED (AST + OpenAPI + 12 Flask WSGI End-to-End Scenarios)!")
