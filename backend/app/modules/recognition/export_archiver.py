"""Safe local archiving for one IDP export receipt."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import os
import tempfile
import time
import zipfile

from app.integrations.idp.contracts import ExportReceipt
from app.modules.recognition.archive_extractor import extract_safe, UnsafeArchive


class ExportArchiveError(RuntimeError):
    pass


@dataclass(frozen=True)
class ArchivedExport:
    export_task_id: str
    content_type: str
    zip_relative_path: str
    sha256: str
    size: int
    extracted_relative_paths: tuple[str, ...]


def archive_export(*, receipt: ExportReceipt, downloader, workspace: Path,
                   max_bytes: int = 2 * 1024**3) -> ArchivedExport:
    """Download ephemeral signed URL; never persist or log the URL."""
    root = workspace.resolve()
    exports_root = root / "exports" / receipt.content_type.value
    exports_root.mkdir(parents=True, exist_ok=True)
    if not exports_root.resolve().is_relative_to(root):
        raise ExportArchiveError("Export destination escaped local workspace")
    # ASCII-only identifier; isalnum() also accepts Unicode confusables.
    safe_task = "".join(ch for ch in receipt.export_task_id
                        if ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
    if not safe_task or safe_task != receipt.export_task_id:
        raise ExportArchiveError("Unsafe export task identifier")
    archive_path = exports_root / f"{safe_task}.zip"
    extract_path = exports_root / safe_task
    if archive_path.exists() or extract_path.exists():
        raise ExportArchiveError("Export archive already exists; refusing overwrite")
    if receipt.expire_at_ms <= int(time.time() * 1000):
        raise ExportArchiveError("Signed download URL has expired")
    fd, temp_name = tempfile.mkstemp(prefix=".download-", suffix=".part", dir=exports_root)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as output:
            size, digest = downloader.download_to(
                receipt.download_url, output, max_bytes=max_bytes
            )
            output.flush()
            os.fsync(output.fileno())
        if size <= 0 or temp_path.stat().st_size != size:
            raise ExportArchiveError("Downloaded ZIP size mismatch")
        if not zipfile.is_zipfile(temp_path):
            raise ExportArchiveError("IDP export download is not a valid ZIP archive")
        # A valid but empty ZIP (22 bytes) is NOT a usable IDP artifact.
        # Preserve evidence only after meaningful entries have been verified.
        with zipfile.ZipFile(temp_path) as archive:
            from app.modules.recognition.archive_extractor import validate_zip
            members = validate_zip(archive, max_total_bytes=max_bytes)
            if not members:
                raise ExportArchiveError("IDP export ZIP contains no files")
            if archive.testzip() is not None:
                raise ExportArchiveError("IDP export ZIP failed CRC verification")
        temp_path.rename(archive_path)
        extracted = extract_safe(archive_path, extract_path, root, max_total_bytes=max_bytes)
        return ArchivedExport(
            export_task_id=receipt.export_task_id,
            content_type=receipt.content_type.value,
            zip_relative_path=archive_path.relative_to(root).as_posix(),
            sha256=digest,
            size=size,
            extracted_relative_paths=tuple(p.relative_to(root).as_posix() for p in extracted),
        )
    except Exception as exc:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        # Preserve a successfully downloaded ZIP if extraction fails: do not destroy evidence.
        if isinstance(exc, (ExportArchiveError, UnsafeArchive)):
            raise
        raise ExportArchiveError("Export download/archive failed; inspect safe error details") from exc
