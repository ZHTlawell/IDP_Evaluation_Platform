"""Read-only dataset scanning: staging folders or explicitly selected local Windows drives."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import WORKSPACE
from app.models.phase2 import Dataset, SourceFile
from app.modules.data_source.customer_guard import customer_access_allowed, customer_directory

SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
LOCAL_ROOT = WORKSPACE / "staging" / "source_files"
# Local folders must be on fixed/removable physical drives. Mapped/UNC shares
# (including aliases to customer X:) are never a LOCAL_DIRECTORY source.
LOCAL_DRIVE_TYPES = {2, 3}

class SourceError(ValueError):
    pass

def _validate_local_drive(path: Path) -> None:
    """Require a real local drive before any file/metadata access."""
    import ctypes
    win = PureWindowsPath(str(path))
    if os.name != "nt" or not win.is_absolute() or not win.drive or win.drive.upper() == "X:":
        raise SourceError("Only absolute paths on local Windows drives are supported")
    if str(path).startswith(("\\\\", "//")) or not win.root:
        raise SourceError("Network/UNC paths are forbidden")
    drive = win.drive + "\\"
    if ctypes.windll.kernel32.GetDriveTypeW(drive) not in LOCAL_DRIVE_TYPES:
        raise SourceError("Network/mapped or non-local drives are forbidden")


def local_directory(raw: str) -> Path:
    """Validate a local selection without opening customer network paths."""
    if not isinstance(raw, str) or not raw.strip() or chr(0) in raw:
        raise SourceError("Absolute local folder path is required")
    value = raw.strip()
    win = PureWindowsPath(value)
    if not win.is_absolute() or win.drive.upper() == "X:" or ".." in win.parts or "/" in win.drive:
        raise SourceError("Only local absolute paths without traversal are supported")
    directory = Path(value)
    _validate_local_drive(directory)
    for ancestor in (directory, *directory.parents):
        if ancestor.is_symlink() or getattr(ancestor, "is_junction", lambda: False)():
            raise SourceError("Symlinks/junctions are forbidden in local source path")
    resolved = directory.resolve(strict=True)
    _validate_local_drive(resolved)
    # Windows 8.3 short-path aliases can canonicalize to long names.
    # Reparse redirection is already rejected for every ancestor above.
    if not resolved.is_dir():
        raise SourceError("Selected local folder does not exist")
    return resolved


def dataset_directory(dataset: Dataset, *, base: Path | None = None) -> Path:
    if dataset.source_kind == "CUSTOMER_X":
        return customer_directory(dataset.source_root)
    if dataset.source_kind == "LOCAL_DIRECTORY":
        return local_directory(dataset.source_root)
    if dataset.source_kind == "LOCAL_STAGING":
        return source_directory(dataset.source_root, base=base)
    raise SourceError("This dataset source kind cannot be scanned")


def source_directory(relative: str, *, base: Path | None = None) -> Path:
    configured_root = base or LOCAL_ROOT
    # Reject staging junctions that could silently redirect local reads to a customer drive.
    for ancestor in (configured_root, *configured_root.parents):
        if ancestor.is_symlink() or getattr(ancestor, "is_junction", lambda: False)():
            raise SourceError("Local staging contains a link/junction")
    root = configured_root.resolve()
    if PureWindowsPath(str(root)).drive.upper() == "X:":
        raise SourceError("Customer drive cannot be a local-only source")
    if not relative or not isinstance(relative, str) or "\x00" in relative:
        raise SourceError("A relative staging folder is required")
    posix = PurePosixPath(relative.replace("\\", "/"))
    win = PureWindowsPath(relative)
    if posix.is_absolute() or win.is_absolute() or win.drive or any(p in {"", ".", ".."} for p in posix.parts):
        raise SourceError("Only a relative folder under local staging is allowed")
    directory = root.joinpath(*posix.parts)
    if directory.is_symlink() or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in [directory, *directory.parents] if p != p.anchor):
        raise SourceError("Links and junctions are not allowed")
    resolved = directory.resolve()
    if not resolved.is_relative_to(root) or resolved == root:
        raise SourceError("Folder escapes local staging")
    if not resolved.is_dir():
        raise SourceError("Local source folder does not exist")
    return resolved

def browse_source(relative: str = "", *, base: Path | None = None) -> dict:
    configured = base or LOCAL_ROOT
    for ancestor in (configured, *configured.parents):
        if ancestor.is_symlink() or getattr(ancestor, "is_junction", lambda: False)():
            raise SourceError("Local staging contains a link/junction")
    if PureWindowsPath(str(configured.resolve())).drive.upper() == "X:":
        raise SourceError("Customer drive is forbidden")
    root = configured.resolve()
    directory = source_directory(relative, base=configured) if relative else root
    if not directory.is_dir():
        return {"path": "", "directories": [], "files": []}
    folders, files = [], []
    for entry in sorted(directory.iterdir(), key=lambda p: p.name.casefold()):
        if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
            continue
        if not entry.resolve().is_relative_to(root):
            continue
        item = {"name": entry.name, "path": entry.relative_to(root).as_posix()}
        if entry.is_dir():
            folders.append(item)
        elif entry.is_file() and entry.suffix.casefold() in SUFFIXES:
            files.append({**item, "size": entry.stat().st_size})
    return {"path": "" if directory == root else directory.relative_to(root).as_posix(),
            "directories": folders, "files": files}

def _hash_file(path: Path, root: Path, *, customer: bool = False) -> tuple[str, int]:
    if customer:
        customer_access_allowed()
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise SourceError("Source link is not allowed")
    if not path.resolve().is_relative_to(root.resolve()):
        raise SourceError("Source path escapes permitted directory")
    if customer:
        customer_access_allowed()
    before = path.stat()
    hash_value = hashlib.sha256()
    if customer:
        customer_access_allowed()
    with path.open("rb") as stream:
        while True:
            if customer:
                customer_access_allowed()
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            hash_value.update(chunk)
    if customer:
        customer_access_allowed()
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise SourceError("Source changed during scan")
    return hash_value.hexdigest(), after.st_size

def scan_dataset(db: Session, dataset: Dataset, *, base: Path | None = None) -> dict:
    """Fail-closed, atomic scan. No data is committed if any source cannot be trusted.

    A skipped file means an ordinary unsupported extension, not a security failure.
    Security violations and hash mismatches abort the entire scan.
    """
    directory = dataset_directory(dataset, base=base)
    customer = dataset.source_kind == "CUSTOMER_X"
    found = added = skipped = 0
    skipped_reasons: dict[str, int] = {}
    try:
        # os.walk with followlinks=False prevents descending into links and junctions.
        # Any such directory still fails the scan rather than silently skipping it.
        for current, directories, filenames in os.walk(directory, followlinks=False, onerror=lambda error: (_ for _ in ()).throw(error)):
            if customer:
                customer_access_allowed()
            current_path = Path(current)
            for name in sorted(directories):
                if customer:
                    customer_access_allowed()
                candidate = current_path / name
                if candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
                    raise SourceError("Symlinks/junctions forbidden in source tree")
                if customer:
                    customer_access_allowed()
                resolved_candidate = candidate.resolve()
                if customer:
                    customer_access_allowed()
                if not resolved_candidate.is_relative_to(directory.resolve()):
                    raise SourceError("Source path escapes permitted directory")
            for name in sorted(filenames):
                if customer:
                    customer_access_allowed()
                file = current_path / name
                if file.is_symlink() or getattr(file, "is_junction", lambda: False)():
                    raise SourceError("Symlinks/junctions forbidden in source tree")
                if file.suffix.casefold() not in SUFFIXES:
                    skipped += 1
                    skipped_reasons["UNSUPPORTED_EXTENSION"] = skipped_reasons.get("UNSUPPORTED_EXTENSION", 0) + 1
                    continue
                if not file.is_file():
                    raise SourceError("SOURCE_NOT_REGULAR_FILE")
                relative = file.relative_to(directory).as_posix()
                digest, size = _hash_file(file, directory, customer=customer)
                existing = db.scalar(select(SourceFile).where(
                    SourceFile.dataset_id == dataset.id, SourceFile.relative_path == relative
                ))
                if existing is not None:
                    if existing.sha256 != digest or existing.size != size:
                        raise SourceError("SOURCE_HASH_MISMATCH: previously indexed file changed")
                else:
                    db.add(SourceFile(dataset_id=dataset.id, relative_path=relative, size=size, sha256=digest))
                    added += 1
                found += 1
        if customer:
            customer_access_allowed()
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"total": found, "new": added, "unchanged": found - added,
            "skipped": skipped, "skipped_reasons": skipped_reasons, "errors": 0,
            "source_kind": dataset.source_kind}

def validate_file_unchanged(dataset: Dataset, record: SourceFile, *, base: Path | None = None) -> None:
    root = dataset_directory(dataset, base=base)
    customer = dataset.source_kind == "CUSTOMER_X"
    if customer:
        customer_access_allowed()
    path = root.joinpath(*PurePosixPath(record.relative_path).parts)
    if path.is_symlink() or not path.is_file():
        raise SourceError("Indexed source missing or is a link")
    digest, size = _hash_file(path, root, customer=customer)
    if digest != record.sha256 or size != record.size:
        raise SourceError("SOURCE_HASH_MISMATCH: indexed file was modified")
