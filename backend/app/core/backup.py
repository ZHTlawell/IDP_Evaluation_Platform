"""Consistent local C-platform workspace snapshots and offline verification.

A backup is a complete *closed-workspace* snapshot, not a live hot-backup.
Shut down the API/worker before invocation so DB rows and filesystem hashes
refer to the same point in time. The SQLite backup API handles WAL safely.
Never read outside the C workspace or follow symlinks/junctions.
"""
from __future__ import annotations

import hashlib
from contextlib import closing
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.core.settings import WORKSPACE, get_database_path

CONTENT_DIRS = (
    "datasets", "exports", "imports", "reports", "staging",
    "standard_answers", "answer_sets", "preview_samples", "test-data",
)
MANIFEST_NAME = "manifest.json"
MAX_MANIFEST_FILES = 200000


def _io_path(path: Path) -> Path:
    if os.name != "nt":
        return path
    path = path.absolute()
    value = str(path)
    if ".." in path.parts:
        raise ValueError("Expected normalized absolute path")
    if value.startswith("\\\\?\\"):
        return path
    if value.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + value[2:])
    return Path("\\\\?\\" + value)


def _walk_error(error: OSError) -> None:
    raise error


def _safe_directory(path: Path, root: Path) -> None:
    if not path.is_relative_to(root):
        raise ValueError("Workspace backup path escaped its root")
    current = _io_path(root)
    if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
        raise ValueError("Workspace root must not be a symlink/junction")
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise ValueError("Workspace snapshot cannot follow symlinks/junctions")


def _digest(path: Path) -> tuple[str, int]:
    hash_obj = hashlib.sha256()
    size = 0
    with _io_path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hash_obj.update(block)
            size += len(block)
    return hash_obj.hexdigest(), size


def _copy_and_hash(source: Path, target: Path) -> dict[str, int | str]:
    source, target = _io_path(source), _io_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    hash_obj = hashlib.sha256()
    size = 0
    with source.open("rb") as reader, target.open("xb") as writer:
        for block in iter(lambda: reader.read(1024 * 1024), b""):
            writer.write(block)
            hash_obj.update(block)
            size += len(block)
        writer.flush()
        os.fsync(writer.fileno())
    return {"sha256": hash_obj.hexdigest(), "size": size}


def _workspace_entries(root: Path):
    root = _io_path(root)
    for dirname in CONTENT_DIRS:
        folder = _io_path(root / dirname)
        _safe_directory(folder, root)
        if not folder.exists():
            continue
        if not folder.is_dir():
            raise ValueError(f"Workspace content is not a directory: {dirname}")
        for current_dir, dirnames, filenames in os.walk(folder, followlinks=False, onerror=_walk_error):
            current = Path(current_dir)
            _safe_directory(current, root)
            for name in sorted(dirnames):
                _safe_directory(current / name, root)
            for name in sorted(filenames):
                file = current / name
                _safe_directory(file, root)
                if not file.is_file():
                    raise ValueError(f"Unexpected non-file in workspace: {name}")
                yield file


def create_snapshot(root: Path = WORKSPACE, *, database: Path | None = None) -> Path:
    """Create a closed-workspace snapshot and SHA256 manifest in recovery/snapshots."""
    root = _io_path(Path(root))
    _safe_directory(root, root)
    db_path = _io_path(database if database is not None else get_database_path())
    if not db_path.is_relative_to(root):
        raise ValueError("Database path outside C workspace")
    _safe_directory(db_path, root)
    if not db_path.is_file():
        raise FileNotFoundError("Database missing: run migration before backup")
    backup_root = root / "recovery" / "snapshots"
    _safe_directory(backup_root, root)
    backup_root.mkdir(parents=True, exist_ok=True)
    snapshot = backup_root / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    )
    snapshot.mkdir()
    try:
        index: dict[str, dict[str, int | str]] = {}
        db_target = snapshot / "database" / "platform.db"
        db_target.parent.mkdir()
        # sqlite3.Connection's context manager commits but DOES NOT close.
        # Closing both handles is required before enumerating snapshot files;
        # otherwise a temporary -wal/-shm sidecar may fail manifest verification.
        with closing(sqlite3.connect(str(db_path))) as source, closing(sqlite3.connect(str(db_target))) as dest:
            source.backup(dest)
            ok = dest.execute("PRAGMA integrity_check").fetchone()
            if ok is None or ok[0] != "ok":
                raise ValueError("SQLite backup integrity check failed")
        key = "database/platform.db"
        digest, size = _digest(db_target)
        index[key] = {"sha256": digest, "size": size}
        for file in _workspace_entries(root):
            relative = file.relative_to(root).as_posix()
            if len(index) >= MAX_MANIFEST_FILES:
                raise ValueError("Too many files for a local recovery snapshot")
            index[relative] = _copy_and_hash(file, snapshot / relative)
        manifest = {"format": 1, "created_at": datetime.now(timezone.utc).isoformat(),
                    "requires_stopped_services": True, "files": index}
        (snapshot / MANIFEST_NAME).write_text(
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8"
        )
        verify_snapshot(snapshot)
        return Path(str(snapshot).removeprefix('\\\\?\\')) if os.name == 'nt' and not str(snapshot).startswith('\\\\?\\UNC\\') else snapshot
    except Exception:
        # Failed snapshots are deliberately retained for forensic inspection.
        (snapshot / "INCOMPLETE").write_text("Snapshot creation failed", encoding="utf-8")
        raise


