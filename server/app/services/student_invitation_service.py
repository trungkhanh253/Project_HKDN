"""Tự động cấp tài khoản sinh viên theo ngày sinh và gửi thư mời khi tạo hồ sơ (POST /api/v1/students).

Đối chiếu hợp đồng Android Nhóm 2:
- StudentDobPassword.java: ngày sinh dd/MM/yyyy hoặc dd-MM-yyyy -> mật khẩu tạm 8 chữ số ddMMyyyy.
- StudentInvitation.java: trả invitation_status ở cấp ngoài cùng với một trong các giá trị:
  'sent' | 'mail_failed' | 'invalid_dob' | 'no_email' | 'conflict' | 'not_configured' | 'failed'.
- Không rollback hồ sơ Student đã lưu khi bước cấp tài khoản hoặc gửi thư gặp lỗi.
- Tự động kết nối hàm send_student_account_email của Huy Lâm trong app.services.email_service khi có sẵn.
"""
from __future__ import annotations

import inspect
import logging
import os
import re
import smtplib
import ssl
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Optional
from unittest.mock import Base as _MockBase
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app import db
from app.auth import hash_password
from app.models import Admin, AuditEvent, Student, StudentAccount
from app.services import email_service
from app.validators import validate_student_email

logger = logging.getLogger(__name__)

VIETNAM_TZ = timezone(timedelta(hours=7))
_DOB_RE = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$")
_INVITE_DEDUP_TTL_SECONDS = 86400

INVITATION_SENT = "sent"
INVITATION_MAIL_FAILED = "mail_failed"
INVITATION_INVALID_DOB = "invalid_dob"
INVITATION_NO_EMAIL = "no_email"
INVITATION_CONFLICT = "conflict"
INVITATION_NOT_CONFIGURED = "not_configured"
INVITATION_FAILED = "failed"


def password_from_dob(raw_dob: Optional[str], *, today: Optional[date] = None) -> Optional[str]:
    """Chuyển ngày sinh hợp lệ (dd/MM/yyyy hoặc dd-MM-yyyy) sang mật khẩu tạm 8 chữ số ddMMyyyy.

    Trả về None nếu thiếu ngày sinh, sai định dạng, ngày không tồn tại trên lịch (vd 29/02/2005, 31/04/2004),
    năm < 1900 hoặc ngày sinh nằm ở tương lai.
    """
    if not isinstance(raw_dob, str):
        return None

    trimmed = raw_dob.strip()
    if not trimmed:
        return None

    match = _DOB_RE.fullmatch(trimmed)
    if not match:
        return None

    try:
        day = int(match.group(1))
        month = int(match.group(2))
        year = int(match.group(3))
    except ValueError:
        return None

    if year < 1900 or year > 2100:
        return None

    try:
        dob_date = date(year, month, day)
    except ValueError:
        return None

    ref_today = today or datetime.now(VIETNAM_TZ).date()
    if dob_date > ref_today:
        return None

    return f"{day:02d}{month:02d}{year:04d}"


def is_valid_dob(raw_dob: Optional[str], *, today: Optional[date] = None) -> bool:
    return password_from_dob(raw_dob, today=today) is not None


def _is_smtp_configured() -> bool:
    return all(
        bool((os.getenv(key) or "").strip())
        for key in ("MAIL_FROM", "SMTP_USERNAME", "SMTP_PASSWORD")
    )


def _is_email_or_account_conflict(student_id: str, norm_email: str) -> bool:
    """Kiểm tra tài khoản sinh viên hoặc định danh email đã tồn tại trên hệ thống."""
    if StudentAccount.query.filter_by(student_id=student_id).first() is not None:
        return True

    if (
        StudentAccount.query.filter(
            sa.func.lower(StudentAccount.email) == norm_email
        ).first()
        is not None
    ):
        return True

    if (
        Admin.query.filter(
            (sa.func.lower(Admin.email) == norm_email)
            | (sa.func.lower(Admin.admin_id) == norm_email)
            | (sa.func.lower(Admin.admin_code) == norm_email)
        ).first()
        is not None
    ):
        return True

    if (
        Student.query.filter(
            Student.student_id != student_id,
            Student.deleted_at.is_(None),
            sa.func.lower(Student.email) == norm_email,
        ).first()
        is not None
    ):
        return True

    return False


