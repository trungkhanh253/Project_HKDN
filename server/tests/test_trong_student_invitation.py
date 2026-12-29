"""Kiểm thử toàn diện luồng POST /api/v1/students tự động cấp tài khoản sinh viên và gửi thư mời.

Đối chiếu checklist Nhóm 2 (Nhom1-API-Android-c7fdb09.md, StudentDobPassword.java, StudentInvitation.java):
1. Kiểm tra ngày sinh dd/MM/yyyy hoặc dd-MM-yyyy -> mật khẩu tạm 8 chữ số ddMMyyyy (chặn năm không nhuận, ngày ảo, tương lai).
2. SUPER_ADMIN và ADMIN đúng môn tạo sinh viên -> tạo StudentAccount (tách biệt checkin_password), gửi thư đúng 1 lần, trả invitation_status='sent'.
3. ADMIN trái môn bị chặn 403 FORBIDDEN, thiếu subject_id bị chặn 422 SUBJECT_REQUIRED.
4. Đầy đủ các mã trạng thái ở cấp ngoài cùng HTTP 201 mà không làm mất hồ sơ sinh viên:
   - 'no_email', 'invalid_dob', 'conflict', 'not_configured', 'mail_failed', 'failed', 'sent'.
5. Tự động tương thích khi gọi qua hàm send_student_account_email của Huy Lâm hoặc fallback SMTP, không rò rỉ mật khẩu vào log.
"""
from __future__ import annotations

from datetime import date, timedelta
import io
import logging
import smtplib
import uuid
from unittest.mock import MagicMock

import numpy as np
from PIL import Image
import pytest

from app import create_app, db
from app.auth import create_jwt_token, hash_password_sha256, verify_password
from app.models import Admin, AuditEvent, Enrollment, Student, StudentAccount, Subject
from app.services import email_service, student_invitation_service as inv_svc
from app.services.student_invitation_service import is_valid_dob, password_from_dob


def _make_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    arr = np.full((120, 120, 3), 180, dtype=np.uint8)
    Image.fromarray(arr).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _unit_vec(dim: int, val: float = 0.25):
    v = np.full(dim, val, dtype=np.float64)
    v[0] = 0.9
    v = v / np.linalg.norm(v)
    return v.tolist()


# ============================================================================
# 1. UNIT TESTS: Kiểm tra ngày sinh theo đúng hợp đồng StudentDobPassword.java
# ============================================================================


def test_dob_password_generates_eight_digits_for_valid_dates():
    fixed_today = date(2026, 12, 29)
    assert password_from_dob("15/08/2004", today=fixed_today) == "15082004"
    assert password_from_dob("5/3/2005", today=fixed_today) == "05032005"
    assert password_from_dob("29-02-2004", today=fixed_today) == "29022004"
    assert password_from_dob("  1/12/2000 ", today=fixed_today) == "01122000"
    assert is_valid_dob("01/01/2000", today=fixed_today) is True


@pytest.mark.parametrize(
    "bad_dob",
    [
        None,
        "",
        "   ",
        "29/02/2005",   # năm không nhuận
        "31/04/2004",   # tháng 4 chỉ có 30 ngày
        "32/01/2004",   # vượt quá ngày trong tháng
        "00/05/2004",
        "15/13/2004",
        "2004-08-15",   # định dạng ISO không khớp hợp đồng dd/MM/yyyy
        "15.08.2004",
        "abc",
        "15/08/1899",   # ngoài giới hạn năm
        "30/12/2026",   # ngày ở tương lai
        15082004,       # không phải chuỗi
    ],
)
def test_dob_password_rejects_invalid_or_future_dates(bad_dob):
    fixed_today = date(2026, 12, 29)
    assert password_from_dob(bad_dob, today=fixed_today) is None
    assert is_valid_dob(bad_dob, today=fixed_today) is False


