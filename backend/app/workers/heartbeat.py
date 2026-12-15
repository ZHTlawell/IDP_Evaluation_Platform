"""Best-effort local scheduler progress marker; no business data."""
import json
import os
import time
from app.core.settings import WORKSPACE
from app.core.logging_config import emit_event

_failed_roles: set[str] = set()
_RETRY_DELAYS = (0.05, 0.15, 0.3)


def mark(role: str, state: str) -> None:
    if role not in ("worker", "live"):
        raise ValueError("Unknown worker role")
    directory = WORKSPACE / "recovery"
    pid = os.getpid()
    target = directory / f"heartbeat-{role}-{pid}.json"
    temp = target.with_suffix(".tmp")
    for attempt in range(len(_RETRY_DELAYS) + 1):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            temp.write_text(json.dumps({"pid": pid, "role": role, "state": state,
                                        "timestamp": time.time()}), encoding="utf-8")
            os.replace(temp, target)
        except OSError as exc:
            if attempt < len(_RETRY_DELAYS):
                time.sleep(_RETRY_DELAYS[attempt])
                continue
            if role not in _failed_roles:
                _failed_roles.add(role)
                emit_event("worker", "heartbeat_write_failed", level="ERROR",
                           stage=role, status="FAILED",
                           error_code="HEARTBEAT_IO_ERROR", exception=exc)
            return
        if role in _failed_roles:
            _failed_roles.remove(role)
            emit_event("worker", "heartbeat_write_recovered", stage=role,
                       status="SUCCEEDED")
        return
