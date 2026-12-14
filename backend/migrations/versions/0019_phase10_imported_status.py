"""Phase 10.9: allow API import terminal status.

Revision ID: 0019_phase10_imported_status
Revises: 0018_phase10_export_archive
"""
from alembic import op

revision = "0019_phase10_imported_status"
down_revision = "0018_phase10_export_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("phase10_api_task_plans", recreate="always") as batch:
        batch.drop_constraint("ck_api_task_plan_status", type_="check")
        batch.create_check_constraint(
            "ck_api_task_plan_status",
            "status IN ('PREPARED','BLOCKED','UPLOAD_UNKNOWN','UPLOADED','POLLING',"
            "'READY_FOR_EXPORT','EXPORTING','COMPLETED','EXPORTS_IMPORTED','FAILED')",
        )


def downgrade() -> None:
    op.execute(
        "UPDATE phase10_api_task_plans SET status='COMPLETED' "
        "WHERE status='EXPORTS_IMPORTED'"
    )
    with op.batch_alter_table("phase10_api_task_plans", recreate="always") as batch:
        batch.drop_constraint("ck_api_task_plan_status", type_="check")
        batch.create_check_constraint(
            "ck_api_task_plan_status",
            "status IN ('PREPARED','BLOCKED','UPLOAD_UNKNOWN','UPLOADED','POLLING',"
            "'READY_FOR_EXPORT','EXPORTING','COMPLETED','FAILED')",
        )
