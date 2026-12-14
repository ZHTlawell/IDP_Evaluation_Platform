"""Create deterministic, tiny synthetic PNG files inside C local staging only."""
from __future__ import annotations
import base64
from pathlib import Path
from app.core.settings import WORKSPACE

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR0sAAAAASUVORK5CYII=")

def ensure_demo_source() -> str:
    folder = WORKSPACE / "staging" / "source_files" / "demo"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("sample_invoice.png", "sample_receipt.png"):
        target = folder / name
        if target.exists():
            if target.read_bytes() != PNG:
                raise ValueError("Existing local demo file differs; refusing overwrite")
        else:
            with target.open("xb") as stream:
                stream.write(PNG)
    return "demo"
