import uuid as uuid_lib
from datetime import datetime, timezone
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from app import db

global_sync_seq = db.Sequence("global_sync_seq", start=1)


def _format_dt(dt):
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(dt)


def _format_embedding(emb):
    if emb is None:
        return None
    if hasattr(emb, "tolist"):
        return [float(x) for x in emb.tolist()]
    return [float(x) for x in emb]


class SyncMetadataMixin:
    uuid = db.Column(
        db.String(255),
        unique=True,
        nullable=False,
        default=lambda: str(uuid_lib.uuid4()),
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        server_default=sa.text("CURRENT_TIMESTAMP"),
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    seq = db.Column(
        db.BigInteger,
        global_sync_seq,
        unique=True,
        nullable=False,
        index=True,
        server_default=sa.text("nextval('global_sync_seq')"),
    )


class Admin(db.Model, SyncMetadataMixin):
    __tablename__ = "admin"
    __table_args__ = (
        db.Index(
            "uq_admin_photo_sha256_active",
            "photo_sha256",
            unique=True,
            postgresql_where=sa.text(
                "photo_sha256 IS NOT NULL AND deleted_at IS NULL"
            ),
        ),
        db.CheckConstraint(
            "face_embedding_512_model IS NULL OR "
            "face_embedding_512_model IN ('r50', 'mbf')",
            name="ck_admin_face_embedding_512_model",
        ),
    )

    admin_id = db.Column(db.String(255), primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(255), nullable=False)
    date_of_birth = db.Column(db.String(50), nullable=True)
    phone = db.Column(db.String(50), nullable=True)
    gender = db.Column(db.String(50), nullable=True)
    photo_path = db.Column(db.Text, nullable=True)
    description = db.Column(db.Text, nullable=True)
    role = db.Column(db.String(50), nullable=False, default="ADMIN", server_default="ADMIN")
    admin_code = db.Column(db.String(100), nullable=True)
    reset_token = db.Column(db.String(255), nullable=True)
    expire_at = db.Column(db.BigInteger, nullable=True)
    is_first_login = db.Column(db.Integer, default=1, server_default="1")
    has_iris = db.Column(db.Integer, default=0, server_default="0")
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true(),)
    auth_version = db.Column(db.Integer, nullable=False, default=0, server_default="0",)
    face_embedding = db.Column(Vector(192), nullable=True)
    face_embedding_512 = db.Column(Vector(512), nullable=True)
    face_embedding_512_model = db.Column(db.String(16), nullable=True)
    photo_sha256 = db.Column(db.String(64), nullable=True, index=True)

    def to_dict(self, include_password=False, include_sensitive=False):
        data = {
            "admin_id": self.admin_id,
            "email": self.email,
            "full_name": self.full_name,
            "date_of_birth": self.date_of_birth,
            "phone": self.phone,
            "gender": self.gender,
            "photo_path": self.photo_path,
            "description": self.description,
            "role": self.role,
            "admin_code": self.admin_code,
            "is_first_login": self.is_first_login,
            "has_iris": self.has_iris,
            "is_active": self.is_active,
            "has_face_embedding": self.face_embedding_512 is not None,
            "uuid": self.uuid,
            "updated_at": _format_dt(self.updated_at),
            "deleted_at": _format_dt(self.deleted_at),
            "seq": self.seq,
        }

        if include_sensitive:
            data["face_embedding"] = _format_embedding(
                self.face_embedding
            )
            data["face_embedding_512"] = _format_embedding(
                self.face_embedding_512
            )
            data["face_embedding_512_model"] = self.face_embedding_512_model

        if include_password:
            data["password"] = self.password

        return data


class Subject(db.Model, SyncMetadataMixin):
    __tablename__ = "subjects"

    subject_id = db.Column(db.String(255), primary_key=True)
    subject_name = db.Column(db.String(255), nullable=False)
    time_slot = db.Column(db.String(255), nullable=True)
    created_by = db.Column(
        db.String(255),
        db.ForeignKey("admin.admin_id", ondelete="SET NULL"),
        nullable=True,
    )
    instructor_id = db.Column(
        db.String(255),
        db.ForeignKey("admin.admin_id", ondelete="SET NULL"),
        nullable=True,
    )
    subject_status = db.Column(
        db.String(50),
        nullable=False,
        default="UNASSIGNED",
        server_default="UNASSIGNED",
    )
    created_at = db.Column(db.String(50), nullable=True)
    semester_start_date = db.Column(db.String(50), nullable=True)
    semester_end_date = db.Column(db.String(50), nullable=True)
    credits = db.Column(db.Integer, nullable=True)
    description = db.Column(db.Text, nullable=True)

    def to_dict(self):
        return {
            "subject_id": self.subject_id,
            "subject_name": self.subject_name,
            "time_slot": self.time_slot,
            "created_by": self.created_by,
            "instructor_id": self.instructor_id,
            "subject_status": self.subject_status,
            "created_at": self.created_at,
            "semester_start_date": self.semester_start_date,
            "semester_end_date": self.semester_end_date,
            "credits": self.credits,
            "description": self.description,
            "uuid": self.uuid,
            "updated_at": _format_dt(self.updated_at),
            "deleted_at": _format_dt(self.deleted_at),
            "seq": self.seq,
        }


