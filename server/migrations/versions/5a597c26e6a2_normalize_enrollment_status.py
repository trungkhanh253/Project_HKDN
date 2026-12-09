"""normalize enrollment status

Revision ID: 5a597c26e6a2
Revises: b2c3d4e5f6a7
Create Date: 2026-12-09 08:37:01.708517

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '5a597c26e6a2'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        UPDATE enrollments
        SET enrollment_status = 'Enrolled',
            updated_at = NOW()
        WHERE enrollment_status = 'ACTIVE'
          AND deleted_at IS NULL
    """)


def downgrade():
    # Không thể phân biệt Enrolled cũ và Enrolled
    # được chuyển đổi từ ACTIVE.
    pass