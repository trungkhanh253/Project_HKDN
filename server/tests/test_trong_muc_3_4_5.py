"""
Bộ kiểm thử tự động toàn diện (Pytest) cho 13 API mới tích hợp - Bùi Văn Trọng (Nhóm 1 - TV4):

* MỤC 3 – Revision và Local Imports (4 API):
  1. GET  /api/v1/sync/revision-capabilities
  2. GET  /api/v1/subjects/{subject_id}/students/{student_id}/revision
  3. PUT  /api/v1/subjects/{subject_id}/students/{student_id}/revision
  4. POST /api/v1/subjects/{subject_id}/sessions/{session_id}/local-imports

* MỤC 4 – Remote Attendance Exceptions (5 API):
  5. GET  /api/v1/student/me/exceptions
  6. POST /api/v1/student/me/exceptions
  7. GET  /api/v1/subjects/{subject_id}/exceptions
  8. GET  /api/v1/subjects/{subject_id}/exceptions/{request_id}/evidence
  9. POST /api/v1/subjects/{subject_id}/exceptions/{request_id}/decision

* MỤC 5 – Context Policy (4 API):
  10. GET /api/v1/subjects/{subject_id}/context-policy
  11. PUT /api/v1/subjects/{subject_id}/context-policy
  12. GET /api/v1/subjects/{subject_id}/sessions/{session_id}/context-policy
  13. PUT /api/v1/subjects/{subject_id}/sessions/{session_id}/context-policy

Cách chạy trực tiếp (không cần bật Docker, nạp Flask App + 21 bảng SQLAlchemy SQLite thật):
  python -m pytest server/tests/test_trong_muc_3_4_5.py -v
"""
from __future__ import annotations

import io
import itertools
import secrets
import sys
import types
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from PIL import Image

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

# Phòng trường hợp môi trường Python local không cài gói pandas (chỉ được import dự phòng trong tasks.py)
sys.modules.setdefault("pandas", types.ModuleType("pandas"))

from pgvector.sqlalchemy import Vector  # noqa: E402
from sqlalchemy.ext.compiler import compiles  # noqa: E402


@compiles(Vector, "sqlite")
def _compile_pgvector_for_sqlite(element, compiler, **kw):
    return "TEXT"


def _iso_utc(dt: datetime) -> str:
    return dt.isoformat() + "Z"


def _make_image_bytes(fmt: str = "JPEG", size: tuple[int, int] = (96, 96), color: str = "steelblue") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture
def env(monkeypatch):
    """
    Khởi tạo Flask App thật (`create_app()`) cùng toàn bộ 21 bảng CSDL SQLAlchemy trên SQLite in-memory:
    - super_headers : Token Admin tổng (SUPER_ADMIN)
    - gv_headers    : Token Giảng viên A phụ trách môn `MH_TRONG_01`
    - other_headers : Token Giảng viên B phụ trách môn `MH_OTHER_02` (dùng kiểm tra chặn 403 vượt quyền)
    - sv1_headers   : Token Sinh viên `SV001` đã ghi danh vào `MH_TRONG_01`
    - sv2_headers   : Token Sinh viên `SV002` KHÔNG thuộc `MH_TRONG_01`
    """
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("SECRET_KEY", "trong-test-secret-key-" + secrets.token_hex(16))

    import app.services.token_revocation_service as rev_svc
    monkeypatch.setattr(rev_svc, "is_token_revoked", lambda _tok: False)

    from app import create_app, db
    from app.auth import create_jwt_token, create_student_token, hash_password
    from app.models import Admin, Enrollment, Student, StudentAccount, Subject

    flask_app = create_app()
    flask_app.config["TESTING"] = True

    import app.routes as routes_mod
    monkeypatch.setattr(routes_mod, "is_token_revoked", lambda _tok: False)

    with flask_app.app_context():
        seq_counter = itertools.count(1)

        def _init_sqlite_conn(dbapi_conn, _conn_record):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
            dbapi_conn.create_function("nextval", 1, lambda _name: next(seq_counter))
            dbapi_conn.create_function("hashtextextended", 2, lambda *_args: 0)
            dbapi_conn.create_function("pg_advisory_xact_lock", 1, lambda _key: 0)

        sa.event.listen(db.engine, "connect", _init_sqlite_conn)
        db.create_all()

        pw_hash = hash_password("Password@123")
        super_admin = Admin(
            admin_id="ADM_SUPER",
            email="admin@hkdn.edu.vn",
            full_name="Admin Tổng Nhà Trường",
            role="SUPER_ADMIN",
            password=pw_hash,
            seq=next(seq_counter),
        )
        gv_main = Admin(
            admin_id="ADM_GV_A",
            email="gv.trong@hkdn.edu.vn",
            full_name="Giảng Viên Phụ Trách A",
            role="ADMIN",
            password=pw_hash,
            seq=next(seq_counter),
        )
        gv_other = Admin(
            admin_id="ADM_GV_B",
            email="gv.khac@hkdn.edu.vn",
            full_name="Giảng Viên Môn Khác B",
            role="ADMIN",
            password=pw_hash,
            seq=next(seq_counter),
        )
        db.session.add_all([super_admin, gv_main, gv_other])
        db.session.flush()

        today = datetime.utcnow()
        sem_start = (today - timedelta(days=30)).strftime("%Y-%m-%d")
        sem_end = (today + timedelta(days=90)).strftime("%Y-%m-%d")

        subj_main = Subject(
            subject_id="MH_TRONG_01",
            subject_name="Lập Trình Di Động Nâng Cao",
            instructor_id="ADM_GV_A",
            created_by="ADM_GV_A",
            semester_start_date=sem_start,
            semester_end_date=sem_end,
            seq=next(seq_counter),
        )
        subj_other = Subject(
            subject_id="MH_OTHER_02",
            subject_name="Môn Của Giảng Viên Khác",
            instructor_id="ADM_GV_B",
            created_by="ADM_GV_B",
            semester_start_date=sem_start,
            semester_end_date=sem_end,
            seq=next(seq_counter),
        )

        sv1 = Student(
            student_id="SV001",
            full_name="Nguyễn Văn Sinh",
            email="sv001@student.hkdn.edu.vn",
            phone="0912345678",
            seq=next(seq_counter),
        )
        sv1_extra = Student(
            student_id="SV003",
            full_name="Lê Thị Hoa",
            email="sv003@student.hkdn.edu.vn",
            phone="0987654321",
            seq=next(seq_counter),
        )
        sv2_outside = Student(
            student_id="SV002",
            full_name="Trần Văn Ngoài Lớp",
            email="sv002@student.hkdn.edu.vn",
            phone="0933445566",
            seq=next(seq_counter),
        )
        db.session.add_all([subj_main, subj_other, sv1, sv1_extra, sv2_outside])
        db.session.flush()

        db.session.add_all(
            [
                Enrollment(
                    student_id="SV001",
                    subject_id="MH_TRONG_01",
                    enrollment_status="Enrolled",
                    seq=next(seq_counter),
                ),
                Enrollment(
                    student_id="SV003",
                    subject_id="MH_TRONG_01",
                    enrollment_status="Enrolled",
                    seq=next(seq_counter),
                ),
                Enrollment(
                    student_id="SV002",
                    subject_id="MH_OTHER_02",
                    enrollment_status="Enrolled",
                    seq=next(seq_counter),
                ),
            ]
        )
        db.session.flush()

        acc_sv1 = StudentAccount(
            account_id=str(uuid4()),
            student_id="SV001",
            email="sv001@student.hkdn.edu.vn",
            password=pw_hash,
        )
        acc_sv2 = StudentAccount(
            account_id=str(uuid4()),
            student_id="SV002",
            email="sv002@student.hkdn.edu.vn",
            password=pw_hash,
        )
        db.session.add_all([acc_sv1, acc_sv2])
        db.session.commit()

        client = flask_app.test_client()
        gv_headers = {"Authorization": "Bearer " + create_jwt_token(gv_main.admin_id, gv_main.email, gv_main.role, "access")}
        super_headers = {"Authorization": "Bearer " + create_jwt_token(super_admin.admin_id, super_admin.email, super_admin.role, "access")}
        other_headers = {"Authorization": "Bearer " + create_jwt_token(gv_other.admin_id, gv_other.email, gv_other.role, "access")}
        sv1_headers = {"Authorization": "Bearer " + create_student_token(acc_sv1)}
        sv2_headers = {"Authorization": "Bearer " + create_student_token(acc_sv2)}

        def create_session(open_now: bool = True, subject_id: str = "MH_TRONG_01", headers=None) -> str:
            sid = str(uuid4())
            now = datetime.utcnow()
            r_create = client.post(
                f"/api/v1/subjects/{subject_id}/sessions",
                headers=headers or gv_headers,
                json={
                    "session_id": sid,
                    "title": "Buổi học kiểm thử tích hợp",
                    "starts_at": _iso_utc(now - timedelta(minutes=5)),
                    "ends_at": _iso_utc(now + timedelta(minutes=55)),
                },
            )
            assert r_create.status_code == 201, r_create.get_json()
            if open_now:
                r_open = client.post(
                    f"/api/v1/subjects/{subject_id}/sessions/{sid}/state",
                    headers=headers or gv_headers,
                    json={"state": "OPEN", "expected_version": 0},
                )
                assert r_open.status_code == 200, r_open.get_json()
            return sid

        yield {
            "app": flask_app,
            "db": db,
            "client": client,
            "super_headers": super_headers,
            "gv_headers": gv_headers,
            "other_headers": other_headers,
            "sv1_headers": sv1_headers,
            "sv2_headers": sv2_headers,
            "gv_email": gv_main.email,
            "subject_id": "MH_TRONG_01",
            "other_subject_id": "MH_OTHER_02",
            "create_session": create_session,
        }

        db.session.remove()
        db.engine.dispose()