def verify_snapshot(snapshot: Path) -> dict[str, int | str]:
    """Verify every manifest entry, reject escapes and extra/missing content."""
    snapshot = _io_path(Path(snapshot))
    _safe_directory(snapshot, snapshot)
    manifest_file = snapshot / MANIFEST_NAME
    if not manifest_file.is_file():
        raise ValueError("Missing snapshot manifest")
    if manifest_file.is_symlink() or getattr(manifest_file, "is_junction", lambda: False)():
        raise ValueError("Snapshot manifest cannot be a link")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("format") != 1:
        raise ValueError("Unsupported snapshot manifest")
    items = manifest.get("files")
    if not isinstance(items, dict) or not items or "database/platform.db" not in items:
        raise ValueError("Snapshot must contain database/platform.db")
    actual: set[str] = set()
    for current, dirs, names in os.walk(snapshot, followlinks=False, onerror=_walk_error):
        folder = Path(current)
        _safe_directory(folder, snapshot)
        for name in dirs:
            _safe_directory(folder / name, snapshot)
        for name in names:
            file = folder / name
            _safe_directory(file, snapshot)
            rel = file.relative_to(snapshot).as_posix()
            if rel == MANIFEST_NAME:
                continue
            actual.add(rel)
    if actual != set(items):
        raise ValueError("Snapshot file inventory differs from manifest")
    for rel, expected in items.items():
        if not isinstance(rel, str) or not rel or "\\" in rel or ":" in rel or any(
            part in ("", ".", "..") for part in rel.split("/")
        ):
            raise ValueError("Invalid snapshot relative path")
        file = snapshot.joinpath(*rel.split("/"))
        _safe_directory(file, snapshot)
        if not file.is_file():
            raise ValueError(f"Snapshot entry is not a file: {rel}")
        digest, size = _digest(file)
        if digest != expected["sha256"] or size != expected["size"]:
            raise ValueError(f"Snapshot checksum mismatch: {rel}")
    with closing(sqlite3.connect(str(snapshot / "database" / "platform.db"))) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise ValueError("Snapshot SQLite integrity check failed")
    return {"files": len(items), "created_at": manifest["created_at"]}


def restore_to_empty(snapshot: Path, destination: Path) -> Path:
    """Offline restore to a *new empty* local directory; never overwrite a live workspace."""
    snapshot = _io_path(Path(snapshot))
    verify_snapshot(snapshot)
    original_destination = Path(destination)
    destination = _io_path(original_destination)
    if destination.exists():
        raise FileExistsError("Restore destination must not exist")
    # Reject parent aliases too: never materialize a restore through a junction.
    for ancestor in (destination, *destination.parents):
        if ancestor.is_symlink() or getattr(ancestor, "is_junction", lambda: False)():
            raise ValueError("Restore destination cannot include symlinks/junctions")
    destination.mkdir(parents=True)
    try:
        manifest = json.loads((snapshot / MANIFEST_NAME).read_text(encoding="utf-8"))
        for relative in manifest["files"]:
            src = snapshot.joinpath(*relative.split("/"))
            _copy_and_hash(src, destination.joinpath(*relative.split("/")))
        return original_destination
    except Exception:
        (destination / "INCOMPLETE_RESTORE").write_text("Restore failed", encoding="utf-8")
        raise


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Closed-workspace C-platform recovery snapshot")
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--restore-to", type=Path)
    arguments = parser.parse_args()
    if arguments.verify:
        detail = verify_snapshot(arguments.verify)
        if arguments.restore_to:
            target = restore_to_empty(arguments.verify, arguments.restore_to)
            print("Restored offline workspace:", target)
        else:
            print("Snapshot verified:", detail)
    else:
        if arguments.restore_to:
            parser.error("--restore-to requires --verify")
        print("Snapshot created:", create_snapshot())


if __name__ == "__main__":
    main()