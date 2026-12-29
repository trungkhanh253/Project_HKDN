"""
Bộ kiểm thử đầy đủ phần việc tích hợp Android Nhóm 2 (Phạm Trọng Linh):
1. Dashboard GET /api/v1/dashboard/session-summary (GLOBAL/OWNED, DRAFT/OPEN/CLOSED,
   FIRST_OPEN_ROSTER_ALL_STATUSES, tỷ lệ null khi mẫu số 0, RBAC & Cache-Control).
2. GET & POST /api/v1/subjects/{subject_id}/attendance-calendar:
   - course là UUID môn (không phải subject_id), dữ liệu rỗng, đồng bộ lịch 2 thiết bị,
     xung đột version (409 STALE_CALENDAR), mất phản hồi sau ghi (idempotent retry),
     validation version/ngày/quyền môn/tài khoản sinh viên.
3. Kiểm tra chuỗi Migration Alembic (1 head duy nhất) & cấu trúc bảng trên PostgreSQL.
"""
import ast
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
from uuid import uuid4

import pytest
import sqlalchemy as sa

from app import create_app, db
from app.auth import create_jwt_token, create_student_token, hash_password
from app.class_slots import ClassSlots
from app.mobile_routes import JoinDate, SpotCheck, TourCompletion
from app.models import (
    Admin,
    AttendanceSession,
    Enrollment,
    Student,
    StudentAccount,
    Subject,
)


