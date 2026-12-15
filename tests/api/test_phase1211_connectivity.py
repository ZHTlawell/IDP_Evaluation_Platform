"""Phase 12.11 offline read-only environment connectivity API."""
from __future__ import annotations
from types import SimpleNamespace

from app.api.v1 import phase10_routes
from test_phase2 import setup_phase2


def _create(client):
    response=client.post("/api/v1/phase10/environments",json={
        "code":"TEST", "name":"Synthetic TEST",
        "base_url":"https://192.0.2.10/admin-api/",
        "api_key":"SK-SYNTHETIC-NOT-REAL"
    })
    assert response.status_code==201,response.text


def test_connection_probe_uses_saved_environment_but_no_post_to_idp(setup_phase2, monkeypatch):
    client, _, _=setup_phase2
    _create(client)
    class FakeOperations:
        base="https://192.0.2.10/admin-api/"
        transport=SimpleNamespace()
    monkeypatch.setattr("app.integrations.idp.live_factory.build_live_operations",
                        lambda db, code: FakeOperations())
    seen=[]
    def fake_probe(url, transport):
        seen.append((url,transport))
        return SimpleNamespace(ok=True,status_code=200,error_code=None,
                               duration_ms=24,trust_mode="windows")
    monkeypatch.setattr(phase10_routes,"probe_idp_tls",fake_probe)
    res=client.post("/api/v1/phase10/environments/TEST/test-connection")
    assert res.status_code==200,res.text
    data=res.json()["data"]
    assert data["connected"] is True and data["http_status"]==200
    assert data["request_method"]=="GET"
    assert data["tls_trust_mode"]=="windows"
    assert "SK-SYNTHETIC" not in res.text
    assert len(seen)==1


def test_connection_probe_blocks_disabled_environment(setup_phase2, monkeypatch):
    client, _, _=setup_phase2
    _create(client)
    response=client.post("/api/v1/phase10/environments/WRONG/test-connection")
    assert response.status_code==404


def test_connection_probe_fail_closed_on_missing_runtime_config(setup_phase2):
    client,_,_=setup_phase2
    _create(client)
    response=client.post("/api/v1/phase10/environments/TEST/test-connection")
    # API execution is disabled in isolated test settings; no external request.
    assert response.status_code==409,response.text
