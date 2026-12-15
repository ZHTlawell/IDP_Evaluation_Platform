"""Phase 11.9: safe durable exception classification without response bodies/secrets.

Failures are recorded as bounded error CODES. Non-idempotent export requests
are never automatically replayed even when an HTTP status suggests failure.
"""
from __future__ import annotations

from http import HTTPStatus
from sqlalchemy.orm import Session

from app.models.worker_job import OperationLog
from app.core.logging_config import emit_event


def safe_exception_code(exc: BaseException) -> str:
    """Stable, bounded diagnosis; never serialize signed URLs or API keys."""
    import requests

    if isinstance(exc, requests.exceptions.HTTPError):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if isinstance(status, int) and 100 <= status <= 599:
            return f"HTTP_{status}"
        return "HTTP_ERROR"
    if isinstance(exc, requests.exceptions.SSLError):
        return "SSL_ERROR"
    if isinstance(exc, requests.exceptions.ProxyError):
        return "PROXY_ERROR"
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return "CONNECT_TIMEOUT"
    if isinstance(exc, (requests.exceptions.ConnectionError, ConnectionError)):
        return "CONNECT_ERROR"
    if isinstance(exc, (requests.exceptions.ReadTimeout, TimeoutError)):
        return "READ_TIMEOUT"
    if isinstance(exc, requests.exceptions.RequestException):
        return "TRANSPORT_ERROR"
    from app.integrations.idp.transport import TransportError
    if isinstance(exc, TransportError):
        if isinstance(exc.__cause__, ValueError):
            return "INVALID_JSON_RESPONSE"
        return "TRANSPORT_ERROR"
    from app.integrations.idp.contracts import ContractError
    if isinstance(exc, ContractError):
        return "RESPONSE_CONTRACT_ERROR"
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return "INVALID_RESPONSE"
    return "EXECUTION_ERROR"


def upload_issue_code(exc: BaseException) -> str:
    """Return a bounded code even when the upload adapter wraps the exception.

    Never log exception messages, HTTP bodies, request URLs or credentials.
    A POST can have reached the remote service regardless of its error code.
    """
    from app.integrations.idp.operations import UnknownUploadResult
    root = exc.__cause__ if isinstance(exc, UnknownUploadResult) and exc.__cause__ else exc
    return safe_exception_code(root)


def log_upload_issue(db: Session, *, batch_id: str, code: str) -> None:
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
    safe = code if 1 <= len(code) <= 40 and all(ch in allowed for ch in code) else "EXECUTION_ERROR"
    db.add(OperationLog(
        entity_type="phase119_upload", entity_id=batch_id,
        action="upload_failure", result=safe,
    ))
    db.commit()
    emit_event("idp_api", "upload_unknown", level="ERROR", batch_id=batch_id,
               error_code=safe, stage="upload", status="UPLOAD_UNKNOWN")


def log_export_issue(db: Session, *, slot_id: str, code: str) -> None:
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
    safe = code if 1 <= len(code) <= 40 and all(ch in allowed for ch in code) else "EXECUTION_ERROR"
    db.add(OperationLog(
        entity_type="phase119_export",
        entity_id=slot_id,
        action="export_failure",
        result=safe,
    ))
    db.commit()
    emit_event("idp_api", "export_result_unknown", level="ERROR",
               slot_id=slot_id, error_code=safe, stage="export", status="UNKNOWN")
