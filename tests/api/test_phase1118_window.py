from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.modules.recognition import live_scheduler
from app.modules.recognition.upload_window import active_count, reserve_upload, CapacityUnavailable
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.case_polling import CasePollState, CaseRecord, initialize_case_polling, poll_injected_cases, waiting_skips
from app.modules.recognition.export_orchestrator import prepare_export_slots
from app.modules.recognition.export_state import ExportTask
from app.models.phase11_schedule import LiveTaskSchedule
from app.models.worker_job import OperationLog
from test_phase2 import setup_phase2
from test_phase10_upload import _prepared
from test_phase10_case_polling import _uploaded, SequenceCases, _case

def test_capacity_reserves_five_and_releases_only_remote_terminal(setup_phase2,monkeypatch):
    client,engine,_=setup_phase2
    task,_,_=_prepared(client,monkeypatch)
    monkeypatch.setattr(live_scheduler,"_upload_allowed",lambda:True)
    with Session(engine) as db:
        db.add_all([UploadBatch(task_id=task,scene_id="scene-test-001",fingerprint=str(i)*64)
                    for i in range(6)])
        db.commit()
        batches=list(db.scalars(select(UploadBatch).where(UploadBatch.task_id==task)))
        for b in batches[:5]:
            reserve_upload(db,b)
        assert active_count(db,task)==5
        assert live_scheduler._next_action(db,task)==("wait",None)
        with pytest.raises(CapacityUnavailable):
            reserve_upload(db,batches[5])
        first=batches[0]
        first.status=UploadState.UPLOADED;first.batch_no="first"
        db.add(CasePollState(batch_id=first.id,status="TIMED_OUT",aggregation_status="COMPLETED"))
        case=CaseRecord(batch_id=first.id,case_no="waiting",case_status="WAITING")
        db.add(case);db.flush()
        db.add(OperationLog(entity_type="phase1118_case_wait",entity_id=case.id,action="waiting_timeout",result="2026-12-08T12:00:40+00:00"))
        db.commit()
        assert active_count(db,task)==5
        case.case_status="COMPLETED"
        db.commit()
        assert active_count(db,task)==4
        reserve_upload(db,batches[5])
        assert active_count(db,task)==5

def test_wait_timeout_partial_export_and_late_completion(setup_phase2,monkeypatch):
    client,engine,_=setup_phase2
    task,batch=_uploaded(client,engine,monkeypatch)
    base=datetime(2026,12,8,12,tzinfo=timezone.utc)
    mixed={"cases":[_case("C1","COMPLETED"),_case("C2","WAITING")],"aggregation":"COMPLETED"}
    adapter=SequenceCases([mixed,mixed,mixed,mixed,mixed,
        {"cases":[_case("C1","COMPLETED"),_case("C2","COMPLETED")],"aggregation":"COMPLETED"}])
    with Session(engine) as db:
        initialize_case_polling(db,batch,interval_seconds=10,max_attempts=20)
        for offset in (0,10,20,30):
            poll_injected_cases(db,batch,adapter=adapter,allow_injected_execution=True,now=base+timedelta(seconds=offset))
        cases=list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id==batch)))
        assert not waiting_skips(db,cases)
        poll_injected_cases(db,batch,adapter=adapter,allow_injected_execution=True,now=base+timedelta(seconds=40))
        assert len(waiting_skips(db,cases))==1
        assert active_count(db,task)==1
        assert live_scheduler._next_action(db,task)==("plan_exports",batch)
        slots=prepare_export_slots(db,batch)
        assert len(slots)==2 and {s.case_no for s in slots}=={"C1"}
        assert live_scheduler._next_action(db,task)[0]=="export"
        poll_injected_cases(db,batch,adapter=adapter,allow_injected_execution=True,now=base+timedelta(seconds=50))
        assert active_count(db,task)==0
        assert live_scheduler._next_action(db,task)==("plan_exports",batch)
        slots=prepare_export_slots(db,batch)
        assert len(slots)==4 and {s.case_no for s in slots}=={"C1","C2"}
        assert db.scalar(select(OperationLog.id).where(OperationLog.action=="late_completed"))

def test_wait_timer_resets_after_processing_or_query_error(setup_phase2,monkeypatch):
    client,engine,_=setup_phase2
    task,batch=_uploaded(client,engine,monkeypatch)
    base=datetime(2026,12,8,12,tzinfo=timezone.utc)
    def status(s):return {"cases":[_case("C1",s)],"aggregation":"COMPLETED"}
    adapter=SequenceCases([status("WAITING"),status("PROCESSING"),status("WAITING"),TimeoutError(),status("WAITING"),status("WAITING")])
    with Session(engine) as db:
        initialize_case_polling(db,batch,interval_seconds=10,max_attempts=20)
        for offset in (0,40,50,90,100,130):
            poll_injected_cases(db,batch,adapter=adapter,allow_injected_execution=True,now=base+timedelta(seconds=offset))
        cases=list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id==batch)))
        assert not waiting_skips(db,cases)

