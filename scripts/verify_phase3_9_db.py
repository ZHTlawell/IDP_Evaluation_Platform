import sqlite3
from pathlib import Path

db_path = Path(__file__).resolve().parents[1] / "workspace" / "database" / "platform.db"
conn = sqlite3.connect(db_path)
print("ALEMBIC", conn.execute("SELECT version_num FROM alembic_version").fetchone()[0])
tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
print("NEW_TABLES", sorted(name for name in tables if name.startswith("quality_issue_")))
print("FK_CHECK", conn.execute("PRAGMA foreign_key_check").fetchall())
print("ISSUES", conn.execute("SELECT COUNT(*) FROM quality_issues").fetchone()[0])
print("RUNS", conn.execute("SELECT COUNT(*) FROM evaluation_runs").fetchone()[0])
conn.close()
