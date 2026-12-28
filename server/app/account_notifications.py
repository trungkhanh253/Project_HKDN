"""Authenticated account messages for Android. Only send to a known account."""
import os
import smtplib
import ssl
from email.message import EmailMessage

from flask import Blueprint, jsonify, request
from sqlalchemy import func

from app.models import Admin, StudentAccount, Student
from app.routes import _get_authenticated_admin, error_response
from app.validators import validate_student_email

notifications = Blueprint("account_notifications", __name__)
SUBJECTS = {
    "account_created": "Tài khoản giảng viên đã được tạo",
    "account_updated": "Thông tin tài khoản đã được cập nhật",
    "account_deleted": "Tài khoản giảng viên đã bị xóa",
    "profile_updated": "Thông tin hồ sơ đã được cập nhật",
    "student_account_created": "Tài khoản sinh viên đã được tạo",
}


def _known_recipient(event, recipient):
    if event == "student_account_created":
        return StudentAccount.query.join(Student).filter(
            func.lower(StudentAccount.email) == recipient,
            StudentAccount.deleted_at.is_(None), Student.deleted_at.is_(None)
        ).first() is not None
    account = Admin.query.filter(func.lower(Admin.email) == recipient).first()
    return account is not None and (account.deleted_at is not None) == (event == "account_deleted")


@notifications.post("/email/account-notification")
def notify_account():
    actor, error = _get_authenticated_admin()
    if error is not None:
        return error
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return error_response("INVALID_JSON", "Dữ liệu JSON không hợp lệ.", 400)
    event = body.get("event")
    name, details = body.get("name"), body.get("details", "")
    if not isinstance(event, str) or event not in SUBJECTS:
        return error_response("VALIDATION_ERROR", "Sự kiện không hợp lệ.", 422)
    if event != "profile_updated" and actor.role != "SUPER_ADMIN":
        return error_response("FORBIDDEN", "Chỉ quản trị viên hệ thống được gửi thông báo này.", 403)
    email = actor.email if event == "profile_updated" else body.get("recipient")
    if (not isinstance(email, str) or not 1 <= len(email.strip()) <= 255
            or not validate_student_email(email)[0]
            or not isinstance(name, str) or not 1 <= len(name.strip()) <= 200
            or not isinstance(details, str) or len(details) > 1000):
        return error_response("VALIDATION_ERROR", "Thông tin email không hợp lệ.", 422)
    email = email.strip().lower()
    if event != "profile_updated" and not _known_recipient(event, email):
        return error_response("ACCOUNT_NOT_SYNCED", "Tài khoản chưa đồng bộ với máy chủ.", 409)

    sender, username, password = (os.getenv(k) for k in ("MAIL_FROM", "SMTP_USERNAME", "SMTP_PASSWORD"))
    if not all((sender, username, password)):
        return error_response("EMAIL_NOT_CONFIGURED", "Máy chủ chưa cấu hình gửi email.", 503)
    try:
        message = EmailMessage()
        message["From"], message["To"] = sender, email
        message["Subject"] = "IriAegis | " + SUBJECTS[event]
        message.set_content(f"Xin chào {name.strip()},\n\n{SUBJECTS[event]}.\n{details}\n\nIriAegis")
        with smtplib.SMTP(os.getenv("SMTP_HOST", "smtp-relay.brevo.com"),
                           int(os.getenv("SMTP_PORT", "587")), timeout=15) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(username, password)
            smtp.send_message(message)
    except (OSError, ValueError, smtplib.SMTPException):
        return error_response("EMAIL_SEND_FAILED", "Không gửi được thông báo tài khoản.", 503)
    return jsonify(sent=True), 200
