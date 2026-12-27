"""
Bộ kiểm thử bổ sung yêu cầu Web Nhóm 5 — Phần Phạm Trọng Linh:
1. PUT /api/v1/admins/{admin_id} — Cập nhật tài khoản Admin / Giảng viên (CRUD, RBAC, validate, disable).
2. DELETE /api/v1/admins/{admin_id} — Xóa mềm tài khoản Admin / Giảng viên (SUPER_ADMIN, chặn tự xóa).
3. Hệ thống Sao lưu & Khôi phục dữ liệu (Backup & Restore):
   - POST   /api/v1/system/backups
   - GET    /api/v1/system/backups
   - GET    /api/v1/system/backups/{backup_id}
   - DELETE /api/v1/system/backups/{backup_id}
   - POST   /api/v1/system/backups/{backup_id}/restore
   - POST   /api/v1/system/restore
"""

import copy
import json
import os
import uuid
from typing import Dict

import pytest
import requests


def _base_url() -> str:
    return os.getenv("TEST_BASE_URL", "http://localhost:5000").rstrip("/")


def _v1() -> str:
    return f"{_base_url()}/api/v1"


def _login(session: requests.Session, email: str, password: str) -> Dict:
    r = session.post(
        f"{_v1()}/auth/login",
        json={"email": email, "password": password},
        timeout=10,
    )
    assert r.status_code == 200, f"Login thất bại ({email}): {r.status_code} {r.text}"
    return r.json()


