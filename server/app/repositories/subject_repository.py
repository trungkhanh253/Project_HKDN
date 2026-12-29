from datetime import date
import re

from app import db
from app.models import Subject, Student, Enrollment
from app.repositories.base_repository import BaseRepository
import sqlalchemy as sa


_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_DMY_DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
MAX_SEMESTER_FUTURE_YEARS = 5

ALLOWED_ENROLLMENT_STATUSES = {
    "enrolled": "Enrolled",
    "not enrolled": "Not Enrolled",
    "active": "ACTIVE",
    "pending": "Pending",
    "completed": "Completed",
    "dropped": "Dropped",
    "inactive": "Inactive",
    "withdrawn": "Withdrawn",
}


def validate_enrollment_status(raw_status) -> str:
    """
    Kiểm tra tính hợp lệ của trạng thái ghi danh (BUG-STU-SUB-005).
    - Nếu None (không truyền) -> mặc định 'Enrolled'.
    - Nếu không phải chuỗi hoặc nằm ngoài danh sách cho phép -> ném ValueError.
    """
    if raw_status is None:
        return "Enrolled"
    if not isinstance(raw_status, str):
        raise ValueError(
            "Trường enrollment_status phải là chuỗi hợp lệ "
            f"(chấp nhận: {', '.join(ALLOWED_ENROLLMENT_STATUSES.values())})."
        )
    key = raw_status.strip().lower()
    if not key or key not in ALLOWED_ENROLLMENT_STATUSES:
        raise ValueError(
            f"Trạng thái ghi danh '{raw_status}' không hợp lệ. "
            f"Chỉ chấp nhận: {', '.join(ALLOWED_ENROLLMENT_STATUSES.values())}."
        )
    return ALLOWED_ENROLLMENT_STATUSES[key]


def parse_semester_date(raw_value, field_label: str, *, enforce_year_range: bool = True):
    """
    Kiểm tra và chuẩn hóa chuỗi ngày học kỳ.
    - Hỗ trợ định dạng YYYY-MM-DD (Web) và DD/MM/YYYY (Android/OpenAPI).
    - Trả về tuple (normalized_str_or_None, parsed_date_or_None).
    - Ném ValueError nếu định dạng sai, ngày không tồn tại hoặc năm ngoài phạm vi hợp lệ.
    """
    if raw_value is None:
        return None, None

    if not isinstance(raw_value, str):
        raise ValueError(
            f"{field_label} không hợp lệ. Vui lòng nhập chuỗi ngày theo định dạng YYYY-MM-DD hoặc DD/MM/YYYY."
        )

    text = raw_value.strip()
    if not text:
        return None, None

    iso_match = _ISO_DATE_RE.match(text)
    dmy_match = _DMY_DATE_RE.match(text)

    if iso_match:
        year, month, day = (int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3)))
        output_format = "iso"
    elif dmy_match:
        day, month, year = (int(dmy_match.group(1)), int(dmy_match.group(2)), int(dmy_match.group(3)))
        output_format = "dmy"
    else:
        raise ValueError(
            f"{field_label} không đúng định dạng (chỉ chấp nhận YYYY-MM-DD hoặc DD/MM/YYYY)."
        )

    try:
        parsed = date(year, month, day)
    except ValueError as exc:
        raise ValueError(
            f"{field_label} '{text}' không phải ngày tồn tại hợp lệ."
        ) from exc

    if enforce_year_range:
        current_year = date.today().year
        min_year = current_year
        max_year = current_year + MAX_SEMESTER_FUTURE_YEARS
        if parsed.year < min_year or parsed.year > max_year:
            raise ValueError(
                f"Năm của {field_label.lower()} ({parsed.year}) không hợp lệ. "
                f"Chỉ chấp nhận năm trong khoảng từ {min_year} đến {max_year}."
            )

    normalized = (
        parsed.strftime("%Y-%m-%d")
        if output_format == "iso"
        else parsed.strftime("%d/%m/%Y")
    )
    return normalized, parsed


