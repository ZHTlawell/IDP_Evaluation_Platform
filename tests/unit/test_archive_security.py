"""Additional archive boundary fixtures: local-only, no customer data."""
from __future__ import annotations
import io
import zipfile
import pytest
from app.modules.recognition.archive_extractor import UnsafeArchive, validate_zip, extract_safe


def test_zip_rejects_windows_absolute_path_and_ads():
    for name in (r"X:\customer\records.pdf", "safe/name:ads.json", "/root/escape.png"):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,"w") as archive:
            archive.writestr(name,b"stuff")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            with pytest.raises(UnsafeArchive):
                validate_zip(archive)


def test_zip_size_limits_are_enforced_during_extraction(tmp_path):
    workspace=tmp_path / "workspace"
    workspace.mkdir()
    path=workspace / "export.zip"
    with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("result/original.json",b"a"*128)
    with pytest.raises(UnsafeArchive):
        extract_safe(path,workspace/"ready",workspace,max_total_bytes=100)
    assert not (workspace/"ready").exists()


def test_zip_blocks_replaced_existing_output(tmp_path):
    root=tmp_path/"workspace"
    root.mkdir()
    archive=root/"export.zip"
    with zipfile.ZipFile(archive,"w") as z:
        z.writestr("result.json",b"{}")
    target=root/"existing"
    target.mkdir()
    (target/"keep.txt").write_bytes(b"original")
    with pytest.raises(UnsafeArchive):
        extract_safe(archive,target,root)
    assert (target/"keep.txt").read_bytes()==b"original"
