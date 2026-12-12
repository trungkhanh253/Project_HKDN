"""Additive cross-device state, excluded from legacy sync and public projections."""
from datetime import datetime
from app import db


class CollaborationReceipt(db.Model):
    __tablename__ = "collaboration_receipts"
    event_id = db.Column(db.String(36), primary_key=True)
    actor_id = db.Column(db.String(255), db.ForeignKey("admin.admin_id", ondelete="RESTRICT"), nullable=False)
    operation = db.Column(db.String(32), nullable=False)
    target_id = db.Column(db.String(300), nullable=False)
    body_sha256 = db.Column(db.String(64), nullable=False)
    response = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class RemoteException(db.Model):
    __tablename__ = "remote_attendance_exceptions"
    request_id = db.Column(db.String(36), primary_key=True)
    account_id = db.Column(db.String(255), db.ForeignKey("student_accounts.account_id", ondelete="RESTRICT"), nullable=False)
    student_id = db.Column(db.String(255), db.ForeignKey("students.student_id", ondelete="RESTRICT"), nullable=False)
    subject_id = db.Column(db.String(255), db.ForeignKey("subjects.subject_id", ondelete="RESTRICT"), nullable=False)
    session_id = db.Column(db.String(36), db.ForeignKey("attendance_sessions.session_id", ondelete="RESTRICT"), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    reason = db.Column(db.String(1000), nullable=False)
    evidence = db.Column(db.LargeBinary, nullable=False)
    evidence_sha256 = db.Column(db.String(64), nullable=False)
    # Digest of the original bounded upload enables immutable same-body retries.
    body_sha256 = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    def to_dict(self):
        from app.models import _format_dt
        decision = db.session.get(RemoteExceptionDecision, self.request_id)
        return {"request_id": self.request_id, "student_id": self.student_id,
                "subject_id": self.subject_id, "session_id": self.session_id,
                "kind": self.kind, "reason": self.reason, "created_at": _format_dt(self.created_at),
                "status": decision.decision if decision else "PENDING",
                "note": decision.note if decision else None,
                "face_update_authorized": bool(decision and decision.decision == "APPROVED"
                                               and self.kind == "FACE_UPDATE")}


class RemoteExceptionDecision(db.Model):
    __tablename__ = "remote_exception_decisions"
    request_id = db.Column(db.String(36), db.ForeignKey("remote_attendance_exceptions.request_id", ondelete="RESTRICT"), primary_key=True)
    event_id = db.Column(db.String(36), nullable=False, unique=True)
    actor_id = db.Column(db.String(255), db.ForeignKey("admin.admin_id", ondelete="RESTRICT"), nullable=False)
    decision = db.Column(db.String(10), nullable=False)
    note = db.Column(db.String(1000), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class LocalAttendanceImport(db.Model):
    __tablename__ = "local_attendance_imports"
    source_event_id = db.Column(db.String(36), primary_key=True)
    session_id = db.Column(db.String(36), db.ForeignKey("attendance_sessions.session_id", ondelete="RESTRICT"), nullable=False)
    student_id = db.Column(db.String(255), db.ForeignKey("students.student_id", ondelete="RESTRICT"), nullable=False)
    actor_id = db.Column(db.String(255), db.ForeignKey("admin.admin_id", ondelete="RESTRICT"), nullable=False)
    source_actor = db.Column(db.String(255), nullable=False)
    source_kind = db.Column(db.String(20), nullable=False)
    captured_at = db.Column(db.DateTime, nullable=False)
    body_sha256 = db.Column(db.String(64), nullable=False)
