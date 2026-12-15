from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
import hashlib
import ssl
import sys
from time import perf_counter
import requests

from app.core.logging_config import emit_event
import truststore

class TransportError(RuntimeError):
    pass

@dataclass(frozen=True)
class SafeResponse:
    status_code: int
    body: Any

class NativeTrustAdapter(requests.adapters.HTTPAdapter):
    """Per-session native TLS trust, without process-global SSL injection."""

    def __init__(self, *args, **kwargs):
        self._native_context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        super().__init__(*args, **kwargs)

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = self._native_context
        return super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        proxy_kwargs["ssl_context"] = self._native_context
        return super().proxy_manager_for(proxy, **proxy_kwargs)

class RequestsTransport:
    def __init__(self, *, session: requests.Session | None = None,
                 connect_timeout: float = 10, read_timeout: float = 120,
                 ca_bundle: str | None = None, environment: str = "production",
                 verify_tls: bool = True, allow_test_http: bool = False,
                 allowed_test_hosts: tuple[str, ...] = (),
                 trust_mode: str = "certifi"):
        if connect_timeout <= 0 or read_timeout <= 0:
            raise ValueError("Timeouts must be positive")
        if trust_mode not in ("certifi", "windows", "custom_ca"):
            raise ValueError("Unknown TLS trust mode")
        if trust_mode == "windows" and sys.platform != "win32":
            raise ValueError("Windows trust mode requires Windows")
        if trust_mode == "custom_ca":
            if not ca_bundle or not Path(ca_bundle).is_absolute() or not Path(ca_bundle).is_file():
                raise ValueError("Custom CA file must exist at an absolute path")
            if Path(ca_bundle).suffix.lower() not in {".pem", ".crt"}:
                raise ValueError("Custom CA must be a PEM or CRT file")
        elif ca_bundle:
            raise ValueError("CA bundle is only valid with custom_ca")
        if not verify_tls and (environment != "test" or not allowed_test_hosts):
            raise ValueError("TLS bypass restricted to test allowlist")
        if not verify_tls and trust_mode != "certifi":
            raise ValueError("TLS trust mode cannot be combined with disabled validation")
        if allow_test_http and (environment != "test" or not allowed_test_hosts):
            raise ValueError("HTTP restricted to test allowlist")
        self.session = session or requests.Session()
        self.timeout = (connect_timeout, read_timeout)
        self.ca_bundle = ca_bundle
        self.environment = environment
        self.verify_tls = verify_tls
        self.allow_test_http = allow_test_http
        self.allowed_test_hosts = frozenset(h.lower() for h in allowed_test_hosts)
        self.trust_mode = trust_mode
        if trust_mode == "windows":
            self.session.mount("https://", NativeTrustAdapter())

    def _policy(self, url: str) -> tuple[str, bool | str]:
        parsed = urlsplit(url)
        if not parsed.hostname or parsed.username or parsed.password:
            raise TransportError("Malformed endpoint URL")
        host = parsed.hostname.lower()
        if parsed.scheme == "https":
            if not self.verify_tls and (self.environment != "test" or host not in self.allowed_test_hosts):
                raise TransportError("TLS bypass restricted to TEST allowlist")
            return host, (self.ca_bundle or True) if self.verify_tls else False
        if parsed.scheme == "http" and self.environment == "test" and self.allow_test_http and host in self.allowed_test_hosts:
            return host, True
        raise TransportError("Unapproved HTTP endpoint")

    def request(self, method: str, url: str, *, headers: dict | None = None,
                json: dict | None = None, files: Any = None,
                data: dict | None = None) -> SafeResponse:
        _, verify = self._policy(url)
        path = urlsplit(url).path
        stage = ("upload" if path.endswith("/files/upload") else
                 "poll" if "/batches/" in path and path.endswith("/cases") else
                 "export" if path.endswith("/exports") else "request")
        start = perf_counter()
        emit_event("idp_api", "request_started", stage=stage, status="STARTED")
        try:
            response = self.session.request(
                method, url, headers=headers, json=json, files=files, data=data,
                timeout=self.timeout, verify=verify, allow_redirects=False,
            )
            response.raise_for_status()
            try:
                body = response.json()
            except ValueError as exc:
                raise TransportError("IDP returned invalid JSON") from exc
            emit_event("idp_api", "request_finished", stage=stage, status="SUCCEEDED",
                       http_status=response.status_code,
                       duration_ms=round((perf_counter()-start)*1000))
            return SafeResponse(response.status_code, body)
        except Exception as exc:
            from app.modules.recognition.failure_diagnostics import safe_exception_code
            emit_event("idp_api", "request_failed", level="ERROR", stage=stage,
                       status="UNKNOWN" if method.upper() == "POST" else "FAILED",
                       error_code=safe_exception_code(exc),
                       duration_ms=round((perf_counter()-start)*1000),
                       exception=exc)
            raise

    def download_to(self, signed_url: str, output, *, max_bytes: int) -> tuple[int, str]:
        _, verify = self._policy(signed_url)
        hasher = hashlib.sha256()
        size = 0
        start = perf_counter()
        emit_event("idp_api", "download_started", stage="download", status="STARTED")
        try:
            with self.session.get(
                signed_url, stream=True, timeout=self.timeout, verify=verify,
                allow_redirects=False, headers={"Accept": "application/zip"},
            ) as response:
                if response.is_redirect:
                    raise TransportError("Signed URL redirects are not followed")
                response.raise_for_status()
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    size += len(chunk)
                    if size > max_bytes:
                        raise TransportError("ZIP exceeded configured limit")
                    output.write(chunk)
                    hasher.update(chunk)
            emit_event("idp_api", "download_finished", stage="download", status="SUCCEEDED",
                       duration_ms=round((perf_counter()-start)*1000))
            return size, hasher.hexdigest()
        except Exception as exc:
            from app.modules.recognition.failure_diagnostics import safe_exception_code
            emit_event("idp_api", "download_failed", level="ERROR", stage="download",
                       status="FAILED", error_code=safe_exception_code(exc),
                       duration_ms=round((perf_counter()-start)*1000),
                       exception=exc)
            raise
