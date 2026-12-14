from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_engine
from app.integrations.idp.live_factory import build_live_operations
from app.modules.recognition.upload_state import UploadBatch, UploadState

with Session(get_engine()) as db:
    batch = db.scalar(select(UploadBatch).where(
        UploadBatch.status == UploadState.UPLOADED,
        UploadBatch.batch_no.is_not(None),
    ).order_by(UploadBatch.created_at.desc()).limit(1))
    if batch is None:
        print("NO_KNOWN_BATCH")
    else:
        try:
            api = build_live_operations(db, "TEST")
            snapshot = api.cases(batch.batch_no)
            print("READ_ONLY_CASE_QUERY_OK", len(snapshot.cases), snapshot.status)
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            print("READ_ONLY_CASE_QUERY_FAILED", type(exc).__name__, status)
