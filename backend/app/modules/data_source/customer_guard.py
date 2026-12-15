"""Fail-closed customer X: source access guard. No filesystem access during authorization."""
from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath

from app.core.settings import get_platform_config
from app.core.time_guard import CutoffReached, assert_customer_access_allowed


class CustomerAccessDenied(ValueError):
    pass


def customer_access_allowed() -> None:
    """Check authorization and cutoff before *every* X drive I/O."""
    try:
        security = get_platform_config()["security"]
        if security.get("customer_source_enabled") is not True:
            raise CustomerAccessDenied("Customer X drive access is disabled")
        timezone = security["customer_timezone"]
        cutoff = security["access_cutoff"]
        if not isinstance(timezone, str) or not isinstance(cutoff, str):
            raise CustomerAccessDenied("Customer time guard is not configured")
        assert_customer_access_allowed(timezone=timezone, cutoff=cutoff)
    except CustomerAccessDenied:
        raise
    except (KeyError, ValueError, TypeError, CutoffReached) as exc:
        raise CustomerAccessDenied("Customer X drive access denied by time guard or configuration") from exc


def assert_x_path(raw: str) -> Path:
    """Lexically reject non-X and traversal before path metadata is inspected."""
    if os.name != "nt" or not isinstance(raw, str) or not raw or chr(0) in raw:
        raise CustomerAccessDenied("An absolute Windows X drive path is required")
    value = raw.strip()
    parsed = PureWindowsPath(value)
    if (parsed.drive.upper() != "X:" or not parsed.is_absolute()
            or any(part in {".", ".."} for part in parsed.parts)
            or value.startswith(("\\\\", "//")) or ":" in value[2:]):
        raise CustomerAccessDenied("Only an absolute X drive folder without traversal is permitted")
    customer_access_allowed()
    return Path(value)


def customer_directory(raw: str) -> Path:
    """Validate only X: as an explicitly authorized source; no other mapped drives."""
    folder = assert_x_path(raw)
    for item in (folder, *folder.parents):
        customer_access_allowed()
        if item.is_symlink() or getattr(item, "is_junction", lambda: False)():
            raise CustomerAccessDenied("Customer source symlinks/junctions are forbidden")
    # Resolve the authorized drive root independently: Windows SMB mappings
    # may canonicalize X: to a UNC share. Never accept a user-supplied UNC.
    root = folder.parents[-1] if folder.parents else folder
    customer_access_allowed()
    resolved_root = PureWindowsPath(str(root.resolve(strict=True)))
    customer_access_allowed()
    resolved = folder.resolve(strict=True)
    target = PureWindowsPath(str(resolved))
    if (not resolved_root.is_absolute()
            or not (resolved_root.drive.upper() == "X:" or resolved_root.drive.startswith("\\\\"))
            or not target.is_relative_to(resolved_root)):
        raise CustomerAccessDenied("Customer source redirects outside X drive")
    customer_access_allowed()
    if not resolved.is_dir():
        raise CustomerAccessDenied("Customer folder does not exist")
    # Keep the authorized drive spelling for persisted datasets and picker results.
    return folder