# ==============================================================================
# MỤC 3: REVISION VÀ LOCAL IMPORTS (4 API)
# ==============================================================================


def test_m3_01_revision_capabilities_auth_and_table_readiness(env):
    """API 1: Kiểm tra trạng thái sẵn sàng của cơ chế đồng bộ theo phiên bản (/sync/revision-capabilities)."""
    c = env["client"]

    # 1. Không gửi token -> 401; dùng nhầm token Sinh viên -> 401/403
    assert c.get("/api/v1/sync/revision-capabilities").status_code == 401
    assert c.get("/api/v1/sync/revision-capabilities", headers=env["sv1_headers"]).status_code in (401, 403)

    # 2. Giảng viên gọi khi đủ 4 bảng cộng tác -> 200 enabled=True
    r_ok = c.get("/api/v1/sync/revision-capabilities", headers=env["gv_headers"])
    assert r_ok.status_code == 200
    body = r_ok.get_json()
    assert body == {
        "contract": "IRIAEGIS_SYNC_REVISION_V1",
        "enabled": True,
        "tables": ["students"],
    }

    # 3. Khi thiếu bảng cộng tác (chưa migrate đủ) -> trả enabled=False an toàn, không văng lỗi 500
    from app.collaboration_models import LocalAttendanceImport

    LocalAttendanceImport.__table__.drop(env["db"].engine)
    r_disabled = c.get("/api/v1/sync/revision-capabilities", headers=env["gv_headers"])
    assert r_disabled.status_code == 200
    assert r_disabled.get_json()["enabled"] is False


def test_m3_02_get_student_revision_rbac_and_enrollment_scope(env):
    """API 2: Xem phiên bản hồ sơ sinh viên trong môn học (GET .../students/{id}/revision)."""
    c = env["client"]
    subj = env["subject_id"]

    # 1. Giảng viên phụ trách xem SV trong lớp -> 200, chỉ lộ 3 trường hồ sơ cho phép
    r_ok = c.get(f"/api/v1/subjects/{subj}/students/SV001/revision", headers=env["gv_headers"])
    assert r_ok.status_code == 200
    data = r_ok.get_json()
    assert data["student_id"] == "SV001"
    assert isinstance(data["seq"], int) and data["seq"] > 0
    assert data["fields"] == {
        "email": "sv001@student.hkdn.edu.vn",
        "full_name": "Nguyễn Văn Sinh",
        "phone": "0912345678",
    }

    # 2. Giảng viên môn khác cố xem trộm -> 403 FORBIDDEN
    r_forbidden = c.get(f"/api/v1/subjects/{subj}/students/SV001/revision", headers=env["other_headers"])
    assert r_forbidden.status_code == 403

    # 3. Sinh viên không học môn này -> 409 NOT_ENROLLED
    r_not_enrolled = c.get(f"/api/v1/subjects/{subj}/students/SV002/revision", headers=env["gv_headers"])
    assert r_not_enrolled.status_code == 409
    assert r_not_enrolled.get_json()["error"]["code"] == "NOT_ENROLLED"


def test_m3_03_put_student_revision_optimistic_lock_idempotency_and_rbac(env):
    """API 3: Gộp thông tin sinh viên chống ghi đè giữa nhiều thiết bị (PUT .../students/{id}/revision)."""
    c = env["client"]
    subj = env["subject_id"]
    path = f"/api/v1/subjects/{subj}/students/SV001/revision"

    base = c.get(path, headers=env["gv_headers"]).get_json()
    old_seq = base["seq"]
    ev_id = str(uuid4())
    merge_body = {
        "event_id": ev_id,
        "expected_seq": old_seq,
        "fields": {
            "full_name": "Nguyễn Văn Sinh Đã Gộp",
            "phone": "0905112233",
        },
    }

    # 1. Giảng viên khác không phụ trách môn cố sửa -> 403 FORBIDDEN
    assert c.put(path, headers=env["other_headers"], json=merge_body).status_code == 403

    # 2. Giảng viên phụ trách cập nhật đúng expected_seq -> 200, seq tăng mới
    r_first = c.put(path, headers=env["gv_headers"], json=merge_body)
    assert r_first.status_code == 200
    updated = r_first.get_json()
    assert updated["seq"] > old_seq
    assert updated["fields"]["full_name"] == "Nguyễn Văn Sinh Đã Gộp"
    assert updated["fields"]["phone"] == "0905112233"

    # 3. Gửi đúp lại đúng cùng event_id + cùng nội dung (mạng lag retry) -> 200, giữ nguyên seq không nhân đôi
    r_retry = c.put(path, headers=env["gv_headers"], json=merge_body)
    assert r_retry.status_code == 200
    assert r_retry.get_json()["seq"] == updated["seq"]

    # 4. Tái sử dụng event_id cũ nhưng sửa nội dung khác -> 409 EVENT_CONFLICT
    r_ev_conflict = c.put(
        path,
        headers=env["gv_headers"],
        json={**merge_body, "fields": {"full_name": "Nội Dung Khác"}},
    )
    assert r_ev_conflict.status_code == 409
    assert r_ev_conflict.get_json()["error"]["code"] == "EVENT_CONFLICT"

    # 5. Máy thứ 2 vẫn cầm expected_seq cũ gửi lên -> 409 VERSION_CONFLICT kèm bản current mới nhất
    r_stale = c.put(
        path,
        headers=env["gv_headers"],
        json={
            "event_id": str(uuid4()),
            "expected_seq": old_seq,
            "fields": {"full_name": "Máy Thứ Hai Ghi Đè Nhầm"},
        },
    )
    assert r_stale.status_code == 409
    stale_json = r_stale.get_json()
    assert stale_json["error"]["code"] == "VERSION_CONFLICT"
    assert stale_json["current"]["fields"]["full_name"] == "Nguyễn Văn Sinh Đã Gộp"


def test_m3_04_put_student_revision_strict_profile_validation_fix(env):
    """API 3 (Kiểm chứng bản vá lỗi 1): Chặn sửa trường cấm, Họ tên có số/ký tự lạ, SĐT rác và Email sai chuẩn."""
    c = env["client"]
    path = f"/api/v1/subjects/{env['subject_id']}/students/SV001/revision"
    cur_seq = c.get(path, headers=env["gv_headers"]).get_json()["seq"]

    bad_payloads = [
        {"has_iris": "1"},                          # Trường sinh trắc học không cho phép sửa qua API gộp hồ sơ
        {"full_name": "   "},                       # Họ tên rỗng
        {"full_name": "Nguyen Van 123 @@@"},        # Họ tên chứa chữ số và ký tự đặc biệt
        {"phone": "---"},                           # SĐT chỉ toàn dấu gạch ngang (lỗi cũ từng lọt 200 OK)
        {"phone": "123"},                           # SĐT quá ngắn (<7 chữ số)
        {"phone": "0912abc678"},                    # SĐT lẫn chữ cái
        {"email": "sai..dinh.dang@a.b"},            # Email chứa 2 dấu chấm liên tiếp / tên miền 1 ký tự
    ]
    for bad_fields in bad_payloads:
        resp = c.put(
            path,
            headers=env["gv_headers"],
            json={
                "event_id": str(uuid4()),
                "expected_seq": cur_seq,
                "fields": bad_fields,
            },
        )
        assert resp.status_code == 422, f"Đáng lẽ phải chặn 422 cho {bad_fields}, nhưng nhận {resp.status_code}"

    # Đảm bảo dữ liệu gốc trong CSDL không hề bị thay đổi sau các lần gửi lỗi
    after = c.get(path, headers=env["gv_headers"]).get_json()
    assert after["seq"] == cur_seq
    assert after["fields"]["full_name"] == "Nguyễn Văn Sinh"


