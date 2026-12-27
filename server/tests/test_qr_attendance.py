"""
Kiểm thử endpoint công bố luồng QR mới (`GET /api/v1/attendance/qr/capabilities`)
để đảm bảo tương thích với App Android Nhóm 2 (ẩn nút quét QR an toàn) sau khi tích hợp lại QR.
"""
import os
from uuid import uuid4

import pytest
import requests

from app import qr_routes


def test_qr_constants_match_android_contract():
    assert qr_routes.QR_PROTOCOL == "IRIAEGIS_QR_V1"
    assert qr_routes.QR_CAPTURE_CONTRACT == "LOCAL_ACTIVE_PASSIVE_PHOTO_V1"
    assert qr_routes.QR_VERIFICATION_CONTRACT == "SERVER_R50_PHOTO_V1"


@pytest.fixture
def qr_base_url():
    base = os.getenv("TEST_BASE_URL", "http://localhost:5000").rstrip("/")
    try:
        requests.get(f"{base}/health", timeout=2)
    except requests.RequestException:
        pytest.skip(f"Server chưa chạy tại {base}")
    return f"{base}/api/v1"


@pytest.mark.api
def test_qr_capabilities_requires_auth(qr_base_url):
    r_missing = requests.get(f"{qr_base_url}/attendance/qr/capabilities", timeout=5)
    assert r_missing.status_code == 401

    r_bad = requests.get(
        f"{qr_base_url}/attendance/qr/capabilities",
        headers={"Authorization": "Bearer invalid.jwt.token"},
        timeout=5,
    )
    assert r_bad.status_code == 401


@pytest.mark.api
def test_qr_capabilities_returns_enabled_for_authenticated_user(qr_base_url):
    email = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
    password = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
    r_login = requests.post(
        f"{qr_base_url}/auth/login",
        json={"email": email, "password": password},
        timeout=5,
    )
    if r_login.status_code != 200:
        pytest.skip("Chưa có tài khoản admin mẫu để test capabilities")

    headers = {"Authorization": f"Bearer {r_login.json()['access_token']}"}
    r_cap = requests.get(f"{qr_base_url}/attendance/qr/capabilities", headers=headers, timeout=5)
    assert r_cap.status_code == 200
    assert r_cap.headers.get("Cache-Control") == "no-store"
    body = r_cap.json()
    assert body["enabled"] is True
    assert body["face_model"] == "r50"
    assert body["checkin_content_type"] == "multipart/form-data"
    assert body["protocol"] == "IRIAEGIS_QR_V1"
    assert body["context_contract"] == "IRIAEGIS_CONTEXT_V1"


@pytest.mark.api
def test_removed_qr_endpoints_return_404(qr_base_url):
    sid = str(uuid4())
    assert requests.post(f"{qr_base_url}/subjects/TEST/sessions/{sid}/qr/tickets", json={}, timeout=5).status_code == 404
    assert requests.post(f"{qr_base_url}/student/me/qr-check-ins/prepare", json={}, timeout=5).status_code == 404
    assert requests.post(f"{qr_base_url}/student/me/qr-check-ins", timeout=5).status_code == 404