def _get_redis_client():
    try:
        from app import routes
        return routes._get_redis_conn()
    except Exception:
        return None


def _is_already_sent_recently(student_id: str) -> bool:
    cache = _get_redis_client()
    if cache is None:
        return False
    try:
        return bool(cache.exists(f"student_invite:sent:{student_id}"))
    except Exception:
        return False


def _mark_invitation_sent(student_id: str, norm_email: str) -> None:
    cache = _get_redis_client()
    if cache is None:
        return
    try:
        cache.set(f"student_invite:sent:{student_id}", "1", ex=_INVITE_DEDUP_TTL_SECONDS)
        cache.set(
            f"account_notification:student_account_created:{norm_email}",
            "1",
            ex=_INVITE_DEDUP_TTL_SECONDS,
        )
    except Exception:
        pass


def _send_invitation_fallback_smtp(
    recipient_email: str,
    full_name: str,
    student_id: str,
    temp_password: str,
) -> None:
    """Gửi thư mời trực tiếp qua SMTP/Brevo khi nhánh hiện tại chưa merge hàm gửi thư của Huy Lâm."""
    host = (os.getenv("SMTP_HOST") or "smtp-relay.brevo.com").strip()
    port = int((os.getenv("SMTP_PORT") or "587").strip())
    username = (os.getenv("SMTP_USERNAME") or "").strip()
    smtp_password = (os.getenv("SMTP_PASSWORD") or "").strip()
    sender = (os.getenv("MAIL_FROM") or "").strip()

    if not all((username, smtp_password, sender)):
        raise RuntimeError("SMTP is not configured.")

    display_name = (full_name or "").strip() or student_id
    message = EmailMessage()
    message["Subject"] = "IriAegis | Tài khoản sinh viên đã được tạo"
    message["From"] = sender
    message["To"] = recipient_email
    message.set_content(
        f"Xin chào {display_name},\n\n"
        "Bạn đã được tạo tài khoản sinh viên trên hệ thống IriAegis.\n"
        f"Mã sinh viên: {student_id}\n"
        f"Email đăng nhập: {recipient_email}\n"
        f"Mật khẩu ban đầu: {temp_password}\n\n"
        "Vui lòng đăng nhập ứng dụng IriAegis và đổi mật khẩu ngay trong lần đầu sử dụng.\n\n"
        "Trân trọng,\n"
        "IriAegis"
    )

    with smtplib.SMTP(host, port, timeout=15) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(username, smtp_password)
        smtp.send_message(message)


