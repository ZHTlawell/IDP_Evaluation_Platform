"""One command: local directory -> scheduled IDP recognition -> completion.

Example (project root): .venv/Scripts/python -m app.workers.quick_start_cli
  --source 'D:\\IDP测试集\\样本' --env TEST --scene 'remote-scene-id'

Never retries an unknown upload/export; unresolved batches are reported as
BLOCKED while other batches continue.
"""
from __future__ import annotations

import argparse
from datetime import date
import time
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.phase118_routes import QuickStartInput, quick_start
from app.core.database import get_engine
from app.models.phase10 import BusinessScene, SceneEnvironment
from app.modules.recognition.live_scheduler import run_schedule_once, schedule_status, change_schedule


def _resolve_scene(db: Session, environment: str, value: str | None) -> UUID:
    candidates = list(db.execute(
        select(BusinessScene.id, SceneEnvironment.remote_scene_id)
        .join(SceneEnvironment, SceneEnvironment.scene_id == BusinessScene.id)
        .where(SceneEnvironment.environment_code == environment, BusinessScene.enabled.is_(True))
    ))
    matches = [(local, remote) for local, remote in candidates
               if not value or local == value or remote == value]
    if len(matches) != 1:
        raise ValueError("场景无法唯一匹配：请使用 --scene 指定已配置的场景 ID")
    return UUID(matches[0][0])


def main() -> None:
    parser = argparse.ArgumentParser(description="IDP one-command automatic recognition")
    parser.add_argument("--source", required=True, help="Absolute local Windows test-set directory")
    parser.add_argument("--env", choices=["TEST", "SAAS"], default="TEST")
    parser.add_argument("--scene", help="Configured business-scene UUID or remote sceneId")
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--date", default=date.today().isoformat(), help="YYYY-MM-DD")
    aggregation = parser.add_mutually_exclusive_group()
    aggregation.add_argument("--aggregate", action="store_true")
    aggregation.add_argument("--no-aggregate", action="store_true", help="Deprecated: aggregation is off by default")
    args = parser.parse_args()
    engine = get_engine()
    with Session(engine) as db:
        scene_id = _resolve_scene(db, args.env, args.scene)
        body = QuickStartInput(
            source_root=args.source, environment_code=args.env,
            scene_id=scene_id, batch_size=args.batch_size,
            recognition_date=date.fromisoformat(args.date),
            case_aggregation=args.aggregate,
        )
        result = quick_start(body, db)["data"]
        task_id = result["task_id"]
        print(f"CREATED task={task_id} files={result['source_files']} batches={result['batches']}", flush=True)
    previous = None
    try:
        while True:
            with Session(engine) as db:
                status = schedule_status(db, task_id)
            signature = (status["status"], status["uploaded"], status["verified"], status["last_action"])
            if signature != previous:
                print(f"STATE {status['status']} uploaded={status['uploaded']}/{status['batches']} "
                      f"verified={status['verified']}/{status['exports']} "
                      f"action={status['last_action']}", flush=True)
                previous = signature
            if status["status"] in {"BLOCKED", "COMPLETED"}:
                if status["status"] != "COMPLETED":
                    raise SystemExit(2)
                break
            if not run_schedule_once(engine):
                time.sleep(2)
    except KeyboardInterrupt:
        with Session(engine) as db:
            change_schedule(db, task_id, run=False)
        print("STOPPED: future scheduling paused", flush=True)


if __name__ == "__main__":
    main()
