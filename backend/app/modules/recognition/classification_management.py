"""Versioned classification mapping administration and safe reclassification."""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
import hashlib
import json

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.settings import WORKSPACE, get_platform_config
from app.models.phase2 import (
    Bill, BillAnnotation, BillArtifactFile, BillClassificationEvent,
    ClassificationConfigVersion, RecognitionException, RecognitionItem,
)
from app.modules.recognition.classification import resolve_by_result_field


class ClassificationManagementError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _mapping_validate(mapping: dict[str, str | None]) -> dict[str, str | None]:
    if not isinstance(mapping, dict):
        raise ClassificationManagementError("mapping must be an object")
    result: dict[str, str | None] = {}
    seen: set[str] = set()
    for raw, bill_type in mapping.items():
        if not isinstance(raw, str) or not raw.strip():
            raise ClassificationManagementError("Mapping source value cannot be empty")
        key = raw.strip()
        normalized = key.casefold()
        if normalized in seen:
            raise ClassificationManagementError(f"Duplicate mapping source value: {key}")
        seen.add(normalized)
        if bill_type is not None and (
            not isinstance(bill_type, str) or not bill_type.strip()
        ):
            raise ClassificationManagementError(
                f"bill_type for '{key}' must be a non-empty string or null"
            )
        result[key] = bill_type.strip() if isinstance(bill_type, str) else None
    return result


def _config_data(row: ClassificationConfigVersion) -> dict[str, Any]:
    mapping = json.loads(row.mapping_json)
    return {
        "version": row.version,
        "strategy": row.strategy,
        "field_name": row.field_name,
        "mapping": mapping,
        "mapping_count": len(mapping),
        "change_note": row.change_note,
        "created_at": row.created_at,
    }


def get_current_config(db: Session, *, commit: bool = True) -> ClassificationConfigVersion:
    current = db.scalar(
        select(ClassificationConfigVersion).order_by(ClassificationConfigVersion.version.desc())
    )
    if current is not None:
        return current
    initial = get_platform_config().get("classification", {})
    strategy = initial.get("strategy", "RESULT_JSON_FIELD_MAPPING")
    field_name = initial.get("field_name", "帳票ID")
    mapping = _mapping_validate(initial.get("mapping", {}))
    if strategy != "RESULT_JSON_FIELD_MAPPING":
        raise ClassificationManagementError("Unsupported classification strategy", 409)
    row = ClassificationConfigVersion(
        version=1, strategy=strategy, field_name=field_name,
        mapping_json=json.dumps(mapping, ensure_ascii=False, sort_keys=True),
        change_note="Initial configuration imported from platform.yaml",
    )
    db.add(row)
    if commit:
        db.commit()
        db.refresh(row)
    else:
        db.flush()
    return row


def read_config(db: Session) -> dict[str, Any]:
    return _config_data(get_current_config(db))


