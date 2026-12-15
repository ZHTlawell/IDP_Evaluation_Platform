from pathlib import Path
from app.modules.annotation import service


def test_long_bill_name_uses_short_temp_name(tmp_path, monkeypatch):
    target = tmp_path / ("bill_" + "a" * 100 + ".json")
    original = service.tempfile.mkstemp
    def checked(*args, **kwargs):
        assert len(kwargs["prefix"]) <= 8
        return original(*args, **kwargs)
    monkeypatch.setattr(service.tempfile, "mkstemp", checked)
    service._atomic_write(target, b'{"ok": true}')
    assert target.read_bytes() == b'{"ok": true}'
    assert list(tmp_path.iterdir()) == [target]


def test_extended_path_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "WORKSPACE", tmp_path)
    relative = "standard_answers/" + "/".join(["a" * 100] * 3) + "/answer.json"
    _, target = service._ensure_answer_parent(relative)
    service._atomic_write(target, b"first")
    assert service._workspace_file(relative).read_bytes() == b"first"
    service._atomic_write(target, b"second")
    assert service._workspace_file(relative).read_bytes() == b"second"
    target.unlink()


def test_replace_retry(tmp_path, monkeypatch):
    target = tmp_path / "answer.json"
    original = service.os.replace
    calls = []
    def flaky(src, dst):
        calls.append(1)
        if len(calls) == 1:
            exc = PermissionError("fixture")
            exc.winerror = 5
            raise exc
        return original(src, dst)
    monkeypatch.setattr(service.os, "replace", flaky)
    service._atomic_write(target, b"ok")
    assert len(calls) == 2
    assert target.read_bytes() == b"ok"


def test_replace_failure_preserves_old_file(tmp_path, monkeypatch):
    import pytest
    target = tmp_path / "answer.json"
    target.write_bytes(b"old")
    def fail(src, dst):
        exc = PermissionError("fixture")
        exc.winerror = 32
        raise exc
    monkeypatch.setattr(service.os, "replace", fail)
    monkeypatch.setattr(service.time, "sleep", lambda _: None)
    with pytest.raises(PermissionError):
        service._atomic_write(target, b"new")
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]
