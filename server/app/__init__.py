import logging
import os
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import urlparse
import yaml
from flask import Flask, Response, jsonify, request
try:
    from flask_cors import CORS
except ImportError:
    CORS = None
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

db = SQLAlchemy()
migrate = Migrate()


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver", "api", "hkdn_api"}


def _is_local_host(host: str) -> bool:
    hostname = (host or "").split(":")[0].strip().lower()
    if not hostname:
        return True
    if hostname in _LOCAL_HOSTS or hostname.endswith(".local"):
        return True
    if hostname.startswith(("127.", "10.", "192.168.")):
        return True
    if hostname.startswith("172."):
        parts = hostname.split(".")
        if len(parts) == 4 and parts[1].isdigit() and 16 <= int(parts[1]) <= 31:
            return True
    return False


def _is_plain_http_public_request() -> bool:
    """Phát hiện request HTTP không mã hóa trên tên miền công khai (BUG-SEC-02)."""
    mode = os.getenv("ENFORCE_HTTPS", "auto").strip().lower()
    if mode in ("0", "false", "off", "no"):
        return False
    if _is_local_host(request.host):
        return False

    forwarded_proto = (request.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
    cf_visitor = (request.headers.get("CF-Visitor") or "").replace(" ", "").lower()

    if forwarded_proto == "http" or '"scheme":"http"' in cf_visitor:
        return True
    if mode in ("1", "true", "on", "yes") and not request.is_secure and forwarded_proto != "https":
        return True
    return False


def _https_redirect_url() -> str:
    full_path = request.full_path or request.path or "/"
    if full_path.endswith("?"):
        full_path = full_path[:-1]
    return f"https://{request.host}{full_path}"


def _load_openapi_text() -> str:
    candidates = [
        Path("/docs/openapi.yml"),
        Path(__file__).resolve().parent.parent.parent / "docs" / "openapi.yml",
    ]
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise FileNotFoundError("Không tìm thấy tệp đặc tả openapi.yml.")


DEFAULT_CORS_ORIGINS: List[str] = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
]

_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def _parse_origin_parts(origin: str) -> Optional[Tuple[str, str, Optional[int]]]:
    """Phân tích Origin hợp lệ thành (scheme, hostname, port). Từ chối đường dẫn/query/user@host."""
    if not isinstance(origin, str):
        return None
    cleaned = origin.strip().rstrip("/")
    if not cleaned:
        return None
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
        return None
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    return scheme, hostname, port


def _is_valid_cors_pattern(pattern: str) -> bool:
    """Chặn wildcard quá rộng như '*', 'https://*', 'https://*.com' để tránh BUG-SEC-01."""
    if not isinstance(pattern, str):
        return False
    cleaned = pattern.strip().rstrip("/")
    if not cleaned or cleaned == "*":
        return False
    parts = _parse_origin_parts(cleaned)
    if parts is None:
        return False
    _, hostname, _ = parts
    if "*" not in hostname:
        return True
    # Chỉ chấp nhận wildcard subdomain dạng '*.domain.tld' (base domain phải có ít nhất 1 dấu chấm)
    if not hostname.startswith("*."):
        return False
    base = hostname[2:]
    if not base or "*" in base or "." not in base:
        return False
    return all(_HOSTNAME_LABEL_RE.match(lbl) for lbl in base.split("."))


def _parse_cors_origins(raw_cors: str) -> List[str]:
    """Đọc danh sách CORS_ORIGINS an toàn; tự loại bỏ wildcard '*' mở toàn cục."""
    if raw_cors:
        parsed = [
            origin.strip().rstrip("/")
            for origin in raw_cors.split(",")
            if _is_valid_cors_pattern(origin)
        ]
        if parsed:
            return parsed
    return list(DEFAULT_CORS_ORIGINS)


