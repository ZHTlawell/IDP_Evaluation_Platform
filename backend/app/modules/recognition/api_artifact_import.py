"""Phase 10.9: fail-closed association of verified exports with existing API items.

No source-drive reads. A batch can contain many source files, so exported
filename stems are the only supported automatic correlation; ambiguity is
recorded for manual review rather than silently assigning by ZIP order.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
import hashlib
import json
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import WORKSPACE
from app.models.phase2 import (
    Bill, RecognitionException, RecognitionItem, RecognitionTask, SourceFile,
    BillArtifactFile,
)
from app.models.worker_job import utcnow
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.upload_orchestrator import UploadBatchItem
from app.modules.recognition.export_state import ExportTask, ExportState
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.artifact_association import (
    match_artifacts, persist_associations, parse_processed_stem, AssociationError,
    normalize_relative_path,
)
from app.modules.recognition.classification_management import get_current_config
from app.modules.recognition.classification import resolve_classifications


class ApiArtifactImportError(ValueError):
    pass


def _verified_files(root: Path, slot: ExportTask) -> tuple[str, ...]:
    if slot.status != ExportState.VERIFIED or not slot.zip_path or not slot.sha256:
        raise ApiArtifactImportError("Export slot is not verified")
    relative = normalize_relative_path(slot.zip_path)
    archive = root.joinpath(*PurePosixPath(relative).parts)
    if not archive.resolve(strict=True).is_relative_to(root):
        raise ApiArtifactImportError("Export ZIP outside C workspace")
    if archive.is_symlink() or getattr(archive, "is_junction", lambda: False)():
        raise ApiArtifactImportError("ZIP path is a link/junction")
    data = archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != slot.sha256 or (
        slot.zip_size is not None and len(data) != slot.zip_size
    ):
        raise ApiArtifactImportError("Original ZIP hash/length changed")
    extract_root = archive.with_suffix("")
    if not extract_root.is_dir() or extract_root.is_symlink() or getattr(extract_root, "is_junction", lambda: False)():
        raise ApiArtifactImportError("Export extraction root is missing/unsafe")
    files: list[str] = []
    with zipfile.ZipFile(archive) as z:
        from app.modules.recognition.archive_extractor import validate_zip
        members = validate_zip(z)
        for member in members:
            target = extract_root.joinpath(*PurePosixPath(member.filename.replace("\\", "/")).parts)
            if not target.resolve(strict=True).is_relative_to(root):
                raise ApiArtifactImportError("Extracted artifact outside C workspace")
            if target.is_symlink() or getattr(target, "is_junction", lambda: False)():
                raise ApiArtifactImportError("Extracted artifact link/junction")
            if not target.is_file():
                raise ApiArtifactImportError("Extracted artifact missing")
            with z.open(member) as expected, target.open("rb") as actual:
                while True:
                    original = expected.read(1024 * 1024)
                    found = actual.read(1024 * 1024)
                    if original != found:
                        raise ApiArtifactImportError("Extracted artifact differs from original ZIP")
                    if not original:
                        break
            files.append(target.relative_to(root).as_posix())
    return tuple(files)


def _find_unique_item(stem: str, items: list[tuple[RecognitionItem, SourceFile]]) -> RecognitionItem | None:
    matches = []
    for item, source in items:
        try:
            parse_processed_stem(stem, source.relative_path)
        except AssociationError:
            continue
        matches.append(item)
    return matches[0] if len(matches) == 1 else None


def _record_exception(db: Session, *, task_id: str, code: str, message: str,
                      item_id: str | None = None) -> None:
    existing = db.scalar(select(RecognitionException).where(
        RecognitionException.task_id == task_id,
        RecognitionException.item_id == item_id,
        RecognitionException.code == code,
        RecognitionException.stage == "API_ARTIFACT_IMPORT",
        RecognitionException.status == "OPEN",
    ))
    if existing is None:
        db.add(RecognitionException(task_id=task_id, item_id=item_id,
                                    code=code, stage="API_ARTIFACT_IMPORT",
                                    message=message[:400], status="OPEN"))


def import_verified_batch(
    db: Session, batch_id: str, *, workspace: Path | None = None,
) -> dict[str, Any]:
    """Attach artifacts without adding RecognitionTask/RecognitionItem records.

    Repeated calls are idempotent: existing Bill and artifact unique keys are
    re-used. Missing/ambiguous files require review and never result in guessed
    source-file mapping.
    """
    root = (workspace or WORKSPACE).resolve()
    batch = db.get(UploadBatch, batch_id)
    if batch is None or batch.status != UploadState.UPLOADED or not batch.batch_no:
        raise ApiArtifactImportError("Import requires confirmed uploaded batch")
    task = db.get(RecognitionTask, batch.task_id)
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == batch.task_id))
    if task is None or task.mode != "API" or plan is None:
        raise ApiArtifactImportError("Import requires existing API task")
    links = list(db.execute(
        select(RecognitionItem, SourceFile).join(
            UploadBatchItem, UploadBatchItem.item_id == RecognitionItem.id
        ).join(SourceFile, SourceFile.id == RecognitionItem.source_file_id)
        .where(UploadBatchItem.batch_id == batch_id)
    ))
    if not links:
        raise ApiArtifactImportError("Batch has no known source files")
    slots = list(db.scalars(select(ExportTask).where(ExportTask.batch_id == batch_id)))
    kinds = {"PREPROCESSED", "VERIFICATION_RESULTS"}
    slot_by_key = {(s.case_no, s.content_type): s for s in slots}
    if len(slot_by_key) != len(slots) or not slots:
        raise ApiArtifactImportError("Invalid export slots")
    case_nos = {s.case_no for s in slots}
    if {(case_no, kind) for case_no in case_nos for kind in kinds} != set(slot_by_key):
        raise ApiArtifactImportError("Missing one of the paired export ZIPs")
    # PREPROCESSED failures do not block a verified RESULT JSON.
    # A pending/unknown image export is not considered evidence of an image.
    if any(s.content_type == "VERIFICATION_RESULTS" and s.status != ExportState.VERIFIED for s in slots):
        raise ApiArtifactImportError("RESULT JSON ZIP must be VERIFIED")
    if any(s.content_type == "PREPROCESSED" and s.status not in {ExportState.VERIFIED, ExportState.FAILED} for s in slots):
        raise ApiArtifactImportError("Image export must be terminal or VERIFIED")

    by_item: dict[str, dict[str, list[str]]] = defaultdict(lambda: {"images": [], "jsons": []})
    # Preserve case ownership until all image/JSON stems have been checked.
    # Mixing an image from case A with a JSON from case B is forbidden even
    # when their source-file stems match.
    candidates: list[tuple[str, str, str, str, str]] = []
    owners: dict[tuple[str, str], set[str]] = defaultdict(set)
    unresolved = 0
    for case_no in sorted(case_nos):
        pre = slot_by_key[(case_no, "PREPROCESSED")]
        result = slot_by_key[(case_no, "VERIFICATION_RESULTS")]
        export_sources = [
            (result, "jsons", {".json"}),
        ]
        if pre.status == ExportState.VERIFIED:
            export_sources.insert(0, (pre, "images", {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".pdf"}))
        for slot, dest_key, allowed in export_sources:
            for relative in _verified_files(root, slot):
                file = PurePosixPath(relative)
                if file.name.casefold() == "standard_fields.json":
                    continue
                if file.suffix.lower() not in allowed:
                    raise ApiArtifactImportError("Unexpected file type in verified ZIP")
                item = _find_unique_item(file.stem, links)
                if item is None:
                    unresolved += 1
                    _record_exception(db, task_id=task.id, code="SOURCE_MATCH_AMBIGUOUS",
                                      message="Export file cannot be uniquely assigned to uploaded source")
                    continue
                key = (item.id, file.stem.casefold())
                owners[key].add(case_no)
                candidates.append((case_no, dest_key, item.id, file.stem.casefold(), relative))

    conflicts = {key for key, cases in owners.items() if len(cases) > 1}
    for case_no, dest_key, item_id, stem, relative in candidates:
        if (item_id, stem) in conflicts:
            unresolved += 1
            _record_exception(
                db, task_id=task.id, item_id=item_id,
                code="CROSS_CASE_ARTIFACT_MISMATCH",
                message="Export image and JSON stem is shared by multiple cases; manual reconciliation required",
            )
            continue
        by_item[item_id][dest_key].append(relative)

    config = get_current_config(db, commit=False)
    config_data = {
        "strategy": config.strategy,
        "field_name": config.field_name,
        "mapping": json.loads(config.mapping_json),
    }
    stats = {"items": len(links), "bills_created": 0, "artifacts_linked": 0,
             "issues": unresolved, "ready_items": 0}
    for item, source in links:
        refs = by_item.get(item.id, {"images": [], "jsons": []})
        resolution = resolve_classifications(refs["jsons"], root, config_data)
        associations = match_artifacts(
            recognition_date=task.recognition_date,
            source_relative_path=source.relative_path,
            images=refs["images"], json_files=refs["jsons"],
            classifications=resolution.classifications,
            classification_errors=resolution.errors,
        )
        # No new bill should be linked to unrelated source files merely because
        # their export ZIP was delivered within the same batch.
        count = persist_associations(
            db, item_id=item.id, workspace=str(root), result=associations, is_mock=False
        )
        stats["bills_created"] += count["bills_created"]
        stats["artifacts_linked"] += count["artifacts_linked"]
        stats["issues"] += len(associations.issues)
        for association in associations.bills:
            bill = db.scalar(select(Bill).where(Bill.item_id == item.id, Bill.stem == association.stem))
            if bill is not None and bill.classification_version is None:
                bill.classification_version = config.version
                bill.classified_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                bill.classification_basis_json = json.dumps(
                    resolution.basis.get(association.stem.casefold(), {
                        "strategy": config.strategy, "field_name": config.field_name,
                        "field_value": None,
                    }), ensure_ascii=False, sort_keys=True,
                )
        item.status = "EXPORTS_IMPORTED" if associations.bills and not associations.issues else "NEEDS_REVIEW"
        if item.status == "EXPORTS_IMPORTED":
            stats["ready_items"] += 1
    # Aggregate every batch of the API task. Finishing one batch must never
    # mark a multi-batch task complete while another batch is unuploaded or
    # has unresolved artifacts.
    all_batches = list(db.scalars(
        select(UploadBatch).where(UploadBatch.task_id == task.id)
    ))
    all_items = list(db.scalars(
        select(RecognitionItem).where(RecognitionItem.task_id == task.id)
    ))
    open_import_issues = list(db.scalars(
        select(RecognitionException.id).where(
            RecognitionException.task_id == task.id,
            RecognitionException.stage == "API_ARTIFACT_IMPORT",
            RecognitionException.status == "OPEN",
        )
    ))
    if any(b.status in (UploadState.UPLOAD_UNKNOWN, UploadState.SENDING) for b in all_batches):
        overall = "UPLOAD_UNKNOWN"
    elif (unresolved or open_import_issues
          or any(i.status == "NEEDS_REVIEW" for i in all_items)
          or any(b.status == UploadState.FAILED_PRE_SEND for b in all_batches)):
        overall = "BLOCKED"
    elif (all_batches
          and all(b.status == UploadState.UPLOADED for b in all_batches)
          and all(i.status == "EXPORTS_IMPORTED" for i in all_items)):
        overall = "EXPORTS_IMPORTED"
    elif any(i.status == "EXPORTS_IMPORTED" for i in all_items):
        overall = "POLLING"
    else:
        overall = task.status
    task.status = plan.status = overall
    task.updated_at = plan.updated_at = utcnow()
    db.commit()
    return stats
