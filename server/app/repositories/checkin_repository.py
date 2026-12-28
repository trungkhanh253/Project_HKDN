from app import db
from app.permissions import filter_accessible
from app.models import CheckinHistory, Student, Subject, Enrollment
from app.repositories.base_repository import BaseRepository
import sqlalchemy as sa
from datetime import datetime

class CancelledCheckin(Exception):
    pass


class CheckinRepository(BaseRepository):
    
    @staticmethod
    def record_checkin(
        student_id: str,
        subject_id: str,
        checkin_time: str,
        checkin_date: str,
        uuid_str: str = None
    ):
        """
        Ghi nhận điểm danh:
        - Chống trùng UUID.
        - Mỗi sinh viên chỉ có một lượt điểm danh
          hợp lệ cho một môn học trong một ngày.
        """
        now = BaseRepository.get_current_time()
        final_uuid = uuid_str or BaseRepository.generate_uuid()

        # QR, automatic face and legacy REST use the same enrollment row lock.
        # Lock Student before Enrollment, matching QR and avoiding a lock-order inversion.
        Student.query.filter_by(student_id=student_id).with_for_update().first()
        Enrollment.query.filter_by(student_id=student_id, subject_id=subject_id,
                                  deleted_at=None, enrollment_status="Enrolled").with_for_update().first()
        dates = [checkin_date]
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                parsed = datetime.strptime(checkin_date, fmt).date()
                dates = [parsed.isoformat(), parsed.strftime("%d/%m/%Y")]
                break
            except (ValueError, TypeError):
                pass

        from app.class_slots import calendar_data, scoped, slot
        subject = db.session.get(Subject, subject_id)
        data = calendar_data(subject)
        def find_existing():
            # Giữ nguyên cơ chế chống trùng UUID
            existing = CheckinHistory.query.filter_by(
                uuid=final_uuid
            ).first()

            if existing:
                if (existing.deleted_at is not None or existing.student_id != student_id
                        or existing.subject_id != subject_id or existing.checkin_date not in dates):
                    raise CancelledCheckin()
                if data and len(dates) == 2 and (
                        slot(data, parsed, existing.checkin_time, subject) != slot(data, parsed, checkin_time, subject)):
                    raise CancelledCheckin()
                return existing

            # Chống trùng theo sinh viên, môn học và ngày
            query = CheckinHistory.query.filter_by(
                student_id=student_id,
                subject_id=subject_id,
                deleted_at=None,
            ).filter(CheckinHistory.checkin_date.in_(dates))
            if data and len(dates) == 2:
                query = scoped(query, data, parsed, checkin_time, subject)
            return query.order_by(
                CheckinHistory.checkin_id.asc()
            ).first()

        existing = find_existing()

        if existing:
            db.session.commit()
            return existing, False

        checkin = CheckinHistory(
            student_id=student_id,
            subject_id=subject_id,
            checkin_time=checkin_time,
            checkin_date=checkin_date,
            uuid=final_uuid,
            updated_at=now,
        )

        db.session.add(checkin)

        try:
            db.session.commit()
            return checkin, True

        except sa.exc.IntegrityError:
            db.session.rollback()

            existing = find_existing()

            if existing:
                if (existing.deleted_at is not None or existing.student_id != student_id
                        or existing.subject_id != subject_id or existing.checkin_date not in dates):
                    raise CancelledCheckin()
                return existing, False

            raise


    @staticmethod
    def record_identified_checkin(student_id: str, subject_id: str, checkin_time: str, checkin_date: str):
        """Lũy đẳng theo sinh viên/môn/ngày cho API nhận diện tự động.

        Khóa hàng ghi danh (PostgreSQL) để tuần tự hóa các request tự động
        đồng thời cho cùng sinh viên và môn. Không thay đổi contract UUID cũ.
        """
        from datetime import date

        student = Student.query.filter_by(student_id=student_id, deleted_at=None).with_for_update().first()
        if student is None:
            db.session.rollback()
            return None, False

        enrollment = (Enrollment.query.filter_by(
            student_id=student_id, subject_id=subject_id,
            deleted_at=None, enrollment_status="Enrolled",
        ).with_for_update().first())
        if enrollment is None:
            db.session.rollback()
            return None, False

        return CheckinRepository.record_checkin(
            student_id=student_id, subject_id=subject_id,
            checkin_time=checkin_time, checkin_date=checkin_date,
        )

    @staticmethod
    def get_history(
        subject_id: str = None,
        checkin_date: str = None,
        student_id: str = None,
        limit: int = 100,
        offset: int = 0
    ):
        query = CheckinHistory.query.filter(
            CheckinHistory.deleted_at.is_(None)
        )

        # Lọc quyền ADMIN/SUPER_ADMIN trước khi truy vấn dữ liệu
        query = filter_accessible(query, CheckinHistory)

        if subject_id:
            query = query.filter(
                CheckinHistory.subject_id == subject_id
            )

        if checkin_date:
            query = query.filter(
                CheckinHistory.checkin_date == checkin_date
            )

        if student_id:
            query = query.filter(
                CheckinHistory.student_id == student_id
            )

        # Total được tính sau khi lọc quyền
        total = query.count()

        items = (
            query.order_by(CheckinHistory.checkin_id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        return items, total
