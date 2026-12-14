"""Requests transport with narrowly scoped test-only HTTP/TLS bypass.

Never use for production. No redirects and no Bearer token on signed downloads.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
import hashlib
import requests


class TransportError(RuntimeError):
    pass


@dataclass(frozen=True)
class SafeResponse:
    status_code: int
    body: Any


class RequestsTransport:
    def __init__(self, *, session: requests.Session | None = None,
                 connect_timeout: float = 10, read_timeout: float = 120,
                 ca_bundle: str | None = None, environment: str = "production",
                 verify_tls: bool = True, allow_test_http: bool = False,
                 allowed_test_hosts: tuple[str, ...] = ()):
        if connect_timeout <= 0 or read_timeout <= 0:
            raise ValueError("Timeouts must be positive")
        if not verify_tls and (environment != "test" or not allowed_test_hosts):
            raise ValueError("TLS verification may be disabled only for allowlisted test hosts")
        if allow_test_http and (environment != "test" or not allowed_test_hosts):
            raise ValueError("HTTP may be enabled only for allowlisted test hosts")
        self.session = session or requests.Session()
        self.timeout = (connect_timeout, read_timeout)
        self.ca_bundle = ca_bundle
        self.environment = environment
        self.verify_tls = verify_tls
        self.allow_test_http = allow_test_http
        self.allowed_test_hosts = frozenset(h.lower() for h in allowed_test_hosts)

    def _policy(self, url: str) -> tuple[str, bool | str]:
        parsed = urlsplit(url)
        if not parsed.hostname or parsed.username or parsed.password:
            raise TransportError("Malformed endpoint URL")
        host = parsed.hostname.lower()
        if parsed.scheme == "https":
            if not self.verify_tls and (self.environment != "test" or host not in self.allowed_test_hosts):
                raise TransportError("TLS bypass is restricted to configured test hosts")
            return host, (self.ca_bundle or True) if self.verify_tls else False
        if parsed.scheme == "http" and self.environment == "test" and self.allow_test_http and host in self.allowed_test_hosts:
            return host, True
        raise TransportError("HTTP endpoint is not allowlisted for test environment")

    def request(self, method: str, url: str, *, headers: dict | None = None,
                json: dict | None = None, files: Any = None,
                data: dict | None = None) -> SafeResponse:
        _, verify = self._policy(url)
        response = self.session.request(
            method, url, headers=headers, json=json, files=files, data=data,
            timeout=self.timeout, verify=verify, allow_redirects=False,
        )
        response.raise_for_status()
        try:
            body = response.json()
        except ValueError as exc:
            raise TransportError("IDP returned an invalid JSON response") from exc
        return SafeResponse(response.status_code, body)

    def download_to(self, signed_url: str, output, *, max_bytes: int) -> tuple[int, str]:
        """Signed URL: no Authorization header, no redirect, stream to caller-owned file."""
        _, verify = self._policy(signed_url)
        hasher = hashlib.sha256()
        size = 0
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
                    raise TransportError("ZIP download exceeded configured size limit")
                output.write(chunk)
                hasher.update(chunk)
        return size, hasher.hexdigest()
