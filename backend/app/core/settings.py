from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import os
from typing import Any

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = ROOT / "config" / "platform.yaml"
def _select_workspace() -> Path:
    """Isolated E2E may override workspace, but only under C's own test_runs."""
    default = ROOT / "workspace"
    requested = os.environ.get("C_PLATFORM_WORKSPACE")
    if not requested:
        return default
    selected = Path(requested)
    if not selected.is_absolute():
        raise ValueError("C_PLATFORM_WORKSPACE must be an absolute local path")
    allowed = default / "test_runs"
    if not selected.is_relative_to(allowed) or selected == allowed or ".." in selected.parts:
        raise ValueError("C_PLATFORM_WORKSPACE must be inside workspace/test_runs/<run_id>")
    for ancestor in reversed((selected, *selected.parents)):
        if ancestor.is_symlink() or getattr(ancestor, "is_junction", lambda: False)():
            raise ValueError("Isolated workspace path cannot include symlinks/junctions")
    return selected


WORKSPACE = _select_workspace()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="C_PLATFORM_", env_file=ROOT / ".env", extra="ignore")
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def get_platform_config() -> dict[str, Any]:
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("platform.yaml must contain an object")
    environment = data.get("environment", "production")
    security = data.get("security", {})
    verify_tls = security.get("verify_tls", True)
    allow_http = security.get("allow_test_http", False)
    allowed_hosts = security.get("allowed_test_hosts", [])
    if not isinstance(allowed_hosts, list) or any(not isinstance(x, str) for x in allowed_hosts):
        raise ValueError("security.allowed_test_hosts must be a list of hostnames")
    if not verify_tls or allow_http:
        if environment != "test" or not allowed_hosts:
            raise ValueError("TLS bypass/HTTP is permitted only in test environment with explicit host allowlist")
    if environment == "production" and (verify_tls is not True or allow_http):
        raise ValueError("Production requires TLS verification and forbids HTTP")
    return data


def get_database_path() -> Path:
    path = (WORKSPACE / "database" / "platform.db").resolve()
    if not path.is_relative_to(WORKSPACE.resolve()):
        raise ValueError("database path escaped C workspace")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path