def _auth_header(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def http_session():
    s = requests.Session()
    yield s
    s.close()


@pytest.fixture(scope="module")
def super_ctx(http_session):
    email = os.getenv("TEST_ADMIN_EMAIL", "admin@hkdn.edu.vn")
    password = os.getenv("TEST_ADMIN_PASSWORD", "admin123")
    data = _login(http_session, email, password)
    admin_obj = data.get("admin") or data.get("user") or {}
    return {
        "headers": _auth_header(data["access_token"]),
        "admin_id": admin_obj.get("admin_id", "SADM_001"),
        "email": email,
    }


@pytest.fixture(scope="module")
def gv_ctx(http_session):
    email = os.getenv("TEST_LECTURER_EMAIL", "lecturer@hkdn.edu.vn")
    password = os.getenv("TEST_LECTURER_PASSWORD", "lecturer123")
    data = _login(http_session, email, password)
    admin_obj = data.get("admin") or data.get("user") or {}
    return {
        "headers": _auth_header(data["access_token"]),
        "admin_id": admin_obj.get("admin_id", "ADM_001"),
        "email": email,
    }


def _register_temp_admin(http_session: requests.Session, super_headers: Dict[str, str]) -> Dict[str, str]:
    suffix = uuid.uuid4().hex[:6].upper()
    admin_id = f"ADM_L5_{suffix}"
    email = f"adm_l5_{suffix.lower()}@hkdn.local"
    password = "TempPassword@123"
    r = http_session.post(
        f"{_v1()}/auth/register",
        headers=super_headers,
        json={
            "admin_id": admin_id,
            "admin_code": f"GVL5_{suffix}",
            "email": email,
            "password": password,
            "confirm_password": password,
            "full_name": f"Giảng Viên Tạm {suffix}",
            "role": "ADMIN",
        },
        timeout=10,
    )
    assert r.status_code in (200, 201), f"Tạo admin tạm thất bại: {r.status_code} {r.text}"
    created = r.json().get("admin") or r.json().get("user") or {}
    actual_id = created.get("admin_id", admin_id)
    login_data = _login(http_session, email, password)
    return {
        "admin_id": actual_id,
        "email": email,
        "password": password,
        "token": login_data["access_token"],
        "headers": _auth_header(login_data["access_token"]),
    }


# =====================================================================
# PHẦN 1: PUT /api/v1/admins/{admin_id}
# =====================================================================

@pytest.mark.api
def test_w5_l01_put_admin_super_admin_update_and_disable(http_session, super_ctx):
    temp = _register_temp_admin(http_session, super_ctx["headers"])
    target_id = temp["admin_id"]

    try:
        # 1. SUPER_ADMIN cập nhật thông tin & mật khẩu mới
        new_email = f"updated_{uuid.uuid4().hex[:6]}@hkdn.local"
        r_upd = http_session.put(
            f"{_v1()}/admins/{target_id}",
            headers=super_ctx["headers"],
            json={
                "full_name": "Giảng Viên Đã Cập Nhật",
                "email": new_email.upper(),
                "phone": "0912345678",
                "gender": "Nữ",
                "description": "Bộ môn Công nghệ Phần mềm",
                "admin_code": "GV_UPDATED",
                "password": "NewPassword@456",
            },
            timeout=10,
        )
        assert r_upd.status_code == 200, r_upd.text
        body = r_upd.json()
        assert body["status"] == "updated"
        adm = body["admin"]
        assert adm["full_name"] == "Giảng Viên Đã Cập Nhật"
        assert adm["email"] == new_email
        assert adm["phone"] == "0912345678"
        assert adm["is_active"] is True
        assert "password" not in adm
        assert "face_embedding" not in adm
        assert "face_embedding_512" not in adm

        # 2. Đăng nhập thành công bằng email + mật khẩu mới
        login_new = _login(http_session, new_email, "NewPassword@456")
        new_headers = _auth_header(login_new["access_token"])

        # 3. Vô hiệu hóa tài khoản (is_active=False) -> chặn đăng nhập & chặn token
        r_disable = http_session.put(
            f"{_v1()}/admins/{target_id}",
            headers=super_ctx["headers"],
            json={"is_active": False},
            timeout=10,
        )
        assert r_disable.status_code == 200, r_disable.text
        assert r_disable.json()["admin"]["is_active"] is False

        r_login_blocked = http_session.post(
            f"{_v1()}/auth/login",
            json={"email": new_email, "password": "NewPassword@456"},
            timeout=10,
        )
        assert r_login_blocked.status_code == 403
        assert r_login_blocked.json()["error"]["code"] == "ACCOUNT_DISABLED"

        r_token_blocked = http_session.get(
            f"{_v1()}/admins/{target_id}",
            headers=new_headers,
            timeout=10,
        )
        assert r_token_blocked.status_code == 401
        assert r_token_blocked.json()["error"]["code"] == "ACCOUNT_DISABLED"

        # 4. Mở khóa lại is_active=True
        r_enable = http_session.put(
            f"{_v1()}/admins/{target_id}",
            headers=super_ctx["headers"],
            json={"is_active": True},
            timeout=10,
        )
        assert r_enable.status_code == 200
        assert r_enable.json()["admin"]["is_active"] is True
    finally:
        http_session.delete(f"{_v1()}/admins/{target_id}", headers=super_ctx["headers"], timeout=10)


@pytest.mark.api
def test_w5_l02_put_admin_rbac_validation_conflict_and_protected_fields(http_session, super_ctx, gv_ctx):
    temp = _register_temp_admin(http_session, super_ctx["headers"])
    target_id = temp["admin_id"]

    try:
        # 1. Không token -> 401
        r_no_auth = http_session.put(f"{_v1()}/admins/{target_id}", json={"full_name": "No Auth"}, timeout=10)
        assert r_no_auth.status_code == 401

        # 2. ADMIN khác không được sửa tài khoản người khác -> 403
        r_other = http_session.put(
            f"{_v1()}/admins/{target_id}",
            headers=gv_ctx["headers"],
            json={"full_name": "Hack Name"},
            timeout=10,
        )
        assert r_other.status_code == 403

        # 3. ADMIN tự sửa chính mình được phép với trường cá nhân -> 200
        r_self_ok = http_session.put(
            f"{_v1()}/admins/{target_id}",
            headers=temp["headers"],
            json={"description": "Tự cập nhật mô tả"},
            timeout=10,
        )
        assert r_self_ok.status_code == 200
        assert r_self_ok.json()["admin"]["description"] == "Tự cập nhật mô tả"

        # 4. ADMIN tự nâng role -> 403
        r_escalate = http_session.put(
            f"{_v1()}/admins/{target_id}",
            headers=temp["headers"],
            json={"role": "SUPER_ADMIN"},
            timeout=10,
        )
        assert r_escalate.status_code == 403

        # 5. Chặn ghi đè trường sinh trắc học / hệ thống -> 400
        r_prot = http_session.put(
            f"{_v1()}/admins/{target_id}",
            headers=super_ctx["headers"],
            json={"face_embedding_512": [0.1, 0.2]},
            timeout=10,
        )
        assert r_prot.status_code == 400

        # 6. Email trùng với SUPER_ADMIN hiện có -> 409 EMAIL_CONFLICT
        r_dup = http_session.put(
            f"{_v1()}/admins/{target_id}",
            headers=super_ctx["headers"],
            json={"email": super_ctx["email"]},
            timeout=10,
        )
        assert r_dup.status_code == 409
        assert r_dup.json()["error"]["code"] == "EMAIL_CONFLICT"

        # 7. Validation lỗi -> 422
        for bad_body in (
            {"email": "email-khong-hop-le"},
            {"phone": "0909abc123"},
            {"role": "ROOT"},
            {"is_active": "yes"},
            {"password": "123"},
        ):
            r_bad = http_session.put(
                f"{_v1()}/admins/{target_id}",
                headers=super_ctx["headers"],
                json=bad_body,
                timeout=10,
            )
            assert r_bad.status_code == 422, f"Kỳ vọng 422 cho {bad_body}, nhận {r_bad.status_code}: {r_bad.text}"

        # 8. Không tồn tại -> 404
        r_404 = http_session.put(
            f"{_v1()}/admins/ADM_KHONG_TON_TAI",
            headers=super_ctx["headers"],
            json={"full_name": "Test"},
            timeout=10,
        )
        assert r_404.status_code == 404
    finally:
        http_session.delete(f"{_v1()}/admins/{target_id}", headers=super_ctx["headers"], timeout=10)


# =====================================================================
# PHẦN 2: DELETE /api/v1/admins/{admin_id}
# =====================================================================

@pytest.mark.api
def test_w5_l03_delete_admin_soft_delete_rbac_and_guards(http_session, super_ctx, gv_ctx):
    temp = _register_temp_admin(http_session, super_ctx["headers"])
    target_id = temp["admin_id"]

    # 1. ADMIN thường không có quyền xóa -> 403
    r_forb = http_session.delete(f"{_v1()}/admins/{target_id}", headers=gv_ctx["headers"], timeout=10)
    assert r_forb.status_code == 403

    # 2. SUPER_ADMIN tự xóa chính mình -> 400 CANNOT_DELETE_SELF
    r_self = http_session.delete(
        f"{_v1()}/admins/{super_ctx['admin_id']}",
        headers=super_ctx["headers"],
        timeout=10,
    )
    assert r_self.status_code == 400
    assert r_self.json()["error"]["code"] == "CANNOT_DELETE_SELF"

    # 3. SUPER_ADMIN xóa mềm thành công -> 200
    r_del = http_session.delete(f"{_v1()}/admins/{target_id}", headers=super_ctx["headers"], timeout=10)
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["status"] == "deleted"
    assert r_del.json()["admin_id"] == target_id

    # 4. Xóa lần 2 -> 404
    r_del2 = http_session.delete(f"{_v1()}/admins/{target_id}", headers=super_ctx["headers"], timeout=10)
    assert r_del2.status_code == 404

    # 5. GET chi tiết sau khi xóa mềm -> 404
    r_get = http_session.get(f"{_v1()}/admins/{target_id}", headers=super_ctx["headers"], timeout=10)
    assert r_get.status_code == 404

    # 6. Tài khoản đã xóa không thể đăng nhập lại -> 401
    r_login = http_session.post(
        f"{_v1()}/auth/login",
        json={"email": temp["email"], "password": temp["password"]},
        timeout=10,
    )
    assert r_login.status_code == 401


# =====================================================================
# PHẦN 3: SYSTEM BACKUP & RESTORE
# =====================================================================

@pytest.mark.api
def test_w5_l04_backup_and_restore_rbac_guards(http_session, gv_ctx):
    # Không token -> 401
    assert http_session.get(f"{_v1()}/system/backups", timeout=10).status_code == 401
    assert http_session.post(f"{_v1()}/system/backups", timeout=10).status_code == 401

    # Giảng viên thường (ADMIN) bị chặn 403 trên tất cả API backup/restore
    assert http_session.get(f"{_v1()}/system/backups", headers=gv_ctx["headers"], timeout=10).status_code == 403
    assert http_session.post(f"{_v1()}/system/backups", headers=gv_ctx["headers"], timeout=10).status_code == 403
    assert http_session.post(
        f"{_v1()}/system/restore",
        headers=gv_ctx["headers"],
        json={"format_version": "1.0", "tables": {}},
        timeout=10,
    ).status_code == 403


@pytest.mark.api
def test_w5_l05_backup_list_download_restore_end_to_end_and_checksum(http_session, super_ctx):
    suffix = uuid.uuid4().hex[:6].upper()
    subj_id = f"MH_BKP_{suffix}"
    stud_id = f"SV_BKP_{suffix}"
    backup_id = None

    try:
        # 1. Tạo dữ liệu gốc (gồm cả các cột mới credits, description, class_name)
        r_s = http_session.post(
            f"{_v1()}/subjects",
            headers=super_ctx["headers"],
            json={
                "subject_id": subj_id,
                "subject_name": "Môn Sao Lưu Gốc",
                "credits": 4,
                "description": "Mô tả trước sao lưu",
            },
            timeout=10,
        )
        assert r_s.status_code == 201, r_s.text

        r_st = http_session.post(
            f"{_v1()}/students",
            headers=super_ctx["headers"],
            json={
                "student_id": stud_id,
                "full_name": "Trần Văn Sao Lưu",
                "class_name": "22DTHD_BKP",
                "subject_id": subj_id,
            },
            timeout=10,
        )
        assert r_st.status_code == 201, r_st.text

        # 2. Tạo bản sao lưu
        r_bkp = http_session.post(
            f"{_v1()}/system/backups",
            headers=super_ctx["headers"],
            json={"note": f"Test backup {suffix}"},
            timeout=20,
        )
        assert r_bkp.status_code == 201, r_bkp.text
        meta = r_bkp.json()["backup"]
        backup_id = meta["backup_id"]
        assert meta["format_version"] == "1.0"
        assert len(meta["checksum_sha256"]) == 64
        assert meta["counts"]["subjects"] >= 1
        assert meta["counts"]["students"] >= 1

        # 3. Liệt kê bản sao lưu -> thấy backup_id vừa tạo
        r_list = http_session.get(f"{_v1()}/system/backups", headers=super_ctx["headers"], timeout=10)
        assert r_list.status_code == 200
        ids = [b["backup_id"] for b in r_list.json()["items"]]
        assert backup_id in ids

        # 4. Tải file backup (?download=1) -> kiểm tra Content-Disposition & nội dung JSON
        r_dl = http_session.get(
            f"{_v1()}/system/backups/{backup_id}",
            headers=super_ctx["headers"],
            params={"download": "true"},
            timeout=20,
        )
        assert r_dl.status_code == 200
        assert "attachment" in r_dl.headers.get("Content-Disposition", "")
        snapshot_json = r_dl.json()
        assert snapshot_json["backup_id"] == backup_id

        # 5. Thay đổi môn học và xóa mềm sinh viên sau thời điểm sao lưu
        r_mod = http_session.put(
            f"{_v1()}/subjects/{subj_id}",
            headers=super_ctx["headers"],
            json={"credits": 1, "description": "Mô tả đã bị thay đổi"},
            timeout=10,
        )
        assert r_mod.status_code == 200
        assert r_mod.json()["credits"] == 1

        r_del_st = http_session.delete(
            f"{_v1()}/students/{stud_id}",
            headers=super_ctx["headers"],
            timeout=10,
        )
        assert r_del_st.status_code == 200
        assert http_session.get(f"{_v1()}/students/{stud_id}", headers=super_ctx["headers"], timeout=10).status_code == 404

        # 6. Khôi phục từ backup lưu trên server -> dữ liệu quay lại đúng ban đầu
        r_restore = http_session.post(
            f"{_v1()}/system/backups/{backup_id}/restore",
            headers=super_ctx["headers"],
            timeout=30,
        )
        assert r_restore.status_code == 200, r_restore.text
        assert r_restore.json()["status"] == "restored"

        r_s_after = http_session.get(f"{_v1()}/subjects/{subj_id}", headers=super_ctx["headers"], timeout=10)
        assert r_s_after.status_code == 200
        assert r_s_after.json()["subject"]["credits"] == 4
        assert r_s_after.json()["subject"]["description"] == "Mô tả trước sao lưu"

        r_st_after = http_session.get(f"{_v1()}/students/{stud_id}", headers=super_ctx["headers"], timeout=10)
        assert r_st_after.status_code == 200
        assert r_st_after.json()["student"]["class_name"] == "22DTHD_BKP"

        # 7. Kiểm tra chống giả mạo: chỉnh sửa snapshot nhưng giữ checksum cũ -> 422 INVALID_BACKUP_FILE
        tampered = copy.deepcopy(snapshot_json)
        tampered["tables"]["subjects"].append({"subject_id": "FAKE", "subject_name": "Tampered"})
        r_tampered = http_session.post(
            f"{_v1()}/system/restore",
            headers=super_ctx["headers"],
            json=tampered,
            timeout=20,
        )
        assert r_tampered.status_code == 422
        assert r_tampered.json()["error"]["code"] == "INVALID_BACKUP_FILE"

        # 8. Khôi phục bằng upload file multipart/form-data hợp lệ -> 200
        r_upload_restore = http_session.post(
            f"{_v1()}/system/restore",
            headers=super_ctx["headers"],
            files={"file": (f"{backup_id}.json", json.dumps(snapshot_json).encode("utf-8"), "application/json")},
            timeout=30,
        )
        assert r_upload_restore.status_code == 200, r_upload_restore.text

        # 9. Chặn backup_id không hợp lệ (path traversal / sai định dạng) -> 422
        r_bad_id = http_session.get(
            f"{_v1()}/system/backups/invalid_id_123",
            headers=super_ctx["headers"],
            timeout=10,
        )
        assert r_bad_id.status_code == 422

        # 10. Xóa bản sao lưu -> 200, GET lại -> 404
        r_del_bkp = http_session.delete(
            f"{_v1()}/system/backups/{backup_id}",
            headers=super_ctx["headers"],
            timeout=10,
        )
        assert r_del_bkp.status_code == 200
        assert http_session.get(
            f"{_v1()}/system/backups/{backup_id}",
            headers=super_ctx["headers"],
            timeout=10,
        ).status_code == 404
        backup_id = None

    finally:
        if backup_id:
            http_session.delete(f"{_v1()}/system/backups/{backup_id}", headers=super_ctx["headers"], timeout=10)
        http_session.delete(f"{_v1()}/students/{stud_id}", headers=super_ctx["headers"], timeout=10)
        http_session.delete(f"{_v1()}/subjects/{subj_id}", headers=super_ctx["headers"], timeout=10)