def test_m3_05_local_imports_success_idempotency_and_no_overwrite(env):
    """API 4: Đồng bộ kết quả điểm danh khuôn mặt ngoại tuyến lên buổi học đang mở (POST .../local-imports)."""
    from app.collaboration_models import LocalAttendanceImport
    from app.models import SessionResult, SessionResultEvent

    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=True)
    path = f"/api/v1/subjects/{subj}/sessions/{sid}/local-imports"

    src_id = str(uuid4())
    batch_body = {
        "event_id": str(uuid4()),
        "expected_session_version": 1,
        "records": [
            {
                "source_event_id": src_id,
                "student_id": "SV001",
                "source_actor": env["gv_email"],
                "source_kind": "GROUP_FACE",
                "captured_at": _iso_utc(datetime.utcnow()),
            }
        ],
    }

    # 1. Import lần đầu -> 201 Created, ghi nhận điểm danh bằng phương thức FACE
    r1 = c.post(path, headers=env["gv_headers"], json=batch_body)
    assert r1.status_code == 201, r1.get_json()
    assert r1.get_json()["source_event_ids"] == [src_id]
    assert SessionResult.query.filter_by(session_id=sid, student_id="SV001").one().method == "FACE"
    assert SessionResultEvent.query.filter_by(session_id=sid, student_id="SV001").count() == 1
    assert LocalAttendanceImport.query.filter_by(source_event_id=src_id).count() == 1

    # 2. Gửi lại đúng gói cũ (retry mạng yếu) -> 200 OK, không nhân đôi dữ liệu
    r_retry = c.post(path, headers=env["gv_headers"], json=batch_body)
    assert r_retry.status_code == 200
    assert SessionResult.query.filter_by(session_id=sid, student_id="SV001").count() == 1

    # 3. Gửi gói mới cố ghi đè lên sinh viên đã có kết quả điểm danh -> 409 RESULT_CONFLICT
    r_overwrite = c.post(
        path,
        headers=env["gv_headers"],
        json={
            "event_id": str(uuid4()),
            "expected_session_version": 1,
            "records": [
                {
                    "source_event_id": str(uuid4()),
                    "student_id": "SV001",
                    "source_actor": env["gv_email"],
                    "source_kind": "KIOSK_FACE",
                    "captured_at": _iso_utc(datetime.utcnow()),
                }
            ],
        },
    )
    assert r_overwrite.status_code == 409
    assert r_overwrite.get_json()["error"]["code"] == "RESULT_CONFLICT"


def test_m3_06_local_imports_rbac_roster_window_and_atomic_rollback(env):
    """API 4: Kiểm tra chặn sai giảng viên, buổi chưa mở, thời gian tương lai và hủy trọn gói (Atomic Rollback)."""
    from app.models import SessionResult

    c = env["client"]
    subj = env["subject_id"]

    # 1. Buổi học mới tạo ở trạng thái DRAFT (chưa OPEN) -> chặn 409 SESSION_CONFLICT
    draft_sid = env["create_session"](open_now=False)
    valid_rec = {
        "source_event_id": str(uuid4()),
        "student_id": "SV001",
        "source_actor": env["gv_email"],
        "source_kind": "GROUP_FACE",
        "captured_at": _iso_utc(datetime.utcnow()),
    }
    r_draft = c.post(
        f"/api/v1/subjects/{subj}/sessions/{draft_sid}/local-imports",
        headers=env["gv_headers"],
        json={"event_id": str(uuid4()), "expected_session_version": 0, "records": [valid_rec]},
    )
    assert r_draft.status_code == 409
    assert r_draft.get_json()["error"]["code"] == "SESSION_CONFLICT"

    # Mở buổi học thật để kiểm tra các chốt chặn tiếp theo
    sid = env["create_session"](open_now=True)
    path = f"/api/v1/subjects/{subj}/sessions/{sid}/local-imports"

    # 2. Giảng viên khác không phụ trách môn cố import -> 403 FORBIDDEN
    assert (
        c.post(
            path,
            headers=env["other_headers"],
            json={"event_id": str(uuid4()), "expected_session_version": 1, "records": [valid_rec]},
        ).status_code
        == 403
    )

    # 3. Email người chụp (source_actor) không khớp với Giảng viên đang đăng nhập -> 403 SOURCE_FORBIDDEN
    r_wrong_actor = c.post(
        path,
        headers=env["gv_headers"],
        json={
            "event_id": str(uuid4()),
            "expected_session_version": 1,
            "records": [{**valid_rec, "source_event_id": str(uuid4()), "source_actor": "nguoi.la@hkdn.edu.vn"}],
        },
    )
    assert r_wrong_actor.status_code == 403
    assert r_wrong_actor.get_json()["error"]["code"] == "SOURCE_FORBIDDEN"

    # 4. UUID viết hoa hoặc thời gian chụp ở tương lai (+1 ngày) -> 422 VALIDATION_ERROR
    r_upper_uuid = c.post(
        path,
        headers=env["gv_headers"],
        json={
            "event_id": str(uuid4()),
            "expected_session_version": 1,
            "records": [{**valid_rec, "source_event_id": str(uuid4()).upper()}],
        },
    )
    assert r_upper_uuid.status_code == 422

    r_future = c.post(
        path,
        headers=env["gv_headers"],
        json={
            "event_id": str(uuid4()),
            "expected_session_version": 1,
            "records": [
                {
                    **valid_rec,
                    "source_event_id": str(uuid4()),
                    "captured_at": _iso_utc(datetime.utcnow() + timedelta(days=1)),
                }
            ],
        },
    )
    assert r_future.status_code == 422

    # 5. Atomic Batch Rollback: Lô gồm SV001 hợp lệ + SV002 không thuộc lớp -> hủy sạch cả lô, SV001 chưa bị lưu
    r_batch_fail = c.post(
        path,
        headers=env["gv_headers"],
        json={
            "event_id": str(uuid4()),
            "expected_session_version": 1,
            "records": [
                {**valid_rec, "source_event_id": str(uuid4()), "student_id": "SV001"},
                {**valid_rec, "source_event_id": str(uuid4()), "student_id": "SV002"},
            ],
        },
    )
    assert r_batch_fail.status_code == 409
    assert SessionResult.query.filter_by(session_id=sid).count() == 0


def _local_record(env, student_id="SV001", **overrides):
    rec = {
        "source_event_id": str(uuid4()),
        "student_id": student_id,
        "source_actor": env["gv_email"],
        "source_kind": "GROUP_FACE",
        "captured_at": _iso_utc(datetime.utcnow()),
    }
    rec.update(overrides)
    return rec


