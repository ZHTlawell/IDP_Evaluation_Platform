"""Phase 10.11 migration: preserve legacy scene links without inventing a default."""
from __future__ import annotations
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


def test_upgrade_legacy_scene_binding_retains_canonical_ids():
    root=Path(__file__).resolve().parents[2]
    backend=root/"backend"
    workspace=root/"workspace"/"test_runs"/("phase10_11_legacy_"+uuid4().hex[:12])
    workspace.mkdir(parents=True)
    env={**os.environ,"C_PLATFORM_WORKSPACE":str(workspace),
         "PYTHONPATH":str(backend)}
    def upgrade(revision):
        result=subprocess.run([sys.executable,"-m","alembic","upgrade",revision],
                       cwd=backend,env=env,check=False,
                       capture_output=True,text=True,timeout=50)
        assert result.returncode==0, result.stderr or result.stdout

    upgrade("0019_phase10_imported_status")
    db_path=workspace/"database"/"platform.db"
    scene_id=str(uuid4())
    link_id=str(uuid4())
    env_link_id=str(uuid4())
    stamp="2026-12-08T12:00:00Z"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO phase10_bill_types "
            "(code,name,description,enabled,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            ("HG02-001","synthetic medical bill","",1,stamp,stamp))
        conn.execute(
            "INSERT INTO phase10_api_environments "
            "(code,name,base_url,credential_env_var,enabled,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            ("TEST","synthetic test","http://192.0.2.10:48081/admin-api/",
             "IDP_TEST_API_KEY",1,stamp,stamp))
        conn.execute(
            "INSERT INTO phase10_business_scenes "
            "(id,name,description,enabled,version,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (scene_id,"synthetic legacy scene","",1,1,stamp,stamp))
        conn.execute(
            "INSERT INTO phase10_scene_bill_types "
            "(id,scene_id,bill_type_code) VALUES (?,?,?)",
            (link_id,scene_id,"HG02-001"))
        conn.execute(
            "INSERT INTO phase10_scene_environments "
            "(id,scene_id,environment_code,remote_scene_id) VALUES (?,?,?,?)",
            (env_link_id,scene_id,"TEST","historical-scene-001"))
    upgrade("head")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("select version_num from alembic_version").fetchone()[0]=="0023_phase18_report_soft_delete"
        assert "credential_ciphertext" in {
            row[1] for row in conn.execute("PRAGMA table_info(phase10_api_environments)")
        }
        linked=conn.execute("select bill_type_code,environment_code,scene_id,is_default from phase10_bill_scene_preferences").fetchall()
        assert linked==[("HG02-001","TEST",scene_id,0)]
        assert conn.execute(
            "select remote_scene_id from phase10_scene_environments").fetchone()[0]=="historical-scene-001"
        assert conn.execute("pragma quick_check").fetchone()==("ok",)
