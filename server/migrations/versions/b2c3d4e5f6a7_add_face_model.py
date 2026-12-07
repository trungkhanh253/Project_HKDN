"""add face embedding 512 model identity

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
"""

from alembic import op
import sqlalchemy as sa


revision = "b2c3d4e5f6a7"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "students",
        sa.Column(
            "face_embedding_512_model",
            sa.String(length=16),
            nullable=True,
        ),
    )

    op.create_check_constraint(
        "ck_students_face_embedding_512_model",
        "students",
        "face_embedding_512_model IS NULL OR "
        "face_embedding_512_model IN ('r50', 'mbf')",
    )


def downgrade():
    op.drop_constraint(
        "ck_students_face_embedding_512_model",
        "students",
        type_="check",
    )

    op.drop_column(
        "students",
        "face_embedding_512_model",
    )