"""
Bộ test tự động cho 4 API Context Policy (subject & session) — Minh Tuyên.
Chạy bằng lệnh: docker compose exec api pytest tests/test_context_policy.py -v
"""

import uuid
import pytest

pytestmark = pytest.mark.api


def _create_subject(api, v1, auth, subject_id: str):
    r = api.post(
        f"{v1}/subjects",
        headers=auth,
        json={
            "subject_id": subject_id,
            "subject_name": f"Subject {subject_id}",
            "credits": 3,
            "semester": "2026-1",
            "start_date": "2026-09-01",
            "end_date": "2026-12-31",
        },
        timeout=10,
    )
    assert r.status_code in (200, 201), f"Tạo môn học thất bại: {r.status_code} {r.text}"
    return r.json()


def _create_session(api, v1, auth, subject_id: str):
    session_id = str(uuid.uuid4())
    r = api.post(
        f"{v1}/subjects/{subject_id}/sessions",
        headers=auth,
        json={
            "session_id": session_id,
            "title": "Buoi hoc test",
            "starts_at": "2026-10-01T08:00:00Z",
            "ends_at": "2026-10-01T10:00:00Z",
        },
        timeout=10,
    )
    assert r.status_code in (200, 201), f"Tạo buổi học thất bại: {r.status_code} {r.text}"
    return session_id


def test_subject_context_policy_crud_and_conflict(api, v1, auth):
    subject_id = f"SUB-{uuid.uuid4().hex[:8]}"
    _create_subject(api, v1, auth, subject_id)

    # 1. GET khi chưa cấu hình
    r_get = api.get(f"{v1}/subjects/{subject_id}/context-policy", headers=auth, timeout=10)
    assert r_get.status_code == 200, r_get.text
    body = r_get.json()
    assert body["configured"] is False
    assert body["version"] == 0
    assert body["policy"] is None

    # 2. PUT cấu hình GPS hợp lệ
    gps_policy = {
        "contract": "IRIAEGIS_CONTEXT_V1",
        "mode": "GPS",
        "lat": 10.762622,
        "lon": 106.660172,
        "radius_m": 100,
        "bssids": [],
        "min_rssi": None,
    }
    r_put = api.put(
        f"{v1}/subjects/{subject_id}/context-policy",
        headers=auth,
        json={"expected_version": 0, "policy": gps_policy},
        timeout=10,
    )
    assert r_put.status_code == 200, r_put.text
    put_body = r_put.json()
    assert put_body["configured"] is True
    assert put_body["version"] == 1
    assert put_body["policy"]["mode"] == "GPS"

    # 3. PUT lại với expected_version cũ -> 409 POLICY_CONFLICT
    r_conflict = api.put(
        f"{v1}/subjects/{subject_id}/context-policy",
        headers=auth,
        json={"expected_version": 0, "policy": gps_policy},
        timeout=10,
    )
    assert r_conflict.status_code == 409, r_conflict.text
    assert r_conflict.json()["error"]["code"] == "POLICY_CONFLICT"

    # 4. PUT với dữ liệu sai -> 422
    bad_policy = {**gps_policy, "mode": "INVALID_MODE"}
    r_bad = api.put(
        f"{v1}/subjects/{subject_id}/context-policy",
        headers=auth,
        json={"expected_version": 1, "policy": bad_policy},
        timeout=10,
    )
    assert r_bad.status_code == 422, r_bad.text


def test_session_context_policy_crud_and_conflict(api, v1, auth):
    subject_id = f"SUB-{uuid.uuid4().hex[:8]}"
    _create_subject(api, v1, auth, subject_id)
    session_id = _create_session(api, v1, auth, subject_id)

    # 1. GET khi chưa cấu hình
    r_get = api.get(
        f"{v1}/subjects/{subject_id}/sessions/{session_id}/context-policy",
        headers=auth,
        timeout=10,
    )
    assert r_get.status_code == 200, r_get.text
    assert r_get.json()["configured"] is False

    # 2. PUT cấu hình WIFI hợp lệ
    wifi_policy = {
        "contract": "IRIAEGIS_CONTEXT_V1",
        "mode": "WIFI",
        "lat": None,
        "lon": None,
        "radius_m": None,
        "bssids": ["AA:BB:CC:DD:EE:FF"],
        "min_rssi": -70,
    }
    r_put = api.put(
        f"{v1}/subjects/{subject_id}/sessions/{session_id}/context-policy",
        headers=auth,
        json={"expected_version": 0, "policy": wifi_policy},
        timeout=10,
    )
    assert r_put.status_code == 200, r_put.text
    put_body = r_put.json()
    assert put_body["configured"] is True
    assert put_body["version"] == 1
    assert put_body["policy"]["bssids"] == ["aa:bb:cc:dd:ee:ff"]

    # 3. GET lại sau khi cấu hình
    r_get2 = api.get(
        f"{v1}/subjects/{subject_id}/sessions/{session_id}/context-policy",
        headers=auth,
        timeout=10,
    )
    assert r_get2.status_code == 200, r_get2.text
    assert r_get2.json()["version"] == 1

    # 4. PUT với expected_version cũ -> 409
    r_conflict = api.put(
        f"{v1}/subjects/{subject_id}/sessions/{session_id}/context-policy",
        headers=auth,
        json={"expected_version": 0, "policy": wifi_policy},
        timeout=10,
    )
    assert r_conflict.status_code == 409, r_conflict.text
