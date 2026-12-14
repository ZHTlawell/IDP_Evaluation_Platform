"""Track two independent export slots per confirmed case.

Revision ID: 0004_export_slots
Revises: 0003_upload_intents
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_export_slots"
down_revision = "0003_upload_intents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "export_tasks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("upload_batches.id"), nullable=False),
        sa.Column("case_no", sa.String(120), nullable=False),
        sa.Column("content_type", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("external_task_id", sa.String(120)),
        sa.Column("zip_path", sa.String(1000)),
        sa.Column("sha256", sa.String(64)),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("batch_id","case_no","content_type",name="uq_export_slot"),
        sa.CheckConstraint("content_type IN ('RESULT','PREPROCESSED')",name="ck_export_type"),
        sa.CheckConstraint(
            "status IN ('PLANNED','REQUESTING','REQUEST_UNKNOWN','ACKNOWLEDGED','DOWNLOADED','VERIFIED','FAILED')",
            name="ck_export_status",
        ),
    )


def downgrade() -> None:
    op.drop_table("export_tasks")