def _is_origin_allowed(req_origin: Optional[str], cors_origins: List[str]) -> bool:
    req_parts = _parse_origin_parts(req_origin or "")
    if req_parts is None:
        return False
    req_scheme, req_host, req_port = req_parts
    for pattern in cors_origins:
        if not _is_valid_cors_pattern(pattern):
            continue
        pat_parts = _parse_origin_parts(pattern)
        if pat_parts is None:
            continue
        pat_scheme, pat_host, pat_port = pat_parts
        if req_scheme != pat_scheme or req_port != pat_port:
            continue
        if "*" not in pat_host:
            if req_host == pat_host:
                return True
        elif pat_host.startswith("*."):
            base = pat_host[2:]
            suffix = "." + base
            if req_host.endswith(suffix):
                sub = req_host[: -len(suffix)]
                if sub and all(_HOSTNAME_LABEL_RE.match(lbl) for lbl in sub.split(".")):
                    return True
    return False


def _to_flask_cors_origins(cors_origins: List[str]):
    converted = []
    for pattern in cors_origins:
        if not _is_valid_cors_pattern(pattern):
            continue
        pat_parts = _parse_origin_parts(pattern)
        if pat_parts is None:
            continue
        pat_scheme, pat_host, pat_port = pat_parts
        port_part = f":{pat_port}" if pat_port is not None else ""
        if "*" not in pat_host:
            converted.append(f"{pat_scheme}://{pat_host}{port_part}")
        elif pat_host.startswith("*."):
            base_escaped = re.escape(pat_host[2:])
            converted.append(
                re.compile(
                    rf"^{re.escape(pat_scheme)}://(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{{0,61}}[a-zA-Z0-9])?\.)+{base_escaped}{re.escape(port_part)}$"
                )
            )
    return converted


SWAGGER_UI_HTML = """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Project_HKDN API Documentation (Swagger UI)</title>
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5.11.0/swagger-ui.css" />
  <style>
    body { margin: 0; background: #fafafa; }
  </style>
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="https://unpkg.com/swagger-ui-dist@5.11.0/swagger-ui-bundle.js"></script>
  <script>
    window.onload = function() {
      window.ui = SwaggerUIBundle({
        url: "/openapi.json",
        dom_id: "#swagger-ui",
        deepLinking: true,
        persistAuthorization: true
      });
    };
  </script>
</body>
</html>
"""


def _is_students_path(path: str) -> bool:
    normalized = (path or "").rstrip("/") or "/"
    if normalized.startswith("/api/v1"):
        normalized = normalized[len("/api/v1") :] or "/"
    return normalized == "/students" or normalized.startswith("/students/")


def _get_students_request_logger() -> logging.Logger:
    logger = logging.getLogger("app.students_request")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            logging.Formatter("[%(asctime)s] %(levelname)s %(name)s: %(message)s")
        )
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger


def _log_students_response(response):
    if not _is_students_path(request.path):
        return

    logger = _get_students_request_logger()
    error_code = None
    reason = None
    extra_parts = []

    try:
        if not response.direct_passthrough and response.is_json:
            res_json = response.get_json(silent=True)
            if isinstance(res_json, dict):
                err_obj = res_json.get("error")
                if isinstance(err_obj, dict):
                    error_code = err_obj.get("code")
                    reason = err_obj.get("message")
                    if err_obj.get("details") is not None:
                        extra_parts.append(f"details={err_obj.get('details')}")
                else:
                    reason = res_json.get("message")
                    student_obj = res_json.get("student")
                    if isinstance(student_obj, dict):
                        extra_parts.append(f"has_192={bool(student_obj.get('face_embedding'))}")
                        extra_parts.append(f"has_512={bool(student_obj.get('face_embedding_512'))}")
                        extra_parts.append(f"has_photo={bool(student_obj.get('photo_path'))}")
    except Exception:
        logger.debug("Failed to inspect /students response JSON", exc_info=True)

    try:
        if response.status_code != 401 and request.method in ("POST", "PUT", "PATCH"):
            if request.mimetype == "multipart/form-data":
                form_keys = sorted(request.form.keys())
                file_keys = sorted(request.files.keys())
                student_id = request.form.get("student_id")
                if student_id:
                    extra_parts.append(f"student_id={student_id}")
                extra_parts.append(f"form_keys={form_keys}")
                extra_parts.append(f"file_keys={file_keys}")
                # Chan doan: chi log DO DAI mat khau; tien to 6 ky tu chi khi
                # chuoi du dai nhu hash (>= 20), tuyet doi khong log mat khau tho.
                pw = request.form.get("checkin_password")
                if pw is not None:
                    extra_parts.append(f"checkin_password_len={len(pw)}")
                    if len(pw) >= 20:
                        extra_parts.append(f"checkin_password_prefix={pw[:6]!r}")
            elif request.is_json:
                req_json = request.get_json(silent=True)
                if isinstance(req_json, dict):
                    student_id = req_json.get("student_id")
                    if student_id:
                        extra_parts.append(f"student_id={student_id}")
                    extra_parts.append(f"json_keys={sorted(req_json.keys())}")
    except Exception:
        logger.debug("Failed to inspect /students request metadata", exc_info=True)

    extra_str = f" {' '.join(extra_parts)}" if extra_parts else ""
    log_fn = logger.warning if response.status_code >= 400 else logger.info
    log_fn(
        "[STUDENTS] method=%s path=%s mimetype=%s status=%s error_code=%s reason=%r%s",
        request.method,
        request.path,
        request.mimetype,
        response.status_code,
        error_code,
        reason,
        extra_str,
    )


