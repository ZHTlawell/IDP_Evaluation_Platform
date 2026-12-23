"""Phase 2 local-only source/recognition records; no remote IDP credentials or actions."""
from __future__ import annotations
from uuid import uuid4
from sqlalchemy import ForeignKey, Index, String, Integer, Text, UniqueConstraint, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base
from app.models.worker_job import utcnow

def new_id() -> str:
    return str(uuid4())

class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    source_root: Mapped[str] = mapped_column(String(1000), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="LOCAL_STAGING")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)

class SourceFile(Base):
    __tablename__ = "source_files"
    __table_args__ = (UniqueConstraint("dataset_id","relative_path"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("datasets.id"), nullable=False, index=True)
    relative_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    form: Mapped[str | None] = mapped_column(String(120))
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)

class RecognitionTask(Base):
    __tablename__ = "recognition_tasks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("datasets.id"), nullable=False, index=True)
    recognition_date: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="MOCK")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)

class RecognitionItem(Base):
    __tablename__ = "recognition_items"
    __table_args__ = (UniqueConstraint("source_file_id", "recognition_date"), Index("ix_recognition_items_task_status", "task_id","status"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("recognition_tasks.id"), nullable=False)
    source_file_id: Mapped[str] = mapped_column(String(36), ForeignKey("source_files.id"), nullable=False)
    recognition_date: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    scene_id: Mapped[str | None] = mapped_column(String(100))

class Bill(Base):
    __tablename__ = "bills"
    __table_args__ = (UniqueConstraint("item_id","stem"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(String(36), ForeignKey("recognition_items.id"), nullable=False, index=True)
    stem: Mapped[str] = mapped_column(String(300), nullable=False)
    bill_type: Mapped[str | None] = mapped_column(String(120))
    classification_state: Mapped[str] = mapped_column(String(20), nullable=False)
    annotation_state: Mapped[str] = mapped_column(String(20), nullable=False, default="UNANNOTATED")
    ready: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_mock: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    classification_version: Mapped[int | None] = mapped_column(Integer)
    classification_basis_json: Mapped[str | None] = mapped_column(Text)
    classified_at: Mapped[str | None] = mapped_column(String(40))

class BillArtifact(Base):
    __tablename__ = "bill_artifacts"
    __table_args__ = (UniqueConstraint("bill_id", "kind"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bill_id: Mapped[str] = mapped_column(String(36), ForeignKey("bills.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    relative_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)

class BillArtifactFile(Base):
    """Immutable per-file references; unlike legacy BillArtifact, supports multiple images."""
    __tablename__ = "bill_artifact_files"
    __table_args__ = (
        UniqueConstraint("bill_id", "kind", "relative_path", name="uq_bill_artifact_file"),
        UniqueConstraint("kind", "relative_path", name="uq_artifact_file_global_path"),
        CheckConstraint("kind IN ('PREPROCESSED_IMAGE','RESULT_JSON')", name="ck_bill_artifact_file_kind"),
        Index("ix_bill_artifact_files_bill_kind", "bill_id", "kind"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bill_id: Mapped[str] = mapped_column(String(36), ForeignKey("bills.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    relative_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)


class BillAnnotation(Base):
    """Current standard-answer index; the JSON itself remains a separate workspace file."""
    __tablename__ = "bill_annotations"
    __table_args__ = (
        UniqueConstraint("bill_id", name="uq_bill_annotation_bill"),
        UniqueConstraint("answer_relative_path", name="uq_bill_annotation_answer_path"),
        CheckConstraint("version >= 1", name="ck_bill_annotation_version"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bill_id: Mapped[str] = mapped_column(String(36), ForeignKey("bills.id"), nullable=False, index=True)
    answer_relative_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    answer_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    saved_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)



class BillTableRowRelation(Base):
    """Internal mapping from immutable source rows to the current answer rows."""
    __tablename__ = "bill_table_row_relations"
    __table_args__ = (
        UniqueConstraint("bill_id", "table_key", "row_key", name="uq_bill_table_row_relation"),
        CheckConstraint("row_kind IN ('ORIGINAL','ADDED')", name="ck_table_row_relation_kind"),
        CheckConstraint("status IN ('ACTIVE','DELETED','CANCELLED')", name="ck_table_row_relation_status"),
        Index("ix_table_row_relations_bill_table", "bill_id", "table_key"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bill_id: Mapped[str] = mapped_column(String(36), ForeignKey("bills.id"), nullable=False, index=True)
    table_key: Mapped[str] = mapped_column(String(400), nullable=False)
    row_key: Mapped[str] = mapped_column(String(120), nullable=False)
    row_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    source_row_index: Mapped[int | None] = mapped_column(Integer)
    source_row_id: Mapped[str | None] = mapped_column(String(120))
    source_row_sha256: Mapped[str | None] = mapped_column(String(64))
    answer_row_index: Mapped[int | None] = mapped_column(Integer)
    answer_row_sha256: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class BillTableRowEvent(Base):
    """Append-only audit trail for table row and cell edits."""
    __tablename__ = "bill_table_row_events"
    __table_args__ = (
        Index("ix_table_row_events_bill_version", "bill_id", "annotation_version"),
        Index("ix_table_row_events_bill_table", "bill_id", "table_key"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bill_id: Mapped[str] = mapped_column(String(36), ForeignKey("bills.id"), nullable=False, index=True)
    table_key: Mapped[str] = mapped_column(String(400), nullable=False)
    row_key: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    annotation_version: Mapped[int] = mapped_column(Integer, nullable=False)
    event_order: Mapped[int] = mapped_column(Integer, nullable=False)
    before_json: Mapped[str | None] = mapped_column(Text)
    after_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class EvaluationRun(Base):
    """Immutable evaluation snapshot and report index."""
    __tablename__ = "evaluation_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    recognition_date: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="SUCCEEDED")
    rule_version: Mapped[str] = mapped_column(String(20), nullable=False)
    scope_json: Mapped[str] = mapped_column(Text, nullable=False)
    summary_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    report_relative_path: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    deleted_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class EvaluationConfig(Base):
    """User-saved reusable evaluation scope; each run still snapshots its own scope."""
    __tablename__ = "evaluation_configs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    scope_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)



class QualityIssue(Base):
    """Persistent, triageable quality finding aggregated across evaluation runs."""
    __tablename__ = "quality_issues"
    __table_args__ = (
        UniqueConstraint("fingerprint", name="uq_quality_issue_fingerprint"),
        CheckConstraint(
            "status IN ('OPEN','CONFIRMED','IN_PROGRESS','RESOLVED','IGNORED')",
            name="ck_quality_issue_status",
        ),
        CheckConstraint(
            "root_cause IN ('UNCLASSIFIED','MODEL_RECOGNITION','PROMPT_RULE','GROUND_TRUTH',"
            "'SYSTEM_VALIDATION','DATA_QUALITY','SOURCE_DOCUMENT','DATA_PIPELINE','OTHER')",
            name="ck_quality_issue_root_cause",
        ),
        Index("ix_quality_issues_status_severity", "status", "severity"),
        Index("ix_quality_issues_category_updated", "category", "updated_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    issue_code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    dimension_type: Mapped[str] = mapped_column(String(32), nullable=False)
    dimension_key: Mapped[str] = mapped_column(String(800), nullable=False)
    bill_type: Mapped[str | None] = mapped_column(String(120))
    field_key: Mapped[str | None] = mapped_column(String(400))
    field_name: Mapped[str | None] = mapped_column(String(240))
    table_key: Mapped[str | None] = mapped_column(String(400))
    column_name: Mapped[str | None] = mapped_column(String(240))
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="OPEN")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    baseline_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evaluation_runs.id"))
    latest_run_id: Mapped[str] = mapped_column(String(36), ForeignKey("evaluation_runs.id"), nullable=False)
    baseline_value: Mapped[float | None] = mapped_column()
    current_value: Mapped[float | None] = mapped_column()
    delta: Mapped[float | None] = mapped_column()
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    first_seen_at: Mapped[str] = mapped_column(String(40), nullable=False)
    last_seen_at: Mapped[str] = mapped_column(String(40), nullable=False)
    resolved_at: Mapped[str | None] = mapped_column(String(40))
    root_cause: Mapped[str] = mapped_column(String(32), nullable=False, default="UNCLASSIFIED")
    root_cause_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    root_cause_updated_at: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class QualityIssueObservation(Base):
    """Immutable evidence that a quality issue appeared in a particular run."""
    __tablename__ = "quality_issue_observations"
    __table_args__ = (
        UniqueConstraint("issue_id", "run_id", name="uq_quality_issue_run"),
        Index("ix_quality_issue_observations_run", "run_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    issue_id: Mapped[str] = mapped_column(String(36), ForeignKey("quality_issues.id"), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("evaluation_runs.id"), nullable=False)
    baseline_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evaluation_runs.id"))
    observed_value: Mapped[float | None] = mapped_column()
    baseline_value: Mapped[float | None] = mapped_column()
    delta: Mapped[float | None] = mapped_column()
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class RecognitionException(Base):
    __tablename__ = "exceptions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    task_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("recognition_tasks.id"))
    item_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("recognition_items.id"))
    bill_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("bills.id"))
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    stage: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(String(400), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)

class ClassificationConfigVersion(Base):
    """Immutable versioned classification mapping snapshot."""
    __tablename__ = "classification_config_versions"
    __table_args__ = (UniqueConstraint("version", name="uq_classification_config_version"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    field_name: Mapped[str] = mapped_column(String(120), nullable=False)
    mapping_json: Mapped[str] = mapped_column(Text, nullable=False)
    change_note: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class BillClassificationEvent(Base):
    """Append-only audit record for every bill reclassification decision."""
    __tablename__ = "bill_classification_events"
    __table_args__ = (Index("ix_bill_classification_events_bill_created", "bill_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bill_id: Mapped[str] = mapped_column(String(36), ForeignKey("bills.id"), nullable=False, index=True)
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    previous_state: Mapped[str] = mapped_column(String(20), nullable=False)
    previous_bill_type: Mapped[str | None] = mapped_column(String(120))
    new_state: Mapped[str] = mapped_column(String(20), nullable=False)
    new_bill_type: Mapped[str | None] = mapped_column(String(120))
    source_field_name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_field_value: Mapped[str | None] = mapped_column(String(300))
    message: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class QualityIssueBillLink(Base):
    """Snapshot-safe link from a quality issue observation to an affected bill."""
    __tablename__ = "quality_issue_bill_links"
    __table_args__ = (
        UniqueConstraint("issue_id", "run_id", "snapshot_bill_id", name="uq_quality_issue_bill_run"),
        Index("ix_quality_issue_bill_links_bill", "snapshot_bill_id"),
        Index("ix_quality_issue_bill_links_run", "run_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    issue_id: Mapped[str] = mapped_column(String(36), ForeignKey("quality_issues.id"), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("evaluation_runs.id"), nullable=False)
    snapshot_bill_id: Mapped[str] = mapped_column(String(36), nullable=False)
    bill_type: Mapped[str | None] = mapped_column(String(120))
    stem: Mapped[str] = mapped_column(String(400), nullable=False)
    source_relative_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    recognition_date: Mapped[str] = mapped_column(String(10), nullable=False)
    answer_version: Mapped[int | None] = mapped_column(Integer)
    result_json_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    answer_json_sha256: Mapped[str | None] = mapped_column(String(64))
    metric_key: Mapped[str | None] = mapped_column(String(64))
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class QualityIssueEvent(Base):
    """Append-only audit history for root-cause, status and fix workflow changes."""
    __tablename__ = "quality_issue_events"
    __table_args__ = (
        Index("ix_quality_issue_events_issue_created", "issue_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    issue_id: Mapped[str] = mapped_column(String(36), ForeignKey("quality_issues.id"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    actor: Mapped[str] = mapped_column(String(40), nullable=False, default="LOCAL_USER")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class QualityIssueFix(Base):
    """A recorded fix attempt and its immutable before/after verification result."""
    __tablename__ = "quality_issue_fixes"
    __table_args__ = (
        CheckConstraint(
            "verification_status IN ('PENDING','VERIFIED','PARTIAL','FAILED','INCONCLUSIVE')",
            name="ck_quality_issue_fix_verification_status",
        ),
        Index("ix_quality_issue_fixes_issue_created", "issue_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    issue_id: Mapped[str] = mapped_column(String(36), ForeignKey("quality_issues.id"), nullable=False, index=True)
    fix_type: Mapped[str] = mapped_column(String(40), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    version_reference: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    baseline_run_id: Mapped[str] = mapped_column(String(36), ForeignKey("evaluation_runs.id"), nullable=False)
    verification_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evaluation_runs.id"))
    verification_status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    metric_key: Mapped[str | None] = mapped_column(String(64))
    before_value: Mapped[float | None] = mapped_column()
    after_value: Mapped[float | None] = mapped_column()
    delta: Mapped[float | None] = mapped_column()
    comparison_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    verified_at: Mapped[str | None] = mapped_column(String(40))
