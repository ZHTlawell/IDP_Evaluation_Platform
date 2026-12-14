"""Phase 10.12: optional Windows DPAPI-encrypted per-environment API Key.

Revision ID: 0021_phase10_encrypted_api_key
Revises: 0020_phase10_scene_preferences
"""
from alembic import op
import sqlalchemy as sa

revision = "0021_phase10_encrypted_api_key"
down_revision = "0020_phase10_scene_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "phase10_api_environments",
        sa.Column("credential_ciphertext", sa.LargeBinary(), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("phase10_api_environments") as batch:
        batch.drop_column("credential_ciphertext")
