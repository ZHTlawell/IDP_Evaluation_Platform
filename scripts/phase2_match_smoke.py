"""Local-only HTTP test for explicit-classification mock artifact matching."""
import json
from urllib.request import Request, urlopen

body = {
    "images": ["sample_D1.png", "sample_D2_P1.png"],
    "json_files": ["sample_D1.json"],
    "classified": {"sample_D1": "HG02-001", "sample_D2_P1": None}
}
request = Request(
    "http://127.0.0.1:8000/api/v1/recognition/mock-artifact-preview",
    headers={"Content-Type": "application/json"},
    data=json.dumps(body).encode("utf-8"),
    method="POST"
)
with urlopen(request, timeout=5) as response:
    payload = json.load(response)["data"]
assert [x["status"] for x in payload["bills"]] == ["READY", "NO_ANNOTATION"]
assert payload["external_calls"] == 0
assert payload["read_files"] == 0
print("PHASE2_MATCH_HTTP_OK", [(r["stem"], r["status"]) for r in payload["bills"]])
