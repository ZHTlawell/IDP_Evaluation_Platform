from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core import settings
from app.main import app, frontend_dist
from app.models.phase2 import SourceFile
from test_phase2 import setup_phase2


def test_source_files_page_in_database_without_duplication(setup_phase2):
    client, engine, _ = setup_phase2
    ds = client.post('/api/v1/datasets/demo').json()['data']
    with Session(engine) as db:
        db.add_all([
            SourceFile(dataset_id=ds['id'], relative_path=f'folder/file-{i:04d}.pdf',
                       size=i + 1, sha256='a' * 64) for i in range(245)
        ])
        db.commit()
    first = client.get(f"/api/v1/datasets/{ds['id']}/files", params={'page': 1, 'page_size': 200})
    second = client.get(f"/api/v1/datasets/{ds['id']}/files", params={'page': 2, 'page_size': 200})
    assert first.status_code == second.status_code == 200
    assert first.json()['data']['total'] == 245
    rows = first.json()['data']['items'] + second.json()['data']['items']
    assert len(first.json()['data']['items']) == 200
    assert len(second.json()['data']['items']) == 45
    assert len({row['relative_path'] for row in rows}) == 245
    assert rows[0]['relative_path'].endswith('file-0000.pdf')
    assert rows[-1]['relative_path'].endswith('file-0244.pdf')


def test_isolated_workspace_is_restricted_to_c_test_runs(monkeypatch):
    monkeypatch.setenv('C_PLATFORM_WORKSPACE', str(settings.ROOT / 'outside'))
    with pytest.raises(ValueError, match='test_runs'):
        settings._select_workspace()
    allowed = settings.ROOT / 'workspace' / 'test_runs' / 'test-case'
    monkeypatch.setenv('C_PLATFORM_WORKSPACE', str(allowed))
    assert settings._select_workspace() == allowed


def test_workspace_rejects_external_path_before_filesystem_checks(monkeypatch):
    monkeypatch.setenv("C_PLATFORM_WORKSPACE", str(settings.ROOT / "outside"))
    def forbidden(*args, **kwargs):
        raise AssertionError("External path must not be inspected")
    monkeypatch.setattr(Path, "resolve", forbidden)
    monkeypatch.setattr(Path, "is_symlink", forbidden)
    with pytest.raises(ValueError, match="test_runs"):
        settings._select_workspace()


def test_workspace_rejects_parent_traversal(monkeypatch):
    monkeypatch.setenv("C_PLATFORM_WORKSPACE", str(settings.ROOT / "workspace" / "test_runs" / ".." / "database"))
    with pytest.raises(ValueError, match="test_runs"):
        settings._select_workspace()


def test_built_single_origin_app_supports_dataset_page_refresh(setup_phase2):
    if not frontend_dist.is_dir():
        pytest.skip('Frontend dist not built')
    client, _, _ = setup_phase2
    response = client.get('/datasets')
    assert response.status_code == 200
    assert 'text/html' in response.headers.get('content-type', '')
    assert '<html' in response.text.lower()
