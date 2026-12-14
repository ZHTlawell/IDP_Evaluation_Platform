from __future__ import annotations

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.base import Base
from app.models.phase2 import Dataset, RecognitionTask
from app.models.worker_job import WorkerJob
from app.core.backup import create_snapshot, restore_to_empty


def test_phase8_restart_reopen_and_restore_persisted_business_state(tmp_path):
    workspace = tmp_path / "workspace"
    (workspace / "database").mkdir(parents=True)
    db_path = workspace / "database" / "platform.db"
    engine = create_engine("sqlite:///" + db_path.as_posix())
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        dataset = Dataset(name="phase8-restart", source_root="test-data", source_kind="LOCAL_STAGING")
        db.add(dataset)
        db.flush()
        task = RecognitionTask(dataset_id=dataset.id, recognition_date="2026-12-07",
                               status="MOCK_COMPLETED", mode="MOCK")
        db.add(task)
        db.commit()
        ds_id, task_id = dataset.id, task.id
    engine.dispose()

    reopened = create_engine("sqlite:///" + db_path.as_posix())
    with Session(reopened) as db:
        assert db.scalar(select(Dataset).where(Dataset.id == ds_id)).name == "phase8-restart"
        restored_task = db.scalar(select(RecognitionTask).where(RecognitionTask.id == task_id))
        assert restored_task.status == "MOCK_COMPLETED"
        assert restored_task.recognition_date == "2026-12-07"
    reopened.dispose()

    snapshot = create_snapshot(workspace, database=db_path)
    restored = restore_to_empty(snapshot, tmp_path / "recovered")
    recovered = create_engine("sqlite:///" + (restored / "database" / "platform.db").as_posix())
    with Session(recovered) as db:
        assert db.scalar(select(Dataset).where(Dataset.id == ds_id)).name == "phase8-restart"
        assert db.scalar(select(RecognitionTask).where(RecognitionTask.id == task_id)).status == "MOCK_COMPLETED"
    recovered.dispose()
