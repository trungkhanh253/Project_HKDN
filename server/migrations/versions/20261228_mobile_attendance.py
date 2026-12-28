"""Supplementary attendance data keyed by enrollment, account and session."""
from alembic import op
import sqlalchemy as sa

revision = "20261228_mobile_attendance"
down_revision = "20261222_web5_admin_face"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("mobile_join_dates",
        sa.Column("enrollment_uuid", sa.String(255), primary_key=True),
        sa.Column("joined_on", sa.Date()),
        sa.Column("version", sa.Integer(), nullable=False))
    op.create_table("mobile_tour_completion",
        sa.Column("role", sa.String(16), primary_key=True),
        sa.Column("account", sa.String(255), primary_key=True))
    op.create_table("mobile_spot_checks",
        sa.Column("session_id", sa.String(36), primary_key=True),
        sa.Column("student_id", sa.String(255), primary_key=True),
        sa.Column("result", sa.String(10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.String(255), nullable=False),
        sa.ForeignKeyConstraint(["session_id", "student_id"],
                                ["session_roster.session_id", "session_roster.student_id"],
                                ondelete="CASCADE"),
        sa.CheckConstraint("result IN ('PENDING','PRESENT','MISSING')", name="ck_mobile_spot_result"))


def downgrade():
    op.drop_table("mobile_spot_checks")
    op.drop_table("mobile_tour_completion")
    op.drop_table("mobile_join_dates")