def test_m3_07_revision_request_shape_and_field_guards(env):
    """API 3: Sai cấu trúc gói tin, sai kiểu trường, SĐT quá 50 ký tự, mã thao tác/phiên bản không hợp lệ."""
    c = env["client"]
    path = f"/api/v1/subjects/{env['subject_id']}/students/SV001/revision"
    seq = c.get(path, headers=env["gv_headers"]).get_json()["seq"]

    def put(body, **kw):
        return c.put(path, headers=env["gv_headers"], **({"json": body} if body is not None else kw))

    # Body không phải JSON object -> 400 INVALID_JSON
    assert c.put(path, headers=env["gv_headers"], data="khong-phai-json", content_type="application/json").status_code == 400
    # Thiếu trường bắt buộc / thừa trường lạ -> 422
    assert put({"event_id": str(uuid4()), "fields": {"phone": "0905111222"}}).status_code == 422
    assert put({"event_id": str(uuid4()), "expected_seq": seq, "fields": {}, "extra": 1}).status_code == 422
    # event_id không phải UUID, expected_seq âm / dạng chuỗi -> 422
    assert put({"event_id": "abc", "expected_seq": seq, "fields": {"phone": "0905111222"}}).status_code == 422
    assert put({"event_id": str(uuid4()), "expected_seq": -1, "fields": {"phone": "0905111222"}}).status_code == 422
    assert put({"event_id": str(uuid4()), "expected_seq": str(seq), "fields": {"phone": "0905111222"}}).status_code == 422
    # fields rỗng / không phải object -> 422
    assert put({"event_id": str(uuid4()), "expected_seq": seq, "fields": {}}).status_code == 422
    assert put({"event_id": str(uuid4()), "expected_seq": seq, "fields": ["phone"]}).status_code == 422
    # Giá trị không phải chuỗi, chứa ký tự điều khiển, dài >255 -> 422
    for bad in ({"full_name": 123}, {"full_name": "Nguyen\x07Van"}, {"email": "a" * 300 + "@x.vn"}):
        assert put({"event_id": str(uuid4()), "expected_seq": seq, "fields": bad}).status_code == 422
    # SĐT dài hơn 50 ký tự -> 422 "Phone is too long"
    assert put({"event_id": str(uuid4()), "expected_seq": seq, "fields": {"phone": "0" * 51}}).status_code == 422
    # Môn học không tồn tại -> 404
    r404 = c.put(
        "/api/v1/subjects/MH_KHONG_TON_TAI/students/SV001/revision",
        headers=env["gv_headers"],
        json={"event_id": str(uuid4()), "expected_seq": seq, "fields": {"phone": "0905111222"}},
    )
    assert r404.status_code == 404
    # Xóa SĐT/Email bằng null là hợp lệ (cho phép để trống thông tin liên hệ)
    r_null = put({"event_id": str(uuid4()), "expected_seq": seq, "fields": {"phone": None}})
    assert r_null.status_code == 200 and r_null.get_json()["fields"]["phone"] is None


def test_m3_08_local_imports_batch_shape_guards(env):
    """API 4: Lô rỗng, lô >50 bản ghi, bản ghi thiếu trường, mã SV sai kiểu, trùng SV trong lô, sai phiên bản buổi học."""
    c = env["client"]
    sid = env["create_session"](open_now=True)
    path = f"/api/v1/subjects/{env['subject_id']}/sessions/{sid}/local-imports"

    def send(records, version=1):
        return c.post(
            path,
            headers=env["gv_headers"],
            json={"event_id": str(uuid4()), "expected_session_version": version, "records": records},
        )

    assert send([]).status_code == 422                                           # lô rỗng
    assert send([_local_record(env) for _ in range(51)]).status_code == 422      # vượt 50 bản ghi
    rec_missing = _local_record(env)
    rec_missing.pop("captured_at")
    assert send([rec_missing]).status_code == 422                               # thiếu trường
    assert send([_local_record(env, student_id=12345)]).status_code == 422      # mã SV không phải chuỗi
    assert send([_local_record(env), _local_record(env)]).status_code == 422    # trùng 1 SV 2 lần trong lô
    assert send([_local_record(env, source_kind="QR")]).status_code == 422      # nguồn chụp không hợp lệ (BUG-API-05)
    r_ver = send([_local_record(env)], version=7)                               # sai phiên bản buổi học
    assert r_ver.status_code == 409 and r_ver.get_json()["error"]["code"] == "SESSION_CONFLICT"
    # Buổi học không tồn tại -> 404
    r_404 = c.post(
        f"/api/v1/subjects/{env['subject_id']}/sessions/{uuid4()}/local-imports",
        headers=env["gv_headers"],
        json={"event_id": str(uuid4()), "expected_session_version": 1, "records": [_local_record(env)]},
    )
    assert r_404.status_code == 404


def test_m3_09_local_imports_roster_window_and_source_binding(env):
    """API 4: SV ghi danh sau khi mở buổi (NOT_IN_ROSTER), giờ chụp trước lúc mở buổi, tái sử dụng mã nguồn chụp."""
    from app.models import Enrollment, SessionResult, Student

    c = env["client"]
    db = env["db"]
    sid = env["create_session"](open_now=True)
    path = f"/api/v1/subjects/{env['subject_id']}/sessions/{sid}/local-imports"

    # 1. Sinh viên mới ghi danh SAU khi buổi học đã mở (không có trong danh sách chốt) -> 409 NOT_IN_ROSTER
    db.session.add(Student(student_id="SV004", full_name="Phạm Văn Muộn", seq=9_000_001))
    db.session.flush()
    db.session.add(Enrollment(student_id="SV004", subject_id=env["subject_id"], enrollment_status="Enrolled", seq=9_000_002))
    db.session.commit()
    r_roster = c.post(path, headers=env["gv_headers"], json={
        "event_id": str(uuid4()), "expected_session_version": 1, "records": [_local_record(env, "SV004")]})
    assert r_roster.status_code == 409 and r_roster.get_json()["error"]["code"] == "NOT_IN_ROSTER"

    # 2. Giờ chụp nằm trước thời điểm mở buổi học -> 409 SOURCE_OUTSIDE_SESSION
    early = _iso_utc(datetime.utcnow() - timedelta(minutes=2))
    r_early = c.post(path, headers=env["gv_headers"], json={
        "event_id": str(uuid4()), "expected_session_version": 1,
        "records": [_local_record(env, captured_at=early)]})
    assert r_early.status_code == 409 and r_early.get_json()["error"]["code"] == "SOURCE_OUTSIDE_SESSION"

    # 3. Nhập thành công 1 mã nguồn chụp cho SV001
    rec = _local_record(env, "SV001")
    assert c.post(path, headers=env["gv_headers"], json={
        "event_id": str(uuid4()), "expected_session_version": 1, "records": [rec]}).status_code == 201

    # 4. Gửi lại đúng bản ghi đó trong một lô mới (mã lô khác) -> chấp nhận, không ghi thêm dòng
    r_same = c.post(path, headers=env["gv_headers"], json={
        "event_id": str(uuid4()), "expected_session_version": 1, "records": [rec]})
    assert r_same.status_code == 201
    assert SessionResult.query.filter_by(session_id=sid).count() == 1

    # 5. Dùng lại mã nguồn chụp đó nhưng gán sang sinh viên khác -> 409 SOURCE_CONFLICT
    r_conf = c.post(path, headers=env["gv_headers"], json={
        "event_id": str(uuid4()), "expected_session_version": 1,
        "records": [{**rec, "student_id": "SV003"}]})
    assert r_conf.status_code == 409 and r_conf.get_json()["error"]["code"] == "SOURCE_CONFLICT"
    assert SessionResult.query.filter_by(session_id=sid, student_id="SV003").count() == 0


# ==============================================================================
# MỤC 4: REMOTE ATTENDANCE EXCEPTIONS (5 API)
# ==============================================================================


def _post_student_exception(
    client,
    headers: dict,
    subject_id: str,
    session_id: str,
    request_id: str | None = None,
    kind: str = "ATTENDANCE",
    reason: str = "Điện thoại em bị hỏng camera trước nên em xin nộp ảnh minh chứng tại lớp.",
    photo_bytes: bytes | None = None,
    extra_fields: dict | None = None,
):
    req_id = request_id or str(uuid4())
    raw_img = photo_bytes if photo_bytes is not None else _make_image_bytes("PNG", (80, 80))
    form_data = {
        "request_id": req_id,
        "subject_id": subject_id,
        "session_id": session_id,
        "kind": kind,
        "reason": reason,
        "photo": (io.BytesIO(raw_img), "minh_chung.png"),
    }
    if extra_fields:
        form_data.update(extra_fields)
    resp = client.post(
        "/api/v1/student/me/exceptions",
        headers=headers,
        data=form_data,
        content_type="multipart/form-data",
    )
    return resp, req_id


