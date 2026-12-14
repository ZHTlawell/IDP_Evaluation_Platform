"""Create upload batch intents only; no live uploads enabled.

Revision ID: 0003_upload_intents
Revises: 0002_local_recognition
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_upload_intents"
down_revision = "0002_local_recognition"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "upload_batches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("recognition_tasks.id"), nullable=False),
        sa.Column("scene_id", sa.String(100), nullable=False),
        sa.Column("batch_no", sa.String(120)),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.CheckConstraint(
            "status IN ('INTENT','SENDING','UPLOAD_UNKNOWN','UPLOADED','FAILED_PRE_SEND')",
            name="ck_upload_status"
        ),
    )
    op.create_index("ix_upload_batches_task_id", "upload_batches", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_upload_batches_task_id", table_name="upload_batches")
    op.drop_table("upload_batches")
