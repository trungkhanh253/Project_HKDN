"""Generate the Group 5/6 Web demo dataset. PostgreSQL only, dry-run by default.

Run with python -m scripts.seed_web_demo from /app. Keep the API and worker
stopped for a replacement. Never run this against a real production database.
"""
import argparse
from datetime import date, datetime, timedelta, timezone
from random import Random
from uuid import uuid4

import sqlalchemy as sa

VN = timezone(timedelta(hours=7))
SUBJECT_NAMES = (
    "Tiếng Anh", "Lập trình Python", "Cơ sở dữ liệu", "Mạng máy tính",
    "Cấu trúc dữ liệu và giải thuật", "Công nghệ phần mềm", "Hệ điều hành",
    "Phát triển ứng dụng Web", "An toàn thông tin", "Trí tuệ nhân tạo",
    "Lập trình di động", "Toán rời rạc",
)
SURNAMES = ("Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Phan", "Võ", "Đặng", "Bùi")
GIVEN_NAMES = (
    "Minh Anh", "Gia Bảo", "Hoài An", "Thanh Bình", "Quốc Huy", "Khánh Linh",
    "Phương Mai", "Đức Minh", "Hải Nam", "Thảo Nguyên", "Bảo Trân", "Tuấn Vũ",
)
# All known course/student dependent tables in the uploaded source. Explicit
# RESTRICT instead of CASCADE: schema changes fail closed if a new FK is added.
RESET_TABLES = (
    "students", "subjects", "enrollments", "checkin_history", "email_recipients",
    "student_accounts", "attendance_sessions", "session_roster",
    "session_state_events", "session_results", "session_result_events",
    "classroom_contexts", "student_qr_exchanges", "student_qr_commits",
    "collaboration_receipts", "remote_attendance_exceptions",
    "remote_exception_decisions", "local_attendance_imports",
    "mobile_join_dates", "mobile_spot_checks", "mobile_class_slots",
)


def _uuid():
    return str(uuid4())


