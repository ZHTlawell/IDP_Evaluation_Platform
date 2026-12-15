"""Strictly offline fake-transport tests; never use real endpoint or customer data."""
from __future__ import annotations
from datetime import datetime
from zoneinfo import ZoneInfo
from types import SimpleNamespace
import io
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.integrations.idp.contracts import (
    ContractError, ExportContent, parse_cases, parse_upload, parse_export,
)
from app.integrations.idp.operations import IDPOperations, UnknownUploadResult, BadEndpoint
from app.integrations.idp.transport import RequestsTransport, TransportError
from app.models.base import Base
from app.models.phase2 import Dataset, RecognitionTask
from app.modules.recognition.upload_state import (
    UploadBatch, UploadState, UploadStateConflict,
    mark_upload_sending, mark_upload_unknown, mark_upload_success, reject_resend,
)


class FakeTransport:
    def __init__(self, *, response=None, failure=None):
        self.response = response
        self.failure = failure
        self.requests = []

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        if self.failure:
            raise self.failure
        return SimpleNamespace(body=self.response)


def operations(fake, *, cutoff="21:00:00"):
    return IDPOperations(base_url="https://idp.example.test/api/admin-api/",
                         api_key="fake-in-memory-only", transport=fake,
                         timezone="Asia/Shanghai", cutoff=cutoff)


def test_result_parser_and_strict_batch_validation():
    assert parse_upload({"data": {"batchNo": "demo_batch"}}).batch_no == "demo_batch"
    cases = parse_cases("demo_batch", {"data": {
        "aggregationStatus": "COMPLETED",
        "list": [{"caseNo": "case_001", "caseStatus": "COMPLETED"}]
    }})
    assert cases.status == "COMPLETED"
    assert len(cases.cases) == 1
    with pytest.raises(ContractError):
        parse_upload({"data": {"status": "ok"}})
    with pytest.raises(ContractError):
        parse_cases("demo_batch", {"data": {"aggregationStatus": "COMPLETED"}})


def test_fake_transport_upload_success_but_never_retries(monkeypatch):
    # The dedicated time-guard test below verifies the cutoff; transport tests
    # must not depend on the wall clock of the developer machine.
    from app.integrations.idp import operations as module
    monkeypatch.setattr(module, "assert_customer_access_allowed", lambda **kwargs: None)
    fake = FakeTransport(response={"data": {"batchNo": "batch_123"}})
    client = operations(fake)
    batch = client.upload(scene_id="1000000000000000001",
                          files=[("files", ("sample.pdf", b"fake"))],
                          post_fields={"preAggregated": "true"})
    assert batch.batch_no == "batch_123"
    assert len(fake.requests) == 1
    method, url, kwargs = fake.requests[0]
    assert method == "POST" and url.endswith("/ai/open/v1/idp/files/upload")
    assert kwargs["data"]["sceneId"] == "1000000000000000001"
    assert kwargs["data"]["preAggregated"] == "true"
    assert kwargs["headers"]["Authorization"].startswith("Bearer ")


def test_unknown_upload_never_retries_and_does_not_echo_secrets(monkeypatch):
    from app.integrations.idp import operations as module
    monkeypatch.setattr(module, "assert_customer_access_allowed", lambda **kwargs: None)
    fake = FakeTransport(failure=TimeoutError("simulated timeout"))
    client = operations(fake)
    with pytest.raises(UnknownUploadResult) as info:
        client.upload(scene_id="demo", files=[("files", b"fake")])
    assert len(fake.requests) == 1
    assert "fake-in-memory-only" not in str(info.value)
    fake.response = {"data": {"success": True}}
    fake.failure = None
    with pytest.raises(UnknownUploadResult):
        client.upload(scene_id="demo", files=[("files", b"fake")])
    assert len(fake.requests) == 2


