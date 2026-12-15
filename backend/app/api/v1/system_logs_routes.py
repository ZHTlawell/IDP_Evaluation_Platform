"""Local-only, read-only Phase 13 structured event diagnostics."""
from __future__ import annotations

import csv
from io import StringIO

from fastapi import APIRouter, HTTPException, Query, Request, Response as FastAPIResponse
from fastapi.responses import Response

from app.core.audit_reader import read_events

router = APIRouter(prefix="/api/v1/system/logs", tags=["Phase 13 diagnostics"])


def _local_only(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "testclient"):
        raise HTTPException(403, "Local diagnostics only")
    origin = request.headers.get("origin", "")
    if origin:
        from urllib.parse import urlsplit
        url = urlsplit(origin)
        if url.scheme not in {"http", "https"} or url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise HTTPException(403, "Local diagnostics origin required")


def _load(module, level, task_id, batch_id, trace_id, event, since, until, page, page_size,
          bill_id=None, run_id=None, dataset_id=None, error_code=None, operation=None):
    try:
        return read_events(module=module, level=level, task_id=task_id,
                           batch_id=batch_id, trace_id=trace_id, event=event,
                           bill_id=bill_id, run_id=run_id, dataset_id=dataset_id,
                           error_code=error_code, operation=operation,
                           since=since, until=until, page=page, page_size=page_size)
    except ValueError:
        raise HTTPException(422, "Invalid log query") from None


@router.get("")
def list_logs(
    request: Request, response: FastAPIResponse,
    module: str | None = None, level: str | None = None,
    task_id: str | None = None, batch_id: str | None = None,
    trace_id: str | None = None, event: str | None = None,
    bill_id: str | None = None, run_id: str | None = None,
    dataset_id: str | None = None, error_code: str | None = None,
    operation: str | None = None,
    since: str | None = None, until: str | None = None,
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=10, ge=1, le=50),
):
    _local_only(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return {"data": _load(module, level, task_id, batch_id, trace_id,
                          event, since, until, page, page_size,
                          bill_id, run_id, dataset_id, error_code, operation)}


@router.get("/export")
def export_logs(
    request: Request, module: str | None = None, level: str | None = None,
    task_id: str | None = None, batch_id: str | None = None,
    trace_id: str | None = None, event: str | None = None,
    bill_id: str | None = None, run_id: str | None = None,
    dataset_id: str | None = None, error_code: str | None = None,
    operation: str | None = None,
    since: str | None = None, until: str | None = None,
):
    _local_only(request)
    result = _load(module, level, task_id, batch_id, trace_id, event,
                   since, until, 1, 1000, bill_id, run_id, dataset_id, error_code, operation)
    rows = result["items"]
    columns = ("timestamp", "level", "module", "event", "process_id", "trace_id",
               "task_id", "batch_id", "slot_id", "bill_id", "run_id", "dataset_id",
               "stage", "operation", "status", "error_code", "exception_type", "source", "line_number",
               "http_status", "duration_ms", "file_count")
    text = StringIO()
    writer = csv.DictWriter(text, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    # Only prevalidated, allowlisted values; no raw exception messages or URLs.
    for item in rows:
        writer.writerow(item)
    return Response(text.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="platform-events.csv"',
                             "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                             "X-Log-Export-Truncated": "true" if result["total"] > len(rows) or result["truncated"] else "false"})
