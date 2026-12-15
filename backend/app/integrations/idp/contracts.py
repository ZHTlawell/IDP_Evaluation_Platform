"""Validated DTOs for IDP upload, case polling and dual export contracts."""
from __future__ import annotations
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import urlsplit


class ContractError(ValueError):
    pass


class ExportContent(StrEnum):
    RESULT = "RESULT"
    PREPROCESSED = "PREPROCESSED"
    VERIFICATION_RESULTS = "VERIFICATION_RESULTS"


@dataclass(frozen=True)
class UploadedBatch:
    batch_no: str


@dataclass(frozen=True)
class CaseSnapshot:
    batch_no: str
    cases: tuple[Mapping[str, Any], ...]
    status: str | None


@dataclass(frozen=True)
class ExportCaseResult:
    case_no: str
    status: str
    fail_reason: str | None


@dataclass(frozen=True)
class ExportReceipt:
    export_task_id: str
    status: str
    download_url: str
    expire_at_ms: int
    cases: tuple[ExportCaseResult, ...]
    content_type: ExportContent

    @property
    def successful_cases(self) -> tuple[str, ...]:
        return tuple(item.case_no for item in self.cases if item.status == "SUCCEEDED")

    @property
    def failed_cases(self) -> tuple[ExportCaseResult, ...]:
        return tuple(item for item in self.cases if item.status != "SUCCEEDED")


def _unwrap(body: Any) -> Mapping[str, Any]:
    if not isinstance(body, Mapping):
        raise ContractError("IDP payload must be an object")
    if body.get("code") not in (None, 0, 200):
        raise ContractError("IDP response code is not success")
    data = body.get("data", body)
    if not isinstance(data, Mapping):
        raise ContractError("IDP response data must be an object")
    return data


def parse_upload(body: Any) -> UploadedBatch:
    data = _unwrap(body)
    batch_no = data.get("batchNo")
    if not isinstance(batch_no, str) or not batch_no.strip():
        raise ContractError("Upload response missing batchNo; manual reconciliation required")
    return UploadedBatch(batch_no=batch_no.strip())


def parse_cases(batch_no: str, body: Any) -> CaseSnapshot:
    data = _unwrap(body)
    items = data.get("list")
    if not isinstance(items, list):
        raise ContractError("Cases response missing list")
    if any(not isinstance(case, Mapping) for case in items):
        raise ContractError("Cases list contains unexpected type")
    status = data.get("aggregationStatus")
    if status is not None and not isinstance(status, str):
        raise ContractError("Cases aggregationStatus must be text")
    return CaseSnapshot(batch_no=batch_no, cases=tuple(items), status=status)


def build_export_request(*, case_nos: tuple[str, ...], content_type: ExportContent) -> dict[str, Any]:
    if not case_nos or any(not isinstance(x, str) or not x.strip() for x in case_nos):
        raise ContractError("caseNos must contain non-empty case numbers")
    if len(set(case_nos)) != len(case_nos):
        raise ContractError("Duplicate caseNos are not allowed")
    # Preserve the historical internal slot name; IDP expects RESULT on the wire.
    wire_type = ExportContent.RESULT if content_type == ExportContent.VERIFICATION_RESULTS else content_type
    return {"caseNos": list(case_nos), "contentType": wire_type.value, "format": "JSON"}


def parse_export(body: Any, *, case_nos: tuple[str, ...],
                 content_type: ExportContent, base_url: str | None = None) -> ExportReceipt:
    if not isinstance(body, Mapping) or body.get("code") != 0:
        raise ContractError("Export response outer code must equal 0")
    data = _unwrap(body)
    export_task_id = data.get("exportTaskId")
    status = data.get("status")
    download_url = data.get("downloadUrl")
    expire_at = data.get("expireAt")
    raw_cases = data.get("cases")
    if not isinstance(export_task_id, str) or not export_task_id.strip():
        raise ContractError("Export response missing exportTaskId")
    if status not in {"SUCCEEDED", "FAILED", "PROCESSING", "PENDING"}:
        raise ContractError("Export response has an unsupported status")
    # Acknowledged asynchronous tasks may not have a signed URL yet.
    # Never invent one or treat PENDING as a successful downloadable ZIP.
    if status == "SUCCEEDED" or download_url not in (None, ""):
        if not isinstance(download_url, str) or not download_url.strip():
            raise ContractError("Export response missing downloadUrl")
        # Root-relative signed paths belong to the frozen API environment origin.
        # Do not join against its /admin-api prefix or re-encode the signed query.
        if any(ord(ch) <= 32 or ord(ch) == 127 for ch in download_url) or "\\" in download_url or "#" in download_url:
            raise ContractError("Export downloadUrl is malformed")
        try:
            if download_url.startswith("/"):
                if download_url.startswith("//") or not base_url:
                    raise ContractError("Export downloadUrl is malformed")
                origin = urlsplit(base_url)
                if origin.scheme not in {"http", "https"} or not origin.hostname or origin.username or origin.password:
                    raise ContractError("Export base URL is malformed")
                download_url = f"{origin.scheme}://{origin.netloc}{download_url}"
            parsed = urlsplit(download_url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                raise ContractError("Export downloadUrl is malformed")
            _ = parsed.port
        except ValueError as exc:
            raise ContractError("Export downloadUrl is malformed") from None
    else:
        download_url = ""
    if status == "SUCCEEDED" or expire_at is not None:
        if isinstance(expire_at, bool) or not isinstance(expire_at, int) or expire_at <= 0:
            raise ContractError("expireAt must be a positive Unix millisecond timestamp")
    else:
        expire_at = 0
    if raw_cases is None and status != "SUCCEEDED":
        raw_cases = []
    if not isinstance(raw_cases, list):
        raise ContractError("Export response cases must be an array")
    results: list[ExportCaseResult] = []
    seen: set[str] = set()
    for item in raw_cases:
        if not isinstance(item, Mapping):
            raise ContractError("Export case item must be an object")
        case_no = item.get("caseNo")
        case_status = item.get("exportStatus")
        fail_reason = item.get("failReason")
        if not isinstance(case_no, str) or not case_no.strip():
            raise ContractError("Export case missing caseNo")
        if case_no in seen:
            raise ContractError(f"Duplicate caseNo in export response: {case_no}")
        if case_status not in {"SUCCEEDED", "FAILED", "PROCESSING", "PENDING"}:
            raise ContractError(f"Unsupported exportStatus for case {case_no}")
        if fail_reason is not None and not isinstance(fail_reason, str):
            raise ContractError(f"Invalid failReason for case {case_no}")
        seen.add(case_no)
        results.append(ExportCaseResult(case_no, case_status, fail_reason))
    requested = set(case_nos)
    if seen != requested and (seen or status == "SUCCEEDED"):
        missing, unexpected = sorted(requested-seen), sorted(seen-requested)
        raise ContractError(f"Export caseNos mismatch; missing={missing}, unexpected={unexpected}")
    if status == "SUCCEEDED" and any(x.status != "SUCCEEDED" for x in results):
        raise ContractError("Outer export SUCCEEDED conflicts with case-level failure/pending status")
    if status == "FAILED" and results and all(x.status == "SUCCEEDED" for x in results):
        raise ContractError("Outer export FAILED conflicts with all case-level success")
    if status == "SUCCEEDED" and not results:
        raise ContractError("Successful export contains no case results")
    return ExportReceipt(export_task_id.strip(), status, download_url, expire_at,
                         tuple(results), content_type)
