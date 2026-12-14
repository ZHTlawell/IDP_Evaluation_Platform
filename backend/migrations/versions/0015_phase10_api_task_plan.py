"""Phase 10.5 API preparation ledger; no worker execution.

Revision ID: 0015_phase10_api_task_plan
Revises: 0014_phase10_config
"""
from alembic import op
import sqlalchemy as sa

revision = "0015_phase10_api_task_plan"
down_revision = "0014_phase10_config"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "phase10_api_task_plans",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("draft_id", sa.String(36), sa.ForeignKey("phase10_recognition_drafts.id"), nullable=False),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("recognition_tasks.id"), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="PREPARED"),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("draft_id", name="uq_api_task_plan_draft"),
        sa.UniqueConstraint("task_id", name="uq_api_task_plan_task"),
        sa.CheckConstraint(
            "status IN ('PREPARED','BLOCKED','UPLOAD_UNKNOWN','UPLOADED','POLLING','READY_FOR_EXPORT','EXPORTING','COMPLETED','FAILED')",
            name="ck_api_task_plan_status"),
    )


def downgrade() -> None:
    op.drop_table("phase10_api_task_plans")
