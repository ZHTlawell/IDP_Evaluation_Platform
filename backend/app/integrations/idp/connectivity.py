"""Read-only IDP TLS connectivity check; no API key, uploads or mutations.

We intentionally use the same RequestsTransport and its trust configuration
as the real IDP client. A GET to the configured base endpoint is sufficient
to validate DNS/TCP/TLS; a 401/403 response still means TLS connected.
"""
from __future__ import annotations
from dataclasses import dataclass
from time import perf_counter
from urllib.parse import urlsplit

import requests

from app.integrations.idp.transport import RequestsTransport, TransportError
from app.modules.recognition.failure_diagnostics import safe_exception_code


@dataclass(frozen=True)
class ConnectivityResult:
    ok: bool
    status_code: int | None
    error_code: str | None
    duration_ms: int
    trust_mode: str


def probe_idp_tls(base_url: str, transport: RequestsTransport) -> ConnectivityResult:
    start = perf_counter()
    status = None
    code = None
    ok = False
    try:
        # Strictly GET to configured base URL, no Authorization header.
        transport._policy(base_url)
        response = transport.session.get(
            base_url, timeout=transport.timeout,
            verify=transport._policy(base_url)[1],
            allow_redirects=False, headers={"Accept": "application/json"},
        )
        status = response.status_code
        ok = True  # Any real HTTP response means TLS handshake succeeded.
    except requests.exceptions.RequestException as exc:
        code = safe_exception_code(exc)
    except (TransportError, OSError, ValueError) as exc:
        code = safe_exception_code(exc)
    duration = round((perf_counter() - start) * 1000)
    return ConnectivityResult(ok, status, code, duration, transport.trust_mode)
