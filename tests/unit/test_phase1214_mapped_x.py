"""Offline Windows path simulation; no real X drive access."""
from pathlib import PureWindowsPath
import pytest
from app.modules.data_source import customer_guard as guard

@pytest.mark.parametrize("target,allowed", [
    (r"\\demo.example.test\share\folder", True),
    (r"\\demo.example.test\share-other\folder", False),
    (r"\\other.example.test\share\folder", False),
    (r"C:\folder", False),
])
def test_mapped_root_containment(monkeypatch, target, allowed):
    root = PureWindowsPath("X:/")
    folder = root / "folder"
    mapping = {root: PureWindowsPath(r"\\demo.example.test\share"),
               folder: PureWindowsPath(target)}
    class FakePath:
        def __init__(self, value): self.value = PureWindowsPath(value)
        def __str__(self): return str(self.value)
        @property
        def parents(self): return tuple(FakePath(p) for p in self.value.parents)
        def is_symlink(self): return False
        def is_junction(self): return False
        def resolve(self, strict=True): return FakePath(mapping[self.value])
        def is_dir(self): return True
    monkeypatch.setattr(guard, "assert_x_path", lambda raw: FakePath(folder))
    monkeypatch.setattr(guard, "customer_access_allowed", lambda: None)
    if allowed:
        assert str(guard.customer_directory(str(folder))) == str(folder)
    else:
        with pytest.raises(guard.CustomerAccessDenied):
            guard.customer_directory(str(folder))
