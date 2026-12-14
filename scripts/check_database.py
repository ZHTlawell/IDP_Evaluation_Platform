from pathlib import Path
import sqlite3

p = Path(__file__).resolve().parents[1] / "workspace" / "database" / "platform.db"
print("db_exists", p.is_file(), "size", p.stat().st_size if p.exists() else None)
if p.exists():
    conn = sqlite3.connect(p.as_posix())
    print("journal_mode", conn.execute("PRAGMA journal_mode").fetchone())
    print("tables", conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall())
    print("indexes", conn.execute("SELECT name, tbl_name FROM sqlite_master WHERE type='index' ORDER BY name").fetchall())
    for name in ("worker_jobs", "operation_logs", "alembic_version"):
        try:
            print(name + " rows", conn.execute('SELECT COUNT(*) FROM "' + name + '"').fetchone())
            if name == "alembic_version":
                print("alembic_version data", conn.execute("SELECT * FROM alembic_version").fetchall())
        except Exception as exc:
            print(name, type(exc).__name__, str(exc))
    conn.close()