def create_app():
    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    database_url = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://postgres:kiet2201@127.0.0.1:5432/attendance_server",
    )

    if database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg2://", 1)

    app.config["SQLALCHEMY_DATABASE_URI"] = database_url
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    if not database_url.startswith("sqlite"):
        app.config.setdefault(
            "SQLALCHEMY_ENGINE_OPTIONS",
            {
                "pool_pre_ping": True,
                "pool_recycle": 300,
            },
        )

    try:
        max_mb = max(1, int(os.getenv("MAX_CONTENT_LENGTH_MB", "16")))
    except ValueError:
        max_mb = 16
    app.config["MAX_CONTENT_LENGTH"] = max_mb * 1024 * 1024

    secret_key = os.getenv("SECRET_KEY", "").strip()

    if not secret_key or secret_key == "hkdn-default-secret-key-2026":
        raise RuntimeError("SECRET_KEY chưa được cấu hình an toàn.")

    app.config["SECRET_KEY"] = secret_key

    # CORS - Cấu hình an toàn theo whitelist (chặn wildcard '*' mở toàn cục theo BUG-SEC-01)
    raw_cors = os.getenv("CORS_ORIGINS", "")
    cors_origins = _parse_cors_origins(raw_cors)

    if CORS is not None:
        CORS(
            app,
            resources={
                r"/*": {
                    "origins": _to_flask_cors_origins(cors_origins),
                }
            },
            methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "Authorization", "X-Requested-With"],
            supports_credentials=False,
        )


    @app.before_request
    def enforce_https_on_public_proxy():
        if not _is_plain_http_public_request():
            return None
        https_url = _https_redirect_url()
        if request.method in ("GET", "HEAD"):
            resp = Response("", status=301)
            resp.headers["Location"] = https_url
            return resp
        resp = jsonify(
            {
                "error": {
                    "code": "HTTPS_REQUIRED",
                    "message": "Kết nối HTTP không được phép. Vui lòng sử dụng HTTPS.",
                }
            }
        )
        resp.status_code = 426
        resp.headers["Upgrade"] = "TLS/1.2"
        resp.headers["Connection"] = "Upgrade"
        resp.headers["Location"] = https_url
        return resp

    @app.before_request
    def handle_options_preflight():
        if request.method == "OPTIONS":
            resp = Response("", status=200)
            req_origin = request.headers.get("Origin")
            if _is_origin_allowed(req_origin, cors_origins):
                resp.headers["Access-Control-Allow-Origin"] = req_origin
                resp.headers["Access-Control-Allow-Headers"] = "Content-Type,Authorization,X-Requested-With"
                resp.headers["Access-Control-Allow-Methods"] = "GET,POST,PUT,DELETE,PATCH,OPTIONS"
                resp.headers.add("Vary", "Origin")
            return resp

    @app.after_request
    def add_cors_headers(response):
        req_origin = request.headers.get("Origin")
        if _is_origin_allowed(req_origin, cors_origins):
            response.headers["Access-Control-Allow-Origin"] = req_origin
            response.headers["Access-Control-Allow-Headers"] = "Content-Type,Authorization,X-Requested-With"
            response.headers["Access-Control-Allow-Methods"] = "GET,POST,PUT,DELETE,PATCH,OPTIONS"
            if "Origin" not in response.headers.get("Vary", ""):
                response.headers.add("Vary", "Origin")
        else:
            response.headers.pop("Access-Control-Allow-Origin", None)
        forwarded_proto = (request.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        if request.is_secure or forwarded_proto == "https":
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        _log_students_response(response)

        # Ghi log API điểm danh khuôn mặt
        if request.path.rstrip("/").endswith("/attendance/face"):
            try:
                body = response.get_json(silent=True) or {}
                error = body.get("error") or {}

                app.logger.warning(
                    "[ATTENDANCE_FACE] method=%s path=%s "
                    "status=%s error_code=%s reason=%s",
                    request.method,
                    request.path,
                    response.status_code,
                    error.get("code"),
                    error.get("message")
                    if response.status_code < 500
                    else "Internal service error",
                )

            except Exception:
                app.logger.exception(
                    "[ATTENDANCE_FACE] Cannot read response"
                )

        return response

    db.init_app(app)

    migrate.init_app(app, db)  

    # Import models để Flask-Migrate / Alembic nhận diện đầy đủ 6 bảng
    from app import models  # noqa: F401
    from app.routes import api_bp

    # Đăng ký blueprint ở cả /api/v1 (chuẩn có version) và gốc / (tương thích ngược)
    app.register_blueprint(api_bp, url_prefix="/api/v1")
    app.register_blueprint(api_bp, name="api_root", url_prefix="")

    from app.audit_routes import audit_bp, record_legacy_audit
    app.register_blueprint(audit_bp, url_prefix="/api/v1")
    app.after_request(record_legacy_audit)

    from app.checkins import bp as checkins_bp
    app.register_blueprint(checkins_bp, url_prefix="/api/v1")
    app.register_blueprint(checkins_bp, name="checkins_root", url_prefix="")

    from app.student_routes import student_bp
    from app.face_requests import face_bp
    app.register_blueprint(face_bp, url_prefix="/api/v1")
    app.register_blueprint(student_bp, url_prefix="/api/v1",)

    from app.session_routes import session_bp
    app.register_blueprint(session_bp, url_prefix="/api/v1",
    )

    from app.collaboration_routes import collaboration_bp
    app.register_blueprint(collaboration_bp, url_prefix="/api/v1",)

    from app.mobile_routes import mobile
    app.register_blueprint(mobile, url_prefix="/api/v1")
    from app.account_notifications import notifications
    app.register_blueprint(notifications, url_prefix="/api/v1")

    from app.admin_face_routes import admin_face_bp
    app.register_blueprint(admin_face_bp, url_prefix="/api/v1")
    app.register_blueprint(admin_face_bp, name="admin_face_root", url_prefix="")

    from app.backup_routes import backup_bp
    app.register_blueprint(backup_bp, url_prefix="/api/v1")
    app.register_blueprint(backup_bp, name="system_backup_root", url_prefix="")

    @app.route("/openapi.yml", methods=["GET"])
    @app.route("/api/v1/openapi.yml", methods=["GET"])
    def serve_openapi_yaml():
        return Response(_load_openapi_text(), mimetype="application/yaml")

    @app.route("/openapi.json", methods=["GET"])
    @app.route("/api/v1/openapi.json", methods=["GET"])
    def serve_openapi_json():
        spec = yaml.safe_load(_load_openapi_text())
        return jsonify(spec), 200

    @app.route("/apidocs", methods=["GET"])
    @app.route("/apidocs/", methods=["GET"])
    @app.route("/swagger", methods=["GET"])
    @app.route("/docs", methods=["GET"])
    def serve_swagger_ui():
        return Response(SWAGGER_UI_HTML, mimetype="text/html")

    # Xử lý lỗi chuẩn JSON {"error": {"code": ..., "message": ...}}
    @app.errorhandler(400)
    def handle_400(err):
        return (
            jsonify(
                {
                    "error": {
                        "code": "BAD_REQUEST",
                        "message": getattr(err, "description", "Yêu cầu không hợp lệ."),
                    }
                }
            ),
            400,
        )

    @app.errorhandler(401)
    def handle_401(err):
        return (
            jsonify(
                {
                    "error": {
                        "code": "UNAUTHORIZED",
                        "message": getattr(err, "description", "Chưa xác thực hoặc token không hợp lệ."),
                    }
                }
            ),
            401,
        )

    @app.errorhandler(404)
    def handle_404(err):
        return (
            jsonify(
                {
                    "error": {
                        "code": "NOT_FOUND",
                        "message": getattr(err, "description", "Đường dẫn hoặc tài nguyên không tồn tại."),
                    }
                }
            ),
            404,
        )

    @app.errorhandler(405)
    def handle_405(err):
        return (
            jsonify(
                {
                    "error": {
                        "code": "METHOD_NOT_ALLOWED",
                        "message": getattr(err, "description", "Phương thức HTTP không được phép."),
                    }
                }
            ),
            405,
        )

    @app.errorhandler(413)
    def handle_413(err):
        return (
            jsonify(
                {
                    "error": {
                        "code": "PAYLOAD_TOO_LARGE",
                        "message": "Kích thước dữ liệu tải lên vượt quá giới hạn cho phép.",
                    }
                }
            ),
            413,
        )

    @app.errorhandler(500)
    def handle_500(err):
        return (
            jsonify(
                {
                    "error": {
                        "code": "INTERNAL_SERVER_ERROR",
                        "message": "Lỗi hệ thống nội bộ trên Server.",
                    }
                }
            ),
            500,
        )

    @app.cli.command("seed-admin")
    def seed_admin_command():
        """Tạo sẵn tài khoản Super Admin và Admin mẫu phục vụ kiểm thử."""
        from seed_admin import seed_default_admins

        seed_default_admins()
        print("Đã khởi tạo tài khoản Admin mẫu thành công.")

    @app.cli.command("verify-phase2")
    def verify_phase2_command():
        """Kiểm tra toàn bộ hạ tầng Giai đoạn 2: PostgreSQL, pgvector(192), 6 bảng & Trigger seq."""
        import sqlalchemy as sa

        ext = db.session.execute(
            sa.text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
        print(f"[1] Extension pgvector: {'OK (v' + str(ext) + ')' if ext else 'MISSING'}")

        seq_exists = db.session.execute(
            sa.text("SELECT to_regclass('public.global_sync_seq')")
        ).scalar()
        print(f"[2] Sequence global_sync_seq: {'OK' if seq_exists else 'MISSING'}")

        tables = [
            "admin",
            "subjects",
            "students",
            "enrollments",
            "checkin_history",
            "email_recipients",
        ]
        for t in tables:
            reg = db.session.execute(
                sa.text("SELECT to_regclass(:tbl)"), {"tbl": f"public.{t}"}
            ).scalar()
            print(f"    - Bảng {t:<18}: {'OK' if reg else 'MISSING'}")

        vec_type = db.session.execute(
            sa.text(
                "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
                "WHERE a.attrelid = 'students'::regclass AND a.attname = 'face_embedding'"
            )
        ).scalar()
        print(f"[3] Kiểu dữ liệu face_embedding: {vec_type}")

    from app import qr_models
    from app import collaboration_models

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "service": "attendance-server"
        }, 200        
        
    from app.qr_routes import qr_bp
    app.register_blueprint(qr_bp, url_prefix="/api/v1")     

    return app