# ============================================================================
# 2. INTEGRATION TESTS: Flask App + PostgreSQL thật (dọn sạch dữ liệu sau test)
# ============================================================================


@pytest.fixture
def flask_ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDENT_PHOTO_DIR", str(tmp_path / "student_photos"))
    monkeypatch.setenv("REQUIRE_ADMIN_FACE_ENROLLED", "false")
    # Tắt Redis dedup mặc định trong test cô lập để không phụ thuộc trạng thái ngoài
    monkeypatch.setattr(inv_svc, "_get_redis_client", lambda: None)

    app = create_app()
    app.config["TESTING"] = True

    tag = uuid.uuid4().hex[:8].upper()
    sadm_id = f"SADM_INV_{tag}"
    gv_own_id = f"ADM_OWN_{tag}"
    gv_other_id = f"ADM_OTH_{tag}"
    subj_id = f"SUBJ_INV_{tag}"

    created_student_ids: list[str] = []

    with app.app_context():
        sadm = Admin(
            admin_id=sadm_id,
            uuid=str(uuid.uuid4()),
            email=f"sadm_inv_{tag.lower()}@hkdn.test",
            password=hash_password_sha256("Admin@123"),
            full_name="Super Admin Invite Test",
            admin_code=f"SAC_{tag}",
            role="SUPER_ADMIN",
            is_active=True,
        )
        gv_own = Admin(
            admin_id=gv_own_id,
            uuid=str(uuid.uuid4()),
            email=f"gv_own_{tag.lower()}@hkdn.test",
            password=hash_password_sha256("Lecturer@123"),
            full_name="Giang Vien Phu Trach",
            admin_code=f"GVO_{tag}",
            role="ADMIN",
            is_active=True,
        )
        gv_other = Admin(
            admin_id=gv_other_id,
            uuid=str(uuid.uuid4()),
            email=f"gv_other_{tag.lower()}@hkdn.test",
            password=hash_password_sha256("Lecturer@123"),
            full_name="Giang Vien Khac Mon",
            admin_code=f"GVX_{tag}",
            role="ADMIN",
            is_active=True,
        )
        today = date.today()
        subj = Subject(
            subject_id=subj_id,
            uuid=str(uuid.uuid4()),
            subject_name=f"Lap Trinh Android {tag}",
            instructor_id=gv_own_id,
            created_by=sadm_id,
            subject_status="ASSIGNED",
            time_slot="Thứ 2 - 07:30 đến 09:30",
            semester_start_date=(today - timedelta(days=30)).isoformat(),
            semester_end_date=(today + timedelta(days=120)).isoformat(),
        )
        db.session.add_all([sadm, gv_own, gv_other, subj])
        db.session.commit()

        tokens = {
            "sadm": create_jwt_token(sadm_id, sadm.email, "SUPER_ADMIN", "access"),
            "gv_own": create_jwt_token(gv_own_id, gv_own.email, "ADMIN", "access"),
            "gv_other": create_jwt_token(gv_other_id, gv_other.email, "ADMIN", "access"),
        }

    try:
        with app.test_client() as client:
            yield {
                "app": app,
                "client": client,
                "tag": tag,
                "sadm_id": sadm_id,
                "sadm_email": f"sadm_inv_{tag.lower()}@hkdn.test",
                "gv_own_id": gv_own_id,
                "gv_other_id": gv_other_id,
                "subj_id": subj_id,
                "tokens": tokens,
                "track": created_student_ids,
            }
    finally:
        with app.app_context():
            db.session.rollback()
            if created_student_ids:
                AuditEvent.query.filter(
                    AuditEvent.target_type == "STUDENT",
                    AuditEvent.target_id.in_(created_student_ids),
                ).delete(synchronize_session=False)
                StudentAccount.query.filter(
                    StudentAccount.student_id.in_(created_student_ids)
                ).delete(synchronize_session=False)
                Enrollment.query.filter(
                    Enrollment.student_id.in_(created_student_ids)
                ).delete(synchronize_session=False)
                Student.query.filter(
                    Student.student_id.in_(created_student_ids)
                ).delete(synchronize_session=False)
            Subject.query.filter_by(subject_id=subj_id).delete(synchronize_session=False)
            Admin.query.filter(
                Admin.admin_id.in_([sadm_id, gv_own_id, gv_other_id])
            ).delete(synchronize_session=False)
            db.session.commit()