class Student(db.Model, SyncMetadataMixin):
    __tablename__ = "students"
    __table_args__ = (
        db.Index(
            "uq_students_photo_sha256_active",
            "photo_sha256",
            unique=True,
            postgresql_where=sa.text(
                "photo_sha256 IS NOT NULL AND deleted_at IS NULL"
            ),
        ),

        db.CheckConstraint(
            "face_embedding_512_model IS NULL OR "
            "face_embedding_512_model IN ('r50', 'mbf')",
            name="ck_students_face_embedding_512_model",
        ),
    )
    student_id = db.Column(db.String(255), primary_key=True)
    full_name = db.Column(db.String(255), nullable=True)
    email = db.Column(db.String(255), nullable=True)
    phone = db.Column(db.String(50), nullable=True)
    class_name = db.Column(db.String(100), nullable=True)
    photo_path = db.Column(db.Text, nullable=True)
    checkin_password = db.Column(db.String(255), nullable=True)
    face_embedding = db.Column(Vector(192), nullable=True)
    face_embedding_512 = db.Column(Vector(512), nullable=True)
    face_embedding_512_model = db.Column(db.String(16), nullable=True)
    photo_sha256 = db.Column(db.String(64), nullable=True, index=True)

    def to_dict(self):
        return {
            "student_id": self.student_id,
            "full_name": self.full_name,
            "email": self.email,
            "phone": self.phone,
            "class_name": self.class_name,
            "photo_path": self.photo_path,
            "checkin_password": self.checkin_password,
            "face_embedding": _format_embedding(self.face_embedding),
            "face_embedding_512": _format_embedding(self.face_embedding_512),
            "face_embedding_512_model": self.face_embedding_512_model,
            "uuid": self.uuid,
            "updated_at": _format_dt(self.updated_at),
            "deleted_at": _format_dt(self.deleted_at),
            "seq": self.seq,
        }
    
    def to_public_dict(self):
        data = self.to_dict()

        data.pop("checkin_password", None)
        data.pop("face_embedding", None)
        data.pop("face_embedding_512", None)
        data.pop("face_embedding_512_model", None)
        data["has_photo"] = bool((self.photo_path or "").strip(" \t\r\n"))

        return data


class StudentAccount(db.Model):
    """Tài khoản đăng nhập riêng của sinh viên."""

    __tablename__ = "student_accounts"

    account_id = db.Column(
        db.String(255),
        primary_key=True,
        default=lambda: str(uuid_lib.uuid4()),
    )

    student_id = db.Column(
        db.String(255),
        db.ForeignKey(
            "students.student_id",
            ondelete="CASCADE",
        ),
        unique=True,
        nullable=False,
    )

    email = db.Column(
        db.String(255),
        unique=True,
        nullable=False,
    )

    password = db.Column(
        db.String(255),
        nullable=False,
    )

    reset_token = db.Column(
        db.String(255),
        nullable=True,
    )

    expire_at = db.Column(
        db.BigInteger,
        nullable=True,
    )

    must_change_password = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default=db.false(),
    )

    deleted_at = db.Column(
        db.DateTime,
        nullable=True,
    )

    student = db.relationship(
        "Student",
        lazy="joined",
    )

    def to_dict(self):
        return {
            "account_id": self.account_id,
            "student_id": self.student_id,
            "email": self.email,
            "full_name": self.student.full_name,
            "role": "STUDENT",
            "must_change_password": bool(self.must_change_password),
        }


class AuditEvent(db.Model):
    """Committed server operations."""

    __tablename__ = "audit_events"

    event_id = db.Column(
        db.String(36),
        primary_key=True,
        default=lambda: str(uuid_lib.uuid4()),
    )

    request_id = db.Column(
        db.String(36),
        nullable=False,
        index=True,
    )

    actor_type = db.Column(
        db.String(16),
        nullable=False,
    )

    actor_id = db.Column(
        db.String(255),
        nullable=False,
    )

    action = db.Column(
        db.String(64),
        nullable=False,
    )

    target_type = db.Column(
        db.String(32),
        nullable=False,
    )

    target_id = db.Column(
        db.String(255),
        nullable=False,
    )

    result = db.Column(
        db.String(16),
        nullable=False,
    )

    occurred_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        index=True,
    )


