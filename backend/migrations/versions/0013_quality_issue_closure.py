"""Add root-cause triage, affected-bill links and fix verification.

Revision ID: 0013_quality_issue_closure
Revises: 0012_quality_issues
"""
from alembic import op
import sqlalchemy as sa

revision = "0013_quality_issue_closure"
down_revision = "0012_quality_issues"
branch_labels = None
depends_on = None

ROOT_CAUSES = (
    "UNCLASSIFIED", "MODEL_RECOGNITION", "PROMPT_RULE", "GROUND_TRUTH",
    "SYSTEM_VALIDATION", "DATA_QUALITY", "SOURCE_DOCUMENT", "DATA_PIPELINE", "OTHER",
)


def upgrade() -> None:
    op.add_column("quality_issues", sa.Column(
        "root_cause", sa.String(32), nullable=False, server_default="UNCLASSIFIED",
    ))
    op.add_column("quality_issues", sa.Column(
        "root_cause_note", sa.Text(), nullable=False, server_default="",
    ))
    op.add_column("quality_issues", sa.Column("root_cause_updated_at", sa.String(40)))
    with op.batch_alter_table("quality_issues") as batch:
        batch.create_check_constraint(
            "ck_quality_issue_root_cause",
            "root_cause IN ('UNCLASSIFIED','MODEL_RECOGNITION','PROMPT_RULE','GROUND_TRUTH',"
            "'SYSTEM_VALIDATION','DATA_QUALITY','SOURCE_DOCUMENT','DATA_PIPELINE','OTHER')",
        )

    op.create_table(
        "quality_issue_bill_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("issue_id", sa.String(36), sa.ForeignKey("quality_issues.id"), nullable=False),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("evaluation_runs.id"), nullable=False),
        sa.Column("snapshot_bill_id", sa.String(36), nullable=False),
        sa.Column("bill_type", sa.String(120)),
        sa.Column("stem", sa.String(400), nullable=False),
        sa.Column("source_relative_path", sa.String(1000), nullable=False),
        sa.Column("recognition_date", sa.String(10), nullable=False),
        sa.Column("answer_version", sa.Integer()),
        sa.Column("result_json_sha256", sa.String(64), nullable=False),
        sa.Column("answer_json_sha256", sa.String(64)),
        sa.Column("metric_key", sa.String(64)),
        sa.Column("error_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("evidence_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("issue_id", "run_id", "snapshot_bill_id", name="uq_quality_issue_bill_run"),
    )
    op.create_index("ix_quality_issue_bill_links_issue_id", "quality_issue_bill_links", ["issue_id"])
    op.create_index("ix_quality_issue_bill_links_bill", "quality_issue_bill_links", ["snapshot_bill_id"])
    op.create_index("ix_quality_issue_bill_links_run", "quality_issue_bill_links", ["run_id"])

    op.create_table(
        "quality_issue_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("issue_id", sa.String(36), sa.ForeignKey("quality_issues.id"), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("actor", sa.String(40), nullable=False, server_default="LOCAL_USER"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_quality_issue_events_issue_id", "quality_issue_events", ["issue_id"])
    op.create_index("ix_quality_issue_events_issue_created", "quality_issue_events", ["issue_id", "created_at"])

    op.create_table(
        "quality_issue_fixes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("issue_id", sa.String(36), sa.ForeignKey("quality_issues.id"), nullable=False),
        sa.Column("fix_type", sa.String(40), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("version_reference", sa.String(160), nullable=False, server_default=""),
        sa.Column("baseline_run_id", sa.String(36), sa.ForeignKey("evaluation_runs.id"), nullable=False),
        sa.Column("verification_run_id", sa.String(36), sa.ForeignKey("evaluation_runs.id")),
        sa.Column("verification_status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("metric_key", sa.String(64)),
        sa.Column("before_value", sa.Float()),
        sa.Column("after_value", sa.Float()),
        sa.Column("delta", sa.Float()),
        sa.Column("comparison_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("verified_at", sa.String(40)),
        sa.CheckConstraint(
            "verification_status IN ('PENDING','VERIFIED','PARTIAL','FAILED','INCONCLUSIVE')",
            name="ck_quality_issue_fix_verification_status",
        ),
    )
    op.create_index("ix_quality_issue_fixes_issue_id", "quality_issue_fixes", ["issue_id"])
    op.create_index("ix_quality_issue_fixes_issue_created", "quality_issue_fixes", ["issue_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_quality_issue_fixes_issue_created", table_name="quality_issue_fixes")
    op.drop_index("ix_quality_issue_fixes_issue_id", table_name="quality_issue_fixes")
    op.drop_table("quality_issue_fixes")
    op.drop_index("ix_quality_issue_events_issue_created", table_name="quality_issue_events")
    op.drop_index("ix_quality_issue_events_issue_id", table_name="quality_issue_events")
    op.drop_table("quality_issue_events")
    op.drop_index("ix_quality_issue_bill_links_run", table_name="quality_issue_bill_links")
    op.drop_index("ix_quality_issue_bill_links_bill", table_name="quality_issue_bill_links")
    op.drop_index("ix_quality_issue_bill_links_issue_id", table_name="quality_issue_bill_links")
    op.drop_table("quality_issue_bill_links")
    with op.batch_alter_table("quality_issues") as batch:
        batch.drop_constraint("ck_quality_issue_root_cause", type_="check")
    op.drop_column("quality_issues", "root_cause_updated_at")
    op.drop_column("quality_issues", "root_cause_note")
    op.drop_column("quality_issues", "root_cause")
