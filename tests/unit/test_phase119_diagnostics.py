"""Phase 11.9 safe export error diagnostics (never persist request payloads)."""
from __future__ import annotations

import requests
from app.modules.recognition.failure_diagnostics import safe_exception_code


def test_http_error_code_without_response_body():
    response=requests.Response()
    response.status_code=502
    response._content=b"sensitive bearer token and signed URL"
    err=requests.HTTPError("contains a sensitive signed url", response=response)
    assert safe_exception_code(err) == "HTTP_502"


def test_network_and_contract_error_codes():
    from app.integrations.idp.contracts import ContractError
    assert safe_exception_code(requests.ConnectTimeout("sensitive")) == "CONNECT_TIMEOUT"
    assert safe_exception_code(requests.exceptions.SSLError("sensitive")) == "SSL_ERROR"
    assert safe_exception_code(requests.exceptions.ProxyError("sensitive")) == "PROXY_ERROR"
    assert safe_exception_code(requests.ReadTimeout("sensitive")) == "READ_TIMEOUT"
    assert safe_exception_code(ContractError("sensitive")) == "RESPONSE_CONTRACT_ERROR"
    assert safe_exception_code(ValueError("sensitive")) == "INVALID_RESPONSE"
