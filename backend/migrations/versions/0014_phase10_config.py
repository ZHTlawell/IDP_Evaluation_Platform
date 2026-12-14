"""Phase 10 configuration catalog and validated recognition drafts.

Revision ID: 0014_phase10_config
Revises: 0013_quality_issue_closure
"""
from alembic import op
import sqlalchemy as sa

revision = "0014_phase10_config"
down_revision = "0013_quality_issue_closure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("phase10_bill_types",
        sa.Column("code", sa.String(120), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False))
    op.create_table("phase10_business_scenes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False, unique=True),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False))
    op.create_table("phase10_api_environments",
        sa.Column("code", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("base_url", sa.String(500), nullable=False),
        sa.Column("credential_env_var", sa.String(100), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False))
    op.create_table("phase10_scene_bill_types",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("scene_id", sa.String(36), sa.ForeignKey("phase10_business_scenes.id"), nullable=False),
        sa.Column("bill_type_code", sa.String(120), sa.ForeignKey("phase10_bill_types.code"), nullable=False),
        sa.UniqueConstraint("scene_id", "bill_type_code"))
    op.create_table("phase10_scene_environments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("scene_id", sa.String(36), sa.ForeignKey("phase10_business_scenes.id"), nullable=False),
        sa.Column("environment_code", sa.String(32), sa.ForeignKey("phase10_api_environments.code"), nullable=False),
        sa.Column("remote_scene_id", sa.String(100), nullable=False),
        sa.UniqueConstraint("scene_id", "environment_code"))
    op.create_table("phase10_recognition_drafts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("datasets.id"), nullable=False),
        sa.Column("recognition_date", sa.String(10), nullable=False),
        sa.Column("scene_id", sa.String(36), sa.ForeignKey("phase10_business_scenes.id"), nullable=False),
        sa.Column("environment_code", sa.String(32), sa.ForeignKey("phase10_api_environments.code"), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="VALIDATED"),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.CheckConstraint("status IN ('DRAFT','VALIDATED')"))


def downgrade() -> None:
    op.drop_table("phase10_recognition_drafts")
    op.drop_table("phase10_scene_environments")
    op.drop_table("phase10_scene_bill_types")
    op.drop_table("phase10_api_environments")
    op.drop_table("phase10_business_scenes")
    op.drop_table("phase10_bill_types")