def test_m4_01_exceptions_auth_and_role_isolation(env):
    """API 5..9: Kiểm tra phân quyền 2 chiều Sinh viên <-> Giảng viên trên toàn bộ 5 API đơn xin phép."""
    c = env["client"]
    subj = env["subject_id"]
    fake_id = str(uuid4())

    # 1. Không đăng nhập -> chặn 401 trên cả 5 API
    assert c.get("/api/v1/student/me/exceptions").status_code == 401
    assert c.post("/api/v1/student/me/exceptions").status_code == 401
    assert c.get(f"/api/v1/subjects/{subj}/exceptions").status_code == 401
    assert c.get(f"/api/v1/subjects/{subj}/exceptions/{fake_id}/evidence").status_code == 401
    assert c.post(f"/api/v1/subjects/{subj}/exceptions/{fake_id}/decision", json={}).status_code == 401

    # 2. Token Giảng viên gọi nhầm API của Sinh viên -> 403
    assert c.get("/api/v1/student/me/exceptions", headers=env["gv_headers"]).status_code == 403

    # 3. Token Sinh viên cố gọi 3 API quản lý/duyệt đơn của Giảng viên -> 401/403
    assert c.get(f"/api/v1/subjects/{subj}/exceptions", headers=env["sv1_headers"]).status_code in (401, 403)
    assert (
        c.get(f"/api/v1/subjects/{subj}/exceptions/{fake_id}/evidence", headers=env["sv1_headers"]).status_code
        in (401, 403)
    )
    assert (
        c.post(
            f"/api/v1/subjects/{subj}/exceptions/{fake_id}/decision",
            headers=env["sv1_headers"],
            json={},
        ).status_code
        in (401, 403)
    )

    # 4. Giảng viên môn khác cố xem danh sách đơn của môn không dạy -> 403
    assert c.get(f"/api/v1/subjects/{subj}/exceptions", headers=env["other_headers"]).status_code == 403


def test_m4_02_student_submit_and_list_own_exceptions_idempotency(env):
    """API 5 & 6: Sinh viên gửi đơn kèm ảnh minh chứng, chống trùng lặp và xem danh sách đơn cá nhân."""
    c = env["client"]
    sid = env["create_session"](open_now=True)
    fixed_img = _make_image_bytes("PNG", (64, 64), "navy")

    # 1. Nộp đơn mới -> 201 Created, trạng thái PENDING
    r_sub, req_id = _post_student_exception(
        c, env["sv1_headers"], env["subject_id"], sid, photo_bytes=fixed_img
    )
    assert r_sub.status_code == 201, r_sub.get_json()
    item = r_sub.get_json()
    assert item["request_id"] == req_id
    assert item["student_id"] == "SV001"
    assert item["status"] == "PENDING"
    assert item["face_update_authorized"] is False

    # 2. Bấm gửi đúp cùng request_id + cùng ảnh/lý do -> 200 OK (Idempotent)
    r_dup, _ = _post_student_exception(
        c, env["sv1_headers"], env["subject_id"], sid, request_id=req_id, photo_bytes=fixed_img
    )
    assert r_dup.status_code == 200

    # 3. Dùng lại request_id cũ nhưng đổi lý do khác -> 409 REQUEST_CONFLICT
    r_conf, _ = _post_student_exception(
        c,
        env["sv1_headers"],
        env["subject_id"],
        sid,
        request_id=req_id,
        reason="Đổi sang nội dung lý do khác hoàn toàn với lần gửi đầu tiên.",
        photo_bytes=fixed_img,
    )
    assert r_conf.status_code == 409
    assert r_conf.get_json()["error"]["code"] == "REQUEST_CONFLICT"

    # 4. Sinh viên SV001 xem đơn của mình -> có 1 đơn; SV002 xem -> rỗng (cô lập dữ liệu cá nhân)
    r_list_1 = c.get("/api/v1/student/me/exceptions?offset=0", headers=env["sv1_headers"])
    assert r_list_1.status_code == 200
    assert len(r_list_1.get_json()["items"]) == 1
    assert r_list_1.get_json()["items"][0]["request_id"] == req_id

    r_list_2 = c.get("/api/v1/student/me/exceptions", headers=env["sv2_headers"])
    assert r_list_2.status_code == 200
    assert r_list_2.get_json()["items"] == []

    # 5. Truyền bộ lọc lạ hoặc offset âm -> chặn 422
    assert c.get("/api/v1/student/me/exceptions?status=PENDING", headers=env["sv1_headers"]).status_code == 422
    assert c.get("/api/v1/student/me/exceptions?offset=-5", headers=env["sv1_headers"]).status_code == 422


def test_m4_03_student_submit_guards_roster_rate_limit_closed_and_bad_image(env):
    """API 6: Kiểm tra các chốt chặn SV ngoài lớp, giới hạn 3 đơn chờ/buổi, buổi đã đóng và ảnh giả mạo."""
    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=True)

    # 1. Sinh viên SV002 không học môn này cố nộp đơn -> 409 NOT_ENROLLED
    r_out, _ = _post_student_exception(c, env["sv2_headers"], subj, sid)
    assert r_out.status_code == 409
    assert r_out.get_json()["error"]["code"] == "NOT_ENROLLED"

    # 2. Lý do quá ngắn (<10 ký tự), ảnh rác không phải hình thật, ảnh quá nhỏ (<32px) -> 422
    r_short, _ = _post_student_exception(c, env["sv1_headers"], subj, sid, reason="Ngắn")
    assert r_short.status_code == 422

    r_fake_img, _ = _post_student_exception(c, env["sv1_headers"], subj, sid, photo_bytes=b"not-an-image" * 30)
    assert r_fake_img.status_code == 422

    r_tiny_img, _ = _post_student_exception(
        c, env["sv1_headers"], subj, sid, photo_bytes=_make_image_bytes("JPEG", (16, 16))
    )
    assert r_tiny_img.status_code == 422

    # 3. Giới hạn tối đa 3 đơn PENDING trong 1 buổi học: đơn thứ 4 bị chặn 429 TOO_MANY_PENDING
    for _ in range(3):
        resp_ok, _ = _post_student_exception(c, env["sv1_headers"], subj, sid)
        assert resp_ok.status_code == 201
    r_spam, _ = _post_student_exception(c, env["sv1_headers"], subj, sid)
    assert r_spam.status_code == 429
    assert r_spam.get_json()["error"]["code"] == "TOO_MANY_PENDING"

    # 4. Khi giảng viên đã đóng buổi học (CLOSED) -> sinh viên nộp đơn mới bị chặn 409 SESSION_CONFLICT
    sid_closed = env["create_session"](open_now=True)
    r_close = c.post(
        f"/api/v1/subjects/{subj}/sessions/{sid_closed}/state",
        headers=env["gv_headers"],
        json={"state": "CLOSED", "expected_version": 1},
    )
    assert r_close.status_code == 200
    r_after_close, _ = _post_student_exception(c, env["sv1_headers"], subj, sid_closed)
    assert r_after_close.status_code == 409
    assert r_after_close.get_json()["error"]["code"] == "SESSION_CONFLICT"


def test_m4_04_teacher_list_and_download_evidence_integrity(env):
    """API 7 & 8: Giảng viên xem danh sách đơn của môn, tải ảnh minh chứng JPEG và kiểm tra toàn vẹn SHA-256."""
    from app.collaboration_models import RemoteException

    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=True)

    r_sub, req_id = _post_student_exception(c, env["sv1_headers"], subj, sid)
    assert r_sub.status_code == 201

    # 1. Giảng viên liệt kê danh sách đơn theo môn -> 200
    r_list = c.get(f"/api/v1/subjects/{subj}/exceptions", headers=env["gv_headers"])
    assert r_list.status_code == 200
    assert r_list.get_json()["items"][0]["request_id"] == req_id

    # 2. Giảng viên môn khác cố tải ảnh minh chứng -> 403; mã đơn không tồn tại -> 404
    assert (
        c.get(f"/api/v1/subjects/{subj}/exceptions/{req_id}/evidence", headers=env["other_headers"]).status_code
        == 403
    )
    assert (
        c.get(f"/api/v1/subjects/{subj}/exceptions/{uuid4()}/evidence", headers=env["gv_headers"]).status_code
        == 404
    )

    # 3. Giảng viên phụ trách tải ảnh minh chứng -> 200 image/jpeg chuẩn hóa + chống cache/sniff
    r_ev = c.get(f"/api/v1/subjects/{subj}/exceptions/{req_id}/evidence", headers=env["gv_headers"])
    assert r_ev.status_code == 200
    assert r_ev.mimetype == "image/jpeg"
    assert r_ev.headers.get("Cache-Control") == "no-store"
    assert r_ev.headers.get("X-Content-Type-Options") == "nosniff"
    assert r_ev.data.startswith(b"\xff\xd8")  # Chữ ký byte chuẩn của ảnh JPEG

    # 4. Nếu dữ liệu nhị phân của ảnh bị can thiệp sai khác mã băm SHA-256 -> chặn 409 EVIDENCE_CORRUPT
    row = env["db"].session.get(RemoteException, req_id)
    row.evidence = b"tampered-binary-bytes"
    env["db"].session.commit()
    r_corrupt = c.get(f"/api/v1/subjects/{subj}/exceptions/{req_id}/evidence", headers=env["gv_headers"])
    assert r_corrupt.status_code == 409
    assert r_corrupt.get_json()["error"]["code"] == "EVIDENCE_CORRUPT"


