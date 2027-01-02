"""Expand the Web demo without resetting the database. Preview unless --apply is given."""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from random import Random
from uuid import uuid4

import sqlalchemy as sa

from app.class_slots import ClassSlots
from app.mobile_routes import JoinDate
from app.models import Admin, AuditEvent, CheckinHistory, Enrollment, Student, StudentAccount, Subject
from scripts.seed_web_demo import VN, SURNAMES, GIVEN_NAMES, SUBJECT_NAMES

COURSES = SUBJECT_NAMES + (
    "Kiến trúc máy tính", "Xác suất thống kê", "Đại số tuyến tính",
    "Lập trình hướng đối tượng", "Kỹ thuật lập trình", "Phân tích thiết kế hệ thống",
    "Kiểm thử phần mềm", "Công nghệ Java", "Điện toán đám mây",
    "Hệ quản trị cơ sở dữ liệu", "Khai phá dữ liệu", "Học máy",
    "Lập trình nhúng", "Internet vạn vật", "Xử lý ảnh",
    "Quản lý dự án phần mềm", "Đồ họa máy tính", "Thương mại điện tử",
)
NAMES = GIVEN_NAMES + (
    "Thùy Dương", "Quang Minh", "Thanh Hà", "Bảo Ngọc", "Tuấn Kiệt", "Gia Hân",
    "Anh Khoa", "Thúy Vy", "Đức Huy", "Thu Trang", "Minh Khang", "Ngọc Ánh",
    "Văn An", "Nhật Nam", "Phúc Lâm", "Trúc Linh", "Tấn Đạt", "Hồng Nhung",
    "Mỹ Duyên", "Quốc Việt", "Khánh An", "Hải Đăng", "Ngọc Mai", "Thị Hoa",
    "Hữu Nghĩa", "Quang Huy", "Bảo Trâm", "Quỳnh Chi", "Thanh Tùng", "Trọng Tín",
    "Thành Công", "Khánh Vy", "Đình Quân", "Thu Thảo", "Lan Anh", "Hà Phương",
    "Mai Anh", "Tú Linh", "Hoàng Phúc", "Kim Ngân", "Quốc Bảo", "Thanh Trúc",
    "Anh Thư", "Minh Tú", "Xuân Trường", "Tuấn Anh", "Thành Nam", "Thảo My",
)
# Each block of three courses is attended by one cohort. Keep M01..M12 unchanged.
HOURS = (8, 10, 13, 15, 10, 8, 15, 13, 18, 18)
DESCRIPTION = "Môn học mẫu phục vụ demo Web."
TABLES = [m.__table__ for m in (Student, Subject, Enrollment, JoinDate, ClassSlots, CheckinHistory)]


def _id():
    return str(uuid4())


def _cohort(i):
    # Keep the original four groups of 30. Give each another 30 students.
    return (i % 120) // 30 if i < 240 else i // 60


