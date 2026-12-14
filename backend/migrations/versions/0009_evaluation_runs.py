"""Persist immutable evaluation results and report references.

Revision ID: 0009_evaluation_runs
Revises: 0008_table_row_relations
"""
from alembic import op
import sqlalchemy as sa

revision = "0009_evaluation_runs"
down_revision = "0008_table_row_relations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("recognition_date", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("rule_version", sa.String(20), nullable=False),
        sa.Column("scope_json", sa.Text(), nullable=False),
        sa.Column("summary_json", sa.Text(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("report_relative_path", sa.String(1000), nullable=False, unique=True),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_evaluation_runs_recognition_date", "evaluation_runs", ["recognition_date"])


def downgrade() -> None:
    op.drop_index("ix_evaluation_runs_recognition_date", table_name="evaluation_runs")
    op.drop_table("evaluation_runs")
