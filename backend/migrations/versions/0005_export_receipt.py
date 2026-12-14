"""Persist safe export receipt metadata without signed URLs.

Revision ID: 0005_export_receipt
Revises: 0004_export_slots
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_export_receipt"
down_revision = "0004_export_slots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("export_tasks", sa.Column("case_export_status", sa.String(24), nullable=True))
    op.add_column("export_tasks", sa.Column("fail_reason", sa.Text(), nullable=True))
    op.add_column("export_tasks", sa.Column("expire_at_ms", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("export_tasks", "expire_at_ms")
    op.drop_column("export_tasks", "fail_reason")
    op.drop_column("export_tasks", "case_export_status")
