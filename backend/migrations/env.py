from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.settings import get_database_path
from app.models.base import Base
from app.models.worker_job import OperationLog, WorkerJob  # noqa: F401
from app.models.phase2 import Dataset, SourceFile, RecognitionTask, RecognitionItem, Bill, BillArtifact, BillArtifactFile, BillAnnotation, BillTableRowRelation, BillTableRowEvent, EvaluationRun, RecognitionException, ClassificationConfigVersion, BillClassificationEvent, QualityIssue, QualityIssueObservation, QualityIssueBillLink, QualityIssueEvent, QualityIssueFix  # noqa: F401
from app.models.phase10 import BillTypeDefinition, BusinessScene, SceneBillType, BillTypeScenePreference, ApiEnvironment, SceneEnvironment, RecognitionDraft  # noqa: F401
from app.modules.recognition.api_task_plan import ApiTaskPlan  # noqa: F401
from app.modules.recognition.upload_state import UploadBatch  # noqa: F401
from app.modules.recognition.upload_orchestrator import UploadBatchItem  # noqa: F401
from app.modules.recognition.case_polling import CasePollState, CaseRecord, CasePollEvent  # noqa: F401
from app.modules.recognition.export_state import ExportTask  # noqa: F401
from app.models.phase11_schedule import LiveTaskSchedule  # noqa: F401

config = context.config
target_metadata = Base.metadata
config.set_main_option("sqlalchemy.url", f"sqlite:///{get_database_path().as_posix()}")


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(
        config.get_main_option("sqlalchemy.url"),
        poolclass=pool.NullPool,
        connect_args={"timeout": 15},
    )
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        # SQLAlchemy 2.x begins a transaction for PRAGMA calls. Commit before migrations.
        connection.commit()
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
        # Explicitly persist Alembic version updates with SQLite.
        connection.commit()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