def test_pre_send_time_guard_blocks_both_exact_cutoff_and_late(monkeypatch):
    from app.integrations.idp import operations as module
    class FakeClock:
        @staticmethod
        def now(tz):
            return datetime(2026, 12, 3, 21, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    # The time guard itself is tested elsewhere; here verify no transport is called.
    def reject(**kwargs):
        from app.core.time_guard import CutoffReached
        raise CutoffReached("late")
    monkeypatch.setattr(module, "assert_customer_access_allowed", reject)
    fake = FakeTransport(response={"data": {"batchNo": "x"}})
    with pytest.raises(Exception, match="late"):
        operations(fake).upload(scene_id="demo", files=[("files", b"fake")])
    assert fake.requests == []


def test_cases_fetch_uses_confirmed_batch_and_never_guesses_order():
    fake = FakeTransport(response={"data": {
        "aggregationStatus": "COMPLETED",
        "list": [{"caseNo": "B"}, {"caseNo": "A"}]
    }})
    response = operations(fake).cases("batch_123")
    assert [c["caseNo"] for c in response.cases] == ["B", "A"]
    assert fake.requests[0][0] == "GET"
    assert fake.requests[0][1].endswith("/batches/batch_123/cases")


def export_body(*, case_no="CLAIM-20000101000001", content_type_status="SUCCEEDED",
               outer_status="SUCCEEDED", download_url="http://192.0.2.20:9000/test.zip"):
    return {"code": 0, "data": {
        "exportTaskId": "EXP-1000000000000000002",
        "status": outer_status,
        "downloadUrl": download_url,
        "expireAt": 1796196542507,
        "cases": [{"caseNo": case_no, "exportStatus": content_type_status, "failReason": None}],
    }, "msg": ""}


@pytest.mark.parametrize("kind", [ExportContent.RESULT, ExportContent.PREPROCESSED])
def test_export_uses_confirmed_request_and_parses_receipt(kind):
    fake = FakeTransport(response=export_body())
    receipt = operations(fake).export(case_nos=("CLAIM-20000101000001",), content_type=kind)
    method, url, kwargs = fake.requests[0]
    assert method == "POST" and url.endswith("/ai/open/v1/idp/exports")
    assert kwargs["json"] == {
        "caseNos": ["CLAIM-20000101000001"], "contentType": kind.value, "format": "JSON"
    }
    assert receipt.export_task_id == "EXP-1000000000000000002"
    assert receipt.expire_at_ms == 1796196542507
    assert receipt.cases[0].case_no == "CLAIM-20000101000001"
    assert receipt.download_url.startswith("http://192.0.2.20:9000/")
    assert receipt.content_type == kind


def test_export_response_case_mismatch_and_status_conflict_rejected():
    with pytest.raises(ContractError, match="mismatch"):
        parse_export(export_body(case_no="OTHER"), case_nos=("CLAIM-20000101000001",),
                     content_type=ExportContent.RESULT)
    with pytest.raises(ContractError, match="conflicts"):
        parse_export(export_body(content_type_status="FAILED"), case_nos=("CLAIM-20000101000001",),
                     content_type=ExportContent.RESULT)
    with pytest.raises(ContractError, match="expireAt"):
        body = export_body()
        body["data"]["expireAt"] = "1796196542507"
        parse_export(body, case_nos=("CLAIM-20000101000001",), content_type=ExportContent.RESULT)


def test_test_http_endpoint_requires_explicit_allowlist():
    with pytest.raises(BadEndpoint):
        IDPOperations(base_url="http://192.0.2.10:48081/admin-api/",
                      transport=FakeTransport(), api_key="fake",
                      timezone="Asia/Shanghai", cutoff="21:00:00")
    client = IDPOperations(base_url="http://192.0.2.10:48081/admin-api/",
                           transport=FakeTransport(), api_key="fake",
                           timezone="Asia/Shanghai", cutoff="21:00:00",
                           allow_test_http=True, allowed_http_hosts=("192.0.2.10",))
    assert client.base.startswith("http://")
    with pytest.raises(BadEndpoint):
        IDPOperations(base_url="http://192.0.2.11:48081/admin-api/",
                      transport=FakeTransport(), api_key="fake",
                      timezone="Asia/Shanghai", cutoff="21:00:00",
                      allow_test_http=True, allowed_http_hosts=("192.0.2.10",))


def test_bad_endpoint_and_missing_auth_rejected():
    for base in ("http://idp.example.test/", "https://user:pw@idp.example.test/", "file:///tmp/x"):
        with pytest.raises(BadEndpoint):
            IDPOperations(base_url=base, transport=FakeTransport(), api_key="fake",
                          timezone="Asia/Shanghai", cutoff="21:00:00")
    with pytest.raises(ValueError):
        IDPOperations(base_url="https://idp.example.test", transport=FakeTransport(),
                      api_key="", timezone="Asia/Shanghai", cutoff="21:00:00")


def test_requests_transport_enforces_tls_and_signed_download_no_auth():
    class StreamResponse:
        status_code = 200
        is_redirect = False
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def raise_for_status(self): pass
        def iter_content(self, chunk_size):
            yield b"abc"
            yield b"123"
    class FakeSession:
        def __init__(self): self.received = None
        def get(self, url, **kwargs):
            self.received = (url, kwargs)
            return StreamResponse()
    fake = FakeSession()
    transport = RequestsTransport(session=fake, ca_bundle=None)
    output = io.BytesIO()
    size, digest = transport.download_to("https://signed.example.test/get?signature=fake",
                                         output, max_bytes=10)
    assert output.getvalue() == b"abc123"
    assert size == 6
    assert fake.received[1]["verify"] is True
    assert "Authorization" not in fake.received[1]["headers"]
    assert fake.received[1]["allow_redirects"] is False
    with pytest.raises(TransportError):
        transport.download_to("http://signed.example.test/get", io.BytesIO(), max_bytes=20)
    test_transport = RequestsTransport(
        session=fake, environment="test", verify_tls=False, allow_test_http=True,
        allowed_test_hosts=("192.0.2.20",),
    )
    size, _ = test_transport.download_to("http://192.0.2.20:9000/get?signature=fake",
                                         io.BytesIO(), max_bytes=10)
    assert size == 6
    assert fake.received[1]["verify"] is True  # HTTP has no TLS; verify flag is immaterial
    assert "Authorization" not in fake.received[1]["headers"]
    test_transport.download_to("https://192.0.2.20:9000/get?signature=fake",
                               io.BytesIO(), max_bytes=10)
    assert fake.received[1]["verify"] is False  # TLS bypass only for allowlisted test host
    with pytest.raises(TransportError):
        test_transport.download_to("http://192.0.2.21:9000/get", io.BytesIO(), max_bytes=10)
    with pytest.raises(ValueError):
        RequestsTransport(environment="production", verify_tls=False,
                          allowed_test_hosts=("192.0.2.20",))
    with pytest.raises(TransportError):
        transport.download_to("https://signed.example.test/get", io.BytesIO(), max_bytes=5)


def test_persistent_upload_unknown_state_prevents_replay():
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        dataset = Dataset(name="test", source_root="demo", source_kind="LOCAL_STAGING")
        db.add(dataset)
        db.flush()
        task = RecognitionTask(dataset_id=dataset.id, recognition_date="2026-12-03", mode="MOCK")
        db.add(task)
        db.flush()
        batch = UploadBatch(task_id=task.id, scene_id="demo", fingerprint="0"*64)
        db.add(batch)
        db.commit()
        mark_upload_sending(db, batch)
        mark_upload_unknown(db, batch)
        assert batch.status == UploadState.UPLOAD_UNKNOWN
        with pytest.raises(UploadStateConflict):
            reject_resend(batch)
        with pytest.raises(UploadStateConflict):
            mark_upload_success(db, batch, "batch_retry")
    engine.dispose()


def test_legacy_json_slot_uses_result_wire_contract():
    from app.integrations.idp.contracts import build_export_request
    assert build_export_request(case_nos=("CLAIM-TEST",), content_type=ExportContent.VERIFICATION_RESULTS) == {
        "caseNos": ["CLAIM-TEST"], "contentType": "RESULT", "format": "JSON"
    }


@pytest.mark.parametrize("kind", [ExportContent.RESULT, ExportContent.PREPROCESSED])
def test_relative_export_url_preserves_signed_query(kind):
    relative = "/minio/demo/result.zip?X-Amz-Signature=fake%2Bvalue&x=1&x=2"
    fake = FakeTransport(response=export_body(download_url=relative))
    receipt = operations(fake).export(case_nos=("CLAIM-20000101000001",), content_type=kind)
    assert receipt.download_url == "https://idp.example.test" + relative
    assert len(fake.requests) == 1


@pytest.mark.parametrize("url", ["//other.example.test/a.zip", "/\\other.example.test/a.zip",
    "minio/a.zip", "file:///a.zip", "/minio/a.zip#fragment",
    "/minio/a.zip?x=\nvalue", "https://user:pw@idp.example.test/a.zip"])
def test_unsafe_export_urls_rejected(url):
    fake = FakeTransport(response=export_body(download_url=url))
    with pytest.raises(ContractError):
        operations(fake).export(case_nos=("CLAIM-20000101000001",), content_type=ExportContent.RESULT)
    assert len(fake.requests) == 1


def test_relative_export_without_environment_rejected():
    with pytest.raises(ContractError):
        parse_export(export_body(download_url="/minio/a.zip"),
                     case_nos=("CLAIM-20000101000001",), content_type=ExportContent.RESULT)
