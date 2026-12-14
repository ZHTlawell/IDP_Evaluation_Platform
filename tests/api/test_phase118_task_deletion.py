"""Deletion is local, transactional and never resends an IDP upload."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.phase2 import (
    RecognitionItem, RecognitionTask, SourceFile, Bill, BillAnnotation,
)
from app.models.phase10 import RecognitionDraft
from app.models.phase11_schedule import LiveTaskSchedule
from app.models.worker_job import OperationLog
from app.modules.recognition import api_task_plan
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.upload_orchestrator import UploadBatchItem
from test_phase10_upload import _prepared
from test_phase2 import setup_phase2


def _task(setup_phase2, monkeypatch):
    client, engine, root = setup_phase2
    tid, ds, files = _prepared(client, monkeypatch)
    batches = client.post(
        f"/api/v1/phase10/api-tasks/{tid}/upload-batches/plan"
    ).json()["data"]["items"]
    return client, engine, tid, ds, files, batches


def test_delete_prepared_releases_source_date_but_keeps_source_files(setup_phase2, monkeypatch):
    client, engine, tid, ds, files, batches = _task(setup_phase2, monkeypatch)
    with Session(engine) as db:
        source_count = len(list(db.scalars(select(SourceFile))))
        draft_id = db.scalar(select(api_task_plan.ApiTaskPlan.draft_id).where(
            api_task_plan.ApiTaskPlan.task_id == tid
        ))
    response = client.delete(f"/api/v1/phase118/tasks/{tid}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["deleted_batches"] == len(batches)
    assert data["deleted_items"] == len(files)
    assert data["external_calls"] == 0
    assert data["source_files_preserved"] is True
    with Session(engine) as db:
        assert db.get(RecognitionTask, tid) is None
        assert db.get(RecognitionDraft, draft_id) is None
        assert not list(db.scalars(select(UploadBatch)))
        assert not list(db.scalars(select(RecognitionItem)))
        assert not list(db.scalars(select(UploadBatchItem)))
        assert len(list(db.scalars(select(SourceFile)))) == source_count
    assert client.delete(f"/api/v1/phase118/tasks/{tid}").status_code == 404
    # The same source/date can now be scheduled again with the existing scene.
    from app.models.phase10 import BusinessScene
    with Session(engine) as db:
        scene_id = db.scalar(select(BusinessScene.id))
    draft = client.post("/api/v1/phase10/drafts", json={
        "dataset_id": ds["id"], "recognition_date": "2026-12-08",
        "scene_id": scene_id, "environment_code": "TEST",
        "batch_size": 1, "concurrency": 2,
    })
    assert draft.status_code == 201, draft.text
    prepared = client.post("/api/v1/phase10/drafts/" + draft.json()["data"]["id"] + "/prepare")
    assert prepared.status_code == 201, prepared.text
    assert prepared.json()["data"]["task_id"] != tid


def test_running_requires_pause_then_delete_and_records_unknowns(setup_phase2, monkeypatch):
    client, engine, tid, ds, files, batches = _task(setup_phase2, monkeypatch)
    from app.modules.recognition import live_scheduler
    monkeypatch.setattr(live_scheduler, "_enabled", lambda: None)
    monkeypatch.setattr(live_scheduler, "live_preflight", lambda *_: {"external_calls": 0})
    with Session(engine) as db:
        live_scheduler.change_schedule(db, tid, run=True)
        b = db.get(UploadBatch, batches[0]["id"])
        b.status = UploadState.UPLOAD_UNKNOWN
        other = db.get(UploadBatch, batches[1]["id"])
        other.status = UploadState.UPLOADED
        other.batch_no = "IDP-UP-LONG-REMOTE-BATCH-NUMBER-0000001234567890"
        db.commit()
    assert client.delete(f"/api/v1/phase118/tasks/{tid}").status_code == 409
    pause = client.post(f"/api/v1/phase11/api-tasks/{tid}/schedule/pause")
    assert pause.status_code == 200
    deleted = client.delete(f"/api/v1/phase118/tasks/{tid}")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"]["unknown_uploads"] == 1
    with Session(engine) as db:
        assert db.scalar(select(LiveTaskSchedule).where(
            LiveTaskSchedule.task_id == tid)) is None
        audit = db.scalar(select(OperationLog).where(
            OperationLog.entity_type == "deleted_upload",
            OperationLog.entity_id == batches[0]["id"],
        ))
        assert audit.action == "needs_remote_check"
        assert db.get(UploadBatch, batches[0]["id"]) is None
        parts = list(db.scalars(select(OperationLog).where(
            OperationLog.entity_type == "deleted_upload",
            OperationLog.entity_id == batches[1]["id"],
            OperationLog.action.like("remote_batch_part%"),
        ).order_by(OperationLog.action)))
        assert "".join(row.result for row in parts) == "IDP-UP-LONG-REMOTE-BATCH-NUMBER-0000001234567890"
        assert db.scalar(select(OperationLog).where(
            OperationLog.entity_type == "deleted_task_batch",
            OperationLog.entity_id == tid,
            OperationLog.result == batches[0]["id"],
        )) is not None


def test_in_flight_lease_blocks_deletion_even_after_pause(setup_phase2, monkeypatch):
    client, engine, tid, ds, files, batches = _task(setup_phase2, monkeypatch)
    with Session(engine) as db:
        db.add(LiveTaskSchedule(task_id=tid, status="PAUSED",
                                lease_owner="worker", lease_until="2099-01-01T00:00:00Z"))
        db.commit()
    assert client.delete(f"/api/v1/phase118/tasks/{tid}").status_code == 409
    with Session(engine) as db:
        assert db.get(RecognitionTask, tid) is not None


def test_annotated_task_is_protected_and_preserved(setup_phase2, monkeypatch):
    client, engine, tid, ds, files, batches = _task(setup_phase2, monkeypatch)
    with Session(engine) as db:
        item = db.scalar(select(RecognitionItem).where(RecognitionItem.task_id == tid))
        bill = Bill(item_id=item.id, stem="demo_D1", classification_state="CLASSIFIED",
                    annotation_state="ANNOTATED")
        db.add(bill)
        db.flush()
        db.add(BillAnnotation(bill_id=bill.id, answer_relative_path="answer/demo_D1.json",
                              answer_sha256="a" * 64, source_sha256="b" * 64))
        db.commit()
    response = client.delete(f"/api/v1/phase118/tasks/{tid}")
    assert response.status_code == 409
    with Session(engine) as db:
        assert db.get(RecognitionTask, tid) is not None
        assert db.scalar(select(BillAnnotation)) is not None
        assert len(list(db.scalars(select(UploadBatch)))) == len(batches)
