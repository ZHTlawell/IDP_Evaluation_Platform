"""Synthetic archive pipeline tests; no real IDP or customer data."""
from __future__ import annotations
import io
import time
import zipfile
from pathlib import Path
import pytest

from app.integrations.idp.contracts import ExportContent, parse_export
from app.modules.recognition.export_archiver import archive_export, ExportArchiveError


class FakeDownloader:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.urls = []
    def download_to(self, url, output, *, max_bytes):
        self.urls.append(url)
        if len(self.payload) > max_bytes:
            raise ValueError("too large")
        output.write(self.payload)
        import hashlib
        return len(self.payload), hashlib.sha256(self.payload).hexdigest()


def make_receipt(*, task_id="EXP-test", url="http://192.0.2.20:9000/signed.zip"):
    return parse_export({
        "code": 0, "data": {
            "exportTaskId": task_id, "status": "SUCCEEDED", "downloadUrl": url,
            "expireAt": int(time.time()*1000)+3600000,
            "cases": [{"caseNo": "case-1", "exportStatus": "SUCCEEDED", "failReason": None}]
        }
    }, case_nos=("case-1",), content_type=ExportContent.PREPROCESSED)


def zip_bytes():
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("CLAIM-001_D1.png",b"synthetic image bytes")
    return buf.getvalue()


def test_archive_export_downloads_and_extracts_under_workspace(tmp_path):
    root=tmp_path/"workspace"
    root.mkdir()
    downloader=FakeDownloader(zip_bytes())
    result=archive_export(receipt=make_receipt(),downloader=downloader,workspace=root)
    assert result.content_type=="PREPROCESSED"
    assert result.size==len(zip_bytes())
    assert (root/result.zip_relative_path).is_file()
    assert len(result.extracted_relative_paths)==1
    assert (root/result.extracted_relative_paths[0]).read_bytes()==b"synthetic image bytes"
    assert len(downloader.urls)==1
    assert "signed.zip" in downloader.urls[0]


def test_archive_export_rejects_expired_signed_url(tmp_path):
    root=tmp_path/"workspace"
    root.mkdir()
    receipt=parse_export({
        "code":0,"data":{
            "exportTaskId":"EXP-old","status":"SUCCEEDED",
            "downloadUrl":"http://192.0.2.20:9000/old.zip",
            "expireAt":int(time.time()*1000)-1000,
            "cases":[{"caseNo":"case-1","exportStatus":"SUCCEEDED","failReason":None}]
        }
    },case_nos=("case-1",),content_type=ExportContent.RESULT)
    with pytest.raises(ExportArchiveError,match="expired"):
        archive_export(receipt=receipt,downloader=FakeDownloader(zip_bytes()),workspace=root)


def test_archive_export_never_overwrites_existing_zip(tmp_path):
    root=tmp_path/"workspace"
    root.mkdir()
    receipt=make_receipt()
    downloader=FakeDownloader(zip_bytes())
    archive_export(receipt=receipt,downloader=downloader,workspace=root)
    with pytest.raises(ExportArchiveError,match="already exists"):
        archive_export(receipt=receipt,downloader=downloader,workspace=root)
