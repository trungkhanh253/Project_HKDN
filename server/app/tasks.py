import csv
import io
import os
import smtplib
from email.message import EmailMessage
import pandas as pd
from sqlalchemy.exc import SQLAlchemyError
from app import create_app, db
from app.models import Admin, Subject, Student, Enrollment, CheckinHistory, EmailRecipient
from app.repositories.base_repository import BaseRepository
from app.auth import hash_password_sha256
from app.validators import validate_student_fields
from app.services.checkin_password_service import (
    normalize_checkin_password,
)

def process_csv_import(csv_content: str, import_type: str = None, default_subject_id: str = None) -> dict:
    """
    Hàm xử lý import CSV chạy trên RQ Worker (hoặc trực tiếp) sử dụng pandas.
    Hỗ trợ 3 loại dữ liệu:
    - students (mặc định): student_id, full_name, [phone, email, checkin_password, photo_path, subject_id, class_name]
    - subjects: subject_id, subject_name, [time_slot, created_by, instructor_id, subject_status, semester_start_date, semester_end_date]
    - admin: [admin_id], email, full_name, [password, phone, date_of_birth, gender, role, admin_code, description]
    """
    app = create_app()
    with app.app_context():
        if not csv_content or not csv_content.strip():
            raise ValueError("Nội dung file CSV trống.")

        # Loại bỏ UTF-8 BOM nếu có
        if csv_content.startswith("\ufeff"):
            csv_content = csv_content.lstrip("\ufeff")

        try:
            # Đọc file CSV bằng pandas, ép kiểu chuỗi toàn bộ để bảo toàn số 0 ở đầu
            df = pd.read_csv(
                io.StringIO(csv_content),
                dtype=str,
                keep_default_na=False,
            )
        except Exception as e:
            raise ValueError(f"Lỗi đọc file CSV: {str(e)}")

        if df.empty and len(df.columns) == 0:
            raise ValueError("File CSV thiếu dòng tiêu đề (header) hoặc không có dữ liệu.")

        # Chuẩn hóa tên cột
        df.columns = [str(h).strip().lower() for h in df.columns if h is not None]
        headers = list(df.columns)

        # Tự động nhận diện loại CSV nếu client không truyền trường `type`
        resolved_type = (import_type or "").strip().lower()
        if not resolved_type:
            if "subject_name" in headers:
                resolved_type = "subjects"
            elif "admin_id" in headers or ("email" in headers and "role" in headers and "student_id" not in headers):
                resolved_type = "admin"
            else:
                resolved_type = "students"

        # Kiểm tra cột bắt buộc tùy theo loại import
        if resolved_type in ("student", "students"):
            required_cols = {"student_id", "full_name"}
        elif resolved_type in ("subject", "subjects"):
            required_cols = {"subject_id", "subject_name"} if "subject_id" in headers else {"subject_code", "subject_name"}
        elif resolved_type in ("admin", "admins", "lecturer", "lecturers"):
            required_cols = {"email", "full_name"}
        else:
            required_cols = set()

        missing_cols = required_cols - set(headers)
        if missing_cols:
            raise ValueError(f"Thiếu các cột bắt buộc: {', '.join(sorted(missing_cols))}")

        total_rows = 0
        imported = 0
        updated = 0
        skipped = 0
        errors = []
        now = BaseRepository.get_current_time()

        # Set để phát hiện trùng lặp khóa ngay trong file CSV
        seen_keys = set()

        for idx, raw_row in df.iterrows():
            line_num = idx + 2  # idx bắt đầu từ 0, dòng 1 là header -> dòng dữ liệu bắt đầu từ 2
            row = {
                str(k).strip().lower(): (
                    str(v)
                    if str(k).strip().lower() == "checkin_password"
                    else str(v).strip()
                ) if v is not None else ""
                for k, v in raw_row.items()
                if k is not None
            }
            
            if not any(row.values()):
                continue

            total_rows += 1
            try:
                # Flush inside a savepoint so a failed row cannot poison the batch.
                with db.session.begin_nested():
                    if resolved_type in ("student", "students"):
                        student_id = row.get("student_id", "")
                        full_name = row.get("full_name", "")
                        if not student_id or not full_name:
                            skipped += 1
                            errors.append(f"Dòng {line_num}: Thiếu student_id hoặc full_name.")
                            continue

                        validation_err = validate_student_fields(
                            full_name=full_name,
                            phone=row.get("phone") or None,
                            email=row.get("email") or None,
                            class_name=row.get("class_name") or None,
                            require_full_name=True,
                        )
                        if validation_err:
                            skipped += 1
                            errors.append(f"Dòng {line_num}: {validation_err}")
                            continue

                        if student_id in seen_keys:
                            skipped += 1
                            errors.append(f"Dòng {line_num}: Trùng mã sinh viên '{student_id}' ngay trong file CSV.")
                            continue
                        seen_keys.add(student_id)
                        checkin_password = None

                        if row.get("checkin_password", "") != "":
                            checkin_password = normalize_checkin_password(
                                row["checkin_password"]
                            )
                        subj_id = row.get("subject_id") or default_subject_id
                        if subj_id and not Subject.query.filter_by(subject_id=subj_id, deleted_at=None).first():
                            raise ValueError(f"Môn học '{subj_id}' không tồn tại hoặc đã xóa.")
                        student = Student.query.filter_by(student_id=student_id).first()
                        if student is not None and student.deleted_at is not None:
                            raise ValueError("Sinh viên đã xóa. Hãy khôi phục trước khi nhập.")
                        is_new = student is None
                        if is_new:
                            student = Student(
                                student_id=student_id,
                                uuid=row.get("uuid") or BaseRepository.generate_uuid(),
                            )
                            db.session.add(student)

                        student.full_name = full_name
                        if row.get("email"):
                            student.email = row["email"]
                        if row.get("phone"):
                            student.phone = row["phone"]
                        if row.get("class_name"):
                            student.class_name = row["class_name"]
                        if checkin_password is not None:
                            student.checkin_password = checkin_password
                        if row.get("photo_path") and row["photo_path"].upper() != "NULL":
                            student.photo_path = row["photo_path"]

                        student.updated_at = now
                        db.session.flush()

                        # Tự động ghi danh vào enrollments nếu có subject_id
                        if subj_id:
                            enrollment = Enrollment.query.filter_by(
                                student_id=student_id,
                                subject_id=subj_id,
                            ).first()
                            if not enrollment:
                                enrollment = Enrollment(
                                    student_id=student_id,
                                    subject_id=subj_id,
                                    enrollment_status="Enrolled",
                                    uuid=BaseRepository.generate_uuid(),
                                    updated_at=now,
                                )
                                db.session.add(enrollment)
                            else:
                                if enrollment.deleted_at is not None or enrollment.enrollment_status != "Enrolled":
                                    raise ValueError("Ghi danh đã ngừng. Hãy ghi danh lại thủ công.")
                                enrollment.enrollment_status = "Enrolled"
                                enrollment.updated_at = now


                    elif resolved_type in ("subject", "subjects"):
                        subject_id = row.get("subject_id") or row.get("subject_code", "")
                        subject_name = row.get("subject_name", "")
                        if not subject_id or not subject_name:
                            skipped += 1
                            errors.append(f"Dòng {line_num}: Thiếu subject_id hoặc subject_name.")
                            continue

                        if subject_id in seen_keys:
                            skipped += 1
                            errors.append(f"Dòng {line_num}: Trùng mã môn học '{subject_id}' ngay trong file CSV.")
                            continue
                        seen_keys.add(subject_id)

                        subject = Subject.query.filter_by(subject_id=subject_id).first()
                        if subject is not None and subject.deleted_at is not None:
                            raise ValueError("Môn học đã xóa. Hãy khôi phục trước khi nhập.")
                        is_new = subject is None
                        if is_new:
                            subject = Subject(
                                subject_id=subject_id,
                                uuid=row.get("uuid") or BaseRepository.generate_uuid(),
                            )
                            db.session.add(subject)

                        raw_start = row.get("semester_start_date") or None
                        raw_end = row.get("semester_end_date") or None
                        if raw_start is not None or raw_end is not None:
                            from app.repositories.subject_repository import validate_semester_dates
                            norm_start, norm_end = validate_semester_dates(
                                raw_start,
                                raw_end,
                                existing_start=subject.semester_start_date if not is_new else None,
                                existing_end=subject.semester_end_date if not is_new else None,
                                start_provided=raw_start is not None,
                                end_provided=raw_end is not None,
                            )
                            row["semester_start_date"] = norm_start or ""
                            row["semester_end_date"] = norm_end or ""

                        subject.subject_name = subject_name
                        for field in (
                            "time_slot",
                            "created_by",
                            "instructor_id",
                            "subject_status",
                            "created_at",
                            "semester_start_date",
                            "semester_end_date",
                        ):
                            if row.get(field):
                                setattr(subject, field, row[field])

                        subject.updated_at = now

                    elif resolved_type in ("admin", "admins", "lecturer", "lecturers"):
                        email = row.get("email", "")
                        full_name = row.get("full_name", "")
                        admin_id = row.get("admin_id") or (f"ADM_{email.split('@')[0]}" if email else "")
                        if not admin_id or not email or not full_name:
                            skipped += 1
                            errors.append(f"Dòng {line_num}: Thiếu admin_id, email hoặc full_name.")
                            continue

                        if admin_id in seen_keys or email in seen_keys:
                            skipped += 1
                            errors.append(f"Dòng {line_num}: Trùng admin_id hoặc email ngay trong file CSV.")
                            continue
                        seen_keys.add(admin_id)
                        seen_keys.add(email)

                        admin = Admin.query.filter(
                            (Admin.admin_id == admin_id) | (Admin.email == email)
                        ).one_or_none()
                        if admin is not None and admin.deleted_at is not None:
                            raise ValueError("Giảng viên đã xóa. Hãy khôi phục trước khi nhập.")
                        is_new = admin is None
                        if is_new:
                            admin = Admin(
                                admin_id=admin_id,
                                email=email,
                                password=hash_password_sha256(row.get("password") or "123456"),
                                full_name=full_name,
                                uuid=row.get("uuid") or BaseRepository.generate_uuid(),
                            )
                            db.session.add(admin)
                        else:
                            admin.email = email
                            admin.full_name = full_name
                            if row.get("password"):
                                admin.password = hash_password_sha256(row["password"])

                        for field in (
                            "date_of_birth",
                            "phone",
                            "gender",
                            "photo_path",
                            "description",
                            "role",
                            "admin_code",
                        ):
                            if row.get(field):
                                setattr(admin, field, row[field])

                        admin.updated_at = now
                    else:
                        raise ValueError(f"Loại import '{resolved_type}' không được hỗ trợ.")

                    db.session.flush()
                if is_new:
                    imported += 1
                else:
                    updated += 1
            except SQLAlchemyError:
                skipped += 1
                errors.append(f"Dòng {line_num}: Dữ liệu xung đột hoặc không hợp lệ.")
            except Exception as row_exc:
                skipped += 1
                errors.append(f"Dòng {line_num}: {str(row_exc)}")

        db.session.commit()
        return {
            "type": resolved_type,
            "total_rows": total_rows,
            "imported": imported,
            "updated": updated,
            "skipped": skipped,
            "errors": errors,
        }


