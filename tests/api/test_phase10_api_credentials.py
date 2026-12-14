"""Phase 10.12 direct API Key storage stays encrypted and never leaks over API."""
from __future__ import annotations

import os
import pytest
from sqlalchemy.orm import Session

from app.core.credential_vault import (
    protect_api_key, reveal_api_key, resolve_environment_api_key,
)
from app.models.phase10 import ApiEnvironment
from test_phase2 import setup_phase2


def test_windows_dpapi_round_trip_and_error_masking():
    key = "SK-SYNTHETIC-NOT-REAL-123456"
    cipher = protect_api_key(key)
    assert isinstance(cipher, bytes) and cipher != key.encode()
    assert key.encode() not in cipher
    assert reveal_api_key(cipher) == key


def test_api_key_create_update_does_not_expose_credential(setup_phase2):
    client, engine, _ = setup_phase2
    secret1="SK-SYNTHETIC-NOT-REAL-CREATE"
    secret2="SK-SYNTHETIC-NOT-REAL-UPDATE"
    url="/api/v1/phase10/environments"
    payload={"code":"TEST","name":"本机测试","base_url":"http://192.0.2.10:48081/admin-api",
             "api_key":secret1}
    response=client.post(url,json=payload)
    assert response.status_code==201,response.text
    assert response.json()["data"]["api_key_configured"] is True
    assert secret1 not in response.text
    listing=client.get(url)
    assert listing.status_code==200
    assert secret1 not in listing.text
    assert "api_key" not in listing.json()["data"]["items"][0]
    with Session(engine) as db:
        row=db.get(ApiEnvironment,"TEST")
        assert row.credential_ciphertext and secret1.encode() not in row.credential_ciphertext
        assert resolve_environment_api_key(row)==secret1
    update=client.put(url+"/TEST",json={
        "code":"TEST","name":"更新名称","base_url":payload["base_url"]})
    assert update.status_code==200,update.text
    with Session(engine) as db:
        assert resolve_environment_api_key(db.get(ApiEnvironment,"TEST"))==secret1
    update=client.put(url+"/TEST",json={**payload,"name":"更新密钥","api_key":secret2})
    assert update.status_code==200,update.text
    assert secret2 not in update.text
    with Session(engine) as db:
        assert resolve_environment_api_key(db.get(ApiEnvironment,"TEST"))==secret2


def test_legacy_reference_remains_compatible(setup_phase2,monkeypatch):
    client, engine, _ = setup_phase2
    response=client.post("/api/v1/phase10/environments",json={
        "code":"TEST","name":"旧配置","base_url":"http://192.0.2.10:48081/admin-api",
        "credential_env_var":"IDP_SYNTHETIC_OLD"})
    assert response.status_code==201,response.text
    assert response.json()["data"]["api_key_configured"] is False
    monkeypatch.setenv("IDP_SYNTHETIC_OLD","SK-SYNTHETIC-LEGACY")
    with Session(engine) as db:
        assert resolve_environment_api_key(db.get(ApiEnvironment,"TEST"))=="SK-SYNTHETIC-LEGACY"


def test_invalid_key_cannot_leak_into_error(setup_phase2):
    client,engine,_=setup_phase2
    key="SK-SYNTHETIC-SECRET-WITH-BAD-NEWLINE"
    resp=client.post("/api/v1/phase10/environments",json={
        "code":"TEST","name":"invalid","base_url":"http://192.0.2.10:48081/admin-api",
        "api_key":key+"\n"})
    assert resp.status_code==422
    assert key not in resp.text

def test_legacy_reference_survives_metadata_only_edit(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    url = "/api/v1/phase10/environments"
    response = client.post(url, json={
        "code": "TEST", "name": "Legacy", "base_url": "http://192.0.2.10:48081/admin-api",
        "credential_env_var": "IDP_SYNTHETIC_OLD",
    })
    assert response.status_code == 201, response.text
    update = client.put(url + "/TEST", json={
        "code": "TEST", "name": "Renamed", "base_url": "http://192.0.2.10:48081/admin-api",
    })
    assert update.status_code == 200, update.text
    assert update.json()["data"]["credential_env_var"] == "IDP_SYNTHETIC_OLD"
    monkeypatch.setenv("IDP_SYNTHETIC_OLD", "SK-SYNTHETIC-LEGACY")
    with Session(engine) as db:
        assert resolve_environment_api_key(db.get(ApiEnvironment, "TEST")) == "SK-SYNTHETIC-LEGACY"


def test_existing_legacy_environment_can_switch_to_direct_api_key(setup_phase2):
    client, engine, _ = setup_phase2
    url = "/api/v1/phase10/environments"
    payload = {"code": "TEST", "name": "Legacy", "base_url": "http://192.0.2.10:48081/admin-api"}
    assert client.post(url, json={**payload, "credential_env_var": "IDP_SYNTHETIC_OLD"}).status_code == 201
    key = "SK-SYNTHETIC-DIRECT-MIGRATION"
    updated = client.put(url + "/TEST", json={**payload, "api_key": key})
    assert updated.status_code == 200, updated.text
    assert key not in updated.text
    assert updated.json()["data"]["api_key_configured"] is True
    with Session(engine) as db:
        assert resolve_environment_api_key(db.get(ApiEnvironment, "TEST")) == key
