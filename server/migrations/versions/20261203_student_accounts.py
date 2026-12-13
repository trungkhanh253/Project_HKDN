
"""Add linked Student login identities."""

from alembic import op
import sqlalchemy as sa


revision = "20261203_student_accounts"
down_revision = "5a597c26e6a2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "student_accounts",
        sa.Column(
            "account_id",
            sa.String(255),
            primary_key=True,
        ),
        sa.Column(
            "student_id",
            sa.String(255),
            sa.ForeignKey(
                "students.student_id",
                ondelete="CASCADE",
            ),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "email",
            sa.String(255),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "password",
            sa.String(255),
            nullable=False,
        ),
        sa.Column(
            "reset_token",
            sa.String(255),
            nullable=True,
        ),
        sa.Column(
            "expire_at",
            sa.BigInteger(),
            nullable=True,
        ),
        sa.Column(
            "deleted_at",
            sa.DateTime(),
            nullable=True,
        ),
    )


def downgrade():
    op.drop_table("student_accounts")
