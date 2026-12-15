"""Offline business reset: retain configuration and quarantine local artifacts."""
from contextlib import closing
from pathlib import Path
import sqlite3
from uuid import uuid4
from app.core.settings import WORKSPACE
from app.core.backup import _safe_directory

KEEP = set("alembic_version operation_logs classification_config_versions evaluation_configs phase10_bill_types phase10_business_scenes phase10_api_environments phase10_scene_bill_types phase10_scene_environments phase10_bill_scene_preferences".split())
CLEAR = set("worker_jobs datasets source_files recognition_tasks recognition_items bills bill_artifacts exceptions upload_batches export_tasks bill_artifact_files bill_annotations bill_table_row_relations bill_table_row_events evaluation_runs bill_classification_events quality_issues quality_issue_observations quality_issue_bill_links quality_issue_events quality_issue_fixes phase10_recognition_drafts phase10_api_task_plans phase10_upload_batch_items phase10_case_poll_states phase10_case_records phase10_case_poll_events phase11_live_schedules".split())
DIRS = ("datasets", "exports", "imports", "reports", "staging", "standard_answers", "answer_sets", "preview_samples", "test-data")


def reset(root: Path, *, apply: bool = False):
    import os
    for ancestor in (root, *root.parents):
        _safe_directory(ancestor, ancestor)
    pending = root / "recovery" / "reset.pending"
    _safe_directory(pending, root)
    if pending.exists():
        raise ValueError("Previous reset interrupted; reconcile recovery archive first")
    db = root / "database" / "platform.db"
    _safe_directory(db, root)
    if not db.is_file():
        raise ValueError("Database missing")
    for name in DIRS:
        folder = root / name
        _safe_directory(folder, root)
        if folder.exists():
            if not folder.is_dir():
                raise ValueError("Unexpected content path")
            for current, dirs, files in os.walk(folder, followlinks=False):
                for entry in dirs + files:
                    _safe_directory(Path(current) / entry, root)
    with closing(sqlite3.connect(db.as_uri() + ("?mode=rw" if apply else "?mode=ro"), uri=True)) as c:
        tables = {row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if tables != KEEP | CLEAR:
            raise ValueError("Unrecognized database schema; reset blocked")
        counts = {t: c.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in sorted(CLEAR)}
        print("Rows to clear:", counts)
        print("Local directories to archive:", DIRS)
        if not apply:
            return counts
        archive = root / "recovery" / ("reset-" + uuid4().hex)
        _safe_directory(archive, root)
        archive.mkdir(parents=True)
        with closing(sqlite3.connect(archive / "platform.db")) as backup:
            c.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("Backup verification failed")
        print("Recovery archive:", archive, flush=True)
        with pending.open("x", encoding="utf-8") as marker:
            marker.write(archive.name + "\n")
            marker.flush()
            os.fsync(marker.fileno())
        moved = []
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("BEGIN EXCLUSIVE")
        try:
            c.execute("PRAGMA defer_foreign_keys=ON")
            for t in sorted(CLEAR):
                c.execute(f'DELETE FROM "{t}"')
            if c.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Foreign key check failed")
            for name in DIRS:
                source = root / name
                if source.exists():
                    source.rename(archive / name)
                    moved.append(name)
            c.commit()
        except BaseException:
            c.rollback()
            for name in reversed(moved):
                (archive / name).rename(root / name)
            pending.unlink()
            raise
        pending.unlink()
        print("RESET_OK")
        return counts


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    reset(WORKSPACE, apply=parser.parse_args().apply)
