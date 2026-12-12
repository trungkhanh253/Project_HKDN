"""Add cross-device receipts, exception evidence/decisions and Local import provenance."""
from alembic import op
import sqlalchemy as sa
revision = "20261210_collaboration"
down_revision = "20261210_student_context_qr"
branch_labels = None
depends_on = None

def fk(name, target, length=255, primary=False):
    return sa.Column(name, sa.String(length), sa.ForeignKey(target, ondelete="RESTRICT"), primary_key=primary, nullable=False)

def upgrade():
    op.create_table("collaboration_receipts",
        sa.Column("event_id",sa.String(36),primary_key=True),fk("actor_id","admin.admin_id"),
        sa.Column("operation",sa.String(32),nullable=False),sa.Column("target_id",sa.String(300),nullable=False),
        sa.Column("body_sha256",sa.String(64),nullable=False),sa.Column("response",sa.JSON(),nullable=False),
        sa.Column("created_at",sa.DateTime(),nullable=False))
    op.create_table("remote_attendance_exceptions",
        sa.Column("request_id",sa.String(36),primary_key=True),fk("account_id","student_accounts.account_id"),
        fk("student_id","students.student_id"),fk("subject_id","subjects.subject_id"),fk("session_id","attendance_sessions.session_id",36),
        sa.Column("kind",sa.String(20),nullable=False),sa.Column("reason",sa.String(1000),nullable=False),
        sa.Column("evidence",sa.LargeBinary(),nullable=False),sa.Column("evidence_sha256",sa.String(64),nullable=False),
        sa.Column("body_sha256",sa.String(64),nullable=False),sa.Column("created_at",sa.DateTime(),nullable=False))
    op.create_table("remote_exception_decisions",
        fk("request_id","remote_attendance_exceptions.request_id",36,True),sa.Column("event_id",sa.String(36),nullable=False,unique=True),
        fk("actor_id","admin.admin_id"),sa.Column("decision",sa.String(10),nullable=False),sa.Column("note",sa.String(1000),nullable=False),
        sa.Column("created_at",sa.DateTime(),nullable=False))
    op.create_table("local_attendance_imports",
        sa.Column("source_event_id",sa.String(36),primary_key=True),fk("session_id","attendance_sessions.session_id",36),
        fk("student_id","students.student_id"),fk("actor_id","admin.admin_id"),sa.Column("source_actor",sa.String(255),nullable=False),
        sa.Column("source_kind",sa.String(20),nullable=False),sa.Column("captured_at",sa.DateTime(),nullable=False),sa.Column("body_sha256",sa.String(64),nullable=False))
    # Append-only audit/provenance: application never updates these tables.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE OR REPLACE FUNCTION collaboration_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Collaboration history is append only'; END $$")
        for table in ("collaboration_receipts","remote_attendance_exceptions","remote_exception_decisions","local_attendance_imports"):
            op.execute(f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION collaboration_immutable()")

def downgrade():
    raise RuntimeError("Preserve history; review a retention migration separately.")
