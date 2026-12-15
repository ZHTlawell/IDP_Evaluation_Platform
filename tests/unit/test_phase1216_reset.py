import sqlite3
from pathlib import Path
import pytest
from app.core.reset_data import reset, KEEP, CLEAR


@pytest.fixture
def fixture(tmp_path):
    db = tmp_path / "database" / "platform.db"
    db.parent.mkdir()
    with sqlite3.connect(db) as c:
        for table in KEEP | CLEAR:
            c.execute(f'CREATE TABLE "{table}" (id TEXT PRIMARY KEY)')
            c.execute(f'INSERT INTO "{table}" VALUES (?)', ("fixture",))
    for name in ("exports", "reports", "standard_answers", "logs"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "sample.txt").write_text("fixture")
    return tmp_path, db


def test_preview_and_reset(fixture):
    root, db = fixture
    assert all(n == 1 for n in reset(root).values())
    assert not (root / "recovery").exists()
    reset(root, apply=True)
    with sqlite3.connect(db) as c:
        for table in KEEP | CLEAR:
            assert c.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] == int(table in KEEP)
    archive = next((root / "recovery").glob("reset-*"))
    assert (archive / "exports" / "sample.txt").exists()
    assert not (root / "exports").exists()
    assert (root / "logs" / "sample.txt").exists()
    with sqlite3.connect(archive / "platform.db") as c:
        assert c.execute("SELECT count(*) FROM bills").fetchone() == (1,)


def test_move_failure_rolls_back(fixture, monkeypatch):
    root, db = fixture
    original = Path.rename
    def fail(self, target):
        if self == root / "reports":
            raise PermissionError("fixture")
        return original(self, target)
    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(PermissionError):
        reset(root, apply=True)
    assert (root / "exports" / "sample.txt").exists()
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM bills").fetchone() == (1,)


def test_unknown_schema_blocked(fixture):
    root, db = fixture
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE unknown_table (id TEXT)")
    with pytest.raises(ValueError, match="schema"):
        reset(root, apply=True)
    assert (root / "exports").exists()


def test_migrated_schema_with_related_records(tmp_path):
    from alembic.config import Config
    from alembic import command
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.models.phase2 import Dataset, SourceFile, RecognitionTask, RecognitionItem, Bill, BillAnnotation
    root = tmp_path / "workspace"
    db = root / "database" / "platform.db"
    db.parent.mkdir(parents=True)
    # Build the actual migration schema using a dedicated SQLite connection.
    import sqlite3
    from app.core.settings import WORKSPACE
    # Use a separately migrated empty fixture, never the active database.
    template = WORKSPACE / "database" / "platform.db"
    assert "test_runs" in WORKSPACE.parts
    with sqlite3.connect(template.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(db) as dst:
        src.backup(dst)
    engine = create_engine("sqlite:///" + db.as_posix())
    with Session(engine) as s:
        ds = Dataset(name="reset-fixture", source_root="synthetic")
        s.add(ds); s.flush()
        source = SourceFile(dataset_id=ds.id, relative_path="fixture.pdf", size=1, sha256="a"*64)
        task = RecognitionTask(dataset_id=ds.id, recognition_date="2026-12-15")
        s.add_all([source, task]); s.flush()
        item = RecognitionItem(task_id=task.id, source_file_id=source.id, recognition_date="2026-12-15", source_hash="a"*64)
        s.add(item); s.flush()
        bill = Bill(item_id=item.id, stem="fixture", classification_state="CLASSIFIED")
        s.add(bill); s.flush()
        s.add(BillAnnotation(bill_id=bill.id, answer_relative_path="standard_answers/fixture.json", source_sha256="a"*64, answer_sha256="b"*64))
        s.commit()
    engine.dispose()
    (root / "standard_answers").mkdir()
    (root / "standard_answers" / "fixture.json").write_text("{}")
    assert reset(root)["bill_annotations"] == 1
    reset(root, apply=True)
    with sqlite3.connect(db) as c:
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
        assert all(c.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] == 0 for t in CLEAR)


def test_interrupted_reset_blocks_next_attempt(fixture):
    root, db = fixture
    (root / "recovery").mkdir()
    (root / "recovery" / "reset.pending").write_text("reset-fixture")
    with pytest.raises(ValueError, match="interrupted"):
        reset(root, apply=True)
    assert (root / "exports").exists()
