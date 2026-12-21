"""Bảng lưu chính sách ngữ cảnh phòng học (GPS / Wi-Fi) cho từng môn học hoặc buổi học."""
from app import db


class ClassroomContext(db.Model):
    __tablename__ = "classroom_contexts"
    scope_key = db.Column(db.String(300), primary_key=True)
    subject_id = db.Column(
        db.String(255),
        db.ForeignKey("subjects.subject_id", ondelete="RESTRICT"),
        nullable=False,
    )
    session_id = db.Column(
        db.String(36),
        db.ForeignKey("attendance_sessions.session_id", ondelete="RESTRICT"),
        nullable=True,
    )
    version = db.Column(db.Integer, nullable=False)
    policy = db.Column(db.JSON, nullable=False)
