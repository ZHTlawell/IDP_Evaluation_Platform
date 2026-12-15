from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from app.core.backup import create_snapshot, verify_snapshot, restore_to_empty


def test_phase8_workspace_backup_restores_db_and_immutable_files(tmp_path):
    root = tmp_path / "workspace"
    (root / "database").mkdir(parents=True)
    database = root / "database" / "platform.db"
    with sqlite3.connect(database) as db:
        db.execute("create table audit (value text not null)")
        db.execute("insert into audit values ('before-backup')")
        db.commit()
    answer = root / "standard_answers" / "2026-12-03" / "bill_D1.json"
    answer.parent.mkdir(parents=True)
    answer.write_text('{"fields": [{"value": "山田太郎"}]}', encoding="utf-8")
    original = root / "exports" / "result" / "bill_D1.json"
    original.parent.mkdir(parents=True)
    original.write_bytes(b'{"fields":[]}')
    report = root / "reports" / "run-1" / "index.html"
    report.parent.mkdir(parents=True)
    report.write_text("<html>frozen report</html>", encoding="utf-8")

    snapshot = create_snapshot(root, database=database)
    info = verify_snapshot(snapshot)
    assert info["files"] == 4
    assert (snapshot / "manifest.json").is_file()
    assert hashlib.sha256(original.read_bytes()).hexdigest() == (
        __import__("json").loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
        ["files"]["exports/result/bill_D1.json"]["sha256"]
    )
    restored = restore_to_empty(snapshot, tmp_path / "recovered")
    with sqlite3.connect(restored / "database" / "platform.db") as db:
        assert db.execute("select value from audit").fetchone() == ("before-backup",)
    assert (restored / "standard_answers" / "2026-12-03" / "bill_D1.json").read_bytes() == answer.read_bytes()
    assert (restored / "exports" / "result" / "bill_D1.json").read_bytes() == original.read_bytes()
    assert (restored / "reports" / "run-1" / "index.html").read_text() == "<html>frozen report</html>"
    with pytest.raises(FileExistsError):
        restore_to_empty(snapshot, restored)


def test_phase8_backup_detects_corruption_and_refuses_restore(tmp_path):
    root = tmp_path / "workspace"
    (root / "database").mkdir(parents=True)
    database = root / "database" / "platform.db"
    with sqlite3.connect(database) as db:
        db.execute("create table audit (id integer)")
    file = root / "standard_answers" / "x.json"
    file.parent.mkdir()
    file.write_text('{"a":1}', encoding="utf-8")
    snapshot = create_snapshot(root, database=database)
    (snapshot / "standard_answers" / "x.json").write_text("TAMPERED", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        verify_snapshot(snapshot)
    with pytest.raises(ValueError, match="checksum"):
        restore_to_empty(snapshot, tmp_path / "must_not_exist")
    assert not (tmp_path / "must_not_exist").exists()


def test_phase8_backup_rejects_links_to_external_content(tmp_path):
    root = tmp_path / "workspace"
    (root / "database").mkdir(parents=True)
    database = root / "database" / "platform.db"
    with sqlite3.connect(database) as db:
        db.execute("create table audit (id integer)")
    external = tmp_path / "external"
    external.mkdir()
    (external / "secret.txt").write_text("do not read", encoding="utf-8")
    link = root / "exports"
    try:
        link.symlink_to(external, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Windows symlinks require developer/admin privileges")
    with pytest.raises(ValueError, match="symlinks"):
        create_snapshot(root, database=database)


def test_snapshot_wal_mode_closes_handles_before_manifest_scan(tmp_path):
    """A WAL-enabled source must not create transient files inside the snapshot."""
    from contextlib import closing
    root = tmp_path / "workspace"
    (root / "database").mkdir(parents=True)
    database = root / "database" / "platform.db"
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() == "wal"
        db.execute("CREATE TABLE checks (value INTEGER)")
        db.execute("INSERT INTO checks VALUES (42)")
        db.commit()
    snapshot = create_snapshot(root, database=database)
    assert verify_snapshot(snapshot)["files"] == 1
    actual = {p.relative_to(snapshot).as_posix() for p in snapshot.rglob("*") if p.is_file()}
    assert actual == {"manifest.json", "database/platform.db"}
    with closing(sqlite3.connect(snapshot / "database" / "platform.db")) as db:
        assert db.execute("SELECT value FROM checks").fetchone() == (42,)


def test_long_path_backup_and_restore(tmp_path):
    from app.core.backup import _io_path
    root = tmp_path / "workspace"
    database = root / "database" / "platform.db"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE sample (id INTEGER)")
    relative = Path("answer_sets") / ("a" * 100) / ("b" * 100) / ("c" * 100) / ("d" * 100) / "日本語.json"
    source = _io_path(root / relative)
    source.parent.mkdir(parents=True)
    source.write_bytes(b"fixture")
    assert len(str(source)) > 350
    snapshot = create_snapshot(root, database=database)
    assert verify_snapshot(snapshot)["files"] == 2
    restored = restore_to_empty(snapshot, tmp_path / "restored")
    assert _io_path(restored / relative).read_bytes() == b"fixture"