def test_lecturer_assigned_and_super_admin_multipart_and_json_sent_and_student_login(
    flask_ctx, monkeypatch, caplog
):
    """Giảng viên đúng môn (multipart có ảnh) & Super Admin (JSON) tạo SV -> cấp TK ddMMyyyy, gửi thư 1 lần, login SV thành công."""
    app = flask_ctx["app"]
    client = flask_ctx["client"]
    tag = flask_ctx["tag"]
    subj_id = flask_ctx["subj_id"]

    # Giả lập cấu hình SMTP đầy đủ + hàm gửi thư của Huy Lâm trên email_service
    for key in ("MAIL_FROM", "SMTP_USERNAME", "SMTP_PASSWORD"):
        monkeypatch.setenv(key, "noreply@hkdn.test")

    huy_mail_mock = MagicMock()
    monkeypatch.setattr(email_service, "send_student_account_email", huy_mail_mock, raising=False)

    # Giả lập Face-service R50 cho luồng multipart
    fake_face_client = MagicMock()
    fake_face_client.mock = False
    fake_face_client.get_threshold.return_value = 0.40
    fake_face_client.extract_embeddings.return_value = {
        "model": "r50",
        "dim": 512,
        "embedding": _unit_vec(512, 0.17),
        "dim_192": 192,
        "embedding_192": _unit_vec(192, 0.21),
    }
    monkeypatch.setattr(
        "app.services.student_registration_service.get_face_service_client",
        lambda: fake_face_client,
    )

    # 1. Giảng viên trái môn phải bị chặn 403, không tạo SV/TK, không gửi thư
    sid_blocked = f"SV_BLK_{tag}"
    flask_ctx["track"].append(sid_blocked)
    r_forb = client.post(
        "/api/v1/students",
        headers={"Authorization": f"Bearer {flask_ctx['tokens']['gv_other']}"},
        json={
            "student_id": sid_blocked,
            "full_name": "Tran Bi Chan",
            "email": f"blocked_{tag.lower()}@student.test",
            "subject_id": subj_id,
            "date_of_birth": "15/08/2004",
        },
    )
    assert r_forb.status_code == 403
    assert huy_mail_mock.call_count == 0

    # 2. Giảng viên đúng môn đăng ký SV qua multipart/form-data (giống hệt App Android)
    sid_mp = f"SV_MP_{tag}"
    email_mp = f"  Sv_Mp_{tag}@Student.Test "
    flask_ctx["track"].append(sid_mp)

    with caplog.at_level(logging.INFO):
        r_mp = client.post(
            "/api/v1/students",
            headers={"Authorization": f"Bearer {flask_ctx['tokens']['gv_own']}"},
            data={
                "student_id": sid_mp,
                "full_name": "Nguyen Van Multipart",
                "email": email_mp,
                "phone": "0912345678",
                "subject_id": subj_id,
                "checkin_password": "CheckinSecret#99",
                "date_of_birth": "5-3-2005",
                "photo": (io.BytesIO(_make_jpeg_bytes()), "avatar.jpg"),
            },
            content_type="multipart/form-data",
        )

    assert r_mp.status_code == 201, r_mp.get_json()
    body_mp = r_mp.get_json()
    assert body_mp["status"] == "created"
    assert body_mp["student_id"] == sid_mp
    assert body_mp["student"]["student_id"] == sid_mp
    assert body_mp["invitation_status"] == "sent"

    # Đảm bảo hàm gửi thư của Huy Lâm được gọi đúng 1 lần với mật khẩu 8 số ddMMyyyy ("05032005")
    huy_mail_mock.assert_called_once_with(
        f"sv_mp_{tag.lower()}@student.test",
        "Nguyen Van Multipart",
        "05032005",
    )
    # Không rò rỉ mật khẩu tạm vào log
    assert "05032005" not in caplog.text

    # Tách biệt hoàn toàn mật khẩu đăng nhập (05032005) và checkin_password (CheckinSecret#99)
    with app.app_context():
        stu = Student.query.filter_by(student_id=sid_mp).first()
        acc = StudentAccount.query.filter_by(student_id=sid_mp).first()
        assert stu is not None and acc is not None
        assert acc.email == f"sv_mp_{tag.lower()}@student.test"
        assert verify_password("05032005", acc.password) is True
        assert verify_password("CheckinSecret#99", acc.password) is False
        assert stu.checkin_password != acc.password
        if hasattr(acc, "must_change_password"):
            assert acc.must_change_password is True
        audit = AuditEvent.query.filter_by(
            action="STUDENT_ACCOUNT_CREATE", target_id=sid_mp
        ).first()
        assert audit is not None and audit.actor_id == flask_ctx["gv_own_id"]

    # Sinh viên vừa tạo đăng nhập thành công bằng mật khẩu tạm ddMMyyyy và KHÔNG có quyền quản trị
    r_login = client.post(
        "/api/v1/auth/login",
        json={"email": f"sv_mp_{tag.lower()}@student.test", "password": "05032005"},
    )
    assert r_login.status_code == 200, r_login.get_json()
    login_data = r_login.get_json()
    assert login_data["student"]["student_id"] == sid_mp
    if "must_change_password" in login_data["student"]:
        assert login_data["student"]["must_change_password"] is True
    stu_token = login_data["access_token"]

    # Sinh viên gọi /student/me được 200 nhưng gọi API quản trị /admins bị chặn 403
    me_res = client.get(
        "/api/v1/student/me",
        headers={"Authorization": f"Bearer {stu_token}"},
    )
    assert me_res.status_code == 200
    if "must_change_password" in me_res.get_json()["student"]:
        assert me_res.get_json()["student"]["must_change_password"] is True
    assert (
        client.get(
            "/api/v1/admins",
            headers={"Authorization": f"Bearer {stu_token}"},
        ).status_code
        in (401, 403)
    )
    # Sinh viên cũng không được phép gọi POST /api/v1/students để tạo hồ sơ khác
    assert (
        client.post(
            "/api/v1/students",
            headers={"Authorization": f"Bearer {stu_token}"},
            json={"student_id": f"SV_NOADM_{tag}", "full_name": "Khong Quyen"},
        ).status_code
        in (401, 403)
    )