def make_plan(today, instructor_id, created_by):
    """Build a deterministic attendance distribution for 36 completed sessions."""
    students, subjects, enrollments, calendars, joins, opportunities = [], [], [], [], [], []
    # Four groups of 30, each group takes three courses.
    for i in range(120):
        sid = f"DEMO-SV{i + 1:03d}"
        students.append(dict(student_id=sid, uuid=_uuid(),
                             full_name=f"{SURNAMES[i // 12]} {GIVEN_NAMES[i % 12]}",
                             email=f"demo-sv{i + 1:03d}@example.test",
                             class_name=f"DEMO-L{1 + i // 30:02d}"))
    for i, name in enumerate(SUBJECT_NAMES):
        subject_id = f"DEMO-M{i + 1:02d}"
        course_uuid = _uuid()
        weekday = i % 6
        start_hour = (8, 10, 13, 15)[i // 3]
        start = f"{start_hour:02d}:00"
        end = f"{start_hour + 2:02d}:00"
        # Strictly before today to ensure no ongoing or future sessions.
        last_day = today - timedelta(days=((today.weekday() - weekday - 1) % 7) + 1)
        days = [last_day - timedelta(days=n * 7) for n in (2, 1, 0)]
        subjects.append(dict(subject_id=subject_id, uuid=course_uuid, subject_name=name,
                             time_slot=f"Thứ {weekday + 2} - {start} đến {end}",
                             instructor_id=instructor_id, created_by=created_by,
                             subject_status="ACTIVE", credits=3,
                             description="Môn học mẫu phục vụ demo Web.",
                             created_at=days[0].isoformat(),
                             semester_start_date=days[0].isoformat(),
                             semester_end_date=(today + timedelta(days=60)).isoformat()))
        group = students[(i // 3) * 30:(i // 3 + 1) * 30]
        calendar = dict(sessions=[d.strftime("%Y%m%d") + " " + start for d in days],
                        ignored=[], excused={}, joined={})
        for student in group:
            sid = student["student_id"]
            enr_uuid = _uuid()
            enrollments.append(dict(student_id=sid, subject_id=subject_id, uuid=enr_uuid,
                                    enrollment_status="Enrolled"))
            joins.append(dict(enrollment_uuid=enr_uuid, joined_on=days[0], version=1))
            calendar["joined"][sid] = days[0].strftime("%Y%m%d")
            for day in days:
                opportunities.append(dict(student_id=sid, subject_id=subject_id,
                                          checkin_date=day.isoformat(),
                                          checkin_time=f"{start_hour:02d}:{(i + int(sid[-3:])) % 15:02d}:00"))
        calendars.append(dict(course=course_uuid, data=calendar, version=1))
    rng = Random(20261228)
    missing = set(rng.sample(range(len(opportunities)), 118))
    checkins = [dict(row, uuid=_uuid()) for index, row in enumerate(opportunities) if index not in missing]
    return dict(students=students, subjects=subjects, enrollments=enrollments,
                mobile_join_dates=joins, mobile_class_slots=calendars, checkin_history=checkins)


def _qualified(name):
    # Names come exclusively from the fixed allowlist, never from user input.
    return f'public."{name}"'


def seed(engine, *, apply=False, confirm_db=None, replace_existing=False, instructor_id=None, today=None):
    if engine.dialect.name != "postgresql":
        raise ValueError("Chỉ hỗ trợ PostgreSQL.")
    today = today or datetime.now(VN).date()
    with engine.begin() as conn:
        target_db = conn.scalar(sa.text("SELECT current_database()"))
        if conn.scalar(sa.text("SELECT current_schema()")) != "public":
            raise ValueError("Schema phải là public.")
        if apply and target_db != confirm_db:
            raise ValueError(f"Từ chối ghi DB: --confirm-db phải khớp chính xác '{target_db}'.")
        required = set(RESET_TABLES) | {"admin", "audit_events", "mobile_tour_completion"}
        missing = required - set(sa.inspect(conn).get_table_names(schema="public"))
        if missing:
            raise ValueError("Database chưa đầy đủ migration: " + ", ".join(sorted(missing)))

        if apply:
            conn.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
            conn.execute(sa.text("LOCK TABLE " + ", ".join(map(_qualified, RESET_TABLES))
                                 + ", public.mobile_tour_completion IN ACCESS EXCLUSIVE MODE"))
        existing = {name: conn.scalar(sa.text(f"SELECT count(*) FROM {_qualified(name)}"))
                    for name in RESET_TABLES}
        student_tours = conn.scalar(sa.text(
            "SELECT count(*) FROM public.mobile_tour_completion WHERE role = 'STUDENT'"))
        admins = conn.execute(sa.text(
            "SELECT admin_id, role FROM public.admin WHERE deleted_at IS NULL AND is_active = true "
            "AND role IN ('ADMIN','SUPER_ADMIN') ORDER BY role, admin_id"
        )).mappings().all()
        if not admins:
            raise ValueError("Chưa có tài khoản quản trị đang hoạt động. Tạo tài khoản trước khi seed.")
        if instructor_id and instructor_id not in {row["admin_id"] for row in admins}:
            raise ValueError("Không tìm thấy giảng viên/admin đang hoạt động.")
        instructor_id = instructor_id or admins[0]["admin_id"]
        created_by = next((row["admin_id"] for row in admins if row["role"] == "SUPER_ADMIN"), instructor_id)

        plan = make_plan(today, instructor_id, created_by)
        counts = {table: len(rows) for table, rows in plan.items()}
        print(f"Database: {target_db}; host: {engine.url.host or 'local socket'}; "
              f"port: {engine.url.port or 'default'}; instructor_id: {instructor_id}; created_by: {created_by}")
        print("Dữ liệu cũ:", existing, "student_tours:", student_tours)
        print("Dữ liệu dự kiến:", counts)
        if not apply:
            print("DRY RUN - không ghi/xóa dữ liệu.")
            return counts
        occupied = any(existing.values()) or student_tours > 0
        if occupied and not replace_existing:
            raise ValueError("DB còn dữ liệu cũ. Sao lưu trước, rồi xác nhận --replace-existing nếu muốn thay thế.")

        if occupied:
            # Transactional reset; preserve staff, audit_events, identity sequences,
            # staff onboarding and files. RESTRICT fails instead of deleting unknown tables.
            conn.execute(sa.text("TRUNCATE TABLE " + ", ".join(map(_qualified, RESET_TABLES))
                                 + " CONTINUE IDENTITY RESTRICT"))
            conn.execute(sa.text("DELETE FROM public.mobile_tour_completion WHERE role = 'STUDENT'"))

        metadata = sa.MetaData(schema="public")
        for table, rows in plan.items():
            target = sa.Table(table, metadata, autoload_with=conn)
            # UUIDs supplied; PostgreSQL defaults/triggers assign seq and updated_at.
            conn.execute(target.insert(), rows)
        # One explicit audit event for this out-of-band demo import.
        events = sa.Table("audit_events", metadata, autoload_with=conn)
        conn.execute(events.insert().values(
            event_id=_uuid(), request_id=_uuid(), actor_type="SYSTEM", actor_id="seed_web_demo",
            action="DEMO_DATA_SEED", target_type="DATABASE", target_id=target_db,
            result="SUCCESS", occurred_at=datetime.utcnow(),
        ))
        for table, expected in counts.items():
            actual = conn.scalar(sa.text(f"SELECT count(*) FROM {_qualified(table)}"))
            if actual != expected:
                raise ValueError(f"Không đúng số lượng {table}: {actual} != {expected}")
    print("COMMITTED - 12 môn, 120 sinh viên, 360 ghi danh, 962 lượt có mặt; 118 vắng.")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Thực sự ghi dữ liệu (mặc định chỉ xem).")
    parser.add_argument("--confirm-db", help="Tên database phải khớp DB đang kết nối.")
    parser.add_argument("--replace-existing", action="store_true", help="Cho phép xóa dữ liệu sinh viên/môn cũ.")
    parser.add_argument("--instructor-id", help="Gán toàn bộ 12 môn cho giảng viên/admin này.")
    args = parser.parse_args()
    if args.replace_existing and not args.apply:
        parser.error("--replace-existing cần --apply")
    from app import create_app, db
    app = create_app()
    try:
        with app.app_context():
            seed(db.engine, apply=args.apply, confirm_db=args.confirm_db,
                 replace_existing=args.replace_existing, instructor_id=args.instructor_id)
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
