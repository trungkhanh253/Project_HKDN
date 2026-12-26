from app import db
from app.permissions import filter_accessible
from app.models import CheckinHistory, Student, Subject, Enrollment
from app.repositories.base_repository import BaseRepository
import sqlalchemy as sa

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

        def find_existing():
            # Giữ nguyên cơ chế chống trùng UUID
            existing = CheckinHistory.query.filter_by(
                uuid=final_uuid
            ).first()

            if existing:
                return existing

            # Chống trùng theo sinh viên, môn học và ngày
            return CheckinHistory.query.filter_by(
                student_id=student_id,
                subject_id=subject_id,
                checkin_date=checkin_date,
                deleted_at=None,
            ).order_by(
                CheckinHistory.checkin_id.asc()
            ).first()

        existing = find_existing()

        if existing:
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
                return existing, False

            raise


    @staticmethod
    def record_identified_checkin(student_id: str, subject_id: str, checkin_time: str, checkin_date: str):
        """Lũy đẳng theo sinh viên/môn/ngày cho API nhận diện tự động.

        Khóa hàng ghi danh (PostgreSQL) để tuần tự hóa các request tự động
        đồng thời cho cùng sinh viên và môn. Không thay đổi contract UUID cũ.
        """
        from datetime import date

        enrollment = (Enrollment.query.filter_by(
            student_id=student_id, subject_id=subject_id,
            deleted_at=None, enrollment_status="Enrolled",
        ).with_for_update().first())
        if enrollment is None:
            db.session.rollback()
            return None, False

        # Hỗ trợ cả dữ liệu cũ định dạng dd/mm/yyyy.
        legacy_date = date.fromisoformat(checkin_date).strftime("%d/%m/%Y")
        existing = (CheckinHistory.query.filter(
            CheckinHistory.student_id == student_id,
            CheckinHistory.subject_id == subject_id,
            CheckinHistory.deleted_at.is_(None),
            CheckinHistory.checkin_date.in_((checkin_date, legacy_date)),
        ).order_by(CheckinHistory.checkin_time.asc(), CheckinHistory.checkin_id.asc()).first())
        if existing is not None:
            db.session.commit()  # Giải phóng khóa; giữ nguyên giờ điểm danh cũ.
            return existing, False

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
