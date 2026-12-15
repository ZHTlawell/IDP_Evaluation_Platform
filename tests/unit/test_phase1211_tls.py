"""Phase 12.11 TLS trust policy, safe read-only probe and diagnostics."""
from __future__ import annotations

from io import BytesIO
from unittest.mock import MagicMock
import ssl
import sys
from pathlib import Path

import pytest
import requests

from app.integrations.idp.transport import RequestsTransport, NativeTrustAdapter
from app.integrations.idp.connectivity import probe_idp_tls
from app.modules.recognition.failure_diagnostics import safe_exception_code, upload_issue_code
from app.integrations.idp.operations import UnknownUploadResult


def test_tls_trust_modes_and_fail_closed(tmp_path):
    default = RequestsTransport()
    assert default.trust_mode == "certifi"
    assert default._policy("https://example.invalid/api")[1] is True

    with pytest.raises(ValueError, match="Unknown"):
        RequestsTransport(trust_mode="insecure")

    if sys.platform == "win32":
        native = RequestsTransport(trust_mode="windows")
        assert isinstance(native.session.get_adapter("https://example.invalid/"), NativeTrustAdapter)
        assert isinstance(native.session.get_adapter("https://example.invalid/")._native_context, ssl.SSLContext)
        assert native._policy("https://example.invalid/")[1] is True
        with pytest.raises(ValueError, match="cannot"):
            RequestsTransport(trust_mode="windows", verify_tls=False,
                              environment="test", allowed_test_hosts=("example.invalid",))
    else:
        with pytest.raises(ValueError, match="Windows"):
            RequestsTransport(trust_mode="windows")

    with pytest.raises(ValueError, match="absolute"):
        RequestsTransport(trust_mode="custom_ca", ca_bundle="relative.pem")
    with pytest.raises(ValueError, match="exist"):
        RequestsTransport(trust_mode="custom_ca", ca_bundle=str(tmp_path / "missing.pem"))
    cert = tmp_path / "fake.pem"
    cert.write_text("not a real certificate")
    custom = RequestsTransport(trust_mode="custom_ca", ca_bundle=str(cert))
    assert custom._policy("https://example.invalid/")[1] == str(cert)
    with pytest.raises(ValueError, match="only valid"):
        RequestsTransport(trust_mode="certifi", ca_bundle=str(cert))
def test_download_uses_same_tls_policy_without_authorization():
    session = MagicMock()
    response = MagicMock()
    response.is_redirect = False
    response.raise_for_status.return_value = None
    response.iter_content.return_value = [b"abc", b"123"]
    session.get.return_value.__enter__.return_value = response
    transport = RequestsTransport(session=session, trust_mode="certifi")
    target = BytesIO()
    size, digest = transport.download_to("https://example.invalid/download", target, max_bytes=20)
    assert size == 6 and target.getvalue() == b"abc123"
    assert session.get.call_args.kwargs["verify"] is True
    assert "Authorization" not in session.get.call_args.kwargs["headers"]


def test_probe_no_key_no_post_no_response_body_and_401_is_tls_success():
    session = MagicMock()
    response = MagicMock(status_code=401)
    session.get.return_value = response
    t = RequestsTransport(session=session)
    result = probe_idp_tls("https://example.invalid/admin-api/", t)
    assert result.ok and result.status_code == 401 and result.error_code is None
    assert result.trust_mode == "certifi"
    assert session.get.call_count == 1
    assert session.post.call_count == 0
    kw = session.get.call_args.kwargs
    assert kw["allow_redirects"] is False
    assert "Authorization" not in kw["headers"]
    assert "example.invalid" not in result.__repr__()


def test_probe_ssl_failure_yields_safe_code():
    session = MagicMock()
    session.get.side_effect = requests.exceptions.SSLError(
        "SENSITIVE_KEY=https://example.invalid/secret?token=private"
    )
    result = probe_idp_tls("https://example.invalid/admin-api/", RequestsTransport(session=session))
    assert not result.ok and result.error_code == "SSL_ERROR"
    assert "secret" not in str(result)


def test_upload_error_wrap_keeps_classification_without_secrets():
    try:
        raise requests.exceptions.SSLError("PRIVATE_TOKEN")
    except requests.exceptions.SSLError as exc:
        try:
            raise UnknownUploadResult("unknown") from exc
        except UnknownUploadResult as wrapped:
            assert upload_issue_code(wrapped) == "SSL_ERROR"
    assert safe_exception_code(requests.exceptions.ProxyError("PRIVATE_TOKEN")) == "PROXY_ERROR"
