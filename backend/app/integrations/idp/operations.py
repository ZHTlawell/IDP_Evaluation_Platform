"""IDP operations with exact export contract and environment-scoped HTTP policy."""
from __future__ import annotations
from typing import Protocol, Any
from urllib.parse import urljoin, urlsplit

from app.core.time_guard import assert_customer_access_allowed
from app.integrations.idp.contracts import (
    CaseSnapshot, ExportContent, ExportReceipt, UploadedBatch,
    build_export_request, parse_cases, parse_export, parse_upload,
)


class UnknownUploadResult(RuntimeError):
    """POST may have reached IDP: must reconcile before any retry."""


class BadEndpoint(ValueError):
    pass


class Transport(Protocol):
    def request(self, method: str, url: str, *, headers: dict | None = None,
                json: dict | None = None, files: Any = None, data: dict | None = None) -> Any: ...


def _validate_endpoint(base: str, *, allow_test_http: bool,
                       allowed_hosts: tuple[str, ...]) -> str:
    parsed = urlsplit(base)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise BadEndpoint("IDP base URL must not contain credentials/query")
    if parsed.scheme == "https":
        pass
    elif parsed.scheme == "http" and allow_test_http and parsed.hostname in allowed_hosts:
        pass
    else:
        raise BadEndpoint("HTTP is allowed only for explicitly allowlisted test endpoints")
    return base.rstrip("/") + "/"


class IDPOperations:
    """Transport is injected; test HTTP is restricted to explicit test host allowlists."""
    def __init__(self, *, base_url: str, transport: Transport,
                 api_key: str, timezone: str, cutoff: str,
                 allow_test_http: bool = False,
                 allowed_http_hosts: tuple[str, ...] = ()):
        if not api_key or not api_key.strip():
            raise ValueError("API key missing")
        self.base = _validate_endpoint(base_url, allow_test_http=allow_test_http,
                                       allowed_hosts=allowed_http_hosts)
        self.transport = transport
        self.auth = {"Authorization": "Bearer " + api_key}
        self.timezone = timezone
        self.cutoff = cutoff

    def _url(self, suffix: str) -> str:
        return urljoin(self.base, suffix.lstrip("/"))

    def upload(self, *, scene_id: str, files: Any,
               post_fields: dict[str, str] | None = None) -> UploadedBatch:
        assert_customer_access_allowed(timezone=self.timezone, cutoff=self.cutoff)
        if not scene_id or not scene_id.strip():
            raise ValueError("scene_id is required")
        if files is None:
            raise ValueError("files are required")
        fields = dict(post_fields or {})
        if "sceneId" in fields or "files" in fields:
            raise ValueError("sceneId and files must not be shadowed")
        fields["sceneId"] = scene_id
        try:
            response = self.transport.request(
                "POST", self._url("ai/open/v1/idp/files/upload"),
                headers=self.auth, data=fields, files=files,
            )
            return parse_upload(response.body)
        except Exception as exc:
            raise UnknownUploadResult(
                "UPLOAD_UNKNOWN: upload may have reached IDP; reconcile before retry"
            ) from exc

    def cases(self, batch_no: str) -> CaseSnapshot:
        if not batch_no or "/" in batch_no or "?" in batch_no or "#" in batch_no:
            raise ValueError("Invalid batch number")
        response = self.transport.request(
            "GET", self._url(f"ai/open/v1/idp/batches/{batch_no}/cases"), headers=self.auth,
        )
        return parse_cases(batch_no, response.body)

    def export(self, *, case_nos: tuple[str, ...], content_type: ExportContent) -> ExportReceipt:
        payload = build_export_request(case_nos=case_nos, content_type=content_type)
        response = self.transport.request(
            "POST", self._url("ai/open/v1/idp/exports"), headers=self.auth, json=payload,
        )
        return parse_export(response.body, case_nos=case_nos, content_type=content_type,
                            base_url=self.base)
