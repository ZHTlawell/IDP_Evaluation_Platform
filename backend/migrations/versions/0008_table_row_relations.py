"""Persist internal table row associations and edit history.

Revision ID: 0008_table_row_relations
Revises: 0007_bill_annotations
"""
from alembic import op
import sqlalchemy as sa

revision = "0008_table_row_relations"
down_revision = "0007_bill_annotations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bill_table_row_relations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bill_id", sa.String(36), sa.ForeignKey("bills.id"), nullable=False),
        sa.Column("table_key", sa.String(400), nullable=False),
        sa.Column("row_key", sa.String(120), nullable=False),
        sa.Column("row_kind", sa.String(16), nullable=False),
        sa.Column("source_row_index", sa.Integer(), nullable=True),
        sa.Column("source_row_id", sa.String(120), nullable=True),
        sa.Column("source_row_sha256", sa.String(64), nullable=True),
        sa.Column("answer_row_index", sa.Integer(), nullable=True),
        sa.Column("answer_row_sha256", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("bill_id", "table_key", "row_key", name="uq_bill_table_row_relation"),
        sa.CheckConstraint("row_kind IN ('ORIGINAL','ADDED')", name="ck_table_row_relation_kind"),
        sa.CheckConstraint("status IN ('ACTIVE','DELETED','CANCELLED')", name="ck_table_row_relation_status"),
    )
    op.create_index("ix_bill_table_row_relations_bill_id", "bill_table_row_relations", ["bill_id"])
    op.create_index("ix_table_row_relations_bill_table", "bill_table_row_relations", ["bill_id", "table_key"])

    op.create_table(
        "bill_table_row_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bill_id", sa.String(36), sa.ForeignKey("bills.id"), nullable=False),
        sa.Column("table_key", sa.String(400), nullable=False),
        sa.Column("row_key", sa.String(120), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("annotation_version", sa.Integer(), nullable=False),
        sa.Column("event_order", sa.Integer(), nullable=False),
        sa.Column("before_json", sa.Text(), nullable=True),
        sa.Column("after_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_bill_table_row_events_bill_id", "bill_table_row_events", ["bill_id"])
    op.create_index("ix_table_row_events_bill_version", "bill_table_row_events", ["bill_id", "annotation_version"])
    op.create_index("ix_table_row_events_bill_table", "bill_table_row_events", ["bill_id", "table_key"])


def downgrade() -> None:
    op.drop_index("ix_table_row_events_bill_table", table_name="bill_table_row_events")
    op.drop_index("ix_table_row_events_bill_version", table_name="bill_table_row_events")
    op.drop_index("ix_bill_table_row_events_bill_id", table_name="bill_table_row_events")
    op.drop_table("bill_table_row_events")
    op.drop_index("ix_table_row_relations_bill_table", table_name="bill_table_row_relations")
    op.drop_index("ix_bill_table_row_relations_bill_id", table_name="bill_table_row_relations")
    op.drop_table("bill_table_row_relations")