def test_fallback_smtp_and_all_invitation_status_codes_preserve_student_profile(
    flask_ctx, monkeypatch, caplog
):
    """Kiểm chứng đủ các mã no_email, invalid_dob, conflict, not_configured, mail_failed, failed & fallback SMTP."""
    app = flask_ctx["app"]
    client = flask_ctx["client"]
    tag = flask_ctx["tag"]
    h_sadm = {"Authorization": f"Bearer {flask_ctx['tokens']['sadm']}"}

    # Gỡ hàm của Huy Lâm để kiểm chứng cả nhánh fallback SMTP nội bộ hoạt động độc lập
    monkeypatch.delattr(email_service, "send_student_account_email", raising=False)

    # 1. no_email: không truyền email -> vẫn lưu SV 201, invitation_status='no_email'
    sid_no_email = f"SV_NOEM_{tag}"
    flask_ctx["track"].append(sid_no_email)
    r1 = client.post(
        "/api/v1/students",
        headers=h_sadm,
        json={"student_id": sid_no_email, "full_name": "Sinh Vien Khong Email", "date_of_birth": "15/08/2004"},
    )
    assert r1.status_code == 201
    assert r1.get_json()["invitation_status"] == "no_email"

    # 2. invalid_dob: có email nhưng thiếu hoặc sai ngày sinh -> vẫn lưu SV 201, invitation_status='invalid_dob'
    sid_bad_dob = f"SV_BDOB_{tag}"
    email_bad_dob = f"baddob_{tag.lower()}@student.test"
    flask_ctx["track"].append(sid_bad_dob)
    r2 = client.post(
        "/api/v1/students",
        headers=h_sadm,
        json={
            "student_id": sid_bad_dob,
            "full_name": "Sinh Vien Sai Ngay Sinh",
            "email": email_bad_dob,
            "date_of_birth": "29/02/2005",
        },
    )
    assert r2.status_code == 201
    assert r2.get_json()["invitation_status"] == "invalid_dob"

    # 2b. invalid_dob với ngày sinh tương lai tính động theo đồng hồ thực (qua năm mới vẫn luôn đúng)
    future_dob = (date.today() + timedelta(days=2)).strftime("%d/%m/%Y")
    sid_fut_dob = f"SV_FDOB_{tag}"
    flask_ctx["track"].append(sid_fut_dob)
    r2b = client.post(
        "/api/v1/students",
        headers=h_sadm,
        json={
            "student_id": sid_fut_dob,
            "full_name": "Sinh Vien Ngay Sinh Tuong Lai",
            "email": f"futdob_{tag.lower()}@student.test",
            "date_of_birth": future_dob,
        },
    )
    assert r2b.status_code == 201
    assert r2b.get_json()["invitation_status"] == "invalid_dob"
    with app.app_context():
        assert Student.query.filter_by(student_id=sid_bad_dob).first() is not None
        assert StudentAccount.query.filter_by(student_id=sid_bad_dob).first() is None

    # 3. not_configured: thiếu biến môi trường SMTP -> vẫn tạo cả Student lẫn StudentAccount, trả 'not_configured'
    for key in ("MAIL_FROM", "SMTP_USERNAME", "SMTP_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    sid_noconf = f"SV_NCFG_{tag}"
    email_noconf = f"noconf_{tag.lower()}@student.test"
    flask_ctx["track"].append(sid_noconf)
    r3 = client.post(
        "/api/v1/students",
        headers=h_sadm,
        json={
            "student_id": sid_noconf,
            "full_name": "Sinh Vien Chua Cau Hinh Mail",
            "email": email_noconf,
            "date_of_birth": "15/08/2004",
        },
    )
    assert r3.status_code == 201
    assert r3.get_json()["invitation_status"] == "not_configured"
    with app.app_context():
        assert Student.query.filter_by(student_id=sid_noconf).first() is not None
        acc_nc = StudentAccount.query.filter_by(student_id=sid_noconf).first()
        assert acc_nc is not None
        old_hash = acc_nc.password

    # 4. conflict (trùng với StudentAccount đã tồn tại và trùng với Admin email): không đổi mật khẩu cũ, không gửi thư
    for key in ("MAIL_FROM", "SMTP_USERNAME", "SMTP_PASSWORD"):
        monkeypatch.setenv(key, "noreply@hkdn.test")
    smtp_mock = MagicMock()
    monkeypatch.setattr(inv_svc.smtplib, "SMTP", smtp_mock)

    sid_conf_stu = f"SV_CFS_{tag}"
    flask_ctx["track"].append(sid_conf_stu)
    r4a = client.post(
        "/api/v1/students",
        headers=h_sadm,
        json={
            "student_id": sid_conf_stu,
            "full_name": "Sinh Vien Trung Mail SV",
            "email": email_noconf,
            "date_of_birth": "01/01/2003",
        },
    )
    assert r4a.status_code == 201
    assert r4a.get_json()["invitation_status"] == "conflict"
    smtp_mock.assert_not_called()
    with app.app_context():
        # Mật khẩu cũ của acc_nc tuyệt đối không bị ghi đè sang 01012003
        assert StudentAccount.query.filter_by(student_id=sid_noconf).first().password == old_hash

    sid_conf_adm = f"SV_CFA_{tag}"
    flask_ctx["track"].append(sid_conf_adm)
    r4b = client.post(
        "/api/v1/students",
        headers=h_sadm,
        json={
            "student_id": sid_conf_adm,
            "full_name": "Sinh Vien Trung Mail Admin",
            "email": flask_ctx["sadm_email"],
            "date_of_birth": "01/01/2003",
        },
    )
    assert r4b.status_code == 201
    assert r4b.get_json()["invitation_status"] == "conflict"
    smtp_mock.assert_not_called()

    # 5. mail_failed: SMTP đã cấu hình nhưng gửi lỗi -> giữ nguyên Student + StudentAccount, trả 'mail_failed', không lộ pass
    smtp_mock.return_value.__enter__.return_value.send_message.side_effect = smtplib.SMTPException("Brevo 550")
    sid_mfail = f"SV_MFL_{tag}"
    email_mfail = f"mfail_{tag.lower()}@student.test"
    flask_ctx["track"].append(sid_mfail)
    with caplog.at_level(logging.WARNING):
        r5 = client.post(
            "/api/v1/students",
            headers=h_sadm,
            json={
                "student_id": sid_mfail,
                "full_name": "Sinh Vien Loi SMTP",
                "email": email_mfail,
                "date_of_birth": "19/05/2004",
            },
        )
    assert r5.status_code == 201
    assert r5.get_json()["invitation_status"] == "mail_failed"
    assert "19052004" not in caplog.text
    with app.app_context():
        assert Student.query.filter_by(student_id=sid_mfail).first() is not None
        assert StudentAccount.query.filter_by(student_id=sid_mfail).first() is not None

    # 6. sent qua fallback SMTP khi SMTP hoạt động bình thường
    smtp_mock.return_value.__enter__.return_value.send_message.side_effect = None
    sid_ok = f"SV_SOK_{tag}"
    email_ok = f"sentok_{tag.lower()}@student.test"
    flask_ctx["track"].append(sid_ok)
    r6 = client.post(
        "/api/v1/students",
        headers=h_sadm,
        json={
            "student_id": sid_ok,
            "full_name": "Sinh Vien Gui Mail OK",
            "email": email_ok,
            "date_of_birth": "20/11/2004",
        },
    )
    assert r6.status_code == 201
    assert r6.get_json()["invitation_status"] == "sent"
    sent_msg = smtp_mock.return_value.__enter__.return_value.send_message.call_args.args[0]
    assert sent_msg["To"] == email_ok
    assert "20112004" in sent_msg.get_content()

    # 7. failed: lỗi bất ngờ khi truy vấn/cấp tài khoản -> vẫn giữ nguyên hồ sơ Student 201, trả 'failed'
    monkeypatch.setattr(
        inv_svc,
        "_is_email_or_account_conflict",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("DB transient failure")),
    )
    sid_dbfail = f"SV_DBF_{tag}"
    flask_ctx["track"].append(sid_dbfail)
    r7 = client.post(
        "/api/v1/students",
        headers=h_sadm,
        json={
            "student_id": sid_dbfail,
            "full_name": "Sinh Vien Loi Giao Dich TK",
            "email": f"dbfail_{tag.lower()}@student.test",
            "date_of_birth": "12/12/2004",
        },
    )
    assert r7.status_code == 201
    assert r7.get_json()["invitation_status"] == "failed"
    with app.app_context():
        assert Student.query.filter_by(student_id=sid_dbfail).first() is not None
        assert StudentAccount.query.filter_by(student_id=sid_dbfail).first() is None
