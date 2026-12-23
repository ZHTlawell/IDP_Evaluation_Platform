"""Read-only dataset overview, scoped by dataset and recognition date.

All metrics come from persisted local C-platform records. No file I/O or IDP calls.
"""
from __future__ import annotations

import json
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.models.phase2 import (
    Dataset, SourceFile, RecognitionTask, RecognitionItem, Bill,
    RecognitionException, EvaluationRun,
)


def dataset_overview(db: Session, dataset_id: str) -> dict | None:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        return None
    source_count = db.scalar(select(func.count(SourceFile.id)).where(SourceFile.dataset_id == dataset_id)) or 0
    task_count = db.scalar(select(func.count(RecognitionTask.id)).where(RecognitionTask.dataset_id == dataset_id)) or 0
    rows = db.execute(
        select(RecognitionItem.recognition_date, Bill.id, Bill.annotation_state,
               Bill.ready, RecognitionItem.status)
        .select_from(RecognitionItem)
        .outerjoin(Bill, Bill.item_id == RecognitionItem.id)
        .join(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .where(SourceFile.dataset_id == dataset_id)
    ).all()
    dates = sorted(set(db.scalars(
        select(RecognitionTask.recognition_date).where(RecognitionTask.dataset_id == dataset_id)
    )), reverse=True)
    # Include imported bill dates, even if a legacy task was removed.
    dates = sorted(set(dates) | {row[0] for row in rows}, reverse=True)
    version_data = {day: {"recognition_date": day, "bill_count": 0,
                          "annotated": 0, "unannotated": 0, "not_required": 0,
                          "ready_bills": 0, "exceptions": 0, "report_count": 0} for day in dates}
    bill_ids_by_date: dict[str, set[str]] = {day: set() for day in dates}
    for day, bill_id, annotation_state, ready, _ in rows:
        if bill_id is None:
            continue
        bill_ids_by_date[day].add(bill_id)
        stats = version_data[day]
        stats["bill_count"] += 1
        if ready:
            stats["ready_bills"] += 1
        if annotation_state == "ANNOTATED":
            stats["annotated"] += 1
        elif annotation_state == "UNANNOTATED":
            stats["unannotated"] += 1
        elif annotation_state == "NOT_REQUIRED":
            stats["not_required"] += 1
    for day, ids in bill_ids_by_date.items():
        if ids:
            version_data[day]["exceptions"] = db.scalar(
                select(func.count(func.distinct(RecognitionException.bill_id))).where(
                    RecognitionException.bill_id.in_(ids), RecognitionException.status == "OPEN"
                )
            ) or 0
    # Count only runs safely attributed to this dataset and recognition date.
    for report in list_dataset_reports(db, dataset_id)["items"]:
        day = report["recognition_date"]
        if day in version_data:
            version_data[day]["report_count"] += 1
    return {
        "dataset_id": dataset_id, "source_files": source_count, "task_count": task_count,
        "versions": [version_data[day] for day in dates],
        "report_scope_note": "Dataset-scoped and exclusively bill-scoped reports count; global date-wide runs do not.",
    }

def list_dataset_reports(db: Session, dataset_id: str, recognition_date: str | None = None) -> dict | None:
    """Attribute runs by explicit dataset scope or exclusively scoped bill IDs."""
    if db.get(Dataset, dataset_id) is None:
        return None
    bill_rows = db.execute(
        select(Bill.id, RecognitionItem.recognition_date)
        .join(RecognitionItem, Bill.item_id == RecognitionItem.id)
        .join(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .where(SourceFile.dataset_id == dataset_id)
    ).all()
    bill_sets: dict[str, set[str]] = {}
    for bill_id, day in bill_rows:
        bill_sets.setdefault(day, set()).add(bill_id)
    query = select(EvaluationRun).where(EvaluationRun.deleted_at.is_(None)).order_by(EvaluationRun.created_at.desc())
    if recognition_date:
        query = query.where(EvaluationRun.recognition_date == recognition_date)
    items = []
    for run in db.scalars(query):
        try:
            scope = json.loads(run.scope_json)
        except (ValueError, TypeError):
            continue
        if not isinstance(scope, dict):
            continue
        if scope.get("recognition_date", run.recognition_date) != run.recognition_date:
            continue
        selected = scope.get("dataset_id")
        raw_ids = scope.get("bill_ids")
        known_ids = bill_sets.get(run.recognition_date, set())
        if selected is not None and selected != dataset_id:
            continue
        valid_ids = (isinstance(raw_ids, list) and bool(raw_ids)
                     and all(isinstance(x, str) for x in raw_ids)
                     and len(raw_ids) == len(set(raw_ids))
                     and set(raw_ids).issubset(known_ids))
        if selected == dataset_id:
            # An explicitly scoped dataset-wide run has bill_ids=None.
            if raw_ids is not None and not valid_ids:
                continue
            if run.recognition_date not in bill_sets:
                continue
        elif not valid_ids:
            # Globally scoped date-wide runs are never attributed.
            continue
        if isinstance(raw_ids, list):
            count = len(raw_ids)
        else:
            # For dataset-wide snapshots use the immutable evaluated/excluded
            # bill identities, not the current contents of the dataset.
            try:
                result = json.loads(run.result_json)
                referenced = [item.get("bill_id") for item in
                              result.get("bills", []) + result.get("exclusions", [])]
            except (ValueError, TypeError, AttributeError):
                continue
            if not referenced or any(not isinstance(x, str) or x not in known_ids
                                     for x in referenced):
                continue
            count = len(set(referenced))
        items.append({
            "run_id": run.id, "recognition_date": run.recognition_date,
            "status": run.status, "rule_version": run.rule_version,
            "created_at": run.created_at, "bill_count": count,
        })
    return {"dataset_id": dataset_id, "items": items, "total": len(items),
            "scope_policy": "DATASET_OR_EXCLUSIVE_BILL_IDS"}
