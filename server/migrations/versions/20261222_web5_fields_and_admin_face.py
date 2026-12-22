"""Add credits/description to subjects, class_name to students, and 512D face columns to admin."""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "20261222_web5_admin_face"
down_revision = "20261210_collaboration"
branch_labels = None
depends_on = None


def upgrade():
    # 1. Subjects: credits (so tin chi) & description (mo ta)
    op.add_column("subjects", sa.Column("credits", sa.Integer(), nullable=True))
    op.add_column("subjects", sa.Column("description", sa.Text(), nullable=True))

    # 2. Students: class_name (lop)
    op.add_column("students", sa.Column("class_name", sa.String(length=100), nullable=True))

    # 3. Admin: 512D face embedding + model identity + photo_sha256
    op.add_column("admin", sa.Column("face_embedding_512", Vector(512), nullable=True))
    op.add_column("admin", sa.Column("face_embedding_512_model", sa.String(length=16), nullable=True))
    op.add_column("admin", sa.Column("photo_sha256", sa.String(length=64), nullable=True))

    op.create_check_constraint(
        "ck_admin_face_embedding_512_model",
        "admin",
        "face_embedding_512_model IS NULL OR face_embedding_512_model IN ('r50', 'mbf')",
    )
    op.create_index("ix_admin_photo_sha256", "admin", ["photo_sha256"], unique=False)
    op.create_index(
        "uq_admin_photo_sha256_active",
        "admin",
        ["photo_sha256"],
        unique=True,
        postgresql_where=sa.text("photo_sha256 IS NOT NULL AND deleted_at IS NULL"),
    )


def downgrade():
    op.drop_index("uq_admin_photo_sha256_active", table_name="admin")
    op.drop_index("ix_admin_photo_sha256", table_name="admin")
    op.drop_constraint("ck_admin_face_embedding_512_model", "admin", type_="check")
    op.drop_column("admin", "photo_sha256")
    op.drop_column("admin", "face_embedding_512_model")
    op.drop_column("admin", "face_embedding_512")

    op.drop_column("students", "class_name")

    op.drop_column("subjects", "description")
    op.drop_column("subjects", "credits")
