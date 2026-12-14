"""Phase 11.1 adapter factory tests; no customer API calls."""
from __future__ import annotations

from types import SimpleNamespace
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.integrations.idp import live_factory as factory
from app.models.base import Base
from app.models.phase10 import ApiEnvironment


@pytest.fixture
def database():
    engine = create_engine("sqlite+pysqlite:///:memory:",
                           connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            yield db
    finally:
        engine.dispose()


def fake_config(*, enabled=True, verify_tls=True, allow_http=True, environment="test"):
    return {"environment": environment, "security": {
        "idp_api_enabled": enabled, "verify_tls": verify_tls,
        "allow_test_http": allow_http,
        "allowed_test_hosts": ["192.0.2.10"],
        "customer_timezone": "Asia/Shanghai", "access_cutoff": "21:00:00",
    }, "idp": {"connect_timeout_seconds": 10, "read_timeout_seconds": 120}}


def create_environment(db, code="TEST", url="http://192.0.2.10:48081/admin-api"):
    db.add(ApiEnvironment(code=code, name=code, base_url=url,
                          credential_env_var="", enabled=True))
    db.commit()


def test_disabled_switch_blocks_before_credential_lookup(database, monkeypatch):
    create_environment(database)
    monkeypatch.setattr(factory, "get_platform_config", lambda: fake_config(enabled=False))
    with pytest.raises(factory.LiveIDPConfigurationError, match="disabled"):
        factory.build_live_operations(database, "TEST")


def test_allowlisted_test_http_and_direct_key_without_network(database, monkeypatch):
    create_environment(database)
    monkeypatch.setattr(factory, "get_platform_config", lambda: fake_config(verify_tls=False))
    monkeypatch.setattr(factory, "resolve_environment_api_key", lambda _: "SYNTHETIC-ONLY")
    class NoNetworkTransport:
        def request(self, *args, **kwargs):
            raise AssertionError("network must not be called by factory")
    result = factory.build_live_operations(database, "TEST", transport=NoNetworkTransport())
    assert result.base == "http://192.0.2.10:48081/admin-api/"
    assert result.auth["Authorization"] == "Bearer SYNTHETIC-ONLY"


@pytest.mark.parametrize("code,url,settings", [
    ("TEST", "http://192.0.2.11:48081/admin-api", fake_config()),
    ("SAAS", "http://192.0.2.10:48081/admin-api", fake_config()),
    ("SAAS", "https://idp.example.test/api/admin-api", fake_config(verify_tls=False)),
])
def test_disallowed_policy_rejects_before_key_read(database, monkeypatch, code, url, settings):
    create_environment(database, code, url)
    monkeypatch.setattr(factory, "get_platform_config", lambda: settings)
    def no_key(_):
        raise AssertionError("must reject before credential access")
    monkeypatch.setattr(factory, "resolve_environment_api_key", no_key)
    with pytest.raises(factory.LiveIDPConfigurationError):
        factory.build_live_operations(database, code)


def test_key_error_is_masked(database, monkeypatch):
    create_environment(database, "SAAS", "https://idp.example.test/api/admin-api")
    monkeypatch.setattr(factory, "get_platform_config", lambda: fake_config())
    from app.core.credential_vault import CredentialVaultError
    def bad_key(_):
        raise CredentialVaultError("sensitive synthetic value")
    monkeypatch.setattr(factory, "resolve_environment_api_key", bad_key)
    with pytest.raises(factory.LiveIDPConfigurationError) as exc:
        factory.build_live_operations(database, "SAAS")
    assert "sensitive" not in str(exc.value)