def test_m4_05_teacher_decide_attendance_approve_reject_and_conflict(env):
    """API 9: Giảng viên duyệt đơn điểm danh (tự động ghi kết quả MANUAL) hoặc từ chối đơn."""
    from app.models import SessionResult, SessionResultEvent

    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=True)

    # --- Luồng A: Duyệt chấp thuận (APPROVED) đơn ATTENDANCE ---
    _, req_approve = _post_student_exception(c, env["sv1_headers"], subj, sid, kind="ATTENDANCE")
    approve_payload = {
        "event_id": str(uuid4()),
        "decision": "APPROVED",
        "note": "Đã xác nhận ảnh minh chứng sinh viên có mặt tại lớp.",
        "status": "ON_TIME",
        "expected_result_version": 0,
        "expected_session_version": 1,
    }
    r_app = c.post(
        f"/api/v1/subjects/{subj}/exceptions/{req_approve}/decision",
        headers=env["gv_headers"],
        json=approve_payload,
    )
    assert r_app.status_code == 201, r_app.get_json()
    assert r_app.get_json()["status"] == "APPROVED"

    res_row = SessionResult.query.filter_by(session_id=sid, student_id="SV001").one()
    assert res_row.status == "ON_TIME"
    assert res_row.method == "MANUAL"
    assert res_row.version == 1
    assert SessionResultEvent.query.filter_by(session_id=sid, student_id="SV001").count() == 1

    # Gửi đúp lại cùng event_id -> 200 OK; cố duyệt lại bằng event_id mới -> 409 DECISION_CONFLICT
    assert (
        c.post(
            f"/api/v1/subjects/{subj}/exceptions/{req_approve}/decision",
            headers=env["gv_headers"],
            json=approve_payload,
        ).status_code
        == 200
    )
    r_redecide = c.post(
        f"/api/v1/subjects/{subj}/exceptions/{req_approve}/decision",
        headers=env["gv_headers"],
        json={**approve_payload, "event_id": str(uuid4())},
    )
    assert r_redecide.status_code == 409
    assert r_redecide.get_json()["error"]["code"] == "DECISION_CONFLICT"

    # --- Luồng B: Từ chối (REJECTED) đơn ở buổi học khác -> không sinh kết quả điểm danh ---
    sid2 = env["create_session"](open_now=True)
    _, req_reject = _post_student_exception(c, env["sv1_headers"], subj, sid2, kind="ATTENDANCE")
    r_rej = c.post(
        f"/api/v1/subjects/{subj}/exceptions/{req_reject}/decision",
        headers=env["gv_headers"],
        json={
            "event_id": str(uuid4()),
            "decision": "REJECTED",
            "note": "Ảnh minh chứng bị mờ, không nhìn rõ thông tin buổi học.",
            "status": None,
            "expected_result_version": 0,
            "expected_session_version": 1,
        },
    )
    assert r_rej.status_code == 201
    assert r_rej.get_json()["status"] == "REJECTED"
    assert SessionResult.query.filter_by(session_id=sid2).count() == 0


def test_m4_06_teacher_decide_face_update_flag_only_no_attendance(env):
    """API 9: Duyệt đơn FACE_UPDATE chỉ bật cờ cho phép cập nhật khuôn mặt, tuyệt đối không ghi điểm danh."""
    from app.models import SessionResult

    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=True)

    _, req_face = _post_student_exception(
        c,
        env["sv1_headers"],
        subj,
        sid,
        kind="FACE_UPDATE",
        reason="Em mới thay kính cận nên xin phép cập nhật lại dữ liệu khuôn mặt.",
    )

    # 1. Cố truyền status điểm danh khi duyệt đơn FACE_UPDATE -> chặn 422
    r_bad = c.post(
        f"/api/v1/subjects/{subj}/exceptions/{req_face}/decision",
        headers=env["gv_headers"],
        json={
            "event_id": str(uuid4()),
            "decision": "APPROVED",
            "note": "Đồng ý cho sinh viên chụp lại khuôn mặt.",
            "status": "ON_TIME",
            "expected_result_version": 0,
            "expected_session_version": 1,
        },
    )
    assert r_bad.status_code == 422

    # 2. Duyệt đúng chuẩn với status=None -> 201, bật face_update_authorized=True và không ghi SessionResult
    r_ok = c.post(
        f"/api/v1/subjects/{subj}/exceptions/{req_face}/decision",
        headers=env["gv_headers"],
        json={
            "event_id": str(uuid4()),
            "decision": "APPROVED",
            "note": "Đồng ý cho sinh viên chụp lại khuôn mặt mới.",
            "status": None,
            "expected_result_version": 0,
            "expected_session_version": 1,
        },
    )
    assert r_ok.status_code == 201
    body = r_ok.get_json()
    assert body["status"] == "APPROVED"
    assert body["face_update_authorized"] is True
    assert SessionResult.query.filter_by(session_id=sid).count() == 0


def test_m4_07_submit_form_and_upload_guards(env):
    """API 6: Môn không tồn tại, form thiếu/thừa trường, loại đơn sai, ảnh <100 byte, gói tải lên >280KB, offset chữ."""
    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=True)
    h = env["sv1_headers"]

    r_course, _ = _post_student_exception(c, h, "MH_KHONG_TON_TAI", sid)
    assert r_course.status_code == 404                                        # môn học không tồn tại

    r_kind, _ = _post_student_exception(c, h, subj, sid, kind="OTHER")
    assert r_kind.status_code == 422                                          # loại đơn không hợp lệ

    r_extra, _ = _post_student_exception(c, h, subj, sid, extra_fields={"student_id": "SV003"})
    assert r_extra.status_code == 422                                         # cố chèn trường mạo danh SV khác

    r_missing = c.post("/api/v1/student/me/exceptions", headers=h, content_type="multipart/form-data", data={
        "request_id": str(uuid4()), "subject_id": subj, "session_id": sid, "kind": "ATTENDANCE",
        "photo": (io.BytesIO(_make_image_bytes()), "a.png")})
    assert r_missing.status_code == 422                                       # thiếu lý do

    r_nophoto = c.post("/api/v1/student/me/exceptions", headers=h, content_type="multipart/form-data", data={
        "request_id": str(uuid4()), "subject_id": subj, "session_id": sid, "kind": "ATTENDANCE",
        "reason": "Em quên đính kèm ảnh minh chứng cho buổi học hôm nay."})
    assert r_nophoto.status_code == 422                                       # thiếu ảnh

    r_bad_uuid, _ = _post_student_exception(c, h, subj, sid, request_id="khong-phai-uuid")
    assert r_bad_uuid.status_code == 422                                      # mã đơn không phải UUID

    r_tiny, _ = _post_student_exception(c, h, subj, sid, photo_bytes=b"x" * 50)
    assert r_tiny.status_code == 422                                          # ảnh dưới 100 byte

    r_big, _ = _post_student_exception(c, h, subj, sid, photo_bytes=b"x" * 300_000)
    assert r_big.status_code == 413                                           # gói tải lên quá 280KB
    assert r_big.get_json()["error"]["code"] == "UPLOAD_TOO_LARGE"

    r_gif, _ = _post_student_exception(c, h, subj, sid, photo_bytes=_make_image_bytes("GIF", (64, 64)))
    assert r_gif.status_code == 422                                           # định dạng ảnh ngoài JPEG/PNG

    r_huge_dim, _ = _post_student_exception(c, h, subj, sid, photo_bytes=_make_image_bytes("PNG", (1500, 40)))
    assert r_huge_dim.status_code == 422                                      # kích thước ảnh >1024px

    assert c.get("/api/v1/student/me/exceptions?offset=abc", headers=h).status_code == 422
    assert c.get(f"/api/v1/subjects/{subj}/exceptions?offset=abc", headers=env["gv_headers"]).status_code == 422

    from app.collaboration_models import RemoteException
    assert RemoteException.query.count() == 0                                 # không đơn rác nào lọt vào CSDL


