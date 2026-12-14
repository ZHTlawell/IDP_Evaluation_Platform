"""Phase 11.6 persistent opt-in live scheduler state.

Revision ID: 0022_phase11_live_schedules
Revises: 0021_phase10_encrypted_api_key
"""
from alembic import op
import sqlalchemy as sa

revision = "0022_phase11_live_schedules"
down_revision = "0021_phase10_encrypted_api_key"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "phase11_live_schedules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("recognition_tasks.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PAUSED"),
        sa.Column("lease_owner", sa.String(64)),
        sa.Column("lease_until", sa.String(40)),
        sa.Column("last_action", sa.String(64)),
        sa.Column("last_result", sa.String(64)),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("task_id", name="uq_phase11_schedule_task"),
        sa.CheckConstraint(
            "status IN ('PAUSED','RUNNING','BLOCKED','COMPLETED')",
            name="ck_phase11_schedule_status",
        ),
    )
    op.create_index("ix_phase11_schedule_status", "phase11_live_schedules",
                    ["status", "updated_at"])


def downgrade() -> None:
    op.drop_index("ix_phase11_schedule_status", table_name="phase11_live_schedules")
    op.drop_table("phase11_live_schedules")
