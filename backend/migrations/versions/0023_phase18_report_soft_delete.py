"""Phase 18: reversible report archive deletion without touching snapshot assets.

Revision ID: 0023_phase18_report_soft_delete
Revises: 0022_phase11_live_schedules
"""
from alembic import op
import sqlalchemy as sa

revision = "0023_phase18_report_soft_delete"
down_revision = "0022_phase11_live_schedules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("evaluation_runs", sa.Column("deleted_at", sa.String(40), nullable=True))
    op.create_index("ix_evaluation_runs_deleted_at", "evaluation_runs", ["deleted_at"])


def downgrade() -> None:
    op.drop_index("ix_evaluation_runs_deleted_at", table_name="evaluation_runs")
    op.drop_column("evaluation_runs", "deleted_at")
