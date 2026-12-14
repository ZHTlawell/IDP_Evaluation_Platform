"""Phase 10.11: C scheme multiple scene choices, defaults and immutable routing."""
from __future__ import annotations
import json
from pathlib import Path
from sqlalchemy import select,func
from sqlalchemy.orm import Session
from app.models.phase2 import SourceFile, RecognitionItem, RecognitionTask
from app.models.phase10 import BillTypeScenePreference, RecognitionDraft
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.upload_orchestrator import UploadBatchItem,list_upload_batches
from test_phase2 import setup_phase2, demo_and_scan
from test_phase10_configuration import _setup


def _catalog(client):
    _setup(client)
    second=client.post("/api/v1/phase10/scenes",json={
        "name":"备用识别场景", "bill_type_codes":["HG02-001"],
        "environment_scene_ids":{"TEST":"scene-test-002"},
    })
    assert second.status_code==201,second.text
    return second.json()["data"]


def test_multiple_binding_default_and_switch(setup_phase2):
    client,engine,_=setup_phase2
    extra=_catalog(client)
    bindings=client.get("/api/v1/phase10/scene-bindings").json()["data"]["items"]
    assert len(bindings)==2
    assert not any(b["is_default"] for b in bindings)
    default=client.put("/api/v1/phase10/bill-types/HG02-001/environments/TEST/default-scene",
                        json={"scene_id":bindings[0]["scene_id"]})
    assert default.status_code==200,default.text
    other=client.put("/api/v1/phase10/bill-types/HG02-001/environments/TEST/default-scene",
                      json={"scene_id":extra["id"]})
    assert other.status_code==200,other.text
    final=client.get("/api/v1/phase10/scene-bindings").json()["data"]["items"]
    assert sum(x["is_default"] for x in final)==1
    assert next(x for x in final if x["is_default"])["scene_id"]==extra["id"]


def test_no_default_rejects_automatic_task(setup_phase2):
    client,engine,_=setup_phase2
    _catalog(client)
    dataset,_=demo_and_scan(client)
    with Session(engine) as db:
        for source in db.scalars(select(SourceFile)):
            source.form="HG02-001"
        db.commit()
    response=client.post("/api/v1/phase10/routes/preview",json={
        "dataset_id":dataset["id"],"environment_code":"TEST"})
    assert response.status_code==409


