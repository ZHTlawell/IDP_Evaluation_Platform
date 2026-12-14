"""Phase 10.6 upload-batch/source-file association.

Revision ID: 0016_phase10_upload_batch_items
Revises: 0015_phase10_api_task_plan
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_phase10_upload_batch_items"
down_revision = "0015_phase10_api_task_plan"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table(
        "phase10_upload_batch_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("upload_batches.id"), nullable=False),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("recognition_items.id"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.UniqueConstraint("item_id", name="uq_phase10_upload_item_once"),
        sa.UniqueConstraint("batch_id", "ordinal", name="uq_phase10_upload_batch_position"),
    )
    op.create_index("ix_phase10_upload_batch_items_batch", "phase10_upload_batch_items", ["batch_id"])

def downgrade() -> None:
    op.drop_index("ix_phase10_upload_batch_items_batch", table_name="phase10_upload_batch_items")
    op.drop_table("phase10_upload_batch_items")
