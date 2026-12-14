"""Create current bill standard-answer index.

Revision ID: 0007_bill_annotations
Revises: 0006_bill_artifact_files
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_bill_annotations"
down_revision = "0006_bill_artifact_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bill_annotations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bill_id", sa.String(36), sa.ForeignKey("bills.id"), nullable=False),
        sa.Column("answer_relative_path", sa.String(1000), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("answer_sha256", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("saved_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("bill_id", name="uq_bill_annotation_bill"),
        sa.UniqueConstraint("answer_relative_path", name="uq_bill_annotation_answer_path"),
        sa.CheckConstraint("version >= 1", name="ck_bill_annotation_version"),
    )
    op.create_index("ix_bill_annotations_bill_id", "bill_annotations", ["bill_id"])


def downgrade() -> None:
    op.drop_index("ix_bill_annotations_bill_id", table_name="bill_annotations")
    op.drop_table("bill_annotations")