def test_global_window_is_shared_across_tasks_and_unknown_uploads(setup_phase2,monkeypatch):
    import json
    from app.models.phase2 import RecognitionTask
    from app.models.phase10 import RecognitionDraft
    from app.modules.recognition.api_task_plan import ApiTaskPlan
    client,engine,_=setup_phase2
    task,_,_=_prepared(client,monkeypatch)
    with Session(engine) as db:
        plan=db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id==task))
        draft=db.get(RecognitionDraft,plan.draft_id)
        second=RecognitionTask(dataset_id=draft.dataset_id,recognition_date="2026-12-09",mode="API",status="PREPARED")
        db.add(second);db.flush()
        snap=json.loads(plan.snapshot_json);snap["recognition_date"]="2026-12-09"
        second_draft=RecognitionDraft(dataset_id=draft.dataset_id,recognition_date="2026-12-09",
                        scene_id=draft.scene_id,environment_code="TEST",snapshot_json=json.dumps(snap))
        db.add(second_draft);db.flush()
        db.add(ApiTaskPlan(task_id=second.id,draft_id=second_draft.id,snapshot_json=json.dumps(snap)))
        db.add_all([UploadBatch(task_id=task,scene_id="scene-test-001",fingerprint=str(i)*64,status=UploadState.UPLOAD_UNKNOWN)
                    for i in range(5)])
        candidate=UploadBatch(task_id=second.id,scene_id="scene-test-001",fingerprint="9"*64)
        db.add(candidate);db.add(LiveTaskSchedule(task_id=task,status="PAUSED"));db.commit()
        assert active_count(db,second.id)==5
        with pytest.raises(CapacityUnavailable):
            reserve_upload(db,candidate)
        assert candidate.status==UploadState.INTENT

def test_partial_batch_import_preserves_completed_source_without_guessing_waiting_file(setup_phase2,monkeypatch,tmp_path):
    import json
    from pathlib import Path
    from app.models.phase2 import Bill, RecognitionItem
    from app.modules.recognition.upload_orchestrator import plan_upload_batches, UploadBatchItem, list_upload_batches
    from app.modules.recognition.api_artifact_import import import_verified_batch
    from app.modules.recognition import task_diagnostics
    from test_phase10_acceptance import _put_zip
    client,engine,_=setup_phase2
    task,_,_=_prepared(client,monkeypatch)
    root=tmp_path/"partial_workspace";root.mkdir()
    monkeypatch.setattr(task_diagnostics,"WORKSPACE",root)
    with Session(engine) as db:
        planned=plan_upload_batches(db,task)
        batches=list(db.scalars(select(UploadBatch).where(UploadBatch.task_id==task)))
        first,second=batches
        link=db.scalar(select(UploadBatchItem).where(UploadBatchItem.batch_id==second.id))
        waiting_item=link.item_id
        link.ordinal=db.scalar(select(UploadBatchItem.ordinal).where(UploadBatchItem.batch_id==first.id))+1
        link.batch_id=first.id
        first.status=UploadState.UPLOADED;first.batch_no="SYN-PARTIAL"
        db.add(CasePollState(batch_id=first.id,status="WAITING",aggregation_status="COMPLETED"))
        done=CaseRecord(batch_id=first.id,case_no="C-DONE",case_status="COMPLETED")
        waiting=CaseRecord(batch_id=first.id,case_no="C-WAIT",case_status="WAITING")
        db.add_all([done,waiting]);db.flush()
        db.add(OperationLog(entity_type="phase1118_case_wait",entity_id=waiting.id,action="waiting_timeout",
                            result="2026-12-08T12:00:40+00:00"))
        db.commit()
        # Use the original first batch source via the recognition-item relationship.
        from app.models.phase2 import SourceFile
        completed_item=db.scalar(select(UploadBatchItem.item_id).where(
            UploadBatchItem.batch_id==first.id,UploadBatchItem.item_id!=waiting_item))
        source=db.get(SourceFile,db.get(RecognitionItem,completed_item).source_file_id)
        stem=Path(source.relative_path).stem+"_D1"
        for slot in prepare_export_slots(db,first.id):
            payload={stem+".png":b"synthetic image"} if slot.content_type=="PREPROCESSED" else {
                stem+".json":json.dumps({"fields":[{"name":"帳票ID","value":"HG02-001"}]},ensure_ascii=False).encode()}
            _put_zip(root,slot,payload)
        db.commit()
        assert live_scheduler._next_action(db,task)==("import_partial",first.id)
        result=import_verified_batch(db,first.id,workspace=root)
        assert result["bills_created"]==1
        assert db.get(RecognitionItem,completed_item).status in {"EXPORTS_IMPORTED","NEEDS_REVIEW"}
        assert db.get(RecognitionItem,waiting_item).status=="NEEDS_REVIEW"
        assert db.scalar(select(Bill.id).where(Bill.item_id==waiting_item)) is None
        assert active_count(db,task)==1

