"""Phase 2 local sources, recognition task metadata, and mock artifacts.

Revision ID: 0002_local_recognition
Revises: 0001_foundation
"""
from alembic import op
import sqlalchemy as sa

revision="0002_local_recognition"
down_revision="0001_foundation"
branch_labels=None
depends_on=None

def upgrade() -> None:
    op.create_table("datasets",
      sa.Column("id",sa.String(36),primary_key=True),
      sa.Column("name",sa.String(160),nullable=False,unique=True),
      sa.Column("source_root",sa.String(1000),nullable=False),
      sa.Column("source_kind",sa.String(20),nullable=False),
      sa.Column("created_at",sa.String(40),nullable=False))
    op.create_table("source_files",
      sa.Column("id",sa.String(36),primary_key=True),
      sa.Column("dataset_id",sa.String(36),sa.ForeignKey("datasets.id"),nullable=False),
      sa.Column("relative_path",sa.String(1000),nullable=False),
      sa.Column("form",sa.String(120)),sa.Column("size",sa.Integer(),nullable=False),
      sa.Column("sha256",sa.String(64),nullable=False),
      sa.Column("created_at",sa.String(40),nullable=False),
      sa.UniqueConstraint("dataset_id","relative_path"))
    op.create_index("ix_source_files_dataset_id","source_files",["dataset_id"])
    op.create_table("recognition_tasks",
      sa.Column("id",sa.String(36),primary_key=True),
      sa.Column("dataset_id",sa.String(36),sa.ForeignKey("datasets.id"),nullable=False),
      sa.Column("recognition_date",sa.String(10),nullable=False),
      sa.Column("status",sa.String(32),nullable=False),
      sa.Column("mode",sa.String(20),nullable=False),
      sa.Column("created_at",sa.String(40),nullable=False),
      sa.Column("updated_at",sa.String(40),nullable=False))
    op.create_index("ix_recognition_tasks_dataset_id","recognition_tasks",["dataset_id"])
    op.create_table("recognition_items",
      sa.Column("id",sa.String(36),primary_key=True),
      sa.Column("task_id",sa.String(36),sa.ForeignKey("recognition_tasks.id"),nullable=False),
      sa.Column("source_file_id",sa.String(36),sa.ForeignKey("source_files.id"),nullable=False),
      sa.Column("recognition_date",sa.String(10),nullable=False),
      sa.Column("status",sa.String(32),nullable=False),
      sa.Column("source_hash",sa.String(64),nullable=False),
      sa.Column("error_code",sa.String(64)),sa.Column("scene_id",sa.String(100)),
      sa.UniqueConstraint("source_file_id","recognition_date"))
    op.create_index("ix_recognition_items_task_status","recognition_items",["task_id","status"])
    op.create_table("bills",
      sa.Column("id",sa.String(36),primary_key=True),
      sa.Column("item_id",sa.String(36),sa.ForeignKey("recognition_items.id"),nullable=False),
      sa.Column("stem",sa.String(300),nullable=False),
      sa.Column("bill_type",sa.String(120)),
      sa.Column("classification_state",sa.String(20),nullable=False),
      sa.Column("annotation_state",sa.String(20),nullable=False),
      sa.Column("ready",sa.Integer(),nullable=False),sa.Column("is_mock",sa.Integer(),nullable=False),
      sa.UniqueConstraint("item_id","stem"))
    op.create_index("ix_bills_item_id","bills",["item_id"])
    op.create_table("bill_artifacts",
      sa.Column("id",sa.String(36),primary_key=True),
      sa.Column("bill_id",sa.String(36),sa.ForeignKey("bills.id"),nullable=False),
      sa.Column("kind",sa.String(30),nullable=False),
      sa.Column("relative_path",sa.String(1000),nullable=False),
      sa.Column("sha256",sa.String(64),nullable=False),
      sa.Column("size",sa.Integer(),nullable=False),
      sa.UniqueConstraint("bill_id","kind"))
    op.create_table("exceptions",
      sa.Column("id",sa.String(36),primary_key=True),
      sa.Column("task_id",sa.String(36),sa.ForeignKey("recognition_tasks.id")),
      sa.Column("item_id",sa.String(36),sa.ForeignKey("recognition_items.id")),
      sa.Column("bill_id",sa.String(36),sa.ForeignKey("bills.id")),
      sa.Column("code",sa.String(64),nullable=False),
      sa.Column("stage",sa.String(64),nullable=False),
      sa.Column("message",sa.String(400),nullable=False),
      sa.Column("status",sa.String(16),nullable=False),
      sa.Column("created_at",sa.String(40),nullable=False))

def downgrade() -> None:
    for table in ("exceptions","bill_artifacts","bills","recognition_items","recognition_tasks","source_files","datasets"):
        if table=="bills": op.drop_index("ix_bills_item_id",table_name=table)
        if table=="recognition_items": op.drop_index("ix_recognition_items_task_status",table_name=table)
        if table=="recognition_tasks": op.drop_index("ix_recognition_tasks_dataset_id",table_name=table)
        if table=="source_files": op.drop_index("ix_source_files_dataset_id",table_name=table)
        op.drop_table(table)
