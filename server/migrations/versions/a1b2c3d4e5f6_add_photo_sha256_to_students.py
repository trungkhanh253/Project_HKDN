"""add photo_sha256 to students

Revision ID: a1b2c3d4e5f6
Revises: ae906f3810fb
"""
from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f6"
down_revision = "ae906f3810fb"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "students",
        sa.Column("photo_sha256", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_students_photo_sha256", "students", ["photo_sha256"], unique=False
    )
    op.create_index(
        "uq_students_photo_sha256_active",
        "students",
        ["photo_sha256"],
        unique=True,
        postgresql_where=sa.text("photo_sha256 IS NOT NULL AND deleted_at IS NULL"),
    )


def downgrade():
    op.drop_index("uq_students_photo_sha256_active", table_name="students")
    op.drop_index("ix_students_photo_sha256", table_name="students")
    op.drop_column("students", "photo_sha256")