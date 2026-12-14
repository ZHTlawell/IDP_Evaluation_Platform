"""Customer X policy tests are pure mocks; never inspect or access actual X:."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session

from app.modules.data_source import customer_guard as guard
from app.modules.data_source import service as data_service
from app.modules.data_source import native_picker
from app.models.base import Base
from app.models.phase2 import Dataset, SourceFile
from test_phase2 import setup_phase2


def test_customer_guard_disabled_no_filesystem(monkeypatch):
    monkeypatch.setattr(guard, "get_platform_config", lambda: {"security":{
        "customer_source_enabled": False, "customer_timezone":"Asia/Shanghai","access_cutoff":"21:00:00"}})
    with pytest.raises(guard.CustomerAccessDenied, match="disabled"):
        guard.assert_x_path("X:\\customer\\folder")


def test_customer_guard_before_at_after_cutoff(monkeypatch):
    from app.core import time_guard
    current = {"value": datetime(2026,12,7,20,59,59,tzinfo=ZoneInfo("Asia/Shanghai"))}
    monkeypatch.setattr(guard, "get_platform_config", lambda: {"security":{
        "customer_source_enabled": True, "customer_timezone":"Asia/Shanghai","access_cutoff":"21:00:00"}})
    original = time_guard.datetime
    class FakeDateTime:
        @staticmethod
        def now(tz=None):
            return current["value"].astimezone(tz)
    monkeypatch.setattr(time_guard, "datetime", FakeDateTime)
    guard.customer_access_allowed()
    current["value"] = datetime(2026,12,7,21,0,0,tzinfo=ZoneInfo("Asia/Shanghai"))
    with pytest.raises(guard.CustomerAccessDenied):
        guard.customer_access_allowed()
    current["value"] = datetime(2026,12,7,21,1,0,tzinfo=ZoneInfo("Asia/Shanghai"))
    with pytest.raises(guard.CustomerAccessDenied):
        guard.customer_access_allowed()


def test_customer_guard_invalid_configuration_fails_closed(monkeypatch):
    monkeypatch.setattr(guard, "get_platform_config", lambda: {"security":{
        "customer_source_enabled": True, "customer_timezone":"Bad/Zone","access_cutoff":"21:00:00"}})
    with pytest.raises(guard.CustomerAccessDenied):
        guard.customer_access_allowed()
    monkeypatch.setattr(guard, "get_platform_config", lambda: {"security":{
        "customer_source_enabled": True}})
    with pytest.raises(guard.CustomerAccessDenied):
        guard.customer_access_allowed()


def test_denied_customer_dataset_api_does_not_read_x(setup_phase2, monkeypatch):
    from app.api.v1 import phase2_routes
    client, _, _ = setup_phase2
    monkeypatch.setattr(guard, "get_platform_config", lambda: {"security":{"customer_source_enabled":False}})
    response = client.post("/api/v1/datasets", json={
        "name":"customer", "source_kind":"CUSTOMER_X", "source_root":"X:\\customer"})
    assert response.status_code == 403
    # Nothing is created on invalid/forbidden source.
    assert client.get("/api/v1/datasets").json()["data"]["total"] == 0
    response = client.post("/api/v1/datasets/pick-local-folder?allow_customer=true")
    assert response.status_code == 403


def test_scan_rolls_back_when_time_guard_closes(tmp_path, monkeypatch):
    first = tmp_path / "source"
    first.mkdir()
    (first / "one.pdf").write_bytes(b"one")
    (first / "two.pdf").write_bytes(b"two")
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    state = {"checks":0}
    def step_guard():
        state["checks"] += 1
        if state["checks"] > 12:
            raise guard.CustomerAccessDenied("21:00 reached")
    monkeypatch.setattr(data_service, "customer_access_allowed", step_guard)
    monkeypatch.setattr(data_service, "dataset_directory", lambda dataset, **kwargs: first)
    ds = Dataset(name="fake-customer", source_root="X:\\example", source_kind="CUSTOMER_X")
    with Session(engine) as db:
        db.add(ds)
        db.commit()
        with pytest.raises(guard.CustomerAccessDenied):
            data_service.scan_dataset(db, ds)
        assert db.scalar(select(func.count(SourceFile.id))) == 0
    engine.dispose()
