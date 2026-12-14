"""Phase 10 manual scene / bill type / environment config; no live API calls."""
from __future__ import annotations
import json
from app.models import phase10 as _phase10_models  # noqa: F401
from test_phase2 import setup_phase2, demo_and_scan


def _setup(client):
    bill = client.post("/api/v1/phase10/bill-types", json={
        "code": "HG02-001", "name": "診療明細書"})
    assert bill.status_code == 201, bill.text
    env = client.post("/api/v1/phase10/environments", json={
        "code": "TEST", "name": "内网测试", "base_url": "http://192.0.2.10:48081/admin-api",
        "credential_env_var": "IDP_TEST_API_KEY"})
    assert env.status_code == 201, env.text
    scene = client.post("/api/v1/phase10/scenes", json={
        "name": "人工配置业务场景", "bill_type_codes": ["HG02-001"],
        "environment_scene_ids": {"TEST": "scene-test-001"}})
    assert scene.status_code == 201, scene.text
    return scene.json()["data"]


def test_manual_config_and_draft_snapshot(setup_phase2):
    client, engine, _ = setup_phase2
    scene = _setup(client)
    dataset, files = demo_and_scan(client)
    response = client.post("/api/v1/phase10/drafts", json={
        "dataset_id": dataset["id"], "recognition_date": "2026-12-06",
        "scene_id": scene["id"], "environment_code": "TEST",
        "source_file_ids": [files[0]["id"]], "batch_size": 1,
        "concurrency": 1})
    assert response.status_code == 201, response.text
    snap = response.json()["data"]["snapshot"]
    assert snap["bill_type_codes"] == ["HG02-001"]
    assert snap["remote_scene_id"] == "scene-test-001"
    assert snap["source_file_ids"] == [files[0]["id"]]
    assert snap["external_calls"] == 0
    assert response.json()["data"]["execution_enabled"] is False

    update = client.put(f"/api/v1/phase10/scenes/{scene['id']}", json={
        "name": "人工配置业务场景（改）", "bill_type_codes": ["HG02-001"],
        "environment_scene_ids": {"TEST": "scene-new-id"}})
    assert update.status_code == 200, update.text
    history = client.get("/api/v1/phase10/drafts").json()["data"]["items"]
    assert history[0]["snapshot"]["remote_scene_id"] == "scene-test-001"
    assert history[0]["snapshot"]["scene_version"] == 1
    assert client.get("/api/v1/recognition/tasks").json()["data"]["total"] == 0


def test_invalid_and_disabled_configuration_rejected(setup_phase2):
    client, _, _ = setup_phase2
    assert client.post("/api/v1/phase10/environments", json={
        "code": "SAAS", "name": "坏配置", "base_url": "http://example.com",
        "credential_env_var": "SECRET"}).status_code == 422
    assert client.post("/api/v1/phase10/environments", json={
        "code": "TEST", "name": "泄露凭证", "base_url": "https://user:pass@example.com",
        "credential_env_var": "IDP_TEST_API_KEY"}).status_code == 422
    scene = _setup(client)
    assert client.post("/api/v1/phase10/bill-types", json={
        "code": "HG02-001", "name": "重复"}).status_code == 409
    assert client.post("/api/v1/phase10/scenes", json={
        "name": "无效场景", "bill_type_codes": ["UNKNOWN"],
        "environment_scene_ids": {"TEST": "id"}}).status_code == 422
    ds, _ = demo_and_scan(client)
    assert client.post("/api/v1/phase10/drafts", json={
        "dataset_id": ds["id"], "recognition_date": "2026-12-06",
        "scene_id": scene["id"], "environment_code": "SAAS"}).status_code in (404, 422)


def test_binds_multiple_types_and_environment_ids(setup_phase2):
    client, _, _ = setup_phase2
    scene = _setup(client)
    assert client.post("/api/v1/phase10/bill-types", json={
        "code": "HE02-001", "name": "診断書"}).status_code == 201
    assert client.post("/api/v1/phase10/environments", json={
        "code": "SAAS", "name": "SaaS", "base_url": "https://idp.example.test/api/admin-api",
        "credential_env_var": "IDP_SAAS_API_KEY"}).status_code == 201
    updated = client.put(f"/api/v1/phase10/scenes/{scene['id']}", json={
        "name": "人工配置业务场景", "bill_type_codes": ["HG02-001", "HE02-001"],
        "environment_scene_ids": {"TEST": "test-id", "SAAS": "saas-id"}})
    assert updated.status_code == 200, updated.text
    info = updated.json()["data"]
    assert info["bill_type_codes"] == ["HE02-001", "HG02-001"]
    assert info["environment_scene_ids"]["SAAS"] == "saas-id"
    assert info["version"] == 2