def test_m4_08_student_token_revoked_after_password_change(env):
    """API 5 & 6: Đổi mật khẩu tài khoản sinh viên -> token cũ lập tức hết hiệu lực (401)."""
    from app.auth import hash_password
    from app.models import StudentAccount

    acc = StudentAccount.query.filter_by(student_id="SV001").one()
    acc.password = hash_password("MatKhauMoi@456")
    env["db"].session.commit()
    sid = env["create_session"](open_now=True)
    assert env["client"].get("/api/v1/student/me/exceptions", headers=env["sv1_headers"]).status_code == 401
    r_sub, _ = _post_student_exception(env["client"], env["sv1_headers"], env["subject_id"], sid)
    assert r_sub.status_code == 401


def test_m4_09_decision_input_and_version_guards(env):
    """API 9: Quyết định sai giá trị, lời phê quá ngắn, đơn không tồn tại, trạng thái sai, sai phiên bản kết quả/buổi."""
    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=True)
    _, req_id = _post_student_exception(c, env["sv1_headers"], subj, sid)
    base = {
        "event_id": str(uuid4()), "decision": "APPROVED", "note": "Đã xác minh ảnh minh chứng tại lớp.",
        "status": "ON_TIME", "expected_result_version": 0, "expected_session_version": 1,
    }
    url = f"/api/v1/subjects/{subj}/exceptions/{req_id}/decision"

    def post(**over):
        return c.post(url, headers=env["gv_headers"], json={**base, "event_id": str(uuid4()), **over})

    assert post(decision="MAYBE").status_code == 422                      # quyết định ngoài APPROVED/REJECTED
    assert post(note="ngắn").status_code == 422                           # lời phê dưới 10 ký tự
    assert post(status="PRESENT").status_code == 422                      # trạng thái điểm danh không hợp lệ
    assert post(event_id="abc").status_code == 422                        # mã thao tác không phải UUID
    r_rv = post(expected_result_version=7)
    assert r_rv.status_code == 409 and r_rv.get_json()["error"]["code"] == "RESULT_CONFLICT"
    r_sv = post(expected_session_version=9)
    assert r_sv.status_code == 409 and r_sv.get_json()["error"]["code"] == "SESSION_CONFLICT"
    bad_body = dict(base)
    bad_body.pop("status")
    assert c.post(url, headers=env["gv_headers"], json=bad_body).status_code == 422   # thiếu trường
    assert c.post(url, headers=env["other_headers"], json=base).status_code == 403    # GV môn khác
    r_404 = c.post(f"/api/v1/subjects/{subj}/exceptions/{uuid4()}/decision", headers=env["gv_headers"], json=base)
    assert r_404.status_code == 404                                       # đơn không tồn tại

    from app.collaboration_models import RemoteExceptionDecision
    assert RemoteExceptionDecision.query.count() == 0                     # mọi lần lỗi đều hoàn tác sạch

    # Sinh viên rút học phần sau khi nộp đơn -> không thể duyệt APPROVED (409 NOT_ENROLLED)
    from app.models import Enrollment
    Enrollment.query.filter_by(student_id="SV001", subject_id=subj).one().deleted_at = datetime.utcnow()
    env["db"].session.commit()
    r_withdraw = post()
    assert r_withdraw.status_code == 409 and r_withdraw.get_json()["error"]["code"] == "NOT_ENROLLED"


# ==============================================================================
# MỤC 5: CONTEXT POLICY – CHÍNH SÁCH NGỮ CẢNH ĐIỂM DANH (4 API)
# ==============================================================================


def test_m5_01_subject_context_policy_get_put_rbac_and_conflict(env):
    """API 10 & 11: Xem và cài đặt chính sách vị trí GPS/Wi-Fi cấp Môn học (GET/PUT .../subjects/{id}/context-policy)."""
    c = env["client"]
    subj = env["subject_id"]
    path = f"/api/v1/subjects/{subj}/context-policy"

    # 1. Chưa đăng nhập -> 401; giảng viên khác không phụ trách môn -> 403
    assert c.get(path).status_code == 401
    assert c.get(path, headers=env["other_headers"]).status_code == 403

    # 2. Ban đầu chưa cài đặt -> configured=False, version=0, policy=None
    r_init = c.get(path, headers=env["gv_headers"])
    assert r_init.status_code == 200
    assert r_init.get_json() == {"configured": False, "version": 0, "policy": None}

    # 3. Cài đặt lần đầu chế độ GPS (expected_version=0) -> version=1
    gps_policy = {
        "contract": "IRIAEGIS_CONTEXT_V1",
        "mode": "GPS",
        "lat": 16.0738,
        "lon": 108.1499,
        "radius_m": 120,
        "bssids": [],
        "min_rssi": None,
    }
    r_put1 = c.put(path, headers=env["gv_headers"], json={"expected_version": 0, "policy": gps_policy})
    assert r_put1.status_code == 200
    p1 = r_put1.get_json()
    assert p1["configured"] is True
    assert p1["version"] == 1
    assert p1["policy"]["mode"] == "GPS"
    assert p1["policy"]["version"] == 1

    # 4. Nâng cấp lên chế độ BOTH (GPS + Wi-Fi, tự chuẩn hóa MAC viết hoa thành viết thường) -> version=2
    both_policy = {
        **gps_policy,
        "mode": "BOTH",
        "bssids": ["AA:BB:CC:11:22:33"],
        "min_rssi": -75,
    }
    r_put2 = c.put(path, headers=env["gv_headers"], json={"expected_version": 1, "policy": both_policy})
    assert r_put2.status_code == 200
    p2 = r_put2.get_json()
    assert p2["version"] == 2
    assert p2["policy"]["bssids"] == ["aa:bb:cc:11:22:33"]

    # 5. Gửi lại với expected_version cũ (1) -> chặn 409 POLICY_CONFLICT
    r_conf = c.put(path, headers=env["gv_headers"], json={"expected_version": 1, "policy": both_policy})
    assert r_conf.status_code == 409
    assert r_conf.get_json()["error"]["code"] == "POLICY_CONFLICT"


def test_m5_02_session_context_policy_override_and_isolation(env):
    """API 12 & 13: Xem và ghi đè chính sách ngữ cảnh riêng cho từng Buổi học (GET/PUT .../sessions/{id}/context-policy)."""
    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=False)

    subj_path = f"/api/v1/subjects/{subj}/context-policy"
    sess_path = f"/api/v1/subjects/{subj}/sessions/{sid}/context-policy"

    # Cài chính sách chung cho Môn học ở chế độ GPS
    c.put(
        subj_path,
        headers=env["gv_headers"],
        json={
            "expected_version": 0,
            "policy": {
                "contract": "IRIAEGIS_CONTEXT_V1",
                "mode": "GPS",
                "lat": 16.0738,
                "lon": 108.1499,
                "radius_m": 100,
                "bssids": [],
                "min_rssi": None,
            },
        },
    )

    # 1. Chính sách riêng của Buổi học lúc đầu vẫn chưa cấu hình (configured=False, version=0)
    r_s_get = c.get(sess_path, headers=env["gv_headers"])
    assert r_s_get.status_code == 200
    assert r_s_get.get_json() == {"configured": False, "version": 0, "policy": None}

    # 2. Cài chính sách riêng cho Buổi học sang chế độ WIFI (ví dụ hôm đó đổi sang phòng thực hành)
    wifi_policy = {
        "contract": "IRIAEGIS_CONTEXT_V1",
        "mode": "WIFI",
        "lat": None,
        "lon": None,
        "radius_m": None,
        "bssids": ["12:34:56:78:9A:BC"],
        "min_rssi": -70,
    }
    r_s_put = c.put(sess_path, headers=env["gv_headers"], json={"expected_version": 0, "policy": wifi_policy})
    assert r_s_put.status_code == 200
    assert r_s_put.get_json()["version"] == 1
    assert r_s_put.get_json()["policy"]["mode"] == "WIFI"
    assert r_s_put.get_json()["policy"]["bssids"] == ["12:34:56:78:9a:bc"]

    # 3. Chính sách gốc của Môn học vẫn giữ nguyên là GPS (không bị buổi học ghi đè nhầm)
    assert c.get(subj_path, headers=env["gv_headers"]).get_json()["policy"]["mode"] == "GPS"

    # 4. Sai expected_version ở cấp buổi học -> 409; buổi học không tồn tại -> 404
    assert (
        c.put(sess_path, headers=env["gv_headers"], json={"expected_version": 0, "policy": wifi_policy}).status_code
        == 409
    )
    assert (
        c.get(f"/api/v1/subjects/{subj}/sessions/{uuid4()}/context-policy", headers=env["gv_headers"]).status_code
        == 404
    )


