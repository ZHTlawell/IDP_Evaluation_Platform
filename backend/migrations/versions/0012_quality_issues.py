"""Persist quality findings and immutable per-run observations.

Revision ID: 0012_quality_issues
Revises: 0011_evaluation_configs
"""
from alembic import op
import sqlalchemy as sa

revision = "0012_quality_issues"
down_revision = "0011_evaluation_configs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "quality_issues",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("issue_code", sa.String(64), nullable=False),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("dimension_type", sa.String(32), nullable=False),
        sa.Column("dimension_key", sa.String(800), nullable=False),
        sa.Column("bill_type", sa.String(120)),
        sa.Column("field_key", sa.String(400)),
        sa.Column("field_name", sa.String(240)),
        sa.Column("table_key", sa.String(400)),
        sa.Column("column_name", sa.String(240)),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="OPEN"),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("baseline_run_id", sa.String(36), sa.ForeignKey("evaluation_runs.id")),
        sa.Column("latest_run_id", sa.String(36), sa.ForeignKey("evaluation_runs.id"), nullable=False),
        sa.Column("baseline_value", sa.Float()),
        sa.Column("current_value", sa.Float()),
        sa.Column("delta", sa.Float()),
        sa.Column("evidence_json", sa.Text(), nullable=False),
        sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("first_seen_at", sa.String(40), nullable=False),
        sa.Column("last_seen_at", sa.String(40), nullable=False),
        sa.Column("resolved_at", sa.String(40)),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("fingerprint", name="uq_quality_issue_fingerprint"),
        sa.CheckConstraint(
            "status IN ('OPEN','CONFIRMED','IN_PROGRESS','RESOLVED','IGNORED')",
            name="ck_quality_issue_status",
        ),
    )
    op.create_index("ix_quality_issues_status_severity", "quality_issues", ["status", "severity"])
    op.create_index("ix_quality_issues_category_updated", "quality_issues", ["category", "updated_at"])

    op.create_table(
        "quality_issue_observations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("issue_id", sa.String(36), sa.ForeignKey("quality_issues.id"), nullable=False),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("evaluation_runs.id"), nullable=False),
        sa.Column("baseline_run_id", sa.String(36), sa.ForeignKey("evaluation_runs.id")),
        sa.Column("observed_value", sa.Float()),
        sa.Column("baseline_value", sa.Float()),
        sa.Column("delta", sa.Float()),
        sa.Column("evidence_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("issue_id", "run_id", name="uq_quality_issue_run"),
    )
    op.create_index("ix_quality_issue_observations_issue_id", "quality_issue_observations", ["issue_id"])
    op.create_index("ix_quality_issue_observations_run", "quality_issue_observations", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_quality_issue_observations_run", table_name="quality_issue_observations")
    op.drop_index("ix_quality_issue_observations_issue_id", table_name="quality_issue_observations")
    op.drop_table("quality_issue_observations")
    op.drop_index("ix_quality_issues_category_updated", table_name="quality_issues")
    op.drop_index("ix_quality_issues_status_severity", table_name="quality_issues")
    op.drop_table("quality_issues")
