import json
from unittest.mock import Mock
import pytest
from app.workers import heartbeat


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(heartbeat, "WORKSPACE", tmp_path)
    monkeypatch.setattr(heartbeat, "_failed_roles", set())
    monkeypatch.setattr(heartbeat.time, "sleep", Mock())
    monkeypatch.setattr(heartbeat, "emit_event", Mock())


@pytest.mark.parametrize("role", ["worker", "live"])
def test_transient_replace_failure(monkeypatch, tmp_path, role):
    original = heartbeat.os.replace
    replace = Mock(side_effect=[PermissionError(5, "denied"), None])
    def flaky(src, dst):
        replace(src, dst)
        original(src, dst)
    monkeypatch.setattr(heartbeat.os, "replace", flaky)
    heartbeat.mark(role, "idle")
    assert replace.call_count == 2
    target = next((tmp_path / "recovery").glob("*.json"))
    assert json.loads(target.read_text())["state"] == "idle"


def test_persistent_failure_preserves_marker_and_recovers(monkeypatch, tmp_path):
    heartbeat.mark("live", "checking")
    target = next((tmp_path / "recovery").glob("*.json"))
    old = target.read_bytes()
    original = heartbeat.os.replace
    fail = Mock(side_effect=PermissionError(5, "denied"))
    monkeypatch.setattr(heartbeat.os, "replace", fail)
    heartbeat.mark("live", "processed")
    heartbeat.mark("live", "idle")
    assert fail.call_count == 8
    assert target.read_bytes() == old
    assert heartbeat.emit_event.call_count == 1
    monkeypatch.setattr(heartbeat.os, "replace", original)
    heartbeat.mark("live", "idle")
    assert json.loads(target.read_text())["state"] == "idle"
    assert heartbeat.emit_event.call_args.args[1] == "heartbeat_write_recovered"


def test_directory_failure_nonfatal(monkeypatch, tmp_path):
    (tmp_path / "recovery").write_text("not a directory")
    heartbeat.mark("live", "idle")
    assert heartbeat.emit_event.call_args.args[1] == "heartbeat_write_failed"
