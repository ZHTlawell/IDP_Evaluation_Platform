"""Phase 10.7: persistent case polling checkpoints.

Revision ID: 0017_phase10_case_polling
Revises: 0016_phase10_upload_batch_items
"""
from alembic import op
import sqlalchemy as sa

revision = "0017_phase10_case_polling"
down_revision = "0016_phase10_upload_batch_items"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing 0015 task-plan CHECK must also accept the READY_FOR_EXPORT stage.
    # SQLite recreates the table in batch mode; Alembic carries data across.
    with op.batch_alter_table("phase10_api_task_plans", recreate="always") as batch_op:
        batch_op.drop_constraint("ck_api_task_plan_status", type_="check")
        batch_op.create_check_constraint(
            "ck_api_task_plan_status",
            "status IN ('PREPARED','BLOCKED','UPLOAD_UNKNOWN','UPLOADED','POLLING',"
            "'READY_FOR_EXPORT','EXPORTING','COMPLETED','FAILED')",
        )
    op.create_table(
        "phase10_case_poll_states",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("upload_batches.id"), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("aggregation_status", sa.String(48)),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=False),
        sa.Column("last_error_code", sa.String(48)),
        sa.Column("last_checked_at", sa.String(40)),
        sa.Column("next_poll_at", sa.String(40)),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("batch_id", name="uq_phase10_case_poll_batch"),
        sa.CheckConstraint(
            "status IN ('PENDING','POLLING','WAITING','READY_FOR_EXPORT','NEEDS_REVIEW','TIMED_OUT','QUERY_ERROR')",
            name="ck_phase10_case_poll_status"),
        sa.CheckConstraint("attempts >= 0 AND max_attempts >= 1 AND interval_seconds >= 1",
                           name="ck_phase10_case_poll_attempts"),
    )
    op.create_table(
        "phase10_case_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("upload_batches.id"), nullable=False),
        sa.Column("case_no", sa.String(120), nullable=False),
        sa.Column("case_status", sa.String(48), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("batch_id", "case_no", name="uq_phase10_case_number_per_batch"),
    )
    op.create_index("ix_phase10_case_records_batch", "phase10_case_records", ["batch_id"])
    op.create_table(
        "phase10_case_poll_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("upload_batches.id"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("aggregation_status", sa.String(48)),
        sa.Column("case_count", sa.Integer(), nullable=False),
        sa.Column("completed_count", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(48)),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("batch_id", "attempt", name="uq_phase10_case_poll_attempt"),
    )
    op.create_index("ix_phase10_case_poll_events_batch", "phase10_case_poll_events", ["batch_id"])


def downgrade() -> None:
    # READY_FOR_EXPORT values must be reconciled before restoring the old CHECK.
    op.execute("UPDATE phase10_api_task_plans SET status = 'POLLING' WHERE status = 'READY_FOR_EXPORT'")
    with op.batch_alter_table("phase10_api_task_plans", recreate="always") as batch_op:
        batch_op.drop_constraint("ck_api_task_plan_status", type_="check")
        batch_op.create_check_constraint(
            "ck_api_task_plan_status",
            "status IN ('PREPARED','BLOCKED','UPLOAD_UNKNOWN','UPLOADED','POLLING',"
            "'EXPORTING','COMPLETED','FAILED')",
        )
    op.drop_index("ix_phase10_case_poll_events_batch", table_name="phase10_case_poll_events")
    op.drop_table("phase10_case_poll_events")
    op.drop_index("ix_phase10_case_records_batch", table_name="phase10_case_records")
    op.drop_table("phase10_case_records")
    op.drop_table("phase10_case_poll_states")
