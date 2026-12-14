"""Phase 10.11 scene binding and deterministic file route resolution.

All methods query only local metadata. No source file reads or external calls.
"""
from __future__ import annotations
from collections import defaultdict
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.phase10 import (
    BillTypeScenePreference, SceneBillType, SceneEnvironment, BusinessScene,
    BillTypeDefinition, ApiEnvironment,
)
from app.models.phase2 import SourceFile
from app.models.worker_job import utcnow


class RoutingConflict(ValueError):
    pass


def bindings(db: Session, bill_type_code: str | None = None, environment_code: str | None = None) -> list[dict]:
    query = select(BillTypeScenePreference).order_by(
        BillTypeScenePreference.bill_type_code, BillTypeScenePreference.environment_code,
        BillTypeScenePreference.created_at, BillTypeScenePreference.scene_id)
    if bill_type_code:
        query = query.where(BillTypeScenePreference.bill_type_code == bill_type_code)
    if environment_code:
        query = query.where(BillTypeScenePreference.environment_code == environment_code)
    result=[]
    for link in db.scalars(query):
        scene=db.get(BusinessScene,link.scene_id)
        association=db.scalar(select(SceneEnvironment).where(
            SceneEnvironment.scene_id==link.scene_id,SceneEnvironment.environment_code==link.environment_code))
        result.append({"id":link.id,"bill_type_code":link.bill_type_code,
                       "environment_code":link.environment_code,"scene_id":link.scene_id,
                       "scene_name":scene.name if scene else None,
                       "scene_version":scene.version if scene else None,
                       "scene_enabled":scene.enabled if scene else False,
                       "remote_scene_id":association.remote_scene_id if association else None,
                       "is_default":link.is_default})
    return result


def reconcile_scene_links(db: Session, scene_id: str, codes: list[str], envs: dict[str,str]) -> None:
    target={(bill,env) for bill in codes for env in envs}
    existing=list(db.scalars(select(BillTypeScenePreference).where(
        BillTypeScenePreference.scene_id==scene_id)))
    for link in existing:
        if (link.bill_type_code,link.environment_code) not in target:
            db.delete(link)
    current={(r.bill_type_code,r.environment_code) for r in existing}
    for bill,env in sorted(target-current):
        db.add(BillTypeScenePreference(
            bill_type_code=bill,environment_code=env,scene_id=scene_id,
            is_default=False))


def assign_default(db: Session, bill_type_code: str, environment_code: str, scene_id: str) -> dict:
    link=db.scalar(select(BillTypeScenePreference).where(
        BillTypeScenePreference.bill_type_code==bill_type_code,
        BillTypeScenePreference.environment_code==environment_code,
        BillTypeScenePreference.scene_id==scene_id))
    if link is None:
        raise RoutingConflict("Selected scene is not bound to this bill type and environment")
    scene=db.get(BusinessScene,scene_id)
    bill=db.get(BillTypeDefinition,bill_type_code)
    env=db.get(ApiEnvironment,environment_code)
    if not scene or not scene.enabled or not bill or not bill.enabled or not env or not env.enabled:
        raise RoutingConflict("Default requires an enabled bill type, scene and environment")
    for row in db.scalars(select(BillTypeScenePreference).where(
        BillTypeScenePreference.bill_type_code==bill_type_code,
        BillTypeScenePreference.environment_code==environment_code)):
        row.is_default=False
    db.flush()
    link.is_default=True
    db.commit()
    return {"bill_type_code":bill_type_code,"environment_code":environment_code,
            "scene_id":scene_id,"remote_scene_id":db.scalar(
                select(SceneEnvironment.remote_scene_id).where(
                    SceneEnvironment.scene_id==scene_id,
                    SceneEnvironment.environment_code==environment_code))}


def resolve_file_routes(db: Session, files: list[SourceFile], environment_code: str,
                        overrides: dict[str,str],
                        bill_type_overrides: dict[str,str] | None = None) -> list[dict]:
    """Return frozen per-file route; unknown bill types require an explicit scene override."""
    env=db.get(ApiEnvironment,environment_code)
    if env is None or not env.enabled:
        raise RoutingConflict("API environment unavailable")
    if set(overrides)-{file.id for file in files}:
        raise RoutingConflict("File scene overrides contain IDs outside this task")
    bill_type_overrides = bill_type_overrides or {}
    if set(bill_type_overrides)-{file.id for file in files}:
        raise RoutingConflict("Bill type overrides contain IDs outside this task")
    all_bindings=bindings(db, environment_code=environment_code)
    by_bill: dict[str,list[dict]]=defaultdict(list)
    for link in all_bindings:
        by_bill[link["bill_type_code"]].append(link)
    out=[]
    for file in files:
        override = bill_type_overrides.get(file.id)
        if override is not None and (not isinstance(override,str) or not override.strip()):
            raise RoutingConflict("File bill type selection cannot be blank")
        code=(override if override is not None else (file.form or "")).strip().upper()
        bill=db.get(BillTypeDefinition,code) if code else None
        if code and (bill is None or not bill.enabled):
            raise RoutingConflict("Source file has inactive or unknown bill type")
        selected=overrides.get(file.id)
        choices=by_bill.get(code,[]) if code else []
        if selected is None:
            defaults=[x for x in choices if x["is_default"]]
            if len(defaults)!=1:
                raise RoutingConflict("Bill type has no unique default scene; select one manually")
            route=defaults[0]
        elif code:
            matches=[x for x in choices if x["scene_id"]==selected]
            if len(matches)!=1:
                raise RoutingConflict("Selected scene is not bound to this bill type")
            route=matches[0]
        else:
            matches=[x for x in all_bindings if x["scene_id"]==selected]
            if not matches:
                raise RoutingConflict("Unknown bill type requires an enabled scene in this environment")
            route=matches[0]
        if not route["scene_enabled"] or not route["remote_scene_id"]:
            raise RoutingConflict("Selected scene is disabled or has no remote Scene ID")
        out.append({
            "source_file_id":file.id,"bill_type_code":code or None,
            "scene_id":route["scene_id"],"scene_name":route["scene_name"],
            "scene_version":route["scene_version"],
            "remote_scene_id":route["remote_scene_id"],
            "relative_path":file.relative_path,
        })
    return out
