from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.phase2 import Dataset, SourceFile
from app.modules.data_source.service import SourceError, scan_dataset
from test_phase2 import setup_phase2


def test_scan_reports_unsupported_extensions_without_indexing(setup_phase2):
    client, engine, root = setup_phase2
    (root / "batch").mkdir()
    (root / "batch" / "a.pdf").write_bytes(b"synthetic-pdf")
    (root / "batch" / "note.txt").write_text("synthetic")
    (root / "batch" / "readme.docx").write_bytes(b"not scanned")
    ds = client.post("/api/v1/datasets", json={"name":"batch", "source_root":"batch"}).json()["data"]
    resp = client.post(f"/api/v1/datasets/{ds['id']}/scan")
    assert resp.status_code == 200, resp.text
    info = resp.json()["data"]
    assert (info["total"], info["new"], info["unchanged"]) == (1, 1, 0)
    assert info["skipped"] == 2
    assert info["skipped_reasons"] == {"UNSUPPORTED_EXTENSION": 2}
    assert info["errors"] == 0


def test_scan_rolls_back_if_later_file_changed(setup_phase2):
    client, engine, root = setup_phase2
    (root / "batch").mkdir()
    (root / "batch" / "a.pdf").write_bytes(b"synthetic-a")
    (root / "batch" / "z.pdf").write_bytes(b"synthetic-z")
    ds = client.post("/api/v1/datasets", json={"name":"batch", "source_root":"batch"}).json()["data"]
    first = client.post(f"/api/v1/datasets/{ds['id']}/scan")
    assert first.status_code == 200
    (root / "batch" / "z.pdf").write_bytes(b"CHANGED")
    (root / "batch" / "0.pdf").write_bytes(b"NEW")
    resp = client.post(f"/api/v1/datasets/{ds['id']}/scan")
    assert resp.status_code == 409
    with Session(engine) as db:
        indexed = db.scalars(select(SourceFile).where(SourceFile.dataset_id == ds["id"])).all()
        assert {f.relative_path for f in indexed} == {"a.pdf", "z.pdf"}


def test_scan_rejects_link_and_never_descends(setup_phase2, tmp_path):
    client, engine, root = setup_phase2
    (root / "batch").mkdir()
    ds = client.post("/api/v1/datasets", json={"name":"batch", "source_root":"batch"}).json()["data"]
    external = tmp_path / "external"
    external.mkdir()
    (external / "private.pdf").write_bytes(b"test fixture")
    link = root / "batch" / "outside"
    try:
        link.symlink_to(external, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Link creation not supported by Windows account")
    resp = client.post(f"/api/v1/datasets/{ds['id']}/scan")
    assert resp.status_code == 409
    with Session(engine) as db:
        assert not list(db.scalars(select(SourceFile).where(SourceFile.dataset_id == ds["id"])))