def test_m5_03_context_policy_validation_bssid_rssi_and_gps_bounds_fix(env):
    """API 11 & 13 (Kiểm chứng bản vá lỗi 2): Chặn MAC giả, RSSI sai biên và tọa độ GPS/bán kính vô lý ở mọi chế độ."""
    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=False)
    subj_path = f"/api/v1/subjects/{subj}/context-policy"
    sess_path = f"/api/v1/subjects/{subj}/sessions/{sid}/context-policy"

    invalid_policies = [
        # 1. Địa chỉ MAC Wi-Fi mặc định giả lập của Android (02:00:00:00:00:00)
        {
            "contract": "IRIAEGIS_CONTEXT_V1",
            "mode": "WIFI",
            "lat": None,
            "lon": None,
            "radius_m": None,
            "bssids": ["02:00:00:00:00:00"],
            "min_rssi": -70,
        },
        # 2. Danh sách BSSID bị trùng lặp 2 cục phát giống hệt nhau
        {
            "contract": "IRIAEGIS_CONTEXT_V1",
            "mode": "WIFI",
            "lat": None,
            "lon": None,
            "radius_m": None,
            "bssids": ["aa:bb:cc:11:22:33", "AA:BB:CC:11:22:33"],
            "min_rssi": -70,
        },
        # 3. Ngưỡng cường độ sóng Wi-Fi (min_rssi) nằm ngoài ngưỡng -100..-20 dBm
        {
            "contract": "IRIAEGIS_CONTEXT_V1",
            "mode": "WIFI",
            "lat": None,
            "lon": None,
            "radius_m": None,
            "bssids": ["aa:bb:cc:11:22:33"],
            "min_rssi": -5,
        },
        # 4. Chế độ GPS nhưng bán kính quá nhỏ (<10m)
        {
            "contract": "IRIAEGIS_CONTEXT_V1",
            "mode": "GPS",
            "lat": 16.07,
            "lon": 108.15,
            "radius_m": 5,
            "bssids": [],
            "min_rssi": None,
        },
        # 5. [BẢN VÁ LỖI 2]: Chế độ OFF nhưng gửi kèm vĩ độ vô lý (lat=999 > 90)
        {
            "contract": "IRIAEGIS_CONTEXT_V1",
            "mode": "OFF",
            "lat": 999,
            "lon": 108.15,
            "radius_m": None,
            "bssids": [],
            "min_rssi": None,
        },
        # 6. [BẢN VÁ LỖI 2]: Chế độ WIFI nhưng gửi kèm bán kính âm (radius_m=-50)
        {
            "contract": "IRIAEGIS_CONTEXT_V1",
            "mode": "WIFI",
            "lat": None,
            "lon": None,
            "radius_m": -50,
            "bssids": ["aa:bb:cc:11:22:33"],
            "min_rssi": -70,
        },
    ]

    for bad_pol in invalid_policies:
        r_subj = c.put(subj_path, headers=env["gv_headers"], json={"expected_version": 0, "policy": bad_pol})
        assert r_subj.status_code == 422, f"Subject policy không chặn 422 cho {bad_pol}: {r_subj.status_code}"

        r_sess = c.put(sess_path, headers=env["gv_headers"], json={"expected_version": 0, "policy": bad_pol})
        assert r_sess.status_code == 422, f"Session policy không chặn 422 cho {bad_pol}: {r_sess.status_code}"


def test_m5_04_context_policy_contract_shape_and_version_guards(env):
    """API 11 & 13: Sai mã hợp đồng, thừa/thiếu trường, Wi-Fi rỗng BSSID, kinh độ ngoài biên, expected_version sai kiểu."""
    c = env["client"]
    subj = env["subject_id"]
    sid = env["create_session"](open_now=False)
    base = {"contract": "IRIAEGIS_CONTEXT_V1", "mode": "OFF", "lat": None, "lon": None,
            "radius_m": None, "bssids": [], "min_rssi": None}
    bad_policies = [
        {**base, "contract": "SAI_HOP_DONG"},                              # sai mã hợp đồng
        {**base, "extra": True},                                           # thừa trường lạ
        {k: v for k, v in base.items() if k != "bssids"},                  # thiếu trường bắt buộc
        {**base, "mode": "WIFI"},                                          # chế độ WIFI mà không có BSSID
        {**base, "mode": "BOTH", "lat": 16.07, "lon": 108.15, "radius_m": 100},  # BOTH thiếu BSSID
        {**base, "lon": 500},                                              # kinh độ ngoài -180..180
        {**base, "radius_m": 5000},                                        # bán kính quá 2000m
        {**base, "lat": "16.07"},                                          # tọa độ dạng chuỗi
        {**base, "min_rssi": -60.5},                                       # RSSI không phải số nguyên
        {**base, "bssids": ["aa:bb:cc:dd:ee:" + f"{i:02x}" for i in range(33)]},  # quá 32 BSSID
        "khong-phai-object",                                               # policy không phải object
    ]
    for path in (f"/api/v1/subjects/{subj}/context-policy",
                 f"/api/v1/subjects/{subj}/sessions/{sid}/context-policy"):
        for bad in bad_policies:
            r = c.put(path, headers=env["gv_headers"], json={"expected_version": 0, "policy": bad})
            assert r.status_code == 422, f"{path} không chặn 422 cho {bad}: {r.status_code}"
        for bad_ver in (-1, "0", 1.5, None):
            r = c.put(path, headers=env["gv_headers"], json={"expected_version": bad_ver, "policy": base})
            assert r.status_code == 422
        assert c.put(path, headers=env["gv_headers"], json={"policy": base}).status_code == 422
        assert c.put(path, headers=env["gv_headers"], data="x", content_type="application/json").status_code == 400
        assert c.get(path).status_code == 401
        assert c.get(path, headers=env["other_headers"]).status_code == 403
        assert c.put(path, headers=env["other_headers"], json={"expected_version": 0, "policy": base}).status_code == 403
        assert c.get(path, headers=env["gv_headers"]).get_json()["configured"] is False  # không có gì bị lưu


def test_m5_05_context_policy_all_modes_and_scope_isolation(env):
    """API 10..13: Cả 5 chế độ hợp lệ đều lưu được; buổi học của môn khác/môn không tồn tại bị chặn."""
    c = env["client"]
    subj = env["subject_id"]
    path = f"/api/v1/subjects/{subj}/context-policy"
    gps = {"lat": 16.0738, "lon": 108.1499, "radius_m": 100}
    wifi = {"bssids": ["aa:bb:cc:11:22:33"], "min_rssi": -70}
    modes = [
        {"mode": "OFF", "lat": None, "lon": None, "radius_m": None, "bssids": [], "min_rssi": None},
        {"mode": "GPS", **gps, "bssids": [], "min_rssi": None},
        {"mode": "WIFI", "lat": None, "lon": None, "radius_m": None, **wifi},
        {"mode": "BOTH", **gps, **wifi},
        {"mode": "ANY", **gps, **wifi},
    ]
    for version, m in enumerate(modes):
        r = c.put(path, headers=env["gv_headers"],
                  json={"expected_version": version, "policy": {"contract": "IRIAEGIS_CONTEXT_V1", **m}})
        assert r.status_code == 200, (m["mode"], r.get_json())
        assert r.get_json()["version"] == version + 1
        assert r.get_json()["policy"]["mode"] == m["mode"]

    # SUPER_ADMIN được quản lý chính sách của mọi môn
    assert c.get(path, headers=env["super_headers"]).status_code == 200
    # Môn học không tồn tại -> 404
    assert c.get("/api/v1/subjects/MH_KHONG_TON_TAI/context-policy", headers=env["gv_headers"]).status_code == 404
    # Buổi học thuộc môn của Giảng viên B, nhưng gọi qua môn của Giảng viên A -> 404 (không lộ chéo môn)
    other_sid = env["create_session"](open_now=False, subject_id=env["other_subject_id"], headers=env["other_headers"])
    r_cross = c.get(f"/api/v1/subjects/{subj}/sessions/{other_sid}/context-policy", headers=env["gv_headers"])
    assert r_cross.status_code == 404
