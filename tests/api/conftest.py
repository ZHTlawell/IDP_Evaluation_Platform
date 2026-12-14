"""Ensure offline synthetic adapter tests are independent of machine live config.

Do not change runtime platform.yaml or relax production/injected execution
checks: only the test modules' configuration readers are patched.
"""
from __future__ import annotations
import pytest


@pytest.fixture(autouse=True)
def offline_test_safety_config(monkeypatch):
    from app.core import settings
    from app.api.v1 import phase10_routes
    from app.modules.recognition import upload_orchestrator, case_polling, export_orchestrator
    import yaml

    def read_offline():
        config = yaml.safe_load((settings.ROOT / "config" / "platform.example.yaml").read_text(encoding="utf-8"))
        return {**config, "environment": "test", "security": {
            **config["security"], "idp_api_enabled": False,
            "allow_test_http": True, "allowed_test_hosts": ["192.0.2.10", "192.0.2.20"],
        }}

    for module in (phase10_routes, upload_orchestrator, case_polling, export_orchestrator):
        monkeypatch.setattr(module, "get_platform_config", read_offline)