def update_config(
    db: Session, *, expected_version: int, field_name: str,
    mapping: dict[str, str | None], change_note: str,
) -> dict[str, Any]:
    current = get_current_config(db)
    if current.version != expected_version:
        raise ClassificationManagementError(
            f"Classification config version conflict: expected V{expected_version}, current V{current.version}",
            409,
        )
    if not isinstance(field_name, str) or not field_name.strip():
        raise ClassificationManagementError("field_name cannot be empty")
    validated = _mapping_validate(mapping)
    # Compare normalized keys to prevent visually duplicate values with different casing.
    folded: dict[str, str | None] = {}
    for key, value in validated.items():
        folded[key.casefold()] = value
    row = ClassificationConfigVersion(
        version=current.version + 1,
        strategy="RESULT_JSON_FIELD_MAPPING",
        field_name=field_name.strip(),
        mapping_json=json.dumps(validated, ensure_ascii=False, sort_keys=True),
        change_note=(change_note or "").strip()[:400],
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ClassificationManagementError(
            "Classification config changed concurrently; refresh and retry", 409
        ) from exc
    db.refresh(row)
    return _config_data(row)


def _safe_artifact(artifact: BillArtifactFile) -> Path:
    root = WORKSPACE.resolve()
    relative = Path(*Path(artifact.relative_path).parts)
    candidate = root / relative
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise OSError("Artifact path contains symlink/junction")
    resolved = candidate.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise OSError("Artifact is missing or outside workspace")
    digest = hashlib.sha256()
    with resolved.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != artifact.sha256:
        raise OSError("Artifact SHA256 changed after import")
    return resolved


def reclassify_bills(
    db: Session, *, config_version: int,
    bill_ids: list[str] | None = None,
    recognition_date: str | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    if not bill_ids and not recognition_date:
        raise ClassificationManagementError(
            "Specify bill_ids or recognition_date to constrain reclassification"
        )
    if recognition_date:
        try:
            date.fromisoformat(recognition_date)
        except ValueError as exc:
            raise ClassificationManagementError("recognition_date must be a valid YYYY-MM-DD date") from exc
    config = get_current_config(db)
    if config.version != config_version:
        raise ClassificationManagementError(
            f"Classification config version conflict: requested V{config_version}, current V{config.version}",
            409,
        )
    stmt = select(Bill).join(RecognitionItem, Bill.item_id == RecognitionItem.id)
    if bill_ids:
        stmt = stmt.where(Bill.id.in_(bill_ids))
    if recognition_date:
        stmt = stmt.where(RecognitionItem.recognition_date == recognition_date)
    bills = list(db.scalars(stmt.order_by(RecognitionItem.recognition_date, Bill.stem)))
    if bill_ids and len(bills) != len(set(bill_ids)):
        raise ClassificationManagementError("One or more bill_ids do not exist in the requested scope", 404)

    counts = {"total": len(bills), "changed": 0, "unchanged": 0, "skipped_annotated": 0,
              "skipped_missing_artifact": 0, "errors": 0}
    details: list[dict[str, Any]] = []
    for bill in bills:
        if bill.annotation_state == "ANNOTATED" or db.scalar(
            select(BillAnnotation.id).where(BillAnnotation.bill_id == bill.id)
        ) is not None:
            counts["skipped_annotated"] += 1
            details.append({"bill_id": bill.id, "stem": bill.stem, "status": "SKIPPED_ANNOTATED"})
            if not dry_run:
                db.add(BillClassificationEvent(
                    bill_id=bill.id, config_version=config.version, action="SKIPPED_ANNOTATED",
                    previous_state=bill.classification_state, previous_bill_type=bill.bill_type,
                    new_state=bill.classification_state, new_bill_type=bill.bill_type,
                    source_field_name=config.field_name,
                    source_field_value=None,
                    message="Skipped to protect the saved standard answer",
                ))
            continue
        artifacts = list(db.scalars(select(BillArtifactFile).where(BillArtifactFile.bill_id == bill.id)))
        by_kind = {a.kind: a for a in artifacts}
        json_artifact = by_kind.get("RESULT_JSON")
        image_artifact = by_kind.get("PREPROCESSED_IMAGE")
        if not json_artifact or not image_artifact:
            counts["skipped_missing_artifact"] += 1
            details.append({"bill_id": bill.id, "stem": bill.stem, "status": "SKIPPED_MISSING_ARTIFACT"})
            continue
        try:
            json_path = _safe_artifact(json_artifact)
            _safe_artifact(image_artifact)
            resolution = resolve_by_result_field(
                [json_path], field_name=config.field_name,
                mapping=json.loads(config.mapping_json),
            )
        except (OSError, ValueError, TypeError) as exc:
            counts["errors"] += 1
            details.append({"bill_id": bill.id, "stem": bill.stem, "status": "ERROR", "message": str(exc)})
            continue

        key = bill.stem.casefold()
        if key in resolution.errors:
            new_state, new_type = "UNKNOWN", None
            error_code, message = resolution.errors[key]
        elif key in resolution.classifications:
            new_type = resolution.classifications[key]
            new_state = "UNCLASSIFIED" if new_type is None else "CLASSIFIED"
            error_code, message = None, ""
        else:
            new_state, new_type = "UNKNOWN", None
            error_code, message = "CLASSIFICATION_RESULT_MISSING", "No classification result for bill"

        basis = resolution.basis.get(key, {
            "strategy": config.strategy, "field_name": config.field_name, "field_value": None
        })
        changed = (bill.classification_state != new_state or bill.bill_type != new_type
                   or bill.classification_version != config.version)
        if not changed:
            counts["unchanged"] += 1
            details.append({"bill_id": bill.id, "stem": bill.stem, "status": "UNCHANGED",
                            "classification_state": new_state, "bill_type": new_type})
            continue
        counts["changed"] += 1
        details.append({"bill_id": bill.id, "stem": bill.stem, "status": "WOULD_UPDATE" if dry_run else "UPDATED",
                        "previous_state": bill.classification_state, "previous_bill_type": bill.bill_type,
                        "classification_state": new_state, "bill_type": new_type})
        if dry_run:
            continue

        previous_state, previous_type = bill.classification_state, bill.bill_type
        bill.classification_state = new_state
        bill.bill_type = new_type
        bill.classification_version = config.version
        bill.classification_basis_json = json.dumps(basis, ensure_ascii=False, sort_keys=True)
        bill.classified_at = _now()
        bill.annotation_state = "NOT_REQUIRED" if new_state == "UNCLASSIFIED" else "UNANNOTATED"

        open_errors = list(db.scalars(select(RecognitionException).where(
            RecognitionException.bill_id == bill.id,
            RecognitionException.status == "OPEN",
        )))
        classification_error_prefixes = ("CLASSIFICATION_",)
        for error in open_errors:
            if error.stage == "CLASSIFICATION" or (
                error.stage == "ARTIFACT_ASSOCIATION" and error.code.startswith(classification_error_prefixes)
            ):
                error.status = "RESOLVED"
        blocking_errors = [error for error in open_errors
                           if error.status == "OPEN" and error.code not in {
                               "CLASSIFICATION_JSON_INVALID", "CLASSIFICATION_FIELD_MISSING",
                               "CLASSIFICATION_FIELD_EMPTY", "CLASSIFICATION_FIELD_DUPLICATED",
                               "CLASSIFICATION_VALUE_UNMAPPED", "CLASSIFICATION_RESULT_MISSING",
                           }]
        bill.ready = int(new_state == "CLASSIFIED" and not blocking_errors)
        if error_code:
            db.add(RecognitionException(
                item_id=bill.item_id, bill_id=bill.id, code=error_code,
                stage="CLASSIFICATION", message=message[:400], status="OPEN",
            ))
        db.add(BillClassificationEvent(
            bill_id=bill.id, config_version=config.version, action="RECLASSIFIED",
            previous_state=previous_state, previous_bill_type=previous_type,
            new_state=new_state, new_bill_type=new_type,
            source_field_name=config.field_name,
            source_field_value=basis.get("field_value"),
            message=message or "Classification recalculated from immutable RESULT JSON",
        ))
    if not dry_run:
        db.commit()
    return {"dry_run": dry_run, "config_version": config.version, "counts": counts, "items": details}


def list_classification_events(db: Session, bill_id: str) -> list[dict[str, Any]]:
    if db.get(Bill, bill_id) is None:
        raise ClassificationManagementError("Bill not found", 404)
    rows = list(db.scalars(select(BillClassificationEvent).where(
        BillClassificationEvent.bill_id == bill_id
    ).order_by(BillClassificationEvent.created_at.desc())))
    return [{
        "id": row.id, "config_version": row.config_version, "action": row.action,
        "previous_state": row.previous_state, "previous_bill_type": row.previous_bill_type,
        "new_state": row.new_state, "new_bill_type": row.new_bill_type,
        "source_field_name": row.source_field_name, "source_field_value": row.source_field_value,
        "message": row.message, "created_at": row.created_at,
    } for row in rows]

def list_config_versions(db: Session, limit: int = 30) -> list[dict[str, Any]]:
    rows = list(db.scalars(
        select(ClassificationConfigVersion)
        .order_by(ClassificationConfigVersion.version.desc())
        .limit(max(1, min(limit, 100)))
    ))
    return [_config_data(row) for row in rows]


def manual_classify_bill(db: Session, *, bill_id: str, bill_type: str) -> dict[str, Any]:
    """Explicit per-bill classification; does not mutate IDP result or global mapping."""
    from app.models.phase10 import BillTypeDefinition
    from app.modules.annotation.service import _load_artifact_json, AnnotationServiceError

    selected = bill_type.strip().upper() if isinstance(bill_type, str) else ""
    if not selected:
        raise ClassificationManagementError("Choose an existing bill type")
    bill = db.get(Bill, bill_id)
    if bill is None:
        raise ClassificationManagementError("Bill not found", 404)
    catalog = db.get(BillTypeDefinition, selected)
    if catalog is None or not catalog.enabled:
        raise ClassificationManagementError("Bill type is missing or disabled", 422)
    if db.scalar(select(BillAnnotation.id).where(BillAnnotation.bill_id == bill.id)) is not None:
        raise ClassificationManagementError("Saved standard answer cannot be reclassified", 409)
    if bill.classification_state == "CLASSIFIED":
        if bill.bill_type == selected:
            return {"bill_id": bill.id, "bill_type": bill.bill_type,
                    "classification_state": bill.classification_state, "ready": bool(bill.ready)}
        raise ClassificationManagementError("Already classified bill cannot be reassigned here", 409)

    json_artifact = db.scalar(select(BillArtifactFile).where(
        BillArtifactFile.bill_id == bill.id, BillArtifactFile.kind == "RESULT_JSON",
    ))
    if json_artifact is None:
        raise ClassificationManagementError("RESULT JSON is required before enabling annotation", 409)
    try:
        payload, _ = _load_artifact_json(json_artifact)
        if not isinstance(payload.get("fields", []), list) or not isinstance(payload.get("table_list", []), list):
            raise ClassificationManagementError("RESULT JSON has invalid field or table schema", 409)
    except (OSError, AnnotationServiceError) as exc:
        raise ClassificationManagementError("RESULT JSON failed integrity verification", 409) from exc

    before_state, before_type = bill.classification_state, bill.bill_type
    config = get_current_config(db)
    bill.classification_state = "CLASSIFIED"
    bill.bill_type = selected
    bill.classification_version = config.version
    bill.classification_basis_json = json.dumps({
        "strategy": "MANUAL_SELECTION", "bill_type": selected,
        "previous_state": before_state,
    }, ensure_ascii=False, sort_keys=True)
    bill.classified_at = _now()
    bill.annotation_state = "UNANNOTATED"
    bill.ready = 1
    for issue in db.scalars(select(RecognitionException).where(
        RecognitionException.bill_id == bill.id,
        RecognitionException.status == "OPEN",
        RecognitionException.code.like("CLASSIFICATION_%"),
    )):
        issue.status = "RESOLVED"
    db.add(BillClassificationEvent(
        bill_id=bill.id, config_version=config.version, action="MANUAL_CLASSIFIED",
        previous_state=before_state, previous_bill_type=before_type,
        new_state="CLASSIFIED", new_bill_type=selected,
        source_field_name="MANUAL_SELECTION", source_field_value=selected,
        message="Local operator manually selected catalog bill type; RESULT JSON unchanged",
    ))
    db.commit()
    return {"bill_id": bill.id, "bill_type": selected,
            "classification_state": "CLASSIFIED", "ready": True}