def test_multifile_one_case_timeout_must_wait_for_all_source_item_outcomes(setup_phase2,monkeypatch):
    """One WAITING case may include multiple files; never assume a file-level terminal state."""
    from app.modules.recognition.upload_orchestrator import UploadBatchItem, plan_upload_batches
    from app.models.phase2 import RecognitionItem
    from app.modules.recognition.local_batch_completion import locally_settled
    client,engine,_=_test_setup=setup_phase2
    task,_,_=_prepared(client,monkeypatch)
    with Session(engine) as db:
        plan_upload_batches(db,task)
        batches=list(db.scalars(select(UploadBatch).where(UploadBatch.task_id==task)))
        first,second=batches
        moved=db.scalar(select(UploadBatchItem).where(UploadBatchItem.batch_id==second.id))
        moved.ordinal=2
        moved.batch_id=first.id
        # This is a single remote case containing two physical uploaded files.
        first.status=UploadState.UPLOADED;first.batch_no="MULTI"
        db.add(CasePollState(batch_id=first.id,status="WAITING",
                             aggregation_status="COMPLETED",last_checked_at="2026-12-10T10:00:40+00:00"))
        case=CaseRecord(batch_id=first.id,case_no="C-MULTI",case_status="WAITING")
        db.add(case);db.flush()
        db.add(OperationLog(entity_type="phase1118_case_wait",entity_id=case.id,
                            action="waiting_timeout",result="2026-12-10T10:00:40+00:00",
                            created_at="2026-12-10T10:00:40+00:00"))
        db.commit()
        assert not locally_settled(db,first.id)
        assert active_count(db,task)==1
        item_ids=list(db.scalars(select(UploadBatchItem.item_id).where(UploadBatchItem.batch_id==first.id)))
        assert len(item_ids)==2
        db.get(RecognitionItem,item_ids[0]).status="EXPORTS_IMPORTED"
        db.commit()
        assert not locally_settled(db,first.id)
        assert active_count(db,task)==1
        db.get(RecognitionItem,item_ids[1]).status="NEEDS_REVIEW"
        db.commit()
        assert locally_settled(db,first.id)
        assert active_count(db,task)==0
        monkeypatch.setattr(live_scheduler, '_upload_allowed', lambda: True)
        assert live_scheduler._next_action(db,task)==('upload',second.id)
        # An old timed-out case must not be mistaken for remote cancellation.
        assert db.get(CaseRecord,case.id).case_status=="WAITING"


def test_mixed_batch_keeps_slot_for_processing_and_new_waiting_episode(setup_phase2,monkeypatch):
    from app.modules.recognition.upload_orchestrator import UploadBatchItem, plan_upload_batches
    from app.models.phase2 import RecognitionItem
    from app.modules.recognition.local_batch_completion import locally_settled
    client,engine,_=setup_phase2
    task,_,_=_prepared(client,monkeypatch)
    with Session(engine) as db:
        plan_upload_batches(db,task)
        batches=list(db.scalars(select(UploadBatch).where(UploadBatch.task_id==task)))
        first,second=batches
        moved=db.scalar(select(UploadBatchItem).where(UploadBatchItem.batch_id==second.id))
        moved.ordinal=2
        moved.batch_id=first.id
        first.status=UploadState.UPLOADED;first.batch_no="MIXED"
        db.add(CasePollState(batch_id=first.id,status="WAITING",
                             aggregation_status="COMPLETED",last_checked_at="2026-12-10T10:00:40+00:00"))
        normal=CaseRecord(batch_id=first.id,case_no="C-NORMAL",case_status="PROCESSING")
        skipped=CaseRecord(batch_id=first.id,case_no="C-SKIPPED",case_status="WAITING")
        db.add_all([normal,skipped]);db.flush()
        db.add(OperationLog(entity_type="phase1118_case_wait",entity_id=skipped.id,
                            action="waiting_timeout",result="2026-12-10T10:00:40+00:00",
                            created_at="2026-12-10T10:00:40+00:00"))
        db.commit()
        assert active_count(db,task)==1
        item_ids=list(db.scalars(select(UploadBatchItem.item_id).where(UploadBatchItem.batch_id==first.id)))
        db.get(RecognitionItem,item_ids[0]).status="EXPORTS_IMPORTED"
        db.get(RecognitionItem,item_ids[1]).status="NEEDS_REVIEW"
        db.commit()
        assert not locally_settled(db,first.id)  # PROCESSING cannot be skipped
        assert active_count(db,task)==1
        normal.case_status="COMPLETED"
        db.commit()
        assert locally_settled(db,first.id)
        assert active_count(db,task)==0
        db.add(OperationLog(entity_type="phase1118_case_wait",entity_id=skipped.id,
                            action="wait_reset",result="2026-12-10T10:00:45+00:00",
                            created_at="2026-12-10T10:00:45+00:00"))
        db.commit()
        assert not locally_settled(db,first.id)
        assert active_count(db,task)==1
