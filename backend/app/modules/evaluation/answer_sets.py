"""Immutable, reusable answer-directory snapshots; all file IO is workspace-local."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from pathlib import PurePosixPath
from uuid import UUID, uuid4
import hashlib
import json

from sqlalchemy import func, select
from app.models.phase2 import Bill, BillAnnotation, BillArtifactFile, Dataset, RecognitionException, RecognitionItem, SourceFile
from app.modules.evaluation import service as ev
from app.modules.evaluation.engine import _field_map, _table_map, normalize_value, EvaluationError, evaluate_json


def _folder(path):
    if not path:
        return ""
    return ev.annotation_service._normalize_relative(path).rstrip("/")


def recognition_dates(db, dataset_id, folder_path=""):
    folder = _folder(folder_path)
    if db.get(Dataset, dataset_id) is None:
        raise ev.EvaluationServiceError("Dataset not found", 404)
    query = (select(RecognitionItem.recognition_date, func.count(Bill.id))
             .select_from(Bill).join(RecognitionItem, Bill.item_id == RecognitionItem.id)
             .join(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
             .where(SourceFile.dataset_id == dataset_id))
    if folder:
        escaped = folder.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        query = query.where(func.replace(SourceFile.relative_path, "\\", "/").like(escaped + "/%", escape="!"))
    rows = db.execute(query.group_by(RecognitionItem.recognition_date)
                      .order_by(RecognitionItem.recognition_date.desc())).all()
    return {"items": [{"recognition_date": day, "total": count} for day, count in rows]}


def scoped_rows(db, recognition_date, dataset_id, folder_path="", bill_ids=None, bill_types=None):
    try:
        if len(recognition_date) != 10:
            raise ValueError
        date.fromisoformat(recognition_date)
    except ValueError as exc:
        raise ev.EvaluationServiceError("recognition_date must use YYYY-MM-DD") from exc
    folder = _folder(folder_path)
    rows = ev._bill_rows(db, recognition_date, bill_ids)
    return [r for r in rows if r[2].dataset_id == dataset_id
            and (not folder or r[2].relative_path.replace("\\", "/").startswith(folder + "/"))
            and (bill_types is None or r[0].bill_type in bill_types)]


def _key(source, bill):
    return (source.relative_path.replace("\\", "/"), bill.stem)


def _entry_key(entry):
    return (entry["source_relative_path"], entry["stem"])


def _safe_root():
    root = ev.WORKSPACE.resolve()
    directory = root / "answer_sets"
    if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
        raise ev.EvaluationServiceError("Answer-set directory is unsafe", 403)
    return directory


def _manifest(set_id):
    try:
        ident = str(UUID(str(set_id)))
    except ValueError as exc:
        raise ev.EvaluationServiceError("Invalid answer-set ID") from exc
    path = ev._workspace_file(f"answer_sets/{ident}/manifest.json")
    raw = path.read_bytes()
    try:
        result = json.loads(raw)
        if result["id"] != ident or result["schema"] != 1 or not isinstance(result["entries"], list):
            raise ValueError("invalid manifest")
    except (ValueError, KeyError, TypeError) as exc:
        raise ev.EvaluationServiceError("Answer-set manifest invalid", 409) from exc
    return result, hashlib.sha256(raw).hexdigest()


def _detached_path():
    return ev.WORKSPACE / "answer_sets" / ".detached.json"


def _detached_ids():
    path = _detached_path()
    if not path.exists():
        return set()
    # Never follow an untrusted link or leave the local workspace.
    validated = ev._workspace_file("answer_sets/.detached.json")
    try:
        data = json.loads(validated.read_text(encoding="utf-8"))
        if not isinstance(data, list) or any(not isinstance(value, str) for value in data):
            raise ValueError("invalid detached index")
        return set(data)
    except (ValueError, OSError) as exc:
        raise ev.EvaluationServiceError("Answer-set association index invalid", 409) from exc


def detach_set(set_id):
    """Remove only the platform association, never the manifest or answer JSON."""
    manifest, _ = _manifest(set_id)
    ident = manifest["id"]
    detached = _detached_ids()
    if ident in detached:
        raise ev.EvaluationServiceError("Answer-set association already removed", 404)
    detached.add(ident)
    ev._atomic_write(_detached_path(), ev._json_bytes(sorted(detached)))
    return {"id": ident, "detached": True, "files_preserved": True}


def restore_set(set_id):
    """Re-register an existing answer set without rewriting its files."""
    manifest, _ = _manifest(set_id)
    ident = manifest["id"]
    detached = _detached_ids()
    if ident not in detached:
        raise ev.EvaluationServiceError("Answer-set association is already active", 409)
    detached.remove(ident)
    ev._atomic_write(_detached_path(), ev._json_bytes(sorted(detached)))
    return {"id": ident, "restored": True, "files_preserved": True}


def list_sets(*, include_detached=False):
    root = _safe_root()
    if not root.exists():
        return {"items": []}
    items = []
    detached = _detached_ids()
    for directory in root.iterdir():
        if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
            continue
        if not directory.is_dir() or not (directory / "manifest.json").is_file():
            continue
        is_detached = directory.name in detached
        if is_detached and not include_detached:
            continue
        manifest, digest = _manifest(directory.name)
        items.append({**_public(manifest, digest), "detached": is_detached})
    return {"items": sorted(items, key=lambda x: x["created_at"], reverse=True)}


def _public(manifest, digest):
    return {k: manifest[k] for k in ("id", "name", "dataset_id", "dataset_name",
                                    "recognition_date", "folder_path", "created_at",
                                    "total", "skipped")} | {
        "manifest_sha256": digest, "directory": f"answer_sets/{manifest['id']}"
    }


def create_set(db, *, name, dataset_id, recognition_date, folder_path=""):
    name = name.strip()
    if not name:
        raise ev.EvaluationServiceError("Answer-set name must not be blank")
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise ev.EvaluationServiceError("Dataset not found", 404)
    rows = scoped_rows(db, recognition_date, dataset_id, folder_path)
    ident = str(uuid4())
    entries, skipped, payloads = [], [], []
    families = {}
    for bill, item, source in rows:
        families.setdefault(source.relative_path.replace("\\", "/"), []).append(bill.stem)
    for bill, item, source in rows:
        if bill.classification_state != "CLASSIFIED" or not bill.ready:
            skipped.append({"stem": bill.stem, "reason": "账票未就绪或未分类"})
            continue
        annotation = db.scalar(select(BillAnnotation).where(BillAnnotation.bill_id == bill.id))
        artifact = db.scalar(select(BillArtifactFile).where(
            BillArtifactFile.bill_id == bill.id, BillArtifactFile.kind == "RESULT_JSON"))
        if annotation is None or artifact is None or bill.annotation_state != "ANNOTATED":
            skipped.append({"stem": bill.stem, "reason": "缺少已确认标准答案"})
            continue
        if db.scalar(select(RecognitionException.id).where(
                RecognitionException.bill_id == bill.id, RecognitionException.status == "OPEN")):
            skipped.append({"stem": bill.stem, "reason": "存在未关闭异常"})
            continue
        if annotation.source_sha256 != artifact.sha256:
            raise ev.EvaluationServiceError("Source answer association hash mismatch", 409)
        actual = ev._load_json(artifact.relative_path, artifact.sha256, "RESULT JSON")
        expected = ev._load_json(annotation.answer_relative_path, annotation.answer_sha256, "标准答案")
        relations = ev._validate_row_relations(db, bill.id, actual, expected)
        evaluate_json(actual, expected, relations)
        relative = f"answer_sets/{ident}/{bill.id}.json"
        payload = ev._workspace_file(annotation.answer_relative_path).read_bytes()
        if hashlib.sha256(payload).hexdigest() != annotation.answer_sha256:
            raise ev.EvaluationServiceError("Answer changed during snapshot", 409)
        payloads.append((relative, payload))
        entries.append({
            "source_relative_path": _key(source, bill)[0], "stem": bill.stem,
            "source_hash": item.source_hash, "bill_type": bill.bill_type,
            "baseline_bill_id": bill.id, "baseline_result_sha256": artifact.sha256,
            "answer_version": annotation.version, "answer_relative_path": relative,
            "answer_sha256": annotation.answer_sha256, "row_relations": relations,
            "family_stems": sorted(families[_key(source, bill)[0]]),
        })
    if not entries:
        raise ev.EvaluationServiceError("当前目录与日期没有可冻结的已确认标准答案", 409)
    keys = [_entry_key(e) for e in entries]
    if len(keys) != len(set(keys)):
        raise ev.EvaluationServiceError("Duplicate answer sample identity", 409)
    manifest = {"schema": 1, "id": ident, "name": name, "dataset_id": dataset_id,
                "dataset_name": dataset.name, "recognition_date": recognition_date,
                "folder_path": _folder(folder_path), "created_at": datetime.now(timezone.utc).isoformat(),
                "total": len(entries), "skipped": skipped, "entries": entries}
    root = _safe_root()
    root.mkdir(exist_ok=True)
    (root / ident).mkdir(exist_ok=False)
    for relative, payload in payloads:
        ev._atomic_write(ev.WORKSPACE / relative, payload)
    data = ev._json_bytes(manifest)
    ev._atomic_write(root / ident / "manifest.json", data)
    return _public(manifest, hashlib.sha256(data).hexdigest())


class RowReviewRequired(EvaluationError):
    def __init__(self, reviews):
        super().__init__("ROW_MAPPING_REVIEW_REQUIRED: " + ", ".join(r["table_key"] for r in reviews))
        self.reviews = reviews


def row_relations(actual, expected, manual=None):
    """Rebuild every relation for this RESULT; exact unique pairs or explicit human mapping."""
    a_tables, e_tables = _table_map(actual, "RESULT"), _table_map(expected, "answer")
    if set(a_tables) != set(e_tables):
        raise EvaluationError("TABLE_SCHEMA_MISMATCH")
    if set(_field_map(actual, "RESULT")) != set(_field_map(expected, "answer")):
        raise EvaluationError("FIELD_SCHEMA_MISMATCH")
    manual = manual or {}
    if not isinstance(manual, dict) or set(manual) - set(a_tables):
        raise EvaluationError("ROW_MAPPING_INVALID: unknown table")
    output, reviews = [], []
    for key in a_tables:
        a, e = a_tables[key]["rows"], e_tables[key]["rows"]
        schemas = {frozenset(k for k in r if k != "rowId") for r in a + e}
        if len(schemas) > 1:
            raise EvaluationError("TABLE_SCHEMA_MISMATCH: " + key)
        def signature(row):
            return tuple(sorted((str(k), normalize_value(v)) for k, v in row.items() if k != "rowId"))
        aa, ee = [signature(r) for r in a], [signature(r) for r in e]
        ca, ce = Counter(aa), Counter(ee)
        matched = {i: ee.index(sig) for i, sig in enumerate(aa) if ca[sig] == ce[sig] == 1}
        remaining_a = set(range(len(a))) - set(matched)
        remaining_e = set(range(len(e))) - set(matched.values())
        if key in manual:
            mapping = manual[key]
            if not isinstance(mapping, list) or len(mapping) != len(a):
                raise EvaluationError("ROW_MAPPING_INVALID: all source rows must be assigned for " + key)
            matched = {}
            for i, j in enumerate(mapping):
                if j is None:
                    continue
                if type(j) is not int or not 0 <= j < len(e) or j in matched.values():
                    raise EvaluationError("ROW_MAPPING_INVALID: invalid or duplicate answer index for " + key)
                matched[i] = j
            remaining_a = set(range(len(a))) - set(matched)
            remaining_e = set(range(len(e))) - set(matched.values())
        elif remaining_a and remaining_e:
            reviews.append({"table_key": key, "table_name": a_tables[key]["name"],
                "actual_rows": a, "answer_rows": e,
                "suggested": [matched.get(i, -1) for i in range(len(a))]})
            continue
        def relation(i, j, kind, status):
            return {"table_key": key, "row_key": f"{key}:{i}:{j}",
                    "row_kind": kind, "status": status, "source_row_index": i, "answer_row_index": j}
        output.extend(relation(i, j, "ORIGINAL", "ACTIVE") for i, j in sorted(matched.items()))
        output.extend(relation(i, None, "ORIGINAL", "DELETED") for i in sorted(remaining_a))
        output.extend(relation(None, j, "ADDED", "ACTIVE") for j in sorted(remaining_e))
    if reviews:
        raise RowReviewRequired(reviews)
    return output


def prepare(db, rows, answer_set_id, dataset_id, recognition_date, folder_path="", bill_types=None, manual_mappings=None):
    if str(answer_set_id) in _detached_ids():
        raise ev.EvaluationServiceError("Answer-set association has been removed", 404)
    manifest, digest = _manifest(answer_set_id)
    index = {_entry_key(e): e for e in manifest["entries"]}
    if len(index) != len(manifest["entries"]):
        raise ev.EvaluationServiceError("Duplicate answer-set identity", 409)
    # Inspect the entire source family even when the UI selected only a subset of bills.
    families = {}
    for bill, item, source in scoped_rows(db, recognition_date, dataset_id, folder_path):
        families.setdefault(_key(source, bill)[0], []).append(bill.stem)
    pairs, exclusions, used, row_reviews = {}, [], set(), []
    manual_mappings = manual_mappings or {}
    if not isinstance(manual_mappings, dict) or set(manual_mappings) - {bill.id for bill, _, _ in rows}:
        raise ev.EvaluationServiceError("Invalid manual row mapping scope")
    for bill, item, source in rows:
        entry = index.get(_key(source, bill))
        if entry:
            used.add(_entry_key(entry))
        reason = None
        if bill.classification_state != "CLASSIFIED" or not bill.ready:
            reason = "账票未就绪或未分类"
        elif db.scalar(select(RecognitionException.id).where(
                RecognitionException.bill_id == bill.id, RecognitionException.status == "OPEN")):
            reason = "存在未关闭异常"
        elif not entry:
            reason = "缺少匹配的标准答案"
        elif entry["source_hash"] != item.source_hash:
            reason = "源文件指纹不一致"
        elif entry["bill_type"] != bill.bill_type:
            reason = "账票类型不一致"
        elif entry["family_stems"] != sorted(families.get(_key(source, bill)[0], [])):
            reason = "逻辑账票分割结构变化，需人工确认"
        if not reason:
            try:
                artifact = db.scalar(select(BillArtifactFile).where(
                    BillArtifactFile.bill_id == bill.id, BillArtifactFile.kind == "RESULT_JSON"))
                if artifact is None:
                    raise EvaluationError("缺少识别 JSON")
                actual = ev._load_json(artifact.relative_path, artifact.sha256, "RESULT JSON")
                expected = ev._load_json(entry["answer_relative_path"], entry["answer_sha256"], "标准答案")
                manual = manual_mappings.get(bill.id)
                if manual is not None:
                    if not isinstance(manual, dict) or manual.get("source_sha256") != artifact.sha256 or manual.get("answer_sha256") != entry["answer_sha256"]:
                        raise EvaluationError("ROW_MAPPING_INVALID: data hash changed; re-confirm row mapping")
                    relations = row_relations(actual, expected, manual.get("tables"))
                elif artifact.sha256 == entry["baseline_result_sha256"]:
                    relations = entry["row_relations"]
                else:
                    relations = row_relations(actual, expected)
                evaluate_json(actual, expected, relations)
                pairs[bill.id] = (artifact, actual, expected, relations, entry)
            except RowReviewRequired as exc:
                reason = str(exc)
                row_reviews.append({"bill_id": bill.id, "stem": bill.stem,
                    "source_sha256": artifact.sha256, "answer_sha256": entry["answer_sha256"],
                    "tables": exc.reviews})
            except (ValueError, OSError) as exc:
                reason = str(exc)
        if reason:
            exclusions.append({"bill_id": bill.id, "stem": bill.stem, "bill_type": bill.bill_type,
                               "reason": reason})
    unused = [{"source_relative_path": e["source_relative_path"], "stem": e["stem"]}
              for k, e in index.items() if k not in used and (bill_types is None or e["bill_type"] in bill_types)]
    return pairs, {"answer_set": _public(manifest, digest), "candidate_bills": len(rows),
                   "matched": len(pairs), "excluded": len(exclusions),
                   "unmatched_answers": len(unused), "exclusions": exclusions, "unused_answers": unused,
                   "row_reviews": row_reviews}
