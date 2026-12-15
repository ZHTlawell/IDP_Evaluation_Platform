"""Read-only, bounded view of locally generated sanitized audit JSONL files."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re

from app.core.logging_config import (
    _directory, _no_reparse_ancestors, MODULES, LEVELS, EVENT_NAME,
    IDENTIFIER, ERROR_CODE, STATES, FIELDS
)

_FILENAME = re.compile(r"events-[0-9]+-[a-f0-9]{12}\.jsonl(\.[1-5])?")
_MAX_FILES = 80
_MAX_LINES_PER_FILE = 300
_MAX_BYTES_PER_FILE = 256 * 1024
_MAX_EVENTS = 8000


def _validated(item: object) -> dict | None:
    if not isinstance(item, dict):
        return None
    if item.get("module") not in MODULES or item.get("level") not in LEVELS:
        return None
    event = item.get("event")
    if not isinstance(event, str) or not EVENT_NAME.fullmatch(event):
        return None
    timestamp = item.get("timestamp")
    try:
        if not isinstance(timestamp, str) or len(timestamp) > 40:
            return None
        moment = datetime.fromisoformat(timestamp)
        if moment.tzinfo is None:
            return None
    except (ValueError, TypeError):
        return None
    result = {k: item[k] for k in ("timestamp", "level", "module", "event")}
    if type(item.get("process_id")) is int and 1 <= item["process_id"] <= 999999999:
        result["process_id"] = item["process_id"]
    kind = item.get("exception_type")
    if isinstance(kind, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", kind):
        result["exception_type"] = kind
    frames = item.get("stack")
    if isinstance(frames, list) and len(frames) <= 6:
        safe_frames = []
        for frame in frames:
            if not isinstance(frame, dict):
                continue
            source = frame.get("source")
            line = frame.get("line")
            function = frame.get("function")
            if (isinstance(source, str) and len(source) <= 160 and
                    re.fullmatch(r"[A-Za-z0-9_./-]+", source) and
                    type(line) is int and 1 <= line <= 10000000 and
                    isinstance(function, str) and re.fullmatch(r"[A-Za-z0-9_<>]{1,80}", function)):
                safe_frames.append({"source": source, "line": line, "function": function})
        if safe_frames:
            result["stack"] = safe_frames
            result["source"] = safe_frames[-1]["source"]
            result["line_number"] = safe_frames[-1]["line"]
    for k in FIELDS:
        value = item.get(k)
        if k in ("duration_ms", "file_count") and type(value) is int and 0 <= value <= 10**9:
            result[k] = value
        elif k == "http_status" and type(value) is int and 100 <= value <= 599:
            result[k] = value
        elif k == "error_code" and isinstance(value, str) and ERROR_CODE.fullmatch(value):
            result[k] = value
        elif k == "status" and isinstance(value, str) and value in STATES:
            result[k] = value
        elif k in ("stage", "operation") and isinstance(value, str) and EVENT_NAME.fullmatch(value):
            result[k] = value
        elif k in ("task_id", "batch_id", "slot_id", "bill_id", "run_id", "dataset_id", "trace_id") and isinstance(value, str) and IDENTIFIER.fullmatch(value):
            result[k] = value
    return result


def _tail(path: Path) -> tuple[list[dict], bool]:
    """Return bounded, validated tail and whether any earlier lines were skipped."""
    with path.open("rb") as stream:
        end = stream.seek(0, 2)
        start = max(0, end - _MAX_BYTES_PER_FILE)
        stream.seek(start)
        raw = stream.read(_MAX_BYTES_PER_FILE)
    if start:
        pos = raw.find(b"\n")
        raw = raw[pos + 1:] if pos >= 0 else b""
    lines = raw.splitlines()
    clipped = bool(start) or len(lines) > _MAX_LINES_PER_FILE
    output = []
    for line in lines[-_MAX_LINES_PER_FILE:]:
        if len(line) > 4096:
            continue
        try:
            safe = _validated(json.loads(line.decode("utf-8")))
            if safe is not None:
                output.append(safe)
        except (UnicodeError, ValueError, TypeError):
            continue
    return output, clipped


def read_events(*, module: str | None = None, level: str | None = None,
                task_id: str | None = None, batch_id: str | None = None,
                bill_id: str | None = None, run_id: str | None = None,
                dataset_id: str | None = None, error_code: str | None = None,
                operation: str | None = None,
                trace_id: str | None = None, event: str | None = None,
                since: str | None = None, until: str | None = None,
                page: int = 1, page_size: int = 10) -> dict:
    if page < 1 or page_size < 1 or page_size > 1000:
        raise ValueError("Invalid pagination")
    if module and module not in MODULES or level and level not in LEVELS:
        raise ValueError("Invalid log filter")
    for value in (task_id, batch_id, bill_id, run_id, dataset_id, trace_id):
        if value and not IDENTIFIER.fullmatch(value):
            raise ValueError("Invalid identifier")
    if error_code and not ERROR_CODE.fullmatch(error_code):
        raise ValueError("Invalid error code")
    if event and not EVENT_NAME.fullmatch(event):
        raise ValueError("Invalid event filter")
    if operation and not EVENT_NAME.fullmatch(operation):
        raise ValueError("Invalid operation filter")
    try:
        after = datetime.fromisoformat(since) if since else None
        before = datetime.fromisoformat(until) if until else None
        if after and after.tzinfo is None or before and before.tzinfo is None:
            raise ValueError("Timezone required")
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid datetime filter") from None
    folder = _directory()
    if not folder.is_dir() or not _no_reparse_ancestors(folder):
        return {"items": [], "total": 0, "page": page, "page_size": page_size, "truncated": False}
    paths = []
    for p in folder.iterdir():
        if _FILENAME.fullmatch(p.name) and p.is_file() and not p.is_symlink():
            paths.append(p)
    def last_modified(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0
    paths.sort(key=last_modified, reverse=True)
    truncated = len(paths) > _MAX_FILES
    rows = []
    for p in paths[:_MAX_FILES]:
        try:
            items, clipped = _tail(p)
            truncated = truncated or clipped
            for item in items:
                if module and item["module"] != module or level and item["level"] != level:
                    continue
                if task_id and item.get("task_id") != task_id:
                    continue
                if batch_id and item.get("batch_id") != batch_id:
                    continue
                if trace_id and item.get("trace_id") != trace_id:
                    continue
                if bill_id and item.get("bill_id") != bill_id:
                    continue
                if run_id and item.get("run_id") != run_id:
                    continue
                if dataset_id and item.get("dataset_id") != dataset_id:
                    continue
                if error_code and item.get("error_code") != error_code:
                    continue
                if event and item["event"] != event:
                    continue
                if operation and item.get("operation") != operation:
                    continue
                moment = datetime.fromisoformat(item["timestamp"])
                if after and moment < after or before and moment > before:
                    continue
                rows.append(item)
                if len(rows) >= _MAX_EVENTS:
                    truncated = True
                    break
        except OSError:
            continue
        if len(rows) >= _MAX_EVENTS:
            break
    rows.sort(key=lambda r: r["timestamp"], reverse=True)
    start = (page - 1) * page_size
    return {"items": rows[start:start + page_size], "total": len(rows),
            "page": page, "page_size": page_size, "truncated": truncated}
