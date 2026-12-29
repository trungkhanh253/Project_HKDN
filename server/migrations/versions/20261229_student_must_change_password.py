"""Add must_change_password column to student_accounts."""
from alembic import op
import sqlalchemy as sa


revision = "20261229_student_must_change_pw"
down_revision = "20261228_class_slots"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "student_accounts",
        sa.Column(
            "must_change_password",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade():
    op.drop_column("student_accounts", "must_change_password")
