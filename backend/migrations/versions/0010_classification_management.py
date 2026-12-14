"""Versioned classification mappings and bill reclassification audit.

Revision ID: 0010_classification_management
Revises: 0009_evaluation_runs
"""
from alembic import op
import sqlalchemy as sa

revision = "0010_classification_management"
down_revision = "0009_evaluation_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bills") as batch:
        batch.add_column(sa.Column("classification_version", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("classification_basis_json", sa.Text(), nullable=True))
        batch.add_column(sa.Column("classified_at", sa.String(length=40), nullable=True))

    op.create_table(
        "classification_config_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("strategy", sa.String(64), nullable=False),
        sa.Column("field_name", sa.String(120), nullable=False),
        sa.Column("mapping_json", sa.Text(), nullable=False),
        sa.Column("change_note", sa.String(400), nullable=False, server_default=""),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("version", name="uq_classification_config_version"),
    )
    op.create_table(
        "bill_classification_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bill_id", sa.String(36), sa.ForeignKey("bills.id"), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("previous_state", sa.String(20), nullable=False),
        sa.Column("previous_bill_type", sa.String(120), nullable=True),
        sa.Column("new_state", sa.String(20), nullable=False),
        sa.Column("new_bill_type", sa.String(120), nullable=True),
        sa.Column("source_field_name", sa.String(120), nullable=False),
        sa.Column("source_field_value", sa.String(300), nullable=True),
        sa.Column("message", sa.String(400), nullable=False, server_default=""),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index(
        "ix_bill_classification_events_bill_created",
        "bill_classification_events", ["bill_id", "created_at"],
    )
    op.create_index(
        "ix_bill_classification_events_bill_id",
        "bill_classification_events", ["bill_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_bill_classification_events_bill_id", table_name="bill_classification_events")
    op.drop_index("ix_bill_classification_events_bill_created", table_name="bill_classification_events")
    op.drop_table("bill_classification_events")
    op.drop_table("classification_config_versions")
    with op.batch_alter_table("bills") as batch:
        batch.drop_column("classified_at")
        batch.drop_column("classification_basis_json")
        batch.drop_column("classification_version")
