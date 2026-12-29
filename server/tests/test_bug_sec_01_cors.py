
"""
Kiểm thử hồi quy bảo mật BUG-SEC-01:
Chặn CORS cho tên miền lạ (không trả Access-Control-Allow-Origin),
kể cả khi biến môi trường CORS_ORIGINS bị đặt nhầm là '*'.
"""
import pytest

from app import _is_origin_allowed, _parse_cors_origins, create_app


@pytest.mark.parametrize(
    "bad_origin",
    [
        "https://evil.example",
        "http://untrusted.example:5173",
        "https://pages.dev.evil.example",
        "https://evil.example/demo.pages.dev",
        "http://demo.pages.dev",
        "https://evil-pages.dev",
    ],
)
def test_bug_sec_01_origin_helper_rejects_untrusted_and_spoofed_domains(bad_origin):
    origins = _parse_cors_origins(
        "*,http://localhost:5173,https://*.pages.dev,https://*.trycloudflare.com,https://api.hkdnsvnhom1.dpdns.org"
    )
    assert "*" not in origins
    assert not _is_origin_allowed(bad_origin, origins)


@pytest.mark.parametrize(
    "good_origin",
    [
        "http://localhost:5173",
        "https://web-nhom5.pages.dev",
        "https://abc-123.trycloudflare.com",
        "https://api.hkdnsvnhom1.dpdns.org",
    ],
)
def test_bug_sec_01_origin_helper_allows_configured_project_domains(good_origin):
    origins = _parse_cors_origins(
        "http://localhost:5173,https://*.pages.dev,https://*.trycloudflare.com,https://api.hkdnsvnhom1.dpdns.org"
    )
    assert _is_origin_allowed(good_origin, origins)


def test_bug_sec_01_wildcard_star_env_cannot_open_cors_to_evil_domains(monkeypatch):
    """Dù CORS_ORIGINS='*' được đặt trong env, server vẫn từ chối tên miền lạ."""
    monkeypatch.setenv("CORS_ORIGINS", "*")
    monkeypatch.setenv("SECRET_KEY", "test-bug-sec-01-secret-key-at-least-32-chars")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        for path in ("/api/v1/auth/login", "/api/v1/students"):
            for evil in ("https://evil.example", "http://untrusted.example:5173"):
                r = client.options(
                    path,
                    headers={
                        "Origin": evil,
                        "Access-Control-Request-Method": "POST",
                    },
                )
                assert "Access-Control-Allow-Origin" not in r.headers, (
                    f"[BUG-SEC-01] {path} phản chiếu Origin lạ {evil}: {dict(r.headers)}"
                )

        # Origin mặc định local vẫn được phép
        r_local = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert r_local.status_code == 200
        assert r_local.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"


def test_bug_sec_01_get_request_from_evil_origin_omits_cors_header(monkeypatch):
    monkeypatch.setenv(
        "CORS_ORIGINS",
        "http://localhost:5173,https://*.pages.dev,https://api.hkdnsvnhom1.dpdns.org",
    )
    monkeypatch.setenv("SECRET_KEY", "test-bug-sec-01-secret-key-at-least-32-chars")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        r_evil = client.get("/health", headers={"Origin": "https://evil.example"})
        assert r_evil.status_code == 200
        assert "Access-Control-Allow-Origin" not in r_evil.headers

        r_ok = client.get("/health", headers={"Origin": "https://demo.pages.dev"})
        assert r_ok.status_code == 200
        assert r_ok.headers.get("Access-Control-Allow-Origin") == "https://demo.pages.dev"


@pytest.mark.api
@pytest.mark.parametrize("path", ["/auth/login", "/students"])
@pytest.mark.parametrize(
    "evil_origin",
    ["https://evil.example", "http://untrusted.example:5173"],
)
def test_bug_sec_01_live_server_rejects_untrusted_origins(api, v1, path, evil_origin):
    """Kiểm thử trực tiếp trên Docker server sống: OPTIONS tới /auth/login và /students không trả ACAO cho tên miền lạ."""
    r = api.options(
        f"{v1}{path}",
        headers={
            "Origin": evil_origin,
            "Access-Control-Request-Method": "POST",
        },
        timeout=10,
    )
    assert "Access-Control-Allow-Origin" not in r.headers, (
        f"[BUG-SEC-01 CHƯA FIX] Server trả Access-Control-Allow-Origin="
        f"{r.headers.get('Access-Control-Allow-Origin')} cho {evil_origin}"
    )
