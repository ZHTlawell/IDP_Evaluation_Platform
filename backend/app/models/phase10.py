"""Phase 10: manually maintained bill types, scenes, environment IDs and immutable drafts."""
from __future__ import annotations
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base
from app.models.phase2 import new_id
from app.models.worker_job import utcnow


class BillTypeDefinition(Base):
    __tablename__ = "phase10_bill_types"
    code: Mapped[str] = mapped_column(String(120), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class BusinessScene(Base):
    __tablename__ = "phase10_business_scenes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class SceneBillType(Base):
    __tablename__ = "phase10_scene_bill_types"
    __table_args__ = (UniqueConstraint("scene_id", "bill_type_code"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    scene_id: Mapped[str] = mapped_column(String(36), ForeignKey("phase10_business_scenes.id"), nullable=False)
    bill_type_code: Mapped[str] = mapped_column(String(120), ForeignKey("phase10_bill_types.code"), nullable=False)


class BillTypeScenePreference(Base):
    __tablename__ = "phase10_bill_scene_preferences"
    __table_args__ = (UniqueConstraint("bill_type_code", "environment_code", "scene_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bill_type_code: Mapped[str] = mapped_column(String(120), ForeignKey("phase10_bill_types.code"), nullable=False)
    environment_code: Mapped[str] = mapped_column(String(32), ForeignKey("phase10_api_environments.code"), nullable=False)
    scene_id: Mapped[str] = mapped_column(String(36), ForeignKey("phase10_business_scenes.id"), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class ApiEnvironment(Base):
    __tablename__ = "phase10_api_environments"
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    credential_env_var: Mapped[str] = mapped_column(String(100), nullable=False)
    credential_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class SceneEnvironment(Base):
    __tablename__ = "phase10_scene_environments"
    __table_args__ = (UniqueConstraint("scene_id", "environment_code"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    scene_id: Mapped[str] = mapped_column(String(36), ForeignKey("phase10_business_scenes.id"), nullable=False)
    environment_code: Mapped[str] = mapped_column(String(32), ForeignKey("phase10_api_environments.code"), nullable=False)
    remote_scene_id: Mapped[str] = mapped_column(String(100), nullable=False)


class RecognitionDraft(Base):
    __tablename__ = "phase10_recognition_drafts"
    __table_args__ = (CheckConstraint("status IN ('DRAFT','VALIDATED')"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("datasets.id"), nullable=False)
    recognition_date: Mapped[str] = mapped_column(String(10), nullable=False)
    scene_id: Mapped[str] = mapped_column(String(36), ForeignKey("phase10_business_scenes.id"), nullable=False)
    environment_code: Mapped[str] = mapped_column(String(32), ForeignKey("phase10_api_environments.code"), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="VALIDATED")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
