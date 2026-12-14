"""Store immutable exported bill artifact file references.

Revision ID: 0006_bill_artifact_files
Revises: 0005_export_receipt
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_bill_artifact_files"
down_revision = "0005_export_receipt"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bill_artifact_files",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bill_id", sa.String(36), sa.ForeignKey("bills.id"), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("relative_path", sa.String(1000), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.UniqueConstraint("bill_id", "kind", "relative_path", name="uq_bill_artifact_file"),
        sa.UniqueConstraint("kind", "relative_path", name="uq_artifact_file_global_path"),
        sa.CheckConstraint(
            "kind IN ('PREPROCESSED_IMAGE','RESULT_JSON')",
            name="ck_bill_artifact_file_kind",
        ),
    )
    op.create_index("ix_bill_artifact_files_bill_id", "bill_artifact_files", ["bill_id"])
    op.create_index("ix_bill_artifact_files_bill_kind", "bill_artifact_files", ["bill_id", "kind"])


def downgrade() -> None:
    op.drop_index("ix_bill_artifact_files_bill_kind", table_name="bill_artifact_files")
    op.drop_index("ix_bill_artifact_files_bill_id", table_name="bill_artifact_files")
    op.drop_table("bill_artifact_files")