def _courses(now, prefix):
    for i, name in enumerate(COURSES):
        hour = HOURS[i // 3]
        weekday = i % 6
        last = now.date() - timedelta(days=(now.weekday() - weekday) % 7)
        # Wait for the end of the late check-in window, including today's class.
        if last == now.date() and (now.hour, now.minute) <= (hour + 2, 15):
            last -= timedelta(days=7)
        days = [last - timedelta(weeks=w) for w in reversed(range(6))]
        slot = f"Thứ {weekday + 2} - {hour:02d}:00 đến {hour + 2:02d}:00"
        yield i, f"{prefix}-M{i+1:02d}", name, slot, hour, days


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _student_groups(conn, prefix, additions, *, report):
    # One logical slot per student. A collision must not shift other students' classes.
    stem = prefix + "-SV"
    s = Student.__table__.c
    existing = {}
    aliases = defaultdict(list)
    for row in conn.execute(sa.select(s.student_id, s.deleted_at, s.email, s.full_name, s.class_name)
                            .where(sa.func.upper(s.student_id).startswith(stem))):
        sid = row.student_id
        existing[sid.upper()] = row
        base, sep, number = sid.partition("-R")
        if sep and number.isdigit():
            aliases[base].append(sid)

    # Include soft-deleted rows and email addresses already assigned to another ID.
    taken = set()
    for model in (Student, Admin, StudentAccount):
        email = sa.func.lower(sa.func.trim(model.__table__.c.email))
        taken.update(conn.scalars(sa.select(email).where(email.startswith(stem.lower()))))

    groups = defaultdict(list)
    replaced = []
    for i in range(600):
        base = f"{stem}{i+1:03d}"
        name = SURNAMES[(i // 12) % 10] + " " + NAMES[(i // 120) * 12 + i % 12]
        group = _cohort(i)
        label = f"{prefix}-L{group+1:02d}"
        # Prefer an existing replacement even if the original ID becomes free later.
        for sid in sorted(aliases[base]) + [base]:
            row = existing.get(sid)
            if (row and row.student_id == sid and row.deleted_at is None
                    and row.email == sid.lower() + "@example.test"
                    and row.full_name == name and row.class_name == label):
                break
        else:
            sid = base
            suffix = 0
            while sid in existing or sid.lower() + "@example.test" in taken:
                suffix += 1
                sid = f"{base}-R{suffix}"
            additions.append(dict(student_id=sid, email=sid.lower() + "@example.test",
                                  full_name=name, class_name=label, uuid=_id()))
        if sid != base:
            replaced.append(f"{base} -> {sid}")
        groups[group].append(sid)
    if report and replaced:
        print(f"Dùng mã thay thế cho {len(replaced)} sinh viên mẫu. Giữ nguyên hồ sơ cũ.")
        print(", ".join(replaced[:10]))
    return groups


def _plan(conn, now, teacher, creator, prefix="DEMO", *, report=False):
    students, subjects, enrollments, joins, slots, history = TABLES
    inserts = {table: [] for table in TABLES}
    updates = defaultdict(list)
    groups = _student_groups(conn, prefix, inserts[students], report=report)
    member_ids = {sid for group in groups.values() for sid in group}
    courses = list(_courses(now, prefix))
    codes = [row[1] for row in courses]

    def rows(table, condition, *fields):
        return conn.execute(sa.select(*fields).select_from(table).where(condition)).mappings()

    m = subjects.c
    old = {r.subject_id: r for r in rows(subjects, m.subject_id.in_(codes), subjects)}
    e = enrollments.c
    pairs = {(code, sid) for i, code, *_ in courses for sid in groups[i // 3]}
    prior = {}
    for r in rows(enrollments, e.subject_id.in_(codes), enrollments):
        key = (r.subject_id, r.student_id)
        active = r.deleted_at is None and r.enrollment_status == "Enrolled"
        if key in pairs or active:
            _require(key in pairs and active, f"Ghi danh khác mẫu: {key}. Không tự ý xóa hoặc khôi phục.")
            prior[key] = r.uuid

    joined = {r.enrollment_uuid: r.joined_on for r in rows(
        joins, joins.c.enrollment_uuid.in_(list(prior.values())), joins)}
    calendar = {r.course: r for r in rows(
        slots, slots.c.course.in_([r.uuid for r in old.values()]), slots)}

    seen = defaultdict(dict)
    h = history.c
    for r in rows(history, h.subject_id.in_(codes), h.subject_id, h.student_id,
                  h.checkin_date, h.checkin_time, h.deleted_at):
        pair = r.subject_id, r.student_id
        if pair in pairs:
            day = date.fromisoformat(r.checkin_date)
            _require(day not in seen[pair], f"Đã có lượt trùng ngày: {pair}, {day}")
            seen[pair][day] = r

    distribution = Counter()
    for i, code, name, slot, hour, days in courses:
        first = days[0]
        subject = old.get(code)
        if subject is None:
            uid = _id()
            inserts[subjects].append(dict(
                subject_id=code, uuid=uid, subject_name=name, time_slot=slot, credits=3,
                subject_status="ACTIVE", description=DESCRIPTION, instructor_id=teacher,
                created_by=creator, created_at=first.isoformat(), semester_start_date=first.isoformat(),
                semester_end_date=(now.date() + timedelta(days=60)).isoformat()))
        else:
            _require(subject.deleted_at is None and subject.subject_name == name
                     and subject.time_slot == slot and subject.description == DESCRIPTION
                     and subject.subject_status == "ACTIVE" and subject.semester_start_date
                     and subject.semester_end_date, f"Môn {code} đã thay đổi hoặc trùng mã.")
            uid = subject.uuid
            changes = {}
            if subject.semester_start_date > first.isoformat():
                changes["semester_start_date"] = first.isoformat()
            if subject.semester_end_date < days[-1].isoformat():
                changes["semester_end_date"] = (now.date() + timedelta(days=60)).isoformat()
            if changes:
                updates[subjects].append((code, changes))

        keys = [f"{day:%Y%m%d} {hour:02d}:00" for day in days]
        previous = calendar.get(uid)
        data = dict(sessions=keys, ignored=[], excused={}, joined={})
        if previous:
            prev = previous.data
            _require(not prev["ignored"] and not prev["excused"]
                     and all(k < keys[0][:8] or k in keys for k in prev["sessions"]),
                     f"Lịch {code} có thay đổi thủ công. Không ghi đè.")
            data["sessions"] = sorted(set(prev["sessions"]) | set(keys))
        rng = Random(20270102 + i)
        roster = groups[i // 3].copy()
        rng.shuffle(roster)
        order = days.copy()
        rng.shuffle(order)
        for j, sid in enumerate(roster):
            pair = (code, sid)
            eid = prior.get(pair)
            if not eid:
                eid = _id()
                inserts[enrollments].append(dict(student_id=sid, subject_id=code,
                                                  uuid=eid, enrollment_status="Enrolled"))
            since = min(first, joined.get(eid) or first)
            if eid not in joined:
                inserts[joins].append(dict(enrollment_uuid=eid, joined_on=since, version=1))
            elif joined[eid] != since:
                updates[joins].append((eid, dict(joined_on=since, version=joins.c.version + 1)))
            data["joined"][sid] = since.strftime("%Y%m%d")

            # A fresh class has 20 students at each of 4, 5 and 6 attendances.
            # Balance absences over the six days. Keep all earlier real check-ins.
            if j < 20:
                misses = (2 * j, 2 * j + 1)
            elif j < 40:
                misses = (20 + j,)
            else:
                misses = ()
            preferred = set(days) - {order[n % 6] for n in misses}
            present = set(seen[pair]).intersection(days)
            for day in present:
                r = seen[pair][day]
                _require(r.deleted_at is None and (r.checkin_time or "")[:5] >= f"{hour:02d}:00",
                         f"Lượt đã hủy hoặc sai ca: {pair}, {day}. Không tự ý thay đổi.")
            for day in sorted(preferred - present)[:max(0, len(preferred) - len(present))]:
                inserts[history].append(dict(
                    student_id=sid, subject_id=code, uuid=_id(), checkin_date=day.isoformat(),
                    checkin_time=f"{hour:02d}:{rng.randrange(15):02d}:00"))
                present.add(day)
            distribution[len(present)] += 1

        if not previous:
            inserts[slots].append(dict(course=uid, data=data, version=1))
        elif previous.data != data:
            updates[slots].append((uid, dict(data=data, version=slots.c.version + 1)))

    _require(len(courses) == 30 and len(member_ids) == 600 and len(pairs) == 1800
             and all(len(group) == 60 for group in groups.values())
             and sum(distribution.values()) == 1800 and set(distribution) <= {4, 5, 6},
             "Kế hoạch không đạt yêu cầu.")
    return inserts, updates, distribution


def expand(conn, now, teacher, creator, *, apply=False, separate=False):
    prefix = "QA600" if separate else "DEMO"
    inserts, updates, distribution = _plan(conn, now, teacher, creator, prefix, report=True)
    counts = {t.name: len(rows) for t, rows in inserts.items()}
    total = sum(n * count for n, count in distribution.items())
    print("Thêm mới:", counts)
    print("Cập nhật:", {t.name: len(changes) for t, changes in updates.items()})
    print("600 SV, 30 lớp học phần, 60 SV/lớp, 1.800 ghi danh, 6 buổi gần nhất mỗi lớp.")
    print("Số ghi danh theo số buổi có mặt:", dict(sorted(distribution.items())))
    print(f"Tổng lượt có mặt trong 6 buổi: {total}.")
    if apply and (any(counts.values()) or updates):
        for table in TABLES:
            if inserts[table]:
                conn.execute(table.insert(), inserts[table])
            for key, changes in updates.get(table, ()):
                pk = next(iter(table.primary_key.columns))
                conn.execute(table.update().where(pk == key).values(**changes))
        remaining, pending, actual = _plan(conn, now, teacher, creator, prefix)
        _require(not any(remaining.values()) and not pending and distribution == actual,
                 "Kiểm tra sau khi nạp thất bại. Hủy giao dịch.")
        conn.execute(AuditEvent.__table__.insert().values(
            event_id=_id(), request_id=_id(), actor_type="SYSTEM", actor_id="seed_web_demo_600",
            action="DEMO_DATA_SEED", target_type="SUBJECT", target_id=f"{prefix}-M01..{prefix}-M30",
            result="SUCCESS", occurred_at=datetime.utcnow()))
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-db")
    parser.add_argument("--instructor-id", help="Giảng viên phụ trách các lớp MỚI.")
    parser.add_argument("--separate", action="store_true",
                        help="Tạo bộ QA600 riêng, thêm 600 SV và 30 lớp, giữ nguyên bộ DEMO.")
    args = parser.parse_args()
    from app import create_app, db
    try:
        with create_app().app_context(), db.engine.begin() as conn:
            _require(conn.dialect.name == "postgresql", "Cần PostgreSQL.")
            name = conn.scalar(sa.text("SELECT current_database()"))
            _require(conn.scalar(sa.text("SELECT current_schema()")) == "public", "Cần schema public.")
            _require(not args.apply or args.confirm_db == name, f"Cần --confirm-db {name} để ghi.")
            missing = {t.name for t in TABLES} | {"admin", "audit_events", "student_accounts"}
            missing -= set(sa.inspect(conn).get_table_names(schema="public"))
            _require(not missing, "Thiếu bảng, cần chạy migration: " + ", ".join(sorted(missing)))
            if args.apply:
                conn.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
                conn.execute(sa.text("LOCK TABLE students, subjects, enrollments, mobile_join_dates, "
                                     "mobile_class_slots, checkin_history IN SHARE ROW EXCLUSIVE MODE"))
            admins = conn.execute(sa.text(
                "SELECT admin_id, role FROM admin WHERE deleted_at IS NULL AND is_active = true "
                "AND role IN ('ADMIN','SUPER_ADMIN') ORDER BY role, admin_id")).all()
            _require(admins, "Chưa có tài khoản giảng viên hoặc quản trị hoạt động.")
            first = "QA600-M01" if args.separate else "DEMO-M01"
            if args.separate:
                print("Bộ QA600 độc lập. Không tính hồ sơ DEMO cũ vào 600 sinh viên mẫu.")
            current = conn.scalar(sa.select(Subject.instructor_id).where(Subject.subject_id == first))
            eligible = {r.admin_id for r in admins}
            if args.instructor_id is not None:
                teacher = args.instructor_id
                _require(teacher in eligible,
                         f"--instructor-id {teacher!r} không hợp lệ. Cần admin_id của ADMIN hoặc "
                         "SUPER_ADMIN đang hoạt động và chưa bị xóa.")
            elif current in eligible:
                teacher = current
            else:
                teacher = admins[0].admin_id
                if current:
                    print(f"Giảng viên {current} của {first} không còn đủ điều kiện. "
                          f"Chọn {teacher} cho các lớp mới. Giữ nguyên phân công lớp cũ.")
            creator = next((r.admin_id for r in admins if r.role == "SUPER_ADMIN"), teacher)
            print(f"Database: {name}. Giảng viên phụ trách lớp mới: {teacher}.")
            expand(conn, datetime.now(VN), teacher, creator, apply=args.apply, separate=args.separate)
        print("COMMITTED" if args.apply else "DRY RUN - chưa ghi dữ liệu.")
    except ValueError as exc:
        parser.exit(2, str(exc) + "\n")


if __name__ == "__main__":
    main()
