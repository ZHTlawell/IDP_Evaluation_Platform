"""Phase 10.8: safe export-slot file count and immutable ZIP archive metadata.

Revision ID: 0018_phase10_export_archive
Revises: 0017_phase10_case_polling
"""
from alembic import op
import sqlalchemy as sa

revision = "0018_phase10_export_archive"
down_revision = "0017_phase10_case_polling"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Preserve the legacy RESULT alias for old export records; Phase 10 writes
    # the canonical VERIFICATION_RESULTS export type.
    with op.batch_alter_table("export_tasks", recreate="always") as batch_op:
        batch_op.drop_constraint("ck_export_type", type_="check")
        batch_op.create_check_constraint(
            "ck_export_type",
            "content_type IN ('RESULT','PREPROCESSED','VERIFICATION_RESULTS')",
        )
        batch_op.add_column(sa.Column("zip_size", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.execute("UPDATE export_tasks SET content_type='RESULT' "
               "WHERE content_type='VERIFICATION_RESULTS'")
    with op.batch_alter_table("export_tasks", recreate="always") as batch_op:
        batch_op.drop_constraint("ck_export_type", type_="check")
        batch_op.create_check_constraint(
            "ck_export_type",
            "content_type IN ('RESULT','PREPROCESSED')",
        )
        batch_op.drop_column("zip_size")
