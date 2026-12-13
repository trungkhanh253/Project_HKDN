
"""Add staff status, revocation generation and server lifecycle events."""

from alembic import op
import sqlalchemy as sa


revision = "20261204_admin_lifecycle"
down_revision = "20261204_session_results"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "admin",
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )

    op.add_column(
        "admin",
        sa.Column(
            "auth_version",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )

    op.create_table(
        "admin_lifecycle_events",
        sa.Column(
            "event_id",
            sa.String(36),
            primary_key=True,
        ),
        sa.Column(
            "request_id",
            sa.String(36),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "actor_id",
            sa.String(255),
            sa.ForeignKey(
                "admin.admin_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
        ),
        sa.Column(
            "target_id",
            sa.String(255),
            sa.ForeignKey(
                "admin.admin_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "reason",
            sa.String(500),
            nullable=False,
        ),
        sa.Column(
            "occurred_at",
            sa.DateTime(),
            nullable=False,
        ),
    )


def downgrade():
    raise RuntimeError(
        "Lifecycle audit retention requires an explicitly reviewed rollback."
    )
