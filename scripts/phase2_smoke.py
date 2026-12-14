"""Phase 2 localhost smoke test. Synthetic sources and MOCK Worker only."""
from __future__ import annotations
import json
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError


BASE = "http://127.0.0.1:8000/api/v1"


def call(path: str, payload: dict | None = None):
    if payload is None:
        req = Request(BASE + path)
    else:
        req = Request(BASE + path, method="POST",
                      headers={"Content-Type": "application/json"},
                      data=json.dumps(payload).encode("utf-8"))
    try:
        with urlopen(req, timeout=8) as response:
            return response.status, json.load(response)["data"]
    except HTTPError as exc:
        return exc.code, json.loads(exc.read())


def main():
    code, dataset = call("/datasets/demo", {})
    assert code == 201, (code, dataset)
    code, scan = call("/datasets/" + dataset["id"] + "/scan", {})
    assert code == 200 and scan["total"] == 2, (code, scan)
    print("local source scan:", scan)
    code, info = call("/recognition/integration-status")
    assert code == 200 and not info["real_upload_enabled"]
    params = {"dataset_id": dataset["id"], "recognition_date": "2026-12-03", "mode": "MOCK"}
    code, task = call("/recognition/tasks", params)
    if code == 409:
        print("same-day uniqueness confirmed (already scheduled):", task)
        code, task_list = call("/recognition/tasks")
        task = next((t for t in task_list["items"]
                     if t["dataset_id"] == dataset["id"] and t["recognition_date"] == "2026-12-03"), None)
        assert task is not None
    else:
        assert code == 202, (code, task)
    task_id = task["task_id"]
    for _ in range(40):
        code, detail = call("/recognition/tasks/" + task_id)
        assert code == 200
        if detail["status"] == "MOCK_COMPLETED":
            assert detail["item_count"] == 2
            print("MOCK COMPLETED, no external IDP calls; task:", task_id)
            break
        time.sleep(0.5)
    else:
        raise RuntimeError("Mock Worker did not complete the local task")
    code, rejected = call("/recognition/tasks", {**params, "mode": "LIVE"})
    assert code == 503
    print("LIVE mode blocked:", rejected)
    print("PHASE2_LOCAL_SMOKE_OK")


if __name__ == "__main__":
    main()
