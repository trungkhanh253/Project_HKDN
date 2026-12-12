"""Additive QR/context state; never part of legacy offline synchronization."""
from datetime import datetime
from app import db


class ClassroomContext(db.Model):
    __tablename__ = "classroom_contexts"
    scope_key = db.Column(db.String(300), primary_key=True)
    subject_id = db.Column(db.String(255), db.ForeignKey("subjects.subject_id", ondelete="RESTRICT"), nullable=False)
    session_id = db.Column(db.String(36), db.ForeignKey("attendance_sessions.session_id", ondelete="RESTRICT"), nullable=True)
    version = db.Column(db.Integer, nullable=False)
    policy = db.Column(db.JSON, nullable=False)


class StudentQrExchange(db.Model):
    __tablename__ = "student_qr_exchanges"
    exchange_id = db.Column(db.String(36), primary_key=True)
    client_event_id = db.Column(db.String(36), nullable=False, unique=True)
    account_id = db.Column(db.String(255), db.ForeignKey("student_accounts.account_id", ondelete="RESTRICT"), nullable=False)
    student_id = db.Column(db.String(255), db.ForeignKey("students.student_id", ondelete="RESTRICT"), nullable=False)
    subject_id = db.Column(db.String(255), db.ForeignKey("subjects.subject_id", ondelete="RESTRICT"), nullable=False)
    session_id = db.Column(db.String(36), db.ForeignKey("attendance_sessions.session_id", ondelete="RESTRICT"), nullable=False)
    session_version = db.Column(db.Integer, nullable=False)
    instructor_id = db.Column(db.String(255), nullable=False)
    policy_key = db.Column(db.String(300), nullable=False)
    policy_version = db.Column(db.Integer, nullable=False)
    expires_at_ms = db.Column(db.BigInteger, nullable=False)


class StudentQrCommit(db.Model):
    __tablename__ = "student_qr_commits"
    __table_args__ = (db.UniqueConstraint("session_id", "student_id", name="uq_qr_session_student"),)
    exchange_id = db.Column(db.String(36), db.ForeignKey("student_qr_exchanges.exchange_id", ondelete="RESTRICT"), primary_key=True)
    client_event_id = db.Column(db.String(36), nullable=False, unique=True)
    session_id = db.Column(db.String(36), nullable=False)
    student_id = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(10), nullable=False)
    photo_sha256 = db.Column(db.String(64), nullable=False)
    context_sha256 = db.Column(db.String(64), nullable=False)
    occurred_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
