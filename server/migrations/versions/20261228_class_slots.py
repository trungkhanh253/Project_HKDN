"""Versioned instructor attendance calendar, isolated by course UUID."""
from alembic import op
import sqlalchemy as sa

revision = "20261228_class_slots"
down_revision = "20261228_mobile_attendance"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("mobile_class_slots",
        sa.Column("course", sa.String(255), primary_key=True),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False))


def downgrade():
    op.drop_table("mobile_class_slots")
