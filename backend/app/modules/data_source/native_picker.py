"""Isolated Windows folder picker, with a hard stop at customer cutoff."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
import subprocess
import sys
import threading
from zoneinfo import ZoneInfo

from .customer_guard import CustomerAccessDenied, customer_access_allowed, customer_directory
from .service import SourceError, local_directory

_PICKER_LOCK = threading.Lock()
PICKER_TIMEOUT = 90
_SCRIPT = r"""
import tkinter as tk
from tkinter import filedialog
import json
import sys
root = tk.Tk()
try:
    root.title("IDP")
    root.geometry("1x1+100+100")
    root.attributes("-topmost", True)
    root.update()
    root.lift()
    root.focus_force()
    root.update()
    path = filedialog.askdirectory(parent=root, title="Select IDP source folder", mustexist=True, initialdir="C:/")
    print(json.dumps(path or None), flush=True)
finally:
    root.destroy()
"""


def _picker_budget(*, allow_customer: bool) -> float:
    """Customer-enabled picker is forcibly killed no later than 21:00."""
    from app.core.settings import get_platform_config
    if not allow_customer:
        return float(PICKER_TIMEOUT)
    customer_access_allowed()
    security = get_platform_config()["security"]
    from datetime import time as walltime
    tz = ZoneInfo(security["customer_timezone"])
    cutoff = walltime.fromisoformat(security["access_cutoff"])
    now = datetime.now(tz)
    deadline = datetime.combine(now.date(), cutoff, tzinfo=tz)
    seconds = (deadline - now).total_seconds()
    if seconds <= 0:
        raise CustomerAccessDenied("Customer source browsing is closed")
    return min(float(PICKER_TIMEOUT), seconds)


def choose_local_folder(*, allow_customer: bool = False) -> str | None:
    if os.name != "nt":
        raise SourceError("Native folder picker requires Windows")
    if not _PICKER_LOCK.acquire(blocking=False):
        raise SourceError("Folder picker is open; finish or cancel it first")
    try:
        timeout = _picker_budget(allow_customer=allow_customer)
        try:
            result = subprocess.run(
                [sys.executable, "-c", _SCRIPT],
                capture_output=True, text=True, encoding="utf-8",
                timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW, check=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise SourceError("Folder selection expired or timed out; retry during permitted hours") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            raise SourceError("Cannot open Windows folder picker; enter the folder path manually") from exc
        try:
            selected = json.loads(result.stdout)
        except ValueError as exc:
            raise SourceError("Invalid folder picker response") from exc
        if not selected:
            return None
        from pathlib import PureWindowsPath
        if PureWindowsPath(selected).drive.upper() == "X:":
            if not allow_customer:
                raise CustomerAccessDenied("Customer X drive selection is not enabled")
            customer_access_allowed()
            return str(customer_directory(selected))
        return str(local_directory(selected))
    finally:
        _PICKER_LOCK.release()
