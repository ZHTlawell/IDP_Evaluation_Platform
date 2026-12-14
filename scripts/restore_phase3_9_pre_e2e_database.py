from __future__ import annotations

import sqlite3
from pathlib import Path

root = Path(__file__).resolve().parents[1]
db_dir = root / "workspace" / "database"
recovery_dir = root / "workspace" / "recovery"
current_path = db_dir / "platform.db"
source_backup = recovery_dir / "platform-db-20261205T1408-phase3_9.sqlite"
contaminated_snapshot = recovery_dir / "platform-db-pre-restore-phase3_9-e2e.sqlite"
restored_temp = db_dir / "platform.restore.tmp.sqlite"

if not source_backup.is_file():
    raise FileNotFoundError(source_backup)
if not current_path.is_file():
    raise FileNotFoundError(current_path)

# Preserve the post-E2E database as a forensic recovery point before restoring.
src_current = sqlite3.connect(current_path)
dst_contaminated = sqlite3.connect(contaminated_snapshot)
try:
    src_current.backup(dst_contaminated)
finally:
    dst_contaminated.close()
    src_current.close()

src = sqlite3.connect(source_backup)
dst = sqlite3.connect(restored_temp)
try:
    version = src.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    run_count = src.execute("SELECT COUNT(*) FROM evaluation_runs").fetchone()[0]
    if run_count != 49:
        raise RuntimeError(f"Expected 49 original evaluation runs in pre-Phase 3.9 backup, got {run_count}")
    if version == "0013_quality_issue_closure":
        raise RuntimeError("Recovery source unexpectedly already includes Phase 3.9 migration")
    src.backup(dst)
finally:
    dst.close()
    src.close()

# Atomic replacement after both SQLite connections are closed.
restored_check = sqlite3.connect(restored_temp)
try:
    restored_version = restored_check.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    restored_runs = restored_check.execute("SELECT COUNT(*) FROM evaluation_runs").fetchone()[0]
    fk = restored_check.execute("PRAGMA foreign_key_check").fetchall()
    if restored_runs != 49 or fk:
        raise RuntimeError(f"Restored database validation failed: runs={restored_runs}, FK={fk}")
finally:
    restored_check.close()

restored_temp.replace(current_path)
print("RESTORE_SOURCE", source_backup)
print("CONTAMINATED_SNAPSHOT", contaminated_snapshot)
print("RESTORED_ALEMBIC_VERSION", restored_version)
print("RESTORED_EVALUATION_RUNS", restored_runs)
print("RESTORED_FOREIGN_KEY_CHECK", "PASS")
