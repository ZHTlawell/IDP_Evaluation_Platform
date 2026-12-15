"""Phase 13: bounded, structured, local-only per-process audit events.

No arbitrary messages, exception strings, URLs, filenames, tokens or payloads
are accepted. API, worker and scheduler each write to their own JSONL file.
"""
from __future__ import annotations

import contextvars
from datetime import datetime, timezone, timedelta
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import traceback
import threading
from time import monotonic
from uuid import uuid4

from app.core.settings import WORKSPACE, ROOT, get_settings

MODULES = frozenset({"application", "api", "idp_api", "task", "worker",
                     "data_source", "annotation", "evaluation", "report", "error"})
LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
EVENT_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
ERROR_CODE = re.compile(r"^[A-Z0-9_]{1,40}$")
STATES = frozenset({"STARTED", "SUCCEEDED", "FAILED", "UNKNOWN", "BLOCKED",
                    "SKIPPED", "PAUSED", "RESUMED", "COMPLETED", "WAITING",
                    "REQUESTING", "UPLOADED", "UPLOAD_UNKNOWN", "VERIFIED"})
FIELDS = ("task_id", "batch_id", "slot_id", "bill_id", "run_id", "dataset_id",
          "trace_id", "stage", "operation", "status",
          "error_code", "duration_ms", "http_status", "file_count")
_TRACE = contextvars.ContextVar("audit_trace", default="")
_TASK = contextvars.ContextVar("audit_task", default="")
_BATCH = contextvars.ContextVar("audit_batch", default="")
_LOCK = threading.RLock()
_LOGGER = logging.getLogger("idp.audit")
_CONFIGURED = False
_ACTIVE_FOLDER: Path | None = None
_LAST_PURGE = 0.0

class EventFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(record.audit_event, ensure_ascii=False, separators=(",", ":"))

def _directory() -> Path:
    return WORKSPACE / "logs" / "events"

def _purge_old(folder: Path) -> None:
    """Deletion limited to our own local, non-symlink event files."""
    threshold = datetime.now(timezone.utc) - timedelta(days=get_settings().log_retention_days)
    for path in folder.glob("events-*.jsonl*"):
        if path.is_symlink() or not path.is_file():
            continue
        if not re.fullmatch(r"events-[0-9]+-[a-f0-9]{12}\.jsonl(\.[1-5])?", path.name):
            continue
        try:
            stamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            if stamp < threshold:
                path.unlink()
        except OSError:
            pass

def _no_reparse_ancestors(target: Path) -> bool:
    # Reject junctions or symlinks in the entire chain, not just events/.
    try:
        return all(not ancestor.is_symlink() and
                   not getattr(ancestor, "is_junction", lambda: False)()
                   for ancestor in (target, *target.parents))
    except OSError:
        return False


