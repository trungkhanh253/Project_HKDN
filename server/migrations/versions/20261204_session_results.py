
"""Add session results and correction audit."""

from alembic import op
import sqlalchemy as sa


revision = "20261204_session_results"
down_revision = "20261204_attendance_sessions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "session_results",
        sa.Column("session_id", sa.String(36), primary_key=True),
        sa.Column("student_id", sa.String(255), primary_key=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("method", sa.String(10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),

        sa.ForeignKeyConstraint(
            ["session_id", "student_id"],
            ["session_roster.session_id", "session_roster.student_id"],
            ondelete="RESTRICT",
        ),

        sa.CheckConstraint(
            "status IN ('ON_TIME','LATE','ABSENT','EXCUSED')",
            name="ck_result_status",
        ),

        sa.CheckConstraint(
            "method IN ('MANUAL','FACE','IRIS')",
            name="ck_result_method",
        ),

        sa.CheckConstraint(
            "version >= 1",
            name="ck_result_version",
        ),
    )

    op.create_table(
        "session_result_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("student_id", sa.String(255), nullable=False),

        sa.Column(
            "actor_id",
            sa.String(255),
            sa.ForeignKey("admin.admin_id", ondelete="RESTRICT"),
            nullable=False,
        ),

        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("before_status", sa.String(10), nullable=True),
        sa.Column("before_method", sa.String(10), nullable=True),
        sa.Column("after_status", sa.String(10), nullable=False),
        sa.Column("after_method", sa.String(10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),

        sa.ForeignKeyConstraint(
            ["session_id", "student_id"],
            ["session_results.session_id", "session_results.student_id"],
            ondelete="RESTRICT",
        ),

        sa.UniqueConstraint(
            "session_id",
            "student_id",
            "version",
            name="uq_result_event_version",
        ),
    )


def downgrade():
    op.drop_table("session_result_events")
    op.drop_table("session_results")
