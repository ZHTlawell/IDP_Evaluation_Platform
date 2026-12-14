from __future__ import annotations

from test_phase2 import setup_phase2

def test_browse_only_local_staging(setup_phase2):
    client, _, root = setup_phase2
    (root / "batch" / "nested").mkdir(parents=True)
    (root / "batch" / "a.pdf").write_bytes(b"pdf fixture")
    (root / "batch" / "ignored.txt").write_text("ignore")
    root_result = client.get("/api/v1/datasets/browse")
    assert root_result.status_code == 200
    assert any(x["path"] == "batch" for x in root_result.json()["data"]["directories"])
    result = client.get("/api/v1/datasets/browse", params={"path": "batch"})
    assert result.status_code == 200
    payload = result.json()["data"]
    assert payload["path"] == "batch"
    assert [x["name"] for x in payload["files"]] == ["a.pdf"]
    assert [x["path"] for x in payload["directories"]] == ["batch/nested"]
    for invalid in ("../", "X:\\claims", "C:\\Windows", "/etc", "batch/../batch", "batch/unknown"):
        assert client.get("/api/v1/datasets/browse", params={"path": invalid}).status_code == 422


def test_duplicate_local_folder_registration_rejected(setup_phase2):
    client, _, root = setup_phase2
    (root / "sample").mkdir()
    first = client.post("/api/v1/datasets", json={"name": "alpha", "source_root": "sample"})
    assert first.status_code == 201
    again = client.post("/api/v1/datasets", json={"name": "beta", "source_root": "sample"})
    assert again.status_code == 409
