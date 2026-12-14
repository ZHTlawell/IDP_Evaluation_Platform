"""Phase 11.6 durable opt-in scheduler state (separate from recognition task state).

A RUNNING job is acquired for only one *short* step at a time. A crashed
in-flight upload/export is never automatically resent.
"""
from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.phase2 import new_id
from app.models.worker_job import utcnow


class LiveTaskSchedule(Base):
    __tablename__ = "phase11_live_schedules"
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_phase11_schedule_task"),
        CheckConstraint("status IN ('PAUSED','RUNNING','BLOCKED','COMPLETED')",
                        name="ck_phase11_schedule_status"),
        Index("ix_phase11_schedule_status", "status", "updated_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("recognition_tasks.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PAUSED")
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[str | None] = mapped_column(String(40))
    last_action: Mapped[str | None] = mapped_column(String(64))
    last_result: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