def send_attendance_report_task(
    subject_id: str,
    date_from: str = None,
    date_to: str = None,
    expected_recipients=None,
    session_key=None,
    course_uuid=None,
    boundaries=None,
) -> dict:
    """
    Tác vụ nền (RQ) tổng hợp và gửi báo cáo điểm danh của môn học `subject_id`
    tới danh sách người nhận trong bảng `email_recipients` có `is_selected = True`.
    """
    app = create_app()
    with app.app_context():
        subject = Subject.query.filter_by(subject_id=subject_id, deleted_at=None).first()
        if not subject:
            raise ValueError(f"Không tìm thấy môn học '{subject_id}'.")

        recipients = (
            EmailRecipient.query.filter_by(
                subject_id=subject_id,
                is_selected=True,
                deleted_at=None,
            )
            .order_by(EmailRecipient.email_id.asc())
            .all()
        )
        recipient_emails = sorted({r.email_address.strip() for r in recipients if r.email_address and r.email_address.strip()})
        if course_uuid is not None and subject.uuid != course_uuid:
            raise ValueError("Môn học đã thay đổi.")
        if expected_recipients is not None and sorted(expected_recipients) != recipient_emails:
            raise ValueError("Danh sách người nhận đã thay đổi. Hãy kiểm tra lại.")
        if not recipient_emails:
            raise ValueError("Chưa chọn người nhận.")

        checkin_query = CheckinHistory.query.filter_by(
            subject_id=subject_id,
            deleted_at=None,
        )
        # Old rows use dd/MM/yyyy and newer rows ISO. Do not compare strings in SQL.
        from app.checkins import _parse_attendance_date
        from app.class_slots import calendar_data, slot
        calendar = calendar_data(subject) if session_key else {}
        if session_key and boundaries is not None:
            actual = sorted(key for key in calendar.get("sessions", []) if key.startswith(session_key[:8] + " "))
            if actual != sorted(boundaries):
                raise ValueError("Lịch chia ca chưa đồng bộ. Hãy kiểm tra lại.")
        if session_key and session_key in calendar.get("ignored", []):
            raise ValueError("Ca đã bị loại khỏi thống kê.")
        checkins = []
        for item in checkin_query.all():
            if (date_from or date_to) and hasattr(item, "checkin_date"):
                try:
                    day = _parse_attendance_date(item.checkin_date)
                except (ValueError, TypeError):
                    continue
                if date_from and day.isoformat() < date_from or date_to and day.isoformat() > date_to:
                    continue
                if session_key and slot(calendar, day, item.checkin_time, subject) != session_key:
                    continue
            checkins.append(item)
        if session_key and not checkins:
            raise ValueError("Ca không có lượt điểm danh.")
        total_enrollments = Enrollment.query.filter_by(
            subject_id=subject_id, enrollment_status="Enrolled", deleted_at=None,
        ).count()

        sent_count = 0
        smtp_status = "skipped_no_recipients"
        attachment_filename = None

        if recipient_emails:
            host = os.getenv("SMTP_HOST", "smtp-relay.brevo.com")
            port = int(os.getenv("SMTP_PORT", "587"))
            username = os.getenv("SMTP_USERNAME")
            password = os.getenv("SMTP_PASSWORD")
            sender = os.getenv("MAIL_FROM")

            student_ids = sorted(
                {
                    getattr(item, "student_id", None)
                    for item in checkins
                    if getattr(item, "student_id", None)
                }
            )
            student_names = {}
            if student_ids:
                students = Student.query.filter(Student.student_id.in_(student_ids)).all()
                student_names = {
                    s.student_id: (s.full_name or "")
                    for s in students
                }

            csv_buffer = io.StringIO()
            writer = csv.writer(csv_buffer)
            writer.writerow(
                [
                    "checkin_id",
                    "student_id",
                    "student_name",
                    "subject_id",
                    "checkin_date",
                    "checkin_time",
                ]
            )
            for item in checkins:
                sid = getattr(item, "student_id", "") or ""
                writer.writerow(
                    [
                        getattr(item, "checkin_id", ""),
                        sid,
                        student_names.get(sid, ""),
                        getattr(item, "subject_id", subject.subject_id) or subject.subject_id,
                        getattr(item, "checkin_date", "") or "",
                        getattr(item, "checkin_time", "") or "",
                    ]
                )
            csv_bytes = ("\ufeff" + csv_buffer.getvalue()).encode("utf-8")
            attachment_filename = f"attendance_report_{subject.subject_id}.csv"

            if all([username, password, sender]):
                period_str = (
                    f" từ {date_from or 'đầu kỳ'} đến {date_to or 'hiện tại'}"
                    if (date_from or date_to)
                    else ""
                )
                if session_key:
                    period_str += " · " + ("ca " + session_key[9:] if len(session_key) > 8 else "ca đầu ngày")
                msg = EmailMessage()
                msg["Subject"] = f"[Báo cáo điểm danh] {subject.subject_name} ({subject.subject_id})"
                msg["From"] = sender
                msg["To"] = ", ".join(recipient_emails)
                msg.set_content(
                    f"Báo cáo điểm danh môn: {subject.subject_name} ({subject.subject_id}){period_str}\n"
                    f"- Tổng số sinh viên ghi danh: {total_enrollments}\n"
                    f"- Tổng số lượt điểm danh ghi nhận: {len(checkins)}\n"
                    f"- Chi tiết điểm danh được đính kèm trong tệp {attachment_filename}.\n"
                )
                msg.add_attachment(
                    csv_bytes,
                    maintype="text",
                    subtype="csv",
                    filename=attachment_filename,
                )
                try:
                    with smtplib.SMTP(host, port, timeout=15) as smtp:
                        smtp.starttls()
                        smtp.login(username, password)
                        refused = smtp.send_message(msg) or {}
                    sent_count = len(recipient_emails) - len(refused)
                    smtp_status = "partial" if sent_count < len(recipient_emails) else "sent"
                except Exception as exc:
                    raise RuntimeError(f"smtp_error: {str(exc)}") from exc
            else:
                raise RuntimeError("SMTP chưa được cấu hình.")

        return {
            "subject_id": subject_id,
            "subject_name": subject.subject_name,
            "date_from": date_from,
            "date_to": date_to,
            "recipients": recipient_emails,
            "recipient_count": len(recipient_emails),
            "sent_count": sent_count,
            "total_enrollments": total_enrollments,
            "total_checkins": len(checkins),
            "attachment_filename": attachment_filename,
            "smtp_status": smtp_status,
        }
