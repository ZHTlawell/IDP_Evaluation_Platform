import json
import os
from app.workers import heartbeat


def test_progress_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(heartbeat, "WORKSPACE", tmp_path)
    heartbeat.mark("worker", "checking")
    heartbeat.mark("worker", "idle")
    path = tmp_path / "recovery" / f"heartbeat-worker-{os.getpid()}.json"
    data = json.loads(path.read_text())
    assert data["state"] == "idle"
    assert data["pid"] == os.getpid()
    assert not path.with_suffix(".tmp").exists()
