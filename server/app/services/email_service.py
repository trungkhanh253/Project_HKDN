
import os
import smtplib
import ssl
from email.message import EmailMessage
from html import escape
from urllib.parse import urlencode


def send_password_reset_email(recipient_email: str, token: str) -> None:
    host = os.getenv("SMTP_HOST", "smtp-relay.brevo.com")
    port = int(os.getenv("SMTP_PORT", "587"))
    username = os.getenv("SMTP_USERNAME")
    password = os.getenv("SMTP_PASSWORD")
    sender = os.getenv("MAIL_FROM")

    if not all([username, password, sender]):
        raise RuntimeError("Chưa cấu hình đầy đủ SMTP.")

    # Link này hiện phục vụ luồng Android.
    reset_url = (
        "https://reset-password-vert.vercel.app/?"
        + urlencode({"email": recipient_email, "token": token})
    )

    message = EmailMessage()
    message["Subject"] = "Đặt lại mật khẩu - IriTech"
    message["From"] = sender
    message["To"] = recipient_email

    message.set_content(
        f"Bạn đã yêu cầu đặt lại mật khẩu.\n"
        f"Đường dẫn: {reset_url}\n"
        f"Liên kết có hiệu lực trong 120 giây.\n"
        f"Nếu không yêu cầu, hãy bỏ qua email này."
    )

    message.add_alternative(
        f"""
        <html>
          <body>
            <h3>Đặt lại mật khẩu IriTech</h3>
            <p>Bạn đã yêu cầu đặt lại mật khẩu.</p>
            <p><a href="{escape(reset_url, quote=True)}">
              Đặt lại mật khẩu
            </a></p>
            <p>Liên kết chỉ có hiệu lực trong 120 giây.</p>
            <p>Nếu không yêu cầu, hãy bỏ qua email này.</p>
          </body>
        </html>
        """,
        subtype="html",
    )

    with smtplib.SMTP(host, port, timeout=15) as smtp:
        smtp.starttls()
        smtp.login(username, password)
        smtp.send_message(message)



def send_student_account_email(
    recipient_email: str,
    full_name: str,
    password: str,
) -> None:
    """Send initial credentials directly."""

    host = os.getenv("SMTP_HOST", "smtp-relay.brevo.com")
    port = int(os.getenv("SMTP_PORT", "587"))
    username = os.getenv("SMTP_USERNAME")
    smtp_password = os.getenv("SMTP_PASSWORD")
    sender = os.getenv("MAIL_FROM")

    if not all((username, smtp_password, sender)):
        raise RuntimeError("SMTP is not configured.")

    message = EmailMessage()
    message["Subject"] = "IriAegis | Tài khoản sinh viên đã được tạo"
    message["From"] = sender
    message["To"] = recipient_email

    message.set_content(
        f"Xin chào {full_name},\n\n"
        "Tài khoản sinh viên của bạn đã được tạo.\n\n"
        f"Email đăng nhập: {recipient_email}\n"
        f"Mật khẩu ban đầu: {password}\n\n"
        "Vui lòng đổi mật khẩu sau khi đăng nhập.\n\n"
        "Trân trọng,\n"
        "IriAegis"
    )

    with smtplib.SMTP(host, port, timeout=15) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(username, smtp_password)
        smtp.send_message(message)
