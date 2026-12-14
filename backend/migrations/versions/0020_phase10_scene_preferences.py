"""Phase 10.11 C scheme: multiple scenes per bill type/environment, one default.

Revision ID: 0020_phase10_scene_preferences
Revises: 0019_phase10_imported_status
"""
from alembic import op
import sqlalchemy as sa
revision = "0020_phase10_scene_preferences"
down_revision = "0019_phase10_imported_status"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("phase10_bill_scene_preferences",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bill_type_code", sa.String(120), sa.ForeignKey("phase10_bill_types.code"), nullable=False),
        sa.Column("environment_code", sa.String(32), sa.ForeignKey("phase10_api_environments.code"), nullable=False),
        sa.Column("scene_id", sa.String(36), sa.ForeignKey("phase10_business_scenes.id"), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("bill_type_code", "environment_code", "scene_id", name="uq_phase10_bill_env_scene"))
    op.create_index("uq_phase10_one_default_per_bill_env", "phase10_bill_scene_preferences",
                    ["bill_type_code", "environment_code"], unique=True,
                    sqlite_where=sa.text("is_default = 1"))
    # Legacy scenes remain available for manual tasks, but get no invented
    # default mapping. An operator must explicitly choose one.
    op.execute("""
        INSERT INTO phase10_bill_scene_preferences
             (id, bill_type_code, environment_code, scene_id, is_default, created_at)
        SELECT lower(hex(randomblob(4))) || '-' || lower(hex(randomblob(2))) || '-' ||
               lower(hex(randomblob(2))) || '-' || lower(hex(randomblob(2))) || '-' ||
               lower(hex(randomblob(6))),
               sb.bill_type_code, se.environment_code, sb.scene_id, 0,
               COALESCE(sc.created_at, '2026-12-08T00:00:00Z')
        FROM phase10_scene_bill_types sb
        JOIN phase10_scene_environments se ON se.scene_id = sb.scene_id
        JOIN phase10_business_scenes sc ON sc.id = sb.scene_id
    """)


def downgrade():
    op.drop_index("uq_phase10_one_default_per_bill_env", table_name="phase10_bill_scene_preferences")
    op.drop_table("phase10_bill_scene_preferences")