class Enrollment(db.Model, SyncMetadataMixin):
    __tablename__ = "enrollments"

    student_id = db.Column(
        db.String(255),
        db.ForeignKey("students.student_id", ondelete="CASCADE"),
        primary_key=True,
    )
    subject_id = db.Column(
        db.String(255),
        db.ForeignKey("subjects.subject_id", ondelete="CASCADE"),
        primary_key=True,
    )
    enrollment_status = db.Column(db.String(50), nullable=True)

    def to_dict(self):
        return {
            "student_id": self.student_id,
            "subject_id": self.subject_id,
            "enrollment_status": self.enrollment_status,
            "uuid": self.uuid,
            "updated_at": _format_dt(self.updated_at),
            "deleted_at": _format_dt(self.deleted_at),
            "seq": self.seq,
        }


class CheckinHistory(db.Model, SyncMetadataMixin):
    __tablename__ = "checkin_history"

    checkin_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    student_id = db.Column(
        db.String(255),
        db.ForeignKey("students.student_id", ondelete="CASCADE"),
        nullable=True,
    )
    subject_id = db.Column(
        db.String(255),
        db.ForeignKey("subjects.subject_id", ondelete="CASCADE"),
        nullable=True,
    )
    checkin_time = db.Column(db.String(50), nullable=True)
    checkin_date = db.Column(db.String(50), nullable=True)

    def to_dict(self):
        return {
            "checkin_id": self.checkin_id,
            "student_id": self.student_id,
            "subject_id": self.subject_id,
            "checkin_time": self.checkin_time,
            "checkin_date": self.checkin_date,
            "uuid": self.uuid,
            "updated_at": _format_dt(self.updated_at),
            "deleted_at": _format_dt(self.deleted_at),
            "seq": self.seq,
        }


class EmailRecipient(db.Model, SyncMetadataMixin):
    __tablename__ = "email_recipients"
    __table_args__ = (
        db.UniqueConstraint("subject_id", "email_address", name="unique_subject_email"),
    )

    email_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    subject_id = db.Column(
        db.String(255),
        db.ForeignKey("subjects.subject_id", ondelete="CASCADE"),
        nullable=False,
    )
    email_address = db.Column(db.String(255), nullable=False)
    recipient_name = db.Column(db.String(255), nullable=True)
    added_date = db.Column(db.String(50), nullable=True)
    is_selected = db.Column(db.Boolean, default=True, server_default=sa.text("TRUE"))

    def to_dict(self):
        return {
            "email_id": self.email_id,
            "subject_id": self.subject_id,
            "email_address": self.email_address,
            "recipient_name": self.recipient_name,
            "added_date": self.added_date,
            "is_selected": self.is_selected,
            "uuid": self.uuid,
            "updated_at": _format_dt(self.updated_at),
            "deleted_at": _format_dt(self.deleted_at),
            "seq": self.seq,
        }

def _session_format_dt(dt):
    if dt is None:
        return None

    if isinstance(dt, datetime):
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc)

        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    return str(dt)

class AttendanceSession(db.Model):
    __tablename__ = "attendance_sessions"

    __table_args__ = (
        db.CheckConstraint(
            "state IN ('DRAFT','OPEN','CLOSED')",
            name="ck_session_state",
        ),
        db.CheckConstraint(
            "ends_at > starts_at",
            name="ck_session_interval",
        ),
        db.CheckConstraint(
            "version >= 0",
            name="ck_session_version",
        ),
        db.Index(
            "ix_session_subject_start",
            "subject_id",
            "starts_at",
            "session_id",
        ),
    )

    session_id = db.Column(db.String(36), primary_key=True)

    subject_id = db.Column(
        db.String(255),
        db.ForeignKey("subjects.subject_id", ondelete="RESTRICT"),
        nullable=False,
    )

    title = db.Column(db.String(200), nullable=False)
    starts_at = db.Column(db.DateTime, nullable=False)
    ends_at = db.Column(db.DateTime, nullable=False)

    state = db.Column(
        db.String(10),
        nullable=False,
        default="DRAFT",
    )

    version = db.Column(
        db.Integer,
        nullable=False,
        default=0,
    )

    created_by = db.Column(
        db.String(255),
        db.ForeignKey("admin.admin_id", ondelete="RESTRICT"),
        nullable=False,
    )

    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
    )

    opened_at = db.Column(db.DateTime, nullable=True)
    closed_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        return {
            "session_id": self.session_id,
            "subject_id": self.subject_id,
            "title": self.title,
            "starts_at": _session_format_dt(self.starts_at),
            "ends_at": _session_format_dt(self.ends_at),
            "state": self.state,
            "version": self.version,
            "created_by": self.created_by,
            "created_at": _session_format_dt(self.created_at),
            "opened_at": _session_format_dt(self.opened_at),
            "closed_at": _session_format_dt(self.closed_at),
        }