def validate_semester_dates(
    start_raw,
    end_raw,
    *,
    existing_start=None,
    existing_end=None,
    start_provided: bool = True,
    end_provided: bool = True,
):
    """
    Kiểm tra đầy đủ cặp ngày học kỳ cho tạo mới / cập nhật môn học (BUG-SRV-001 & SRV-VAL-020).
    Trả về (normalized_start, normalized_end) cho các trường được gửi lên (hoặc giá trị hiện có).
    """
    if start_provided:
        norm_start, parsed_start = parse_semester_date(
            start_raw, "Ngày bắt đầu học kỳ", enforce_year_range=True
        )
    else:
        norm_start = existing_start
        try:
            _, parsed_start = parse_semester_date(
                existing_start, "Ngày bắt đầu học kỳ", enforce_year_range=False
            )
        except ValueError:
            parsed_start = None

    if end_provided:
        norm_end, parsed_end = parse_semester_date(
            end_raw, "Ngày kết thúc học kỳ", enforce_year_range=True
        )
    else:
        norm_end = existing_end
        try:
            _, parsed_end = parse_semester_date(
                existing_end, "Ngày kết thúc học kỳ", enforce_year_range=False
            )
        except ValueError:
            parsed_end = None

    if parsed_start is not None and parsed_end is not None:
        if parsed_end < parsed_start:
            raise ValueError(
                "Ngày kết thúc học kỳ không được trước ngày bắt đầu học kỳ."
            )

    return norm_start, norm_end


