"""Persist upload intent before a non-idempotent POST. No automatic retry of UNKNOWN.

This module doesn't touch customer drive; use against local staging only.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum
from sqlalchemy import String, ForeignKey, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column, Session
from uuid import uuid4
from app.models.base import Base
from app.models.worker_job import utcnow


class UploadState(StrEnum):
    INTENT = "INTENT"
    SENDING = "SENDING"
    UPLOAD_UNKNOWN = "UPLOAD_UNKNOWN"
    UPLOADED = "UPLOADED"
    FAILED_PRE_SEND = "FAILED_PRE_SEND"


class UploadBatch(Base):
    __tablename__ = "upload_batches"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("recognition_tasks.id"), nullable=False, index=True)
    scene_id: Mapped[str] = mapped_column(String(100), nullable=False)
    batch_no: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(30), nullable=False, default=UploadState.INTENT)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utcnow, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), default=utcnow, nullable=False)


class UploadStateConflict(ValueError):
    pass


def mark_upload_sending(db: Session, batch: UploadBatch) -> None:
    if batch.status != UploadState.INTENT:
        raise UploadStateConflict("Only an unconsumed upload intent may enter SENDING")
    batch.status = UploadState.SENDING
    batch.updated_at = utcnow()
    db.commit()


def mark_upload_unknown(db: Session, batch: UploadBatch) -> None:
    if batch.status != UploadState.SENDING:
        raise UploadStateConflict("Only sending batches may become UPLOAD_UNKNOWN")
    batch.status = UploadState.UPLOAD_UNKNOWN
    batch.updated_at = utcnow()
    db.commit()


def mark_upload_success(db: Session, batch: UploadBatch, batch_no: str) -> None:
    if batch.status != UploadState.SENDING:
        raise UploadStateConflict("Only sending batches can save an upload receipt")
    if not batch_no or not batch_no.strip():
        raise UploadStateConflict("Cannot save an empty batchNo")
    batch.batch_no = batch_no
    batch.status = UploadState.UPLOADED
    batch.updated_at = utcnow()
    db.commit()


def reject_resend(batch: UploadBatch) -> None:
    if batch.status in (UploadState.SENDING, UploadState.UPLOAD_UNKNOWN, UploadState.UPLOADED):
        raise UploadStateConflict("Unsafe reupload prohibited; reconcile server first")