class SessionRoster(db.Model):
    __tablename__ = "session_roster"

    session_id = db.Column(
        db.String(36),
        db.ForeignKey(
            "attendance_sessions.session_id",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )

    student_id = db.Column(
        db.String(255),
        db.ForeignKey(
            "students.student_id",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )

    student_name = db.Column(
        db.String(255),
        nullable=True,
    )



class SessionStateEvent(db.Model):
    __tablename__ = "session_state_events"

    __table_args__ = (
        db.UniqueConstraint(
            "session_id",
            "version",
            name="uq_session_state_version",
        ),
    )

    event_id = db.Column(
        db.String(36),
        primary_key=True,
        default=lambda: str(uuid_lib.uuid4()),
    )

    session_id = db.Column(
        db.String(36),
        db.ForeignKey(
            "attendance_sessions.session_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    actor_id = db.Column(
        db.String(255),
        db.ForeignKey("admin.admin_id", ondelete="RESTRICT"),
        nullable=False,
    )

    from_state = db.Column(db.String(10), nullable=False)
    to_state = db.Column(db.String(10), nullable=False)
    version = db.Column(db.Integer, nullable=False)

    occurred_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
    )



class SessionResult(db.Model):
    __tablename__ = "session_results"

    __table_args__ = (
        db.ForeignKeyConstraint(
            ["session_id", "student_id"],
            ["session_roster.session_id", "session_roster.student_id"],
            ondelete="RESTRICT",
        ),

        db.CheckConstraint(
            "status IN ('ON_TIME','LATE','ABSENT','EXCUSED')",
            name="ck_result_status",
        ),

        db.CheckConstraint(
            "method IN ('MANUAL','FACE','IRIS')",
            name="ck_result_method",
        ),

        db.CheckConstraint(
            "version >= 1",
            name="ck_result_version",
        ),
    )

    session_id = db.Column(db.String(36), primary_key=True)
    student_id = db.Column(db.String(255), primary_key=True)

    status = db.Column(db.String(10), nullable=False)
    method = db.Column(db.String(10), nullable=False)
    version = db.Column(db.Integer, nullable=False)

    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
    )

    def to_dict(self):
        return {
            "session_id": self.session_id,
            "student_id": self.student_id,
            "status": self.status,
            "method": self.method,
            "version": self.version,
            "updated_at": _session_format_dt(self.updated_at),
        }



class SessionResultEvent(db.Model):
    __tablename__ = "session_result_events"

    __table_args__ = (
        db.ForeignKeyConstraint(
            ["session_id", "student_id"],
            ["session_results.session_id", "session_results.student_id"],
            ondelete="RESTRICT",
        ),

        db.UniqueConstraint(
            "session_id",
            "student_id",
            "version",
            name="uq_result_event_version",
        ),
    )

    event_id = db.Column(db.String(36), primary_key=True)

    session_id = db.Column(db.String(36), nullable=False)
    student_id = db.Column(db.String(255), nullable=False)

    actor_id = db.Column(
        db.String(255),
        db.ForeignKey("admin.admin_id", ondelete="RESTRICT"),
        nullable=False,
    )

    reason = db.Column(db.String(1000), nullable=False)

    before_status = db.Column(db.String(10), nullable=True)
    before_method = db.Column(db.String(10), nullable=True)
    after_status = db.Column(db.String(10), nullable=False)
    after_method = db.Column(db.String(10), nullable=False)

    version = db.Column(db.Integer, nullable=False)

    occurred_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
    )

    def to_dict(self):
        return {
            "event_id": self.event_id,
            "session_id": self.session_id,
            "student_id": self.student_id,
            "actor_id": self.actor_id,
            "reason": self.reason,
            "before_status": self.before_status,
            "before_method": self.before_method,
            "after_status": self.after_status,
            "after_method": self.after_method,
            "version": self.version,
            "occurred_at": _session_format_dt(self.occurred_at),
        }

