"""Local-only end-to-end foundation smoke test. No IDP / customer access."""
import json
import time
from urllib.request import Request, urlopen


def get(url):
    with urlopen(url, timeout=5) as resp:
        return resp.status, resp.read()


def main():
    code, body = get("http://127.0.0.1:8000/api/v1/health")
    health = json.loads(body)["data"]
    assert code == 200 and health["database"] == "ok", health
    print("health: OK", health)
    code, body = get("http://127.0.0.1:5173/")
    assert code == 200 and b"/src/main.ts" in body, "Vite dev entry missing"
    print("frontend: OK / HTTP", code)
    req = Request("http://127.0.0.1:8000/api/v1/demo/jobs", method="POST")
    with urlopen(req, timeout=5) as response:
        assert response.status == 202
        task = json.loads(response.read())["data"]
    print("submitted demo task", task["task_id"])
    for i in range(30):
        time.sleep(0.5)
        _, raw = get("http://127.0.0.1:8000/api/v1/demo/jobs/" + task["task_id"])
        detail = json.loads(raw)["data"]
        if detail["status"] == "COMPLETED":
            print("worker: OK", detail["status"], detail["result"])
            return
        if detail["status"] == "FAILED":
            raise RuntimeError("Mock task failed")
    raise TimeoutError("Local demo Worker did not process mock task")


if __name__ == "__main__":
    main()
