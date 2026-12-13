"""Add classroom policies and Student QR exchange/commit audit. Not applied by this task."""
from alembic import op
import sqlalchemy as sa

revision = "20261210_student_context_qr"
down_revision = "20261204_admin_lifecycle"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("classroom_contexts",
        sa.Column("scope_key", sa.String(300), primary_key=True),
        sa.Column("subject_id", sa.String(255), sa.ForeignKey("subjects.subject_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("session_id", sa.String(36), sa.ForeignKey("attendance_sessions.session_id", ondelete="RESTRICT")),
        sa.Column("version", sa.Integer(), nullable=False),sa.Column("policy", sa.JSON(), nullable=False))
    op.create_table("student_qr_exchanges",
        sa.Column("exchange_id", sa.String(36), primary_key=True),
        sa.Column("client_event_id", sa.String(36), nullable=False, unique=True),
        sa.Column("account_id", sa.String(255), sa.ForeignKey("student_accounts.account_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.String(255), sa.ForeignKey("students.student_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("subject_id", sa.String(255), sa.ForeignKey("subjects.subject_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("session_id", sa.String(36), sa.ForeignKey("attendance_sessions.session_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("session_version", sa.Integer(), nullable=False),sa.Column("instructor_id", sa.String(255), nullable=False),
        sa.Column("policy_key", sa.String(300), nullable=False),sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("expires_at_ms", sa.BigInteger(), nullable=False))
    op.create_table("student_qr_commits",
        sa.Column("exchange_id", sa.String(36), sa.ForeignKey("student_qr_exchanges.exchange_id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("client_event_id", sa.String(36), nullable=False, unique=True),
        sa.Column("session_id", sa.String(36), nullable=False),sa.Column("student_id", sa.String(255), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),sa.Column("photo_sha256", sa.String(64), nullable=False),
        sa.Column("context_sha256", sa.String(64), nullable=False),sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("session_id", "student_id", name="uq_qr_session_student"))


def downgrade():
    raise RuntimeError("Preserve attendance/audit history; review a retention migration separately.")
