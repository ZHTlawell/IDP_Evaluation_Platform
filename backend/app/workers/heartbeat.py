"""Local scheduler progress marker; never contains task data or credentials."""
import json
import os
import time
from app.core.settings import WORKSPACE


def mark(role: str, state: str) -> None:
    if role not in ("worker", "live"):
        raise ValueError("Unknown worker role")
    directory = WORKSPACE / "recovery"
    directory.mkdir(parents=True, exist_ok=True)
    pid = os.getpid()
    target = directory / f"heartbeat-{role}-{pid}.json"
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps({"pid": pid, "role": role, "state": state,
                                "timestamp": time.time()}), encoding="utf-8")
    os.replace(temp, target)
