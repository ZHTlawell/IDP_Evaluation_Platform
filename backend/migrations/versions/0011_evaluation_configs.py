"""Persist reusable evaluation scope configurations.

Revision ID: 0011_evaluation_configs
Revises: 0010_classification_management
"""
from alembic import op
import sqlalchemy as sa

revision = "0011_evaluation_configs"
down_revision = "0010_classification_management"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluation_configs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False, unique=True),
        sa.Column("scope_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("evaluation_configs")