def configure_logging(level: str | None = None, *, folder: Path | None = None) -> None:
    global _CONFIGURED, _ACTIVE_FOLDER, _LAST_PURGE
    level = level or get_settings().log_level
    with _LOCK:
        logging.basicConfig(
            level=getattr(logging, level.upper(), logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
            handlers=[logging.StreamHandler()], force=True,
        )
        target = folder or _directory()
        # Check BEFORE mkdir: a linked workspace/logs parent could otherwise
        # redirect our new directory creation into customer X storage.
        if not _no_reparse_ancestors(target):
            raise ValueError("Audit path cannot contain a symlink or junction")
        if folder is None and not target.resolve().is_relative_to(WORKSPACE.resolve()):
            raise ValueError("Audit logs must remain in local workspace")
        target.mkdir(parents=True, exist_ok=True)
        _purge_old(target)
        for old in list(_LOGGER.handlers):
            _LOGGER.removeHandler(old)
            old.close()
        filename = f"events-{os.getpid()}-{uuid4().hex[:12]}.jsonl"
        handler = RotatingFileHandler(target / filename, mode="a",
                                      maxBytes=get_settings().log_max_mb*1024*1024,
                                      backupCount=5, encoding="utf-8")
        handler.setFormatter(EventFormatter())
        _LOGGER.addHandler(handler)
        _LOGGER.setLevel(getattr(logging, level.upper(), logging.INFO))
        _LOGGER.propagate = False
        _ACTIVE_FOLDER = target
        _LAST_PURGE = monotonic()
        _CONFIGURED = True

def set_trace(trace_id: str):
    return _TRACE.set(trace_id)

def reset_trace(token) -> None:
    _TRACE.reset(token)

def bind_task(task_id: str = "", batch_id: str = ""):
    return _TASK.set(task_id), _BATCH.set(batch_id)

def reset_task(tokens) -> None:
    _TASK.reset(tokens[0])
    _BATCH.reset(tokens[1])

def emit_event(module: str, event: str, *, level: str = "INFO", **data) -> None:
    """Best-effort telemetry must never alter transactions or upload states."""
    global _LAST_PURGE
    try:
        if module not in MODULES or level not in LEVELS or not EVENT_NAME.fullmatch(event):
            return
        current = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": level, "module": module, "event": event,
            "process_id": os.getpid(),
        }
        data = dict(data)
        error = data.pop("exception", None)
        if isinstance(error, BaseException):
            kind = type(error).__name__
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", kind):
                current["exception_type"] = kind
            frames = []
            source_root = (ROOT / "backend" / "app").resolve()
            for frame, line in traceback.walk_tb(error.__traceback__):
                try:
                    file = Path(frame.f_code.co_filename).resolve()
                    relative = file.relative_to(source_root).as_posix()
                    function = frame.f_code.co_name
                    if (len(relative) <= 160 and re.fullmatch(r"[A-Za-z0-9_./-]+", relative)
                            and re.fullmatch(r"[A-Za-z0-9_<>]{1,80}", function)):
                        frames.append({"source": relative, "line": int(line), "function": function})
                except (ValueError, OSError):
                    continue
            if frames:
                current["stack"] = frames[-6:]
                current["source"] = frames[-1]["source"]
                current["line_number"] = frames[-1]["line"]
        for key, default in (("trace_id", _TRACE.get()), ("task_id", _TASK.get()),
                             ("batch_id", _BATCH.get())):
            if not data.get(key) and default:
                data[key] = default
        for key in FIELDS:
            value = data.get(key)
            if value is None or value == "":
                continue
            if key in ("duration_ms", "file_count"):
                if type(value) is int and 0 <= value <= 10**9:
                    current[key] = value
            elif key == "http_status":
                if type(value) is int and 100 <= value <= 599:
                    current[key] = value
            elif key == "error_code":
                if type(value) is str and ERROR_CODE.fullmatch(value):
                    current[key] = value
            elif key == "status":
                if type(value) is str and value in STATES:
                    current[key] = value
            elif key in ("stage", "operation"):
                if type(value) is str and EVENT_NAME.fullmatch(value):
                    current[key] = value
            elif type(value) is str and IDENTIFIER.fullmatch(value):
                current[key] = value
        if not _CONFIGURED:
            with _LOCK:
                if not _CONFIGURED:
                    configure_logging()
        if monotonic() - _LAST_PURGE > 86400:
            with _LOCK:
                if monotonic() - _LAST_PURGE > 86400 and _ACTIVE_FOLDER is not None:
                    _purge_old(_ACTIVE_FOLDER)
                    _LAST_PURGE = monotonic()
        if not _LOGGER.isEnabledFor(getattr(logging, level)):
            return
        record = _LOGGER.makeRecord(_LOGGER.name, getattr(logging, level),
                                    __file__, 0, event, (), None)
        record.audit_event = current
        _LOGGER.handle(record)
    except (Exception):
        # Logging failure cannot change a business decision or retry a POST.
        return
