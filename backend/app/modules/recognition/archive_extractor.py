"""ZIP handling with bounded decompression and no overwriting original artifacts."""
from __future__ import annotations

import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath


class UnsafeArchive(ValueError):
    pass


def validate_zip(archive: zipfile.ZipFile, *, max_files: int = 5000,
                 max_total_bytes: int = 2 * 1024**3) -> list[zipfile.ZipInfo]:
    if max_files <= 0 or max_total_bytes <= 0:
        raise UnsafeArchive("ZIP limits must be positive")
    members: list[zipfile.ZipInfo] = []
    total = 0
    names: set[str] = set()
    for info in archive.infolist():
        raw = info.filename.replace("\\", "/")
        name = PurePosixPath(raw)
        win = PureWindowsPath(raw)
        if (not raw or raw.startswith("/") or name.is_absolute() or win.is_absolute()
                or win.drive or ".." in name.parts or any(":" in part for part in name.parts)):
            raise UnsafeArchive("Unsafe ZIP path")
        if stat.S_IFMT(info.external_attr >> 16) == stat.S_IFLNK:
            raise UnsafeArchive("Symlinks in ZIP are forbidden")
        if info.is_dir():
            continue
        if raw.casefold() in names:
            raise UnsafeArchive("Duplicate ZIP member")
        names.add(raw.casefold())
        total += info.file_size
        if total > max_total_bytes or len(members) >= max_files:
            raise UnsafeArchive("ZIP exceeds file count or size limit")
        members.append(info)
    return members


def extract_safe(archive_path: Path, destination: Path, workspace: Path, *,
                 max_total_bytes: int = 2 * 1024**3) -> list[Path]:
    root = workspace.resolve()
    if not archive_path.resolve().is_relative_to(root):
        raise UnsafeArchive("ZIP must be stored inside C workspace")
    if destination.exists() or destination.is_symlink():
        raise UnsafeArchive("Destination already exists; original artifacts are immutable")
    if not destination.resolve().is_relative_to(root):
        raise UnsafeArchive("Destination outside local workspace")
    # A compromised symlink/junction must not redirect any extracted bytes outside C.
    if any(parent.is_symlink() or getattr(parent, "is_junction", lambda: False)()
           for parent in (destination.parent, *destination.parents) if parent != root.parent):
        raise UnsafeArchive("Destination contains a link/junction")
    with zipfile.ZipFile(archive_path) as archive:
        members = validate_zip(archive, max_total_bytes=max_total_bytes)
        parent = destination.parent
        parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=".unpack-", dir=parent))
        try:
            actual_total = 0
            for info in members:
                target = temporary.joinpath(*PurePosixPath(info.filename.replace("\\", "/")).parts)
                if not target.resolve().is_relative_to(temporary.resolve()):
                    raise UnsafeArchive("ZIP path traversal")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, target.open("xb") as output:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        actual_total += len(chunk)
                        if actual_total > max_total_bytes or output.tell() + len(chunk) > info.file_size:
                            raise UnsafeArchive("Decompressed ZIP exceeded declared size")
                        output.write(chunk)
            if destination.exists():
                raise UnsafeArchive("Destination was created concurrently")
            temporary.rename(destination)
        except Exception:
            shutil.rmtree(temporary)
            raise
    return [destination.joinpath(*PurePosixPath(i.filename.replace("\\", "/")).parts)
            for i in members]
