from __future__ import annotations
import io
import zipfile
from pathlib import Path
import pytest

from app.modules.data_source.service import SourceError, source_directory
from app.modules.recognition.artifact_matcher import MatchError, match_exported_bills
from app.modules.recognition.archive_extractor import UnsafeArchive, validate_zip, extract_safe
from app.integrations.idp.client import IDPClient, IDPIntegrationUnavailable


def test_local_source_deny_traversal_and_absolute(tmp_path):
    (tmp_path / "demo").mkdir()
    assert source_directory("demo", base=tmp_path) == tmp_path / "demo"
    for path in ("../demo", "C:\\temp", "X:\\claims", "/tmp", "demo/../demo", ""):
        with pytest.raises(SourceError):
            source_directory(path, base=tmp_path)


def test_local_source_reject_link(tmp_path):
    (tmp_path / "real").mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "real", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Cannot create local symlink without privilege")
    with pytest.raises(SourceError):
        source_directory("link", base=tmp_path)


def test_match_with_explicit_type_and_unclassified():
    rows, errors = match_exported_bills(
        ["ticket_D1.png", "ticket_D2_P1.png"],
        ["ticket_D1.json"],
        {"ticket_D1": "HG02-001", "ticket_D2_P1": None}
    )
    assert errors == []
    assert [x.status for x in rows] == ["READY", "NO_ANNOTATION"]
    assert rows[1].classification_state == "UNCLASSIFIED"


def test_classified_missing_json_is_exception():
    rows, errors = match_exported_bills(["a.png"], [], {"a": "HG02-001"})
    assert rows[0].status == "EXCEPTION"
    assert errors == ["CLASSIFIED_JSON_MISSING:a"]


def test_unknown_classification_or_duplicate_rejected():
    with pytest.raises(MatchError):
        match_exported_bills(["a.png"], [], {})
    with pytest.raises(MatchError):
        match_exported_bills(["A.png", "a.jpeg"], [], {"A": "HG02-001"})
    with pytest.raises(MatchError):
        match_exported_bills([], ["a.json"], {})


def test_zip_blocks_traversal_and_duplicates(tmp_path):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("../escape.txt", b"x")
    raw.seek(0)
    with zipfile.ZipFile(raw) as archive:
        with pytest.raises(UnsafeArchive):
            validate_zip(archive)
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("A.json", b"{}")
        archive.writestr("a.json", b"{}")
    raw.seek(0)
    with zipfile.ZipFile(raw) as archive:
        with pytest.raises(UnsafeArchive):
            validate_zip(archive)


def test_safe_unpack_never_overwrites(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    archive_path = workspace / "result.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("result/bill.json", '{"fields":[]}')
    dest = workspace / "result"
    extracted = extract_safe(archive_path, dest, workspace)
    assert extracted[0].read_text(encoding="utf-8") == '{"fields":[]}'
    with pytest.raises(UnsafeArchive):
        extract_safe(archive_path, dest, workspace)


def test_real_idp_gate_fails_closed():
    with pytest.raises(IDPIntegrationUnavailable):
        IDPClient().upload()
