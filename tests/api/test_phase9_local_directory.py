"""Phase 9.1.1 native Windows local directory registration and safety."""
from __future__ import annotations

import os
import pytest
from app.modules.data_source.service import SourceError, local_directory
from test_phase2 import setup_phase2


@pytest.mark.skipif(os.name != "nt", reason="Windows drive validation")
def test_local_folder_registration_recursive_scan_and_source_immutability(setup_phase2, tmp_path):
    client, _, _ = setup_phase2
    source = tmp_path / "local-input"
    (source / "nested").mkdir(parents=True)
    document = source / "nested" / "sample.pdf"
    document.write_bytes(b"%PDF-local-test")
    before = document.read_bytes()
    response = client.post("/api/v1/datasets", json={
        "name": "local-drive-test", "source_root": str(source), "source_kind": "LOCAL_DIRECTORY"
    })
    assert response.status_code == 201, response.text
    ds = response.json()["data"]
    assert ds["source_kind"] == "LOCAL_DIRECTORY"
    assert ds["source_root"] == str(source)
    scanned = client.post(f"/api/v1/datasets/{ds['id']}/scan")
    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["data"]["total"] == 1
    assert scanned.json()["data"]["source_kind"] == "LOCAL_DIRECTORY"
    assert client.get(f"/api/v1/datasets/{ds['id']}/files").json()["data"]["items"][0]["relative_path"] == "nested/sample.pdf"
    assert document.read_bytes() == before
    assert client.post("/api/v1/datasets", json={
        "name": "duplicate", "source_root": str(source), "source_kind": "LOCAL_DIRECTORY"
    }).status_code == 409


@pytest.mark.skipif(os.name != "nt", reason="Windows drive validation")
def test_local_directory_rejects_customer_drive_network_traversal_and_links(setup_phase2, tmp_path):
    client, _, _ = setup_phase2
    for path in ("X:\\claims", "N:\\claims", "\\\\server\\share", "C:\\safe\\..\\customer"):
        response = client.post("/api/v1/datasets", json={
            "name": "not-allowed", "source_root": path, "source_kind": "LOCAL_DIRECTORY"
        })
        assert response.status_code == 422, (path, response.text)
    local = tmp_path / "local"
    local.mkdir()
    link = tmp_path / "linked"
    try:
        link.symlink_to(local, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Creating symlinks needs Windows developer privileges")
    with pytest.raises(SourceError):
        local_directory(str(link))


def test_picker_does_not_open_for_nonlocal_origin(setup_phase2, monkeypatch):
    from app.api.v1 import phase2_routes
    client, _, _ = setup_phase2
    monkeypatch.setattr(phase2_routes, "choose_local_folder", lambda: (_ for _ in ()).throw(AssertionError("opened")))
    response = client.post("/api/v1/datasets/pick-local-folder", headers={"origin": "https://evil.example"})
    assert response.status_code == 403
