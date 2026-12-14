"""Deterministic association of RESULT JSON and PREPROCESSED images.

Identity is scoped by recognition date + source relative path + exported bill
relative path/stem. Classification must come from trusted IDP metadata; a
missing classification entry is UNKNOWN, never silently UNCLASSIFIED.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from collections import defaultdict
from collections.abc import Iterable, Mapping
import hashlib
import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.phase2 import (
    Bill, BillArtifactFile, RecognitionException, RecognitionItem, SourceFile,
)


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".pdf"}
JSON_EXTS = {".json"}
_SUFFIX = re.compile(r"^(?P<source>.+?)(?P<suffix>_D\d+(?:_P\d+)?|\(\d+\))$", re.IGNORECASE)
_ASSOCIATION_STAGE = "ARTIFACT_ASSOCIATION"


class AssociationError(ValueError):
    pass


@dataclass(frozen=True)
class ArtifactRef:
    relative_path: str
    stem: str
    extension: str
    parent_key: str
    key: str


@dataclass(frozen=True)
class BillAssociation:
    association_key: str
    stem: str
    classification_state: str
    bill_type: str | None
    image_paths: tuple[str, ...]
    json_path: str | None
    exception_codes: tuple[str, ...] = ()
    exception_messages: tuple[str, ...] = ()


@dataclass(frozen=True)
class AssociationIssue:
    code: str
    message: str
    relative_path: str | None = None


@dataclass(frozen=True)
class AssociationResult:
    bills: tuple[BillAssociation, ...]
    issues: tuple[AssociationIssue, ...]


def normalize_relative_path(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise AssociationError("Artifact path must be a non-empty relative path")
    value = raw.strip().replace("\\", "/")
    win = PureWindowsPath(value)
    path = PurePosixPath(value)
    if (value.startswith("/") or path.is_absolute() or win.is_absolute() or win.drive
            or any(part in {"", ".", ".."} for part in path.parts)
            or any(":" in part for part in path.parts)):
        raise AssociationError("Artifact path must stay inside the export workspace")
    return path.as_posix()


def _artifact(raw: str, expected_extensions: set[str]) -> ArtifactRef:
    normalized = normalize_relative_path(raw)
    path = PurePosixPath(normalized)
    extension = path.suffix.lower()
    if extension not in expected_extensions:
        raise AssociationError("Unexpected artifact file extension")
    stem = path.stem
    if not stem:
        raise AssociationError("Artifact filename has an empty stem")
    parent_key = path.parent.as_posix().casefold()
    if parent_key == ".":
        parent_key = ""
    # The parent folder inside each ZIP is not part of the business identity.
    # The source relative path is supplied by RecognitionItem; duplicate stems
    # anywhere within that item are treated as ambiguous instead of guessed.
    return ArtifactRef(normalized, stem, extension, parent_key, stem.casefold())


def parse_processed_stem(stem: str, source_filename: str) -> str:
    """Validate the confirmed suffix forms and return Dn/Pn/(n) suffix."""
    source_stem = PurePosixPath(source_filename.replace("\\", "/")).stem
    if stem.casefold() == source_stem.casefold():
        return ""
    match = _SUFFIX.fullmatch(stem)
    if not match or match.group("source").casefold() != source_stem.casefold():
        raise AssociationError(
            f"Processed filename '{stem}' does not match source filename '{source_stem}'"
        )
    return match.group("suffix")


def association_key(recognition_date: str, source_relative_path: str,
                    artifact_relative_path: str) -> str:
    from datetime import date
    try:
        normalized_date = date.fromisoformat(recognition_date).isoformat()
    except (TypeError, ValueError) as exc:
        raise AssociationError("Recognition date must use YYYY-MM-DD") from exc
    source_path = normalize_relative_path(source_relative_path)
    artifact_path = normalize_relative_path(artifact_relative_path)
    artifact = PurePosixPath(artifact_path)
    return "|".join((normalized_date, source_path.casefold(), artifact.stem.casefold()))


def match_artifacts(*, recognition_date: str, source_relative_path: str,
                    images: Iterable[str], json_files: Iterable[str],
                    classifications: Mapping[str, str | None],
                    classification_errors: Mapping[str, tuple[str, str]] | None = None) -> AssociationResult:
    """Match by exact filename stem within one date + source-relative-path item.

    classifications is keyed by processed filename stem (case-insensitive).
    Value None means confirmed unclassified. Missing key means classification
    could not be established (UNKNOWN).
    """
    from datetime import date
    try:
        date.fromisoformat(recognition_date)
    except (TypeError, ValueError) as exc:
        raise AssociationError("Recognition date must use YYYY-MM-DD") from exc
    source_path = normalize_relative_path(source_relative_path)
    normalized_classifications: dict[str, str | None] = {}
    conflicting_classifications: set[str] = set()
    for raw_key, value in classifications.items():
        key = str(raw_key).strip().casefold()
        if not key or "/" in key or "\\" in key or PurePosixPath(key).suffix:
            issues_key = key or "<empty>"
            conflicting_classifications.add(issues_key)
            continue
        if key in normalized_classifications and normalized_classifications[key] != value:
            conflicting_classifications.add(key)
        else:
            normalized_classifications[key] = value

    image_groups: dict[str, list[ArtifactRef]] = defaultdict(list)
    json_groups: dict[str, list[ArtifactRef]] = defaultdict(list)
    issues: list[AssociationIssue] = []
    for bad_key in sorted(conflicting_classifications):
        issues.append(AssociationIssue("CLASSIFICATION_METADATA_INVALID",
            f"Classification metadata key is invalid or duplicated: {bad_key}"))

    def add_files(files: Iterable[str], extensions: set[str], target: dict[str, list[ArtifactRef]]) -> None:
        for raw in files:
            try:
                item = _artifact(raw, extensions)
            except AssociationError as exc:
                issues.append(AssociationIssue("INVALID_ARTIFACT_PATH_OR_TYPE", str(exc), str(raw)))
                continue
            if extensions == JSON_EXTS and PurePosixPath(item.relative_path).name.casefold() == "standard_fields.json":
                continue
            target[item.key].append(item)

    add_files(images, IMAGE_EXTS, image_groups)
    add_files(json_files, JSON_EXTS, json_groups)

    source_name = PurePosixPath(source_path).name
    for unused_key in sorted(set(normalized_classifications) - (set(image_groups) | set(json_groups))):
        issues.append(AssociationIssue("CLASSIFICATION_WITHOUT_IMAGE",
            f"Classification metadata has no matching PREPROCESSED image: {unused_key}"))

    duplicate_keys = set()
    for key, items in image_groups.items():
        if len(items) > 1:
            duplicate_keys.add(key)
            issues.append(AssociationIssue("DUPLICATE_PREPROCESSED_IMAGE",
                "Multiple PREPROCESSED images share the same filename stem within one source file",
                items[0].relative_path))
    for key, items in json_groups.items():
        if len(items) > 1:
            duplicate_keys.add(key)
            issues.append(AssociationIssue("DUPLICATE_RESULT_JSON",
                "Multiple RESULT JSON files share the same filename stem within one source file",
                items[0].relative_path))

    result: list[BillAssociation] = []
    for key in sorted(set(image_groups) | set(json_groups)):
        images_for_key = image_groups.get(key, [])
        if key in duplicate_keys:
            continue
        identity = images_for_key[0] if images_for_key else json_groups[key][0]
        try:
            parse_processed_stem(identity.stem, source_name)
        except AssociationError as exc:
            if not images_for_key:
                issues.append(AssociationIssue("ORPHAN_RESULT_JSON",
                    "RESULT JSON filename does not match the uploaded source file", identity.relative_path))
            else:
                issues.append(AssociationIssue("INVALID_PROCESSED_FILENAME", str(exc), identity.relative_path))
            continue

        classification_key = identity.stem.casefold()
        if classification_errors and classification_key in classification_errors:
            state, bill_type = "UNKNOWN", None
            codes = [classification_errors[classification_key][0]]
            error_messages = [classification_errors[classification_key][1]]
        elif (classification_key in conflicting_classifications
                or classification_key not in normalized_classifications):
            state, bill_type = "UNKNOWN", None
            codes = ["CLASSIFICATION_UNKNOWN"]
            error_messages = []
        else:
            bill_type = normalized_classifications[classification_key]
            if bill_type is None:
                state, codes, error_messages = "UNCLASSIFIED", [], []
            elif isinstance(bill_type, str) and bill_type.strip():
                state, bill_type, codes, error_messages = "CLASSIFIED", bill_type.strip(), [], []
            else:
                state, bill_type, codes, error_messages = "UNKNOWN", None, ["CLASSIFICATION_UNKNOWN"], []

        json_items = json_groups.get(key, [])
        json_path = json_items[0].relative_path if len(json_items) == 1 else None
        if state == "CLASSIFIED" and json_path is None:
            codes.append("CLASSIFIED_JSON_MISSING")
        elif state == "UNCLASSIFIED" and json_path is not None:
            codes.append("UNCLASSIFIED_WITH_JSON")

        result.append(BillAssociation(
            association_key=association_key(recognition_date, source_path, identity.relative_path),
            stem=identity.stem,
            classification_state=state,
            bill_type=bill_type,
            image_paths=tuple(image.relative_path for image in images_for_key),
            json_path=json_path,
            exception_codes=tuple(codes),
            exception_messages=tuple(error_messages),
        ))

    if not image_groups and not json_groups:
        issues.append(AssociationIssue("NO_EXPORTED_ARTIFACTS",
            "No PREPROCESSED images or RESULT JSON were found for this recognition item"))
    return AssociationResult(tuple(result), tuple(issues))


def _safe_workspace_file(workspace: str, relative_path: str):
    from pathlib import Path
    root = Path(workspace).resolve()
    normalized = normalize_relative_path(relative_path)
    candidate = root.joinpath(*PurePosixPath(normalized).parts)
    current = root
    for part in PurePosixPath(normalized).parts:
        current = current / part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise AssociationError("Artifact path contains a symlink or junction")
    resolved = candidate.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise AssociationError("Artifact is missing or outside the C workspace")
    digest = hashlib.sha256()
    size = 0
    with resolved.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return normalized, digest.hexdigest(), size


def persist_associations(db: Session, *, item_id: str, workspace: str,
                         result: AssociationResult, is_mock: bool = False) -> dict:
    """Persist bill records, immutable artifact references and deduplicated exceptions."""
    item = db.get(RecognitionItem, item_id)
    if item is None:
        raise AssociationError("Recognition item not found")
    source = db.get(SourceFile, item.source_file_id)
    if source is None:
        raise AssociationError("Recognition item source file not found")

    expected_prefix = "|".join((
        item.recognition_date,
        normalize_relative_path(source.relative_path).casefold(),
    )) + "|"
    for association in result.bills:
        expected_key = expected_prefix + association.stem.casefold()
        if association.association_key != expected_key:
            raise AssociationError(
                "Association result does not belong to this recognition date/source file"
            )

    created = 0
    artifact_count = 0
    exception_count = 0
    active_codes: set[tuple[str | None, str]] = set()

    def record_exception(code: str, message: str, bill_id: str | None = None) -> None:
        nonlocal exception_count
        active_codes.add((bill_id, code))
        existing = db.scalar(select(RecognitionException).where(
            RecognitionException.item_id == item.id,
            RecognitionException.bill_id == bill_id,
            RecognitionException.code == code,
            RecognitionException.stage == _ASSOCIATION_STAGE,
            RecognitionException.status == "OPEN",
        ))
        if existing is None:
            db.add(RecognitionException(
                task_id=item.task_id, item_id=item.id, bill_id=bill_id,
                code=code, stage=_ASSOCIATION_STAGE, message=message[:400], status="OPEN",
            ))
            exception_count += 1

    for issue in result.issues:
        record_exception(issue.code, f"{issue.message}: {issue.relative_path or ''}")

    for association in result.bills:
        existing_bill = db.scalar(select(Bill).where(
            Bill.item_id == item.id, Bill.stem == association.stem
        ))
        bill = existing_bill
        if bill is None:
            bill = Bill(
                item_id=item.id, stem=association.stem, bill_type=association.bill_type,
                classification_state=association.classification_state,
                annotation_state=("NOT_REQUIRED" if association.classification_state == "UNCLASSIFIED" else "UNANNOTATED"),
                ready=int(association.classification_state == "CLASSIFIED" and association.json_path is not None),
                is_mock=int(is_mock),
            )
            db.add(bill)
            db.flush()
            created += 1
        elif (bill.classification_state != association.classification_state
              or bill.bill_type != association.bill_type):
            record_exception("CLASSIFICATION_CONFLICT",
                "Re-import classification differs from the existing bill; existing record was not overwritten",
                bill.id)
            continue

        for index, code in enumerate(association.exception_codes):
            message = (association.exception_messages[index]
                       if index < len(association.exception_messages)
                       else f"{code}: {association.stem}")
            record_exception(code, message, bill.id)

        files = [(path, "PREPROCESSED_IMAGE") for path in association.image_paths]
        if association.json_path:
            files.append((association.json_path, "RESULT_JSON"))
        linked_kinds: set[str] = set()
        artifact_invalid = False
        for relative_path, kind in files:
            try:
                normalized, digest, size = _safe_workspace_file(workspace, relative_path)
            except (OSError, AssociationError) as exc:
                artifact_invalid = True
                record_exception("ARTIFACT_FILE_INVALID", f"{kind}: {exc}", bill.id)
                continue
            if kind == "RESULT_JSON":
                json_file = Path(workspace).joinpath(
                    *PurePosixPath(normalized).parts
                )
                try:
                    with json_file.open("r", encoding="utf-8-sig") as stream:
                        json.load(stream)
                except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                    artifact_invalid = True
                    record_exception("JSON_PARSE_INVALID",
                        f"RESULT_JSON is not valid UTF-8 JSON: {type(exc).__name__}", bill.id)
                    continue
            artifact = db.scalar(select(BillArtifactFile).where(
                BillArtifactFile.bill_id == bill.id,
                BillArtifactFile.kind == kind,
                BillArtifactFile.relative_path == normalized,
            ))
            if artifact is None:
                conflict = db.scalar(select(BillArtifactFile).where(
                    BillArtifactFile.kind == kind,
                    BillArtifactFile.relative_path == normalized,
                ))
                if conflict is not None:
                    artifact_invalid = True
                    record_exception("ARTIFACT_PATH_ALREADY_LINKED",
                        f"{kind} path is already linked to another bill: {normalized}", bill.id)
                    continue
                db.add(BillArtifactFile(
                    bill_id=bill.id, kind=kind, relative_path=normalized,
                    sha256=digest, size=size,
                ))
                artifact_count += 1
                linked_kinds.add(kind)
            elif artifact.sha256 != digest or artifact.size != size:
                artifact_invalid = True
                record_exception("ARTIFACT_CONTENT_CHANGED",
                    f"Immutable artifact changed after first association: {normalized}", bill.id)
            else:
                linked_kinds.add(kind)
        # A classified bill can be annotated with a verified immutable RESULT JSON
        # even when PREPROCESSED export is unavailable. Any present artifact must
        # still pass its integrity checks. UNKNOWN/UNCLASSIFIED remain non-editable.
        bill.ready = int(
            association.classification_state == "CLASSIFIED"
            and "RESULT_JSON" in linked_kinds
            and not artifact_invalid
            and not association.exception_codes
        )

    # Resolve prior association exceptions that are no longer present in this fresh reconciliation.
    open_rows = list(db.scalars(select(RecognitionException).where(
        RecognitionException.item_id == item.id,
        RecognitionException.stage == _ASSOCIATION_STAGE,
        RecognitionException.status == "OPEN",
    )))
    for row in open_rows:
        if (row.bill_id, row.code) not in active_codes:
            row.status = "RESOLVED"

    db.commit()
    return {"bills_created": created, "artifacts_linked": artifact_count,
            "exceptions_opened": exception_count, "bill_count": len(result.bills),
            "issue_count": len(result.issues)}
