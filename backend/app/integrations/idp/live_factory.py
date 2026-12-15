"""Phase 11.1: construct a live IDP operations adapter only after policy checks.

This factory does not make network calls. Real execution must be invoked by
an independently authorized task runner, never during import or UI listing.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.core.credential_vault import CredentialVaultError, resolve_environment_api_key
from app.core.settings import get_platform_config
from app.integrations.idp.operations import IDPOperations
from app.integrations.idp.transport import RequestsTransport
from app.models.phase10 import ApiEnvironment


class LiveIDPConfigurationError(RuntimeError):
    """Safe-to-display, credential-free configuration error."""


def build_live_operations(
    db: Session, environment_code: str, *,
    transport: RequestsTransport | None = None,
) -> IDPOperations:
    """Return operations for a configured environment; no HTTP side effects.

    Preserve TEST's explicit HTTP/TLS exception only for allowlisted hosts.
    Never use TEST exceptions in SAAS. Credentials stay in process memory and
    are intentionally omitted from raised exceptions.
    """
    config = get_platform_config()
    security = config.get("security", {})
    if security.get("idp_api_enabled") is not True:
        raise LiveIDPConfigurationError("Real IDP API execution is disabled")
    code = environment_code.strip().upper()
    if code not in {"TEST", "SAAS"}:
        raise LiveIDPConfigurationError("Unknown API environment")
    row = db.get(ApiEnvironment, code)
    if row is None or not row.enabled:
        raise LiveIDPConfigurationError("API environment is missing or disabled")
    base_url = row.base_url.strip()
    parsed = urlsplit(base_url)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise LiveIDPConfigurationError("Invalid API endpoint")
    hosts = tuple(str(h).lower() for h in security.get("allowed_test_hosts", []))
    is_test = code == "TEST" and config.get("environment") == "test"
    test_host = is_test and parsed.hostname.lower() in hosts
    allow_http = bool(test_host and security.get("allow_test_http") is True)
    if parsed.scheme == "http" and not allow_http:
        raise LiveIDPConfigurationError("HTTP is not allowed for this API environment")
    if parsed.scheme not in {"https", "http"}:
        raise LiveIDPConfigurationError("API endpoint must use HTTP or HTTPS")
    if code == "SAAS" and (parsed.scheme != "https" or security.get("verify_tls") is not True):
        raise LiveIDPConfigurationError("SAAS requires verified HTTPS")
    verify_tls = security.get("verify_tls") is True
    if parsed.scheme == "https" and not verify_tls and not test_host:
        raise LiveIDPConfigurationError("Unverified TLS is restricted to allowlisted TEST hosts")
    try:
        key = resolve_environment_api_key(row)
    except CredentialVaultError:
        raise LiveIDPConfigurationError("API Key is missing or cannot be decrypted") from None
    if transport is None:
        tls_settings = config.get("idp", {})
        trust_mode = tls_settings.get("tls_trust_mode", "certifi")
        ca_bundle = tls_settings.get("tls_ca_bundle")
        if not isinstance(trust_mode, str) or trust_mode not in {"certifi", "windows", "custom_ca"}:
            raise LiveIDPConfigurationError("Invalid TLS trust mode")
        if trust_mode == "custom_ca" and (not isinstance(ca_bundle, str) or not ca_bundle.strip()):
            raise LiveIDPConfigurationError("Custom CA bundle is required")
        try:
            transport = RequestsTransport(
            environment="test" if is_test else "production",
            verify_tls=verify_tls,
            allow_test_http=allow_http,
            allowed_test_hosts=hosts if is_test else (),
            connect_timeout=float(config.get("idp", {}).get("connect_timeout_seconds", 10)),
            read_timeout=float(config.get("idp", {}).get("read_timeout_seconds", 120)),
            trust_mode=trust_mode,
            ca_bundle=ca_bundle if trust_mode == "custom_ca" else None,
        )
        except (ValueError, OSError) as exc:
            raise LiveIDPConfigurationError("TLS trust configuration is invalid") from None
    return IDPOperations(
        base_url=base_url,
        transport=transport,
        api_key=key,
        timezone=str(security["customer_timezone"]),
        cutoff=str(security["access_cutoff"]),
        allow_test_http=allow_http,
        allowed_http_hosts=hosts if is_test else (),
    )
