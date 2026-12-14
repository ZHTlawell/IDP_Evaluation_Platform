"""Independent RESULT/PREPROCESSED export slots and case-level receipt states."""
from __future__ import annotations
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import ForeignKey, String, UniqueConstraint, BigInteger, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.models.base import Base
from app.models.worker_job import utcnow
from app.integrations.idp.contracts import ExportReceipt


class ExportState(StrEnum):
    PLANNED = "PLANNED"
    REQUESTING = "REQUESTING"
    REQUEST_UNKNOWN = "REQUEST_UNKNOWN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    DOWNLOADED = "DOWNLOADED"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"


class ExportTask(Base):
    """Never persist signed downloadUrl; it is ephemeral and must be redacted."""
    __tablename__ = "export_tasks"
    __table_args__ = (
        UniqueConstraint("batch_id", "case_no", "content_type", name="uq_export_slot"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("upload_batches.id"), nullable=False)
    case_no: Mapped[str] = mapped_column(String(120), nullable=False)
    content_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=ExportState.PLANNED)
    external_task_id: Mapped[str | None] = mapped_column(String(120))
    case_export_status: Mapped[str | None] = mapped_column(String(24))
    fail_reason: Mapped[str | None] = mapped_column(Text)
    expire_at_ms: Mapped[int | None] = mapped_column(BigInteger)
    zip_path: Mapped[str | None] = mapped_column(String(1000))
    sha256: Mapped[str | None] = mapped_column(String(64))
    zip_size: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[str] = mapped_column(String(40), default=utcnow, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), default=utcnow, nullable=False)


class ExportStateConflict(ValueError):
    pass


def mark_requesting(db: Session, task: ExportTask) -> None:
    if task.status != ExportState.PLANNED:
        raise ExportStateConflict("Only a planned export can enter REQUESTING")
    task.status = ExportState.REQUESTING
    task.updated_at = utcnow()
    db.commit()


def mark_acknowledged(db: Session, task: ExportTask, external_task_id: str) -> None:
    if task.status != ExportState.REQUESTING:
        raise ExportStateConflict("Export was not requesting")
    if not external_task_id or not external_task_id.strip():
        raise ExportStateConflict("Missing export task ID; reconcile request")
    task.external_task_id = external_task_id
    task.status = ExportState.ACKNOWLEDGED
    task.updated_at = utcnow()
    db.commit()


def mark_receipt(db: Session, task: ExportTask, receipt: ExportReceipt) -> None:
    """Persist safe receipt metadata only; signed URL is deliberately not stored."""
    if task.status != ExportState.REQUESTING:
        raise ExportStateConflict("Export was not requesting")
    case_result = next((x for x in receipt.cases if x.case_no == task.case_no), None)
    if receipt.content_type.value != task.content_type or (
        case_result is None and receipt.status == "SUCCEEDED"
    ):
        raise ExportStateConflict("Export receipt does not match this case/type slot")
    task.external_task_id = receipt.export_task_id
    task.case_export_status = case_result.status if case_result else receipt.status
    task.fail_reason = case_result.fail_reason if case_result else None
    task.expire_at_ms = receipt.expire_at_ms
    if (case_result is not None and case_result.status == "FAILED") or receipt.status == "FAILED":
        task.status = ExportState.FAILED
    elif case_result is not None and case_result.status == "SUCCEEDED" and receipt.status == "SUCCEEDED":
        task.status = ExportState.ACKNOWLEDGED
    else:
        task.status = ExportState.ACKNOWLEDGED
    task.updated_at = utcnow()
    db.commit()


def mark_request_unknown(db: Session, task: ExportTask) -> None:
    if task.status != ExportState.REQUESTING:
        raise ExportStateConflict("Only requesting export may be UNKNOWN")
    task.status = ExportState.REQUEST_UNKNOWN
    task.updated_at = utcnow()
    db.commit()


def mark_downloaded(db: Session, task: ExportTask, *, relative_path: str, sha256: str) -> None:
    if task.status != ExportState.ACKNOWLEDGED:
        raise ExportStateConflict("Only an acknowledged export can be marked downloaded")
    if not relative_path or not sha256 or len(sha256) != 64:
        raise ExportStateConflict("Local ZIP path and SHA256 are required")
    task.zip_path = relative_path
    task.sha256 = sha256
    task.status = ExportState.DOWNLOADED
    task.updated_at = utcnow()
    db.commit()


def mark_verified(db: Session, task: ExportTask) -> None:
    if task.status != ExportState.DOWNLOADED:
        raise ExportStateConflict("ZIP must be downloaded before verification")
    if not task.zip_path or not task.sha256 or len(task.sha256) != 64:
        raise ExportStateConflict("Downloaded ZIP metadata is incomplete")
    task.status = ExportState.VERIFIED
    task.updated_at = utcnow()
    db.commit()
