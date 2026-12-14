from __future__ import annotations

import sqlite3
from pathlib import Path

root = Path(__file__).resolve().parents[1]
current_path = root / "workspace" / "database" / "platform.db"
backup_path = root / "workspace" / "recovery" / "platform-db-20261205T1408-phase3_9.sqlite"

backup = sqlite3.connect(backup_path)
current = sqlite3.connect(current_path)
try:
    backup_issue_count = backup.execute("SELECT COUNT(*) FROM quality_issues").fetchone()[0]
    backup_observation_count = backup.execute(
        "SELECT COUNT(*) FROM quality_issue_observations"
    ).fetchone()[0]
    if backup_issue_count != 0 or backup_observation_count != 0:
        raise RuntimeError("Pre-Phase 3.9 backup contains existing quality records; cleanup aborted.")

    original_runs = backup.execute(
        "SELECT id, recognition_date, rule_version, scope_json, summary_json, result_json "
        "FROM evaluation_runs"
    ).fetchall()
    current_runs = {
        row[0]: row[1:]
        for row in current.execute(
            "SELECT id, recognition_date, rule_version, scope_json, summary_json, result_json "
            "FROM evaluation_runs"
        )
    }
    missing = [row[0] for row in original_runs if row[0] not in current_runs]
    changed = [
        row[0] for row in original_runs
        if row[0] in current_runs and current_runs[row[0]] != row[1:]
    ]
    if missing or changed:
        raise RuntimeError(
            f"Historical evaluation snapshot mismatch; missing={missing}, changed={changed}"
        )

    current.execute("BEGIN")
    for table in (
        "quality_issue_fixes", "quality_issue_bill_links",
        "quality_issue_events", "quality_issue_observations", "quality_issues",
    ):
        current.execute(f"DELETE FROM {table}")
    current.commit()

    remaining = {
        table: current.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in (
            "quality_issue_fixes", "quality_issue_bill_links",
            "quality_issue_events", "quality_issue_observations", "quality_issues",
        )
    }
    fk_errors = current.execute("PRAGMA foreign_key_check").fetchall()
    if any(remaining.values()) or fk_errors:
        raise RuntimeError(f"Cleanup integrity check failed: {remaining}; FK={fk_errors}")

    print(f"ORIGINAL_EVALUATION_RUNS_PRESERVED={len(original_runs)}")
    print(f"CURRENT_EVALUATION_RUNS={len(current_runs)}")
    print(f"QUALITY_E2E_ROWS_CLEANED={remaining}")
    print("FOREIGN_KEY_CHECK=PASS")
finally:
    backup.close()
    current.close()