def test_per_file_route_snapshot_and_scene_grouped_batches(setup_phase2,monkeypatch):
    from app.modules.recognition import api_task_plan
    monkeypatch.setattr(api_task_plan,"_check_upload_window",lambda:None)
    client,engine,_=setup_phase2
    extra=_catalog(client)
    ds,files=demo_and_scan(client)
    bindings=client.get("/api/v1/phase10/scene-bindings").json()["data"]["items"]
    first=next(x for x in bindings if x["scene_id"]!=extra["id"])
    with Session(engine) as db:
        for source in db.scalars(select(SourceFile)):
            source.form="HG02-001"
        db.commit()
    default=client.put("/api/v1/phase10/bill-types/HG02-001/environments/TEST/default-scene",
                       json={"scene_id":first["scene_id"]})
    assert default.status_code==200
    overrides={files[0]["id"]:extra["id"]}
    preview=client.post("/api/v1/phase10/routes/preview",json={
        "dataset_id":ds["id"],"environment_code":"TEST","file_scene_overrides":overrides})
    assert preview.status_code==200,preview.text
    routes=preview.json()["data"]["items"]
    assert {r["remote_scene_id"] for r in routes}=={"scene-test-001","scene-test-002"}
    draft=client.post("/api/v1/phase10/drafts",json={
        "dataset_id":ds["id"],"recognition_date":"2026-12-08",
        "scene_id":first["scene_id"],"environment_code":"TEST",
        "auto_route":True,"file_scene_overrides":overrides,
        "batch_size":10,
    })
    assert draft.status_code==201,draft.text
    snap=draft.json()["data"]["snapshot"]
    assert snap["routing_mode"]=="AUTO"
    assert {x["remote_scene_id"] for x in snap["file_routes"]}=={"scene-test-001","scene-test-002"}
    prepared=client.post(f"/api/v1/phase10/drafts/{draft.json()['data']['id']}/prepare")
    assert prepared.status_code==201,prepared.text
    task_id=prepared.json()["data"]["task_id"]
    grouped=client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan")
    assert grouped.status_code==201,grouped.text
    batches=grouped.json()["data"]["items"]
    assert len(batches)==2
    assert {b["scene_id"] for b in batches}=={"scene-test-001","scene-test-002"}
    assert all(b["file_count"]==1 for b in batches)
    assert client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan").json()["data"]["total"]==2
    scene_before={b["scene_id"] for b in batches}
    update=client.put("/api/v1/phase10/scenes/"+extra["id"],json={
        "name":"备用识别场景","bill_type_codes":["HG02-001"],
        "environment_scene_ids":{"TEST":"scene-test-003"},
    })
    assert update.status_code==200,update.text
    task=client.get(f"/api/v1/phase10/api-tasks/{task_id}").json()["data"]
    assert {r["remote_scene_id"] for r in task["snapshot"]["file_routes"]}==scene_before
    assert {b["scene_id"] for b in client.get(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches").json()["data"]["items"]}==scene_before


def test_unclassified_requires_explicit_scene(setup_phase2):
    client,engine,_=setup_phase2
    extra=_catalog(client)
    ds,files=demo_and_scan(client)
    missing=client.post("/api/v1/phase10/routes/preview",json={
        "dataset_id":ds["id"],"environment_code":"TEST"})
    assert missing.status_code==409
    selected=client.post("/api/v1/phase10/routes/preview",json={
        "dataset_id":ds["id"],"environment_code":"TEST",
        "file_scene_overrides":{f["id"]:extra["id"] for f in files}})
    assert selected.status_code==200,selected.text
    assert selected.json()["data"]["total"]==2


def test_task_only_bill_type_override_without_changing_source_metadata(setup_phase2, monkeypatch):
    from app.modules.recognition import api_task_plan
    monkeypatch.setattr(api_task_plan,"_check_upload_window",lambda:None)
    client,engine,_=setup_phase2
    alternate=_catalog(client)
    ds,files=demo_and_scan(client)
    pairs=client.get("/api/v1/phase10/scene-bindings").json()["data"]["items"]
    main=next(b for b in pairs if b["scene_id"]!=alternate["id"])
    assert client.put("/api/v1/phase10/bill-types/HG02-001/environments/TEST/default-scene",
                       json={"scene_id":main["scene_id"]}).status_code==200
    codes={file["id"]:"HG02-001" for file in files}
    overrides={files[0]["id"]:alternate["id"]}
    body={"dataset_id":ds["id"],"environment_code":"TEST",
          "file_bill_types":codes,"file_scene_overrides":overrides}
    preview=client.post("/api/v1/phase10/routes/preview",json=body)
    assert preview.status_code==200,preview.text
    assert {r["remote_scene_id"] for r in preview.json()["data"]["items"]}=={
        "scene-test-001","scene-test-002"}
    draft=client.post("/api/v1/phase10/drafts",json={**body,
        "recognition_date":"2026-12-08","scene_id":main["scene_id"],
        "auto_route":True,"batch_size":10})
    assert draft.status_code==201,draft.text
    snapshot=draft.json()["data"]["snapshot"]
    assert all(route["bill_type_code"]=="HG02-001" for route in snapshot["file_routes"])
    task=client.post(f"/api/v1/phase10/drafts/{draft.json()['data']['id']}/prepare")
    assert task.status_code==201,task.text
    batches=client.post(f"/api/v1/phase10/api-tasks/{task.json()['data']['task_id']}/upload-batches/plan")
    assert batches.status_code==201,batches.text
    assert batches.json()["data"]["total"]==2
    with Session(engine) as db:
        assert all(f.form is None for f in db.scalars(select(SourceFile)))


def test_invalid_bill_type_override_fail_closed(setup_phase2):
    client,engine,_=setup_phase2
    _catalog(client)
    ds,files=demo_and_scan(client)
    unknown_id="00000000-0000-0000-0000-000000000001"
    for bill_types in ({unknown_id:"HG02-001"},
                       {files[0]["id"]:"MADE-UP"},
                       {files[0]["id"]:""}):
        reply=client.post("/api/v1/phase10/routes/preview",json={
            "dataset_id":ds["id"],"environment_code":"TEST",
            "file_bill_types":bill_types})
        assert reply.status_code==409,reply.text