class SubjectRepository(BaseRepository):
    @staticmethod
    def get_by_id(subject_id: str, include_deleted: bool = False):
        query = Subject.query.filter_by(subject_id=subject_id)
        if not include_deleted:
            query = query.filter(Subject.deleted_at.is_(None))
        return query.first()

    @staticmethod
    def get_by_instructor(instructor_id: str):
        return Subject.query.filter_by(instructor_id=instructor_id, deleted_at=None).all()

    @staticmethod
    def list_paginated(q: str = None, sort: str = None, limit: int = 10, offset: int = 0, instructor_id: str = None):
        query = Subject.query.filter(Subject.deleted_at.is_(None))
        if instructor_id:
            query = query.filter(Subject.instructor_id == instructor_id)

        if q and q.strip():
            kw = f"%{q.strip()}%"
            query = query.filter(
                sa.or_(
                    Subject.subject_id.ilike(kw),
                    Subject.subject_name.ilike(kw),
                    Subject.time_slot.ilike(kw),
                    Subject.description.ilike(kw),
                )
            )

        total = query.count()

        if sort:
            parts = sort.split(":")
            field_name = parts[0].strip().lower()
            order_dir = parts[1].strip().lower() if len(parts) > 1 else "asc"
            col = getattr(Subject, field_name, None)
            if col is not None:
                query = query.order_by(col.desc() if order_dir == "desc" else col.asc())
            else:
                query = query.order_by(Subject.subject_id.asc())
        else:
            query = query.order_by(Subject.subject_id.asc())

        items = query.offset(offset).limit(limit).all()
        return items, total

    @staticmethod
    def create(subject_data: dict):
        norm_start, norm_end = validate_semester_dates(
            subject_data.get("semester_start_date"),
            subject_data.get("semester_end_date"),
            start_provided=True,
            end_provided=True,
        )
        subject = Subject(
            subject_id=subject_data['subject_id'],
            subject_name=subject_data['subject_name'],
            time_slot=subject_data.get('time_slot'),
            created_by=subject_data.get('created_by'),
            instructor_id=subject_data.get('instructor_id'),
            subject_status=subject_data.get('subject_status', 'ACTIVE'),
            created_at=subject_data.get('created_at'),
            semester_start_date=norm_start,
            semester_end_date=norm_end,
            credits=subject_data.get('credits'),
            description=subject_data.get('description'),
            uuid=subject_data.get('uuid', BaseRepository.generate_uuid()),
            updated_at=BaseRepository.get_current_time()
        )
        db.session.add(subject)
        db.session.commit()
        return subject

    @staticmethod
    def update(subject_id: str, update_data: dict):
        subject = SubjectRepository.get_by_id(subject_id)
        if not subject:
            return None

        start_provided = "semester_start_date" in update_data
        end_provided = "semester_end_date" in update_data
        if start_provided or end_provided:
            norm_start, norm_end = validate_semester_dates(
                update_data.get("semester_start_date"),
                update_data.get("semester_end_date"),
                existing_start=subject.semester_start_date,
                existing_end=subject.semester_end_date,
                start_provided=start_provided,
                end_provided=end_provided,
            )
            if start_provided:
                subject.semester_start_date = norm_start
            if end_provided:
                subject.semester_end_date = norm_end

        allowed_fields = [
            "subject_name",
            "time_slot",
            "instructor_id",
            "subject_status",
        ]
        for field in allowed_fields:
            if field in update_data and update_data[field] is not None:
                setattr(subject, field, update_data[field])
        if "credits" in update_data:
            subject.credits = update_data["credits"]
        if "description" in update_data:
            subject.description = update_data["description"]
        subject.updated_at = BaseRepository.get_current_time()
        db.session.commit()
        return subject

    @staticmethod
    def soft_delete(subject_id: str):
        subject = SubjectRepository.get_by_id(subject_id)
        if not subject:
            return False
        now = BaseRepository.get_current_time()
        subject.deleted_at = now
        subject.updated_at = now
        Enrollment.query.filter_by(subject_id=subject_id, deleted_at=None).update(
            {"deleted_at": now, "updated_at": now}, synchronize_session=False
        )
        db.session.commit()
        return True

    @staticmethod
    def get_enrolled_students(subject_id: str, limit: int = 50, offset: int = 0, q: str = None):
        query = (
            db.session.query(Student, Enrollment)
            .join(Enrollment, (Enrollment.student_id == Student.student_id) & (Enrollment.deleted_at.is_(None)))
            .filter(Enrollment.subject_id == subject_id)
            .filter(Enrollment.enrollment_status == "Enrolled")
            .filter(Student.deleted_at.is_(None))
        )
        if q and q.strip():
            kw = f"%{q.strip()}%"
            query = query.filter(
                sa.or_(
                    Student.student_id.ilike(kw),
                    Student.full_name.ilike(kw),
                    Student.email.ilike(kw),
                    Student.phone.ilike(kw),
                    Student.class_name.ilike(kw),
                )
            )
        total = query.count()
        rows = query.order_by(Student.student_id.asc()).offset(offset).limit(limit).all()
        items = []
        for student, enrollment in rows:
            s_dict = student.to_public_dict()
            s_dict["enrollment_status"] = enrollment.enrollment_status
            s_dict["enrollment_uuid"] = enrollment.uuid
            items.append(s_dict)
        return items, total

    
    @staticmethod
    def student_counts(subject_ids):
        """Count current enrollments for a batch of subjects."""
        if not subject_ids:
            return {}

        rows = (
            db.session.query(
                Enrollment.subject_id,
                sa.func.count(Enrollment.student_id)
            )
            .join(
                Student,
                Student.student_id == Enrollment.student_id
            )
            .filter(
                Enrollment.subject_id.in_(subject_ids),
                Enrollment.deleted_at.is_(None),
                Enrollment.enrollment_status == "Enrolled",
                Student.deleted_at.is_(None),
            )
            .group_by(Enrollment.subject_id)
            .all()
        )

        return dict(rows)


    @staticmethod
    def enroll_student(subject_id: str, student_id: str, enrollment_status: str = "Enrolled"):
        enrollment_status = validate_enrollment_status(enrollment_status)
        student = Student.query.filter_by(student_id=student_id, deleted_at=None).first()
        if not student:
            raise KeyError(f"Không tìm thấy sinh viên với mã '{student_id}'.")
        subject = SubjectRepository.get_by_id(subject_id)
        if not subject:
            raise KeyError(f"Không tìm thấy môn học với mã '{subject_id}'.")

        now = BaseRepository.get_current_time()
        existing = Enrollment.query.filter_by(subject_id=subject_id, student_id=student_id).first()
        if existing:
            if existing.deleted_at is not None:
                existing.deleted_at = None
                existing.enrollment_status = enrollment_status or "Enrolled"
                existing.updated_at = now
                db.session.commit()
                return existing, False
            if enrollment_status and existing.enrollment_status != enrollment_status:
                existing.enrollment_status = enrollment_status
                existing.updated_at = now
                db.session.commit()
            return existing, True

        new_enr = Enrollment(
            student_id=student_id,
            subject_id=subject_id,
            enrollment_status=enrollment_status or "Enrolled",
            uuid=BaseRepository.generate_uuid(),
            updated_at=now,
        )
        db.session.add(new_enr)
        db.session.commit()
        return new_enr, False

    @staticmethod
    def unenroll_student(subject_id: str, student_id: str):
        existing = Enrollment.query.filter_by(
            subject_id=subject_id, student_id=student_id, deleted_at=None
        ).first()
        if not existing:
            return False
        now = BaseRepository.get_current_time()
        existing.deleted_at = now
        existing.updated_at = now
        db.session.commit()
        return True
