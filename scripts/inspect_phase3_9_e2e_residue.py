import sqlite3
from pathlib import Path

root = Path(__file__).resolve().parents[1]
current = sqlite3.connect(root / "workspace/database/platform.db")
backup = sqlite3.connect(root / "workspace/recovery/platform-db-20261205T1408-phase3_9.sqlite")
current.row_factory = sqlite3.Row
backup.row_factory = sqlite3.Row
tables = [r[0] for r in current.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
print("TABLE_COUNTS")
for t in tables:
    if t.startswith("sqlite_") or t == "alembic_version":
        continue
    try:
        n = current.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        if n:
            print(t, n)
    except Exception:
        pass
old_runs = {r["id"] for r in backup.execute("SELECT id FROM evaluation_runs")}
new_rows = current.execute("SELECT * FROM evaluation_runs").fetchall()
extra = [r for r in new_rows if r["id"] not in old_runs]
print("ORIGINAL_RUNS", len(old_runs), "CURRENT_RUNS", len(new_rows), "EXTRA_RUNS", len(extra))
for r in extra:
    print("EXTRA_RUN", r["id"], "date", r["recognition_date"], "created", r["created_at"], "status", r["status"])
for t in tables:
    if t.startswith("sqlite_") or t == "alembic_version":
        continue
    cols = [r[1] for r in current.execute(f'PRAGMA table_info("{t}")')]
    if "run_id" in cols:
        print("RUN_FK_TABLE", t, "rows", current.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])
current.close()
backup.close()