def _auth(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def pg_env():
    """Tạo dữ liệu kiểm thử tách biệt hoàn toàn trên PostgreSQL và tự dọn sạch sau mỗi test."""
    app = create_app()
    app.config["TESTING"] = True

    tag = uuid4().hex[:8].upper()
    gv1_id = f"GV_L1_{tag}"
    gv2_id = f"GV_L2_{tag}"
    sadm_id = f"SA_L_{tag}"
    stu1_id = f"SV_L1_{tag}"
    stu2_id = f"SV_L2_{tag}"
    stu_out_id = f"SV_OUT_{tag}"
    subj1_id = f"MH_L1_{tag}"
    subj2_id = f"MH_L2_{tag}"
    subj1_uuid = str(uuid4())
    subj2_uuid = str(uuid4())
    acc_id = str(uuid4())

    with app.app_context():
        gv1 = Admin(
            admin_id=gv1_id,
            email=f"gv1_{tag.lower()}@hkdn.test",
            password=hash_password("Pass@123"),
            full_name="Giang Vien 1",
            role="ADMIN",
            is_active=True,
        )
        gv2 = Admin(
            admin_id=gv2_id,
            email=f"gv2_{tag.lower()}@hkdn.test",
            password=hash_password("Pass@123"),
            full_name="Giang Vien 2",
            role="ADMIN",
            is_active=True,
        )
        sadm = Admin(
            admin_id=sadm_id,
            email=f"sadm_{tag.lower()}@hkdn.test",
            password=hash_password("Pass@123"),
            full_name="Super Admin Test",
            role="SUPER_ADMIN",
            is_active=True,
        )
        subj1 = Subject(
            subject_id=subj1_id,
            subject_name="Mon Test Lich 1",
            instructor_id=gv1_id,
            subject_status="ACTIVE",
            uuid=subj1_uuid,
        )
        subj2 = Subject(
            subject_id=subj2_id,
            subject_name="Mon Test Lich 2",
            instructor_id=gv2_id,
            subject_status="ACTIVE",
            uuid=subj2_uuid,
        )
        stu1 = Student(student_id=stu1_id, full_name="Sinh Vien Mot")
        stu2 = Student(student_id=stu2_id, full_name="Sinh Vien Hai")
        stu_out = Student(student_id=stu_out_id, full_name="Sinh Vien Ngoai Lop")

        db.session.add_all([gv1, gv2, sadm, subj1, subj2, stu1, stu2, stu_out])
        db.session.flush()

        enr1 = Enrollment(student_id=stu1_id, subject_id=subj1_id, enrollment_status="Enrolled")
        enr2 = Enrollment(student_id=stu2_id, subject_id=subj1_id, enrollment_status="Enrolled")
        enr_other = Enrollment(student_id=stu_out_id, subject_id=subj2_id, enrollment_status="Enrolled")
        stu_acc = StudentAccount(
            account_id=acc_id,
            student_id=stu1_id,
            email=f"sv1_{tag.lower()}@hkdn.test",
            password=hash_password("Student@123"),
        )
        db.session.add_all([enr1, enr2, enr_other, stu_acc])
        db.session.commit()

        enr_uuids = [enr1.uuid, enr2.uuid, enr_other.uuid]
        gv1_tok = create_jwt_token(gv1.admin_id, gv1.email, gv1.role)
        gv2_tok = create_jwt_token(gv2.admin_id, gv2.email, gv2.role)
        sadm_tok = create_jwt_token(sadm.admin_id, sadm.email, sadm.role)
        stu_tok = create_student_token(stu_acc)

    ctx = {
        "app": app,
        "client": app.test_client(),
        "gv1_id": gv1_id,
        "gv2_id": gv2_id,
        "sadm_id": sadm_id,
        "stu1_id": stu1_id,
        "stu2_id": stu2_id,
        "stu_out_id": stu_out_id,
        "subj1_id": subj1_id,
        "subj2_id": subj2_id,
        "subj1_uuid": subj1_uuid,
        "subj2_uuid": subj2_uuid,
        "gv1_headers": _auth(gv1_tok),
        "gv2_headers": _auth(gv2_tok),
        "sadm_headers": _auth(sadm_tok),
        "stu_headers": _auth(stu_tok),
    }

    try:
        yield ctx
    finally:
        with app.app_context():
            now = datetime.utcnow()
            sess_ids = [
                row[0]
                for row in db.session.query(AttendanceSession.session_id)
                .filter(AttendanceSession.subject_id.in_([subj1_id, subj2_id]))
                .all()
            ]
            if sess_ids:
                SpotCheck.query.filter(SpotCheck.session_id.in_(sess_ids)).delete(synchronize_session=False)

            ClassSlots.query.filter(ClassSlots.course.in_([subj1_uuid, subj2_uuid])).delete(synchronize_session=False)
            JoinDate.query.filter(JoinDate.enrollment_uuid.in_(enr_uuids)).delete(synchronize_session=False)
            # Xóa mềm tài khoản/môn/SV tạm thay vì xóa cứng bảng lịch sử append-only (audit/events)
            StudentAccount.query.filter_by(account_id=acc_id).update({"deleted_at": now}, synchronize_session=False)
            Enrollment.query.filter(Enrollment.subject_id.in_([subj1_id, subj2_id])).update(
                {"deleted_at": now, "updated_at": now}, synchronize_session=False
            )
            Student.query.filter(Student.student_id.in_([stu1_id, stu2_id, stu_out_id])).update(
                {"deleted_at": now, "updated_at": now}, synchronize_session=False
            )
            Subject.query.filter(Subject.subject_id.in_([subj1_id, subj2_id])).update(
                {"deleted_at": now, "updated_at": now}, synchronize_session=False
            )
            Admin.query.filter(Admin.admin_id.in_([gv1_id, gv2_id, sadm_id])).update(
                {"deleted_at": now, "updated_at": now}, synchronize_session=False
            )
            db.session.commit()


# ============================================================================
# 1. DASHBOARD GET /api/v1/dashboard/session-summary
# ============================================================================

def test_dashboard_session_summary_contract_scope_and_calculations(pg_env):
    client = pg_env["client"]
    gv1 = pg_env["gv1_headers"]
    gv2 = pg_env["gv2_headers"]
    sadm = pg_env["sadm_headers"]
    stu = pg_env["stu_headers"]
    s1 = pg_env["subj1_id"]
    s2 = pg_env["subj2_id"]

    # 1. Kiểm tra phân quyền & query param
    assert client.get("/api/v1/dashboard/session-summary").status_code == 401
    assert client.get("/api/v1/dashboard/session-summary", headers=stu).status_code == 403
    assert client.get("/api/v1/dashboard/session-summary?scope=GLOBAL", headers=gv1).status_code == 422

    # 2. Giảng viên mới chưa có buổi nào -> mẫu số = 0, present_percent = null
    r_empty = client.get("/api/v1/dashboard/session-summary", headers=gv1)
    assert r_empty.status_code == 200
    assert r_empty.headers.get("Cache-Control") == "no-store"
    empty_body = r_empty.get_json()
    assert empty_body == {
        "scope": "OWNED",
        "actor_id": pg_env["gv1_id"],
        "denominator": "FIRST_OPEN_ROSTER_ALL_STATUSES",
        "total_sessions": 0,
        "opened_sessions": 0,
        "states": {"DRAFT": 0, "OPEN": 0, "CLOSED": 0},
        "counts": {"ON_TIME": 0, "LATE": 0, "ABSENT": 0, "EXCUSED": 0, "UNRECORDED": 0},
        "eligible_entries": 0,
        "present_entries": 0,
        "present_percent": None,
    }

    def _create_session(hdrs, subject_id, hour, open_it=True):
        sid = str(uuid4())
        r_c = client.post(
            f"/api/v1/subjects/{subject_id}/sessions",
            headers=hdrs,
            json={
                "session_id": sid,
                "title": f"Buoi {hour}h",
                "starts_at": f"2026-12-10T{hour:02d}:00:00Z",
                "ends_at": f"2026-12-10T{hour + 1:02d}:00:00Z",
            },
        )
        assert r_c.status_code == 201, r_c.get_data(as_text=True)
        if open_it:
            r_o = client.post(
                f"/api/v1/subjects/{subject_id}/sessions/{sid}/state",
                headers=hdrs,
                json={"state": "OPEN", "expected_version": 0},
            )
            assert r_o.status_code == 200, r_o.get_data(as_text=True)
        return sid

    # Tạo cho GV1: 1 DRAFT (không tính vào mẫu số), 1 OPEN, 1 CLOSED; tạo cho GV2: 1 OPEN
    _create_session(gv1, s1, hour=2, open_it=False)
    open_sid = _create_session(gv1, s1, hour=4, open_it=True)
    closed_sid = _create_session(gv1, s1, hour=6, open_it=True)
    _create_session(gv2, s2, hour=8, open_it=True)

    # Ghi nhận kết quả: open_sid -> stu1 ON_TIME, stu2 EXCUSED; closed_sid -> stu1 LATE, stu2 UNRECORDED
    for sess_id, student_id, status_val in (
        (open_sid, pg_env["stu1_id"], "ON_TIME"),
        (open_sid, pg_env["stu2_id"], "EXCUSED"),
        (closed_sid, pg_env["stu1_id"], "LATE"),
    ):
        r_res = client.put(
            f"/api/v1/subjects/{s1}/sessions/{sess_id}/results/{student_id}",
            headers=gv1,
            json={
                "event_id": str(uuid4()),
                "status": status_val,
                "reason": "Ghi nhan test",
                "expected_version": 0,
                "expected_session_version": 1,
            },
        )
        assert r_res.status_code == 200, r_res.get_data(as_text=True)

    r_close = client.post(
        f"/api/v1/subjects/{s1}/sessions/{closed_sid}/state",
        headers=gv1,
        json={"state": "CLOSED", "expected_version": 1},
    )
    assert r_close.status_code == 200

    # GV1 chỉ thấy 3 buổi của mình (1 DRAFT, 1 OPEN, 1 CLOSED); mẫu số = 2 buổi đã mở x 2 SV = 4; có mặt = 1 ON_TIME + 1 LATE = 2 -> 50.0%
    r_gv1 = client.get("/api/v1/dashboard/session-summary", headers=gv1)
    assert r_gv1.status_code == 200
    assert r_gv1.get_json() == {
        "scope": "OWNED",
        "actor_id": pg_env["gv1_id"],
        "denominator": "FIRST_OPEN_ROSTER_ALL_STATUSES",
        "total_sessions": 3,
        "opened_sessions": 2,
        "states": {"DRAFT": 1, "OPEN": 1, "CLOSED": 1},
        "counts": {"ON_TIME": 1, "LATE": 1, "ABSENT": 0, "EXCUSED": 1, "UNRECORDED": 1},
        "eligible_entries": 4,
        "present_entries": 2,
        "present_percent": 50.0,
    }

    # SUPER_ADMIN thấy scope GLOBAL (bao gồm cả buổi của GV1 và GV2)
    r_global = client.get("/api/v1/dashboard/session-summary", headers=sadm)
    assert r_global.status_code == 200
    g_body = r_global.get_json()
    assert g_body["scope"] == "GLOBAL"
    assert g_body["actor_id"] == pg_env["sadm_id"]
    assert g_body["total_sessions"] >= 4
    assert g_body["opened_sessions"] >= 3
    assert g_body["eligible_entries"] >= 5


# ============================================================================
# 2. ATTENDANCE CALENDAR: ĐỒNG BỘ 2 THIẾT BỊ, XUNG ĐỘT VERSION, RETRY, RBAC
# ============================================================================

def test_attendance_calendar_two_device_sync_stale_conflict_and_retry(pg_env):
    client = pg_env["client"]
    gv1 = pg_env["gv1_headers"]
    gv2 = pg_env["gv2_headers"]
    stu = pg_env["stu_headers"]
    url = f"/api/v1/subjects/{pg_env['subj1_id']}/attendance-calendar"

    # 1. Phân quyền cơ bản
    assert client.get(url).status_code == 401
    assert client.get(url, headers=gv2).status_code == 403
    assert client.get(url, headers=stu).status_code == 403
    assert client.get("/api/v1/subjects/MH_KHONG_TON_TAI/attendance-calendar", headers=gv1).status_code == 404

    # 2. GET lần đầu trả course là UUID môn (KHÔNG phải subject_id), version=0, data rỗng
    r_init = client.get(url, headers=gv1)
    assert r_init.status_code == 200
    init_body = r_init.get_json()
    assert init_body["course"] == pg_env["subj1_uuid"]
    assert init_body["course"] != pg_env["subj1_id"]
    assert init_body["version"] == 0
    assert init_body["data"] == {"sessions": [], "ignored": [], "joined": {}, "excused": {}}

    # 3. Gửi mã subject_id thay cho UUID -> 409 COURSE_CHANGED
    r_wrong_course = client.post(
        url,
        headers=gv1,
        json={"course": pg_env["subj1_id"], "version": 0, "data": init_body["data"]},
    )
    assert r_wrong_course.status_code == 409
    assert r_wrong_course.get_json()["error"]["code"] == "COURSE_CHANGED"

    # 4. Dữ liệu rỗng lần đầu -> lưu thành công và trả version >= 1
    r_empty_save = client.post(
        url,
        headers=gv1,
        json={"course": pg_env["subj1_uuid"], "version": 0, "data": init_body["data"]},
    )
    assert r_empty_save.status_code == 200
    assert r_empty_save.get_json()["version"] == 1

    # 5. Mô phỏng 2 thiết bị (Máy A & Máy B) cùng đọc version=1
    dev_a = client.get(url, headers=gv1).get_json()
    dev_b = client.get(url, headers=gv1).get_json()
    assert dev_a["version"] == 1 and dev_b["version"] == 1

    # Máy A cập nhật trước -> version lên 2
    dev_a["data"]["sessions"] = ["20261215"]
    dev_a["data"]["joined"] = {pg_env["stu1_id"]: "20261210"}
    r_a = client.post(url, headers=gv1, json=dev_a)
    assert r_a.status_code == 200
    assert r_a.get_json()["version"] == 2

    # Máy B ghi đè bằng bản cũ version=1 -> PHẢI bị chặn 409 STALE_CALENDAR
    dev_b["data"]["sessions"] = ["20261216"]
    r_b_stale = client.post(url, headers=gv1, json=dev_b)
    assert r_b_stale.status_code == 409
    assert r_b_stale.get_json()["error"]["code"] == "STALE_CALENDAR"

    # Máy B đọc lại từ server (version=2), hợp nhất thay đổi và gửi lại -> thành công version=3
    dev_b_reload = client.get(url, headers=gv1).get_json()
    assert dev_b_reload["version"] == 2
    assert dev_b_reload["data"]["sessions"] == ["20261215"]
    merged_data = {
        "sessions": ["20261215", "20261216"],
        "ignored": ["20261215"],
        "joined": {pg_env["stu1_id"]: "20261210"},
        "excused": {pg_env["stu2_id"]: ["20261216"]},
    }
    r_b_retry = client.post(
        url,
        headers=gv1,
        json={"course": pg_env["subj1_uuid"], "version": 2, "data": merged_data},
    )
    assert r_b_retry.status_code == 200
    assert r_b_retry.get_json()["version"] == 3

    # 6. Mất phản hồi sau ghi: Máy B gửi lại y nguyên gói cũ (version=2, cùng merged_data) -> trả 200 version=3 (idempotent)
    r_lost_resp_retry = client.post(
        url,
        headers=gv1,
        json={"course": pg_env["subj1_uuid"], "version": 2, "data": merged_data},
    )
    assert r_lost_resp_retry.status_code == 200
    assert r_lost_resp_retry.get_json()["version"] == 3

    # 7. Kiểm tra validation version chặt (sai kiểu / âm -> 422; version tương lai -> 409 STALE_CALENDAR)
    for bad_ver in ("3", True, -1):
        r_bad_ver = client.post(
            url,
            headers=gv1,
            json={"course": pg_env["subj1_uuid"], "version": bad_ver, "data": merged_data},
        )
        assert r_bad_ver.status_code == 422, f"version={bad_ver!r} phải trả 422, nhận {r_bad_ver.status_code}"

    r_future_ver = client.post(
        url,
        headers=gv1,
        json={"course": pg_env["subj1_uuid"], "version": 99, "data": merged_data},
    )
    assert r_future_ver.status_code == 409
    assert r_future_ver.get_json()["error"]["code"] == "STALE_CALENDAR"

    # 8. Sinh viên ngoài lớp trong joined -> 409 ENROLLMENT_CHANGED; ngày tương lai -> 422
    r_unenrolled = client.post(
        url,
        headers=gv1,
        json={
            "course": pg_env["subj1_uuid"],
            "version": 3,
            "data": {**merged_data, "joined": {pg_env["stu_out_id"]: "20261210"}},
        },
    )
    assert r_unenrolled.status_code == 409
    assert r_unenrolled.get_json()["error"]["code"] == "ENROLLMENT_CHANGED"

    r_future_join = client.post(
        url,
        headers=gv1,
        json={
            "course": pg_env["subj1_uuid"],
            "version": 3,
            "data": {**merged_data, "joined": {pg_env["stu1_id"]: "20990101"}},
        },
    )
    assert r_future_join.status_code == 422


# ============================================================================
# 3. KIỂM TRA MIGRATION ALEMBIC (1 HEAD DUY NHẤT) & BẢNG TRÊN POSTGRESQL
# ============================================================================

def test_alembic_migrations_have_single_linear_head_and_mobile_tables_exist():
    versions_dir = Path(__file__).resolve().parent.parent / "migrations" / "versions"
    revisions: Dict[str, Optional[str]] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        rev = down = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name == "revision":
                    rev = ast.literal_eval(node.value)
                elif name == "down_revision":
                    down = ast.literal_eval(node.value)
        assert rev is not None, f"Thiếu revision trong {py_file.name}"
        revisions[rev] = down

    referenced = {d for d in revisions.values() if isinstance(d, str)}
    heads: List[str] = [r for r in revisions if r not in referenced]
    assert len(heads) == 1, f"Phát hiện nhiều migration heads: {heads}"
    assert heads[0] == "20261228_class_slots"

    app = create_app()
    with app.app_context():
        insp = sa.inspect(db.engine)
        for table_name, required_cols in (
            ("mobile_class_slots", {"course", "data", "version"}),
            ("mobile_join_dates", {"enrollment_uuid", "joined_on", "version"}),
            ("mobile_tour_completion", {"role", "account"}),
            ("mobile_spot_checks", {"session_id", "student_id", "result", "version", "actor_id"}),
        ):
            assert insp.has_table(table_name), f"Thiếu bảng migration '{table_name}' trên PostgreSQL"
            cols = {c["name"] for c in insp.get_columns(table_name)}
            assert required_cols.issubset(cols), f"Bảng {table_name} thiếu cột: {required_cols - cols}"
