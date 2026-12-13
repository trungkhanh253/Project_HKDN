
"""Add real attendance sessions."""

from alembic import op
import sqlalchemy as sa


revision = "20261204_attendance_sessions"
down_revision = "20261204_audit_events"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "attendance_sessions",
        sa.Column("session_id", sa.String(36), primary_key=True),
        sa.Column(
            "subject_id",
            sa.String(255),
            sa.ForeignKey("subjects.subject_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("starts_at", sa.DateTime(), nullable=False),
        sa.Column("ends_at", sa.DateTime(), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "created_by",
            sa.String(255),
            sa.ForeignKey("admin.admin_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("opened_at", sa.DateTime(), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),

        sa.CheckConstraint(
            "state IN ('DRAFT','OPEN','CLOSED')",
            name="ck_session_state",
        ),
        sa.CheckConstraint(
            "ends_at > starts_at",
            name="ck_session_interval",
        ),
        sa.CheckConstraint(
            "version >= 0",
            name="ck_session_version",
        ),
    )

    op.create_index(
        "ix_session_subject_start",
        "attendance_sessions",
        ["subject_id", "starts_at", "session_id"],
    )

    op.create_table(
        "session_roster",
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey(
                "attendance_sessions.session_id",
                ondelete="RESTRICT",
            ),
            primary_key=True,
        ),
        sa.Column(
            "student_id",
            sa.String(255),
            sa.ForeignKey(
                "students.student_id",
                ondelete="RESTRICT",
            ),
            primary_key=True,
        ),
        sa.Column("student_name", sa.String(255), nullable=True),
    )

    op.create_table(
        "session_state_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey(
                "attendance_sessions.session_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
        ),
        sa.Column(
            "actor_id",
            sa.String(255),
            sa.ForeignKey("admin.admin_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("from_state", sa.String(10), nullable=False),
        sa.Column("to_state", sa.String(10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),

        sa.UniqueConstraint(
            "session_id",
            "version",
            name="uq_session_state_version",
        ),
    )


def downgrade():
    op.drop_table("session_state_events")
    op.drop_table("session_roster")

    op.drop_index(
        "ix_session_subject_start",
        table_name="attendance_sessions",
    )

    op.drop_table("attendance_sessions")
