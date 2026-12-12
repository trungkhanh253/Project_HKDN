
"""Add audit events for server operations."""

from alembic import op
import sqlalchemy as sa


revision = "20261204_audit_events"
down_revision = "20261203_student_accounts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "audit_events",
        sa.Column(
            "event_id",
            sa.String(36),
            primary_key=True,
        ),
        sa.Column(
            "request_id",
            sa.String(36),
            nullable=False,
        ),
        sa.Column(
            "actor_type",
            sa.String(16),
            nullable=False,
        ),
        sa.Column(
            "actor_id",
            sa.String(255),
            nullable=False,
        ),
        sa.Column(
            "action",
            sa.String(64),
            nullable=False,
        ),
        sa.Column(
            "target_type",
            sa.String(32),
            nullable=False,
        ),
        sa.Column(
            "target_id",
            sa.String(255),
            nullable=False,
        ),
        sa.Column(
            "result",
            sa.String(16),
            nullable=False,
        ),
        sa.Column(
            "occurred_at",
            sa.DateTime(),
            nullable=False,
        ),
    )

    op.create_index(
        "ix_audit_events_request_id",
        "audit_events",
        ["request_id"],
    )

    op.create_index(
        "ix_audit_events_occurred_at",
        "audit_events",
        ["occurred_at"],
    )


def downgrade():
    raise RuntimeError(
        "Audit retention requires an explicitly reviewed rollback."
    )
