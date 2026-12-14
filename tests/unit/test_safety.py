from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.core.paths import require_local_workspace_path
from app.core.time_guard import CutoffReached, assert_customer_access_allowed


def test_cutoff_at_21_hour():
    tz = ZoneInfo("Asia/Shanghai")
    assert_customer_access_allowed(timezone="Asia/Shanghai", cutoff="21:00:00",
        now=datetime(2026, 12, 3, 20, 59, 59, tzinfo=tz))
    with pytest.raises(CutoffReached):
        assert_customer_access_allowed(timezone="Asia/Shanghai", cutoff="21:00:00",
            now=datetime(2026, 12, 3, 21, 0, 0, tzinfo=tz))


def test_workspace_boundary(tmp_path: Path):
    path = tmp_path / "workspace"
    path.mkdir()
    assert require_local_workspace_path(path / "test.txt", path) == path / "test.txt"
    with pytest.raises(ValueError):
        require_local_workspace_path(tmp_path / "outside.txt", path)
    with pytest.raises(ValueError):
        require_local_workspace_path("X:\\client\\data.json", path)