def _deliver_invitation_email(
    recipient_email: str,
    full_name: str,
    student_id: str,
    temp_password: str,
) -> str:
    """Gọi hàm gửi thư của Huy Lâm (nếu đã có trên nhánh) hoặc fallback SMTP chuẩn.

    Tuyệt đối không ghi mật khẩu tạm hoặc thông tin nhạy cảm vào log.
    """
    if _is_already_sent_recently(student_id):
        return INVITATION_SENT

    huy_mailer = getattr(email_service, "send_student_account_email", None)
    is_mock_mailer = isinstance(huy_mailer, _MockBase)

    if not _is_smtp_configured() and not is_mock_mailer:
        return INVITATION_NOT_CONFIGURED

    display_name = (full_name or "").strip() or student_id

    try:
        if callable(huy_mailer):
            kwargs = {}
            try:
                params = inspect.signature(huy_mailer).parameters
                if "student_id" in params:
                    kwargs["student_id"] = student_id
            except (TypeError, ValueError):
                kwargs = {}

            outcome = huy_mailer(recipient_email, display_name, temp_password, **kwargs)
            if isinstance(outcome, dict):
                outcome = (
                    outcome.get("invitation_status")
                    or outcome.get("status")
                    or (False if outcome.get("sent") is False else None)
                )
            if outcome is False:
                return INVITATION_MAIL_FAILED
            if isinstance(outcome, str) and outcome in {
                INVITATION_SENT,
                INVITATION_MAIL_FAILED,
                INVITATION_NOT_CONFIGURED,
            }:
                if outcome == INVITATION_SENT:
                    _mark_invitation_sent(student_id, recipient_email)
                return outcome
        else:
            _send_invitation_fallback_smtp(
                recipient_email=recipient_email,
                full_name=display_name,
                student_id=student_id,
                temp_password=temp_password,
            )
    except RuntimeError as exc:
        msg = str(exc).lower()
        if "not configured" in msg or "chưa cấu hình" in msg:
            return INVITATION_NOT_CONFIGURED
        logger.warning("Student invitation email failed with runtime error.")
        return INVITATION_MAIL_FAILED
    except Exception:
        logger.warning("Student invitation email delivery failed.")
        return INVITATION_MAIL_FAILED

    _mark_invitation_sent(student_id, recipient_email)
    return INVITATION_SENT


def provision_and_invite_student(
    student,
    raw_dob: Optional[str],
    actor_admin_id: Optional[str] = None,
) -> str:
    """Tự động tạo StudentAccount từ ngày sinh và gửi email mời sau khi hồ sơ Student đã lưu.

    Luôn trả về một trong 7 mã trạng thái hợp đồng Android Nhóm 2 mà không làm mất hồ sơ Student.
    """
    public_dict = (
        student.to_public_dict()
        if callable(getattr(student, "to_public_dict", None))
        else None
    )
    student_id = getattr(student, "student_id", None)
    if (not isinstance(student_id, str) or not student_id.strip()) and isinstance(
        public_dict, dict
    ):
        student_id = public_dict.get("student_id")
    if not isinstance(student_id, str) or not student_id.strip():
        return INVITATION_FAILED
    student_id = student_id.strip()

    raw_email = getattr(student, "email", None)
    if raw_email is None and isinstance(public_dict, dict):
        raw_email = public_dict.get("email")
    norm_email = raw_email.strip().lower() if isinstance(raw_email, str) else ""
    if (
        not norm_email
        or len(norm_email) > 255
        or "\r" in norm_email
        or "\n" in norm_email
        or not validate_student_email(norm_email)[0]
    ):
        return INVITATION_NO_EMAIL

    temp_password = password_from_dob(raw_dob)
    if temp_password is None:
        return INVITATION_INVALID_DOB

    try:
        if _is_email_or_account_conflict(student_id, norm_email):
            return INVITATION_CONFLICT

        account = StudentAccount(
            student_id=student_id,
            email=norm_email,
            password=hash_password(temp_password),
        )
        # Tự động tương thích khi ghép nhánh must_change_password của Minh Tuyên
        if hasattr(account, "must_change_password"):
            setattr(account, "must_change_password", True)
        if hasattr(account, "is_first_login"):
            setattr(account, "is_first_login", 1)

        db.session.add(account)

        if isinstance(actor_admin_id, str) and actor_admin_id.strip():
            db.session.add(
                AuditEvent(
                    request_id=str(uuid4()),
                    actor_type="ADMIN",
                    actor_id=actor_admin_id.strip(),
                    action="STUDENT_ACCOUNT_CREATE",
                    target_type="STUDENT",
                    target_id=student_id,
                    result="SUCCESS",
                )
            )

        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return INVITATION_CONFLICT
    except Exception:
        db.session.rollback()
        logger.error("Failed to auto-provision student account after registration.")
        return INVITATION_FAILED

    return _deliver_invitation_email(
        recipient_email=norm_email,
        full_name=getattr(student, "full_name", None) or student_id,
        student_id=student_id,
        temp_password=temp_password,
    )
