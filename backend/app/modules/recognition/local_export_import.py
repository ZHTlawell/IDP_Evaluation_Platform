"""Import already-exported IDP ZIPs from C workspace into C's own records.

This is deliberately offline: it never calls IDP and never reads customer source drives.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
import hashlib
import json
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import WORKSPACE
from app.modules.recognition.classification_management import get_current_config
from app.models.phase2 import Dataset, SourceFile, RecognitionTask, RecognitionItem
from app.modules.recognition.archive_extractor import extract_safe
from app.modules.recognition.classification import resolve_classifications
from app.modules.recognition.artifact_association import (
    AssociationError, match_artifacts, persist_associations,
)


class LocalExportImportError(ValueError):
    pass


def _workspace_file(raw: str) -> tuple[Path, str]:
    if not isinstance(raw, str) or not raw.strip():
        raise LocalExportImportError("Workspace-relative file path is required")
    value = raw.strip().replace("\\\\", "/").replace("\\", "/")
    win, posix = PureWindowsPath(value), PurePosixPath(value)
    if (value.startswith("/") or win.is_absolute() or win.drive or posix.is_absolute()
            or any(part in {"", ".", ".."} or ":" in part for part in posix.parts)):
        raise LocalExportImportError("File path must be workspace-relative")
    root = WORKSPACE.resolve()
    candidate = root.joinpath(*posix.parts)
    current = root
    for part in posix.parts:
        current = current / part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise LocalExportImportError("Workspace path contains a symlink/junction")
    resolved = candidate.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise LocalExportImportError("File is missing or outside C workspace")
    return resolved, posix.as_posix()


def _sha256(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), size


def import_local_exports(
    db: Session, *, dataset_name: str, recognition_date: date,
    source_file_path: str, source_relative_path: str,
    preprocessed_zip_path: str, result_zip_path: str,
    classifications: dict[str, str | None] | None = None,
) -> dict:
    """Import paired ZIPs and classify from the configured RESULT JSON field.

    Explicit request-supplied classifications are disabled: the current
    classification basis must be the configured JSON field + explicit mapping.
    """
    if not dataset_name or len(dataset_name.strip()) > 160:
        raise LocalExportImportError("Dataset name must be 1-160 characters")
    if classifications:
        raise LocalExportImportError(
            "Request-supplied classifications are disabled; configure the RESULT JSON field mapping instead"
        )
    try:
        source_logical = PurePosixPath(source_relative_path.replace("\\\\", "/").replace("\\", "/"))
        if (not source_relative_path.strip() or source_logical.is_absolute()
                or any(p in {"", ".", ".."} or ":" in p for p in source_logical.parts)
                or PureWindowsPath(source_relative_path).drive):
            raise ValueError
        source_relative = source_logical.as_posix()
    except (AttributeError, ValueError) as exc:
        raise LocalExportImportError("Original source relative path is invalid") from exc

    source_path, _ = _workspace_file(source_file_path)
    pre_zip, pre_rel = _workspace_file(preprocessed_zip_path)
    result_zip, result_rel = _workspace_file(result_zip_path)
    source_hash, source_size = _sha256(source_path)
    existing_dataset = db.scalar(select(Dataset).where(Dataset.name == dataset_name.strip()))
    if existing_dataset is None:
        dataset = Dataset(name=dataset_name.strip(), source_root="test-data/local-export-import")
        db.add(dataset)
        db.flush()
    else:
        dataset = existing_dataset

    source = db.scalar(select(SourceFile).where(
        SourceFile.dataset_id == dataset.id, SourceFile.relative_path == source_relative
    ))
    if source is None:
        source = SourceFile(dataset_id=dataset.id, relative_path=source_relative,
                            size=source_size, sha256=source_hash)
        db.add(source)
        db.flush()
    elif source.sha256 != source_hash or source.size != source_size:
        raise LocalExportImportError("Source file hash differs from the existing dataset record")

    duplicate = db.scalar(select(RecognitionItem).where(
        RecognitionItem.source_file_id == source.id,
        RecognitionItem.recognition_date == recognition_date.isoformat()
    ))
    if duplicate is not None:
        raise LocalExportImportError("DUPLICATE_RECOGNITION: this source file is already imported for this date")

    task_id = str(uuid.uuid4())
    task = RecognitionTask(dataset_id=dataset.id, recognition_date=recognition_date.isoformat(),
                           status="IMPORTING_EXPORTS", mode="LOCAL_EXPORT_IMPORT")
    db.add(task)
    db.flush()
    item = RecognitionItem(task_id=task.id, source_file_id=source.id,
                           recognition_date=recognition_date.isoformat(),
                           status="IMPORTING_EXPORTS", source_hash=source_hash)
    db.add(item)
    db.flush()

    import_root = WORKSPACE / "imports" / recognition_date.isoformat() / task_id
    pre_destination = import_root / "preprocessed"
    result_destination = import_root / "result"
    pre_files = extract_safe(pre_zip, pre_destination, WORKSPACE)
    result_files = extract_safe(result_zip, result_destination, WORKSPACE)
    pre_rel_root = pre_destination.relative_to(WORKSPACE).as_posix()
    result_rel_root = result_destination.relative_to(WORKSPACE).as_posix()
    images = [(Path(pre_rel_root) / p.relative_to(pre_destination)).as_posix() for p in pre_files]
    jsons = [(Path(result_rel_root) / p.relative_to(result_destination)).as_posix() for p in result_files]
    try:
        config_row = get_current_config(db, commit=False)
        resolution = resolve_classifications(
            jsons, WORKSPACE, {
                "strategy": config_row.strategy,
                "field_name": config_row.field_name,
                "mapping": json.loads(config_row.mapping_json),
            }
        )
    except (TypeError, ValueError) as exc:
        raise LocalExportImportError(f"Classification configuration is invalid: {exc}") from exc
    matched = match_artifacts(
        recognition_date=recognition_date.isoformat(),
        source_relative_path=source_relative,
        images=images, json_files=jsons,
        classifications=resolution.classifications,
        classification_errors=resolution.errors,
    )

    item.status = "EXPORTS_IMPORTED"
    task.status = "EXPORTS_IMPORTED"
    counts = persist_associations(
        db, item_id=item.id, workspace=str(WORKSPACE), result=matched, is_mock=False
    )
    from app.models.phase2 import Bill
    for association in matched.bills:
        bill = db.scalar(select(Bill).where(Bill.item_id == item.id, Bill.stem == association.stem))
        if bill is not None:
            bill.classification_version = config_row.version
            bill.classified_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            bill.classification_basis_json = json.dumps(
                resolution.basis.get(association.stem.casefold(), {
                    "strategy": config_row.strategy,
                    "field_name": config_row.field_name,
                    "field_value": None,
                }), ensure_ascii=False, sort_keys=True
            )
    db.commit()
    return {
        "task_id": task.id, "recognition_item_id": item.id, "dataset_id": dataset.id,
        "recognition_date": recognition_date.isoformat(),
        "source_relative_path": source_relative,
        "source_file_sha256": source_hash,
        "archives": {"preprocessed": pre_rel, "result": result_rel},
        "extracted": {"preprocessed_files": len(images), "result_json_files": len(jsons)},
        "association": counts,
        "bills": [{
            "stem": b.stem, "classification_state": b.classification_state,
            "bill_type": b.bill_type, "json_path": b.json_path,
            "image_paths": list(b.image_paths), "exception_codes": list(b.exception_codes),
            "classification_basis": resolution.basis.get(b.stem.casefold()),
        } for b in matched.bills],
        "issues": [{"code": i.code, "message": i.message, "relative_path": i.relative_path}
                   for i in matched.issues],
        "classification_note": (
            "Classification uses RESULT JSON fields[*].name == configured field_name, "
            "then resolves field_value through classification.mapping. The field value "
            "is never used directly as bill_type; missing/empty/unmapped values remain UNKNOWN."
        ),
        "classification_strategy": config_row.strategy,
        "classification_config_version": config_row.version,
    }
