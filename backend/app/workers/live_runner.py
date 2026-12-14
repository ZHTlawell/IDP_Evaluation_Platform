"""Explicit Phase 11 scheduler worker, separate from mock-only worker."""
from __future__ import annotations

from app.workers.heartbeat import mark

import argparse
import time
from sqlalchemy.orm import Session
from app.core.database import get_engine
from app.core.settings import get_platform_config
from app.modules.recognition.live_scheduler import run_schedule_once, recover_expired_schedules


def main() -> None:
    parser = argparse.ArgumentParser(description="Opt-in IDP live task scheduler")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if get_platform_config().get("security", {}).get("idp_api_enabled") is not True:
        raise SystemExit("Live IDP execution disabled by platform configuration")
    engine = get_engine()
    with Session(engine) as db:
        count = recover_expired_schedules(db)
    print("interrupted_schedules_blocked=" + str(count))
    if args.once:
        print("step_processed=" + str(run_schedule_once(engine)))
        return
    try:
        while True:
            mark("live", "checking")
            handled = run_schedule_once(engine)
            mark("live", "processed" if handled else "idle")
            if not handled:
                time.sleep(2)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
