from __future__ import annotations

from pathlib import Path
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.base import Base
from app.models.phase2 import (
    Dataset, SourceFile, RecognitionTask, RecognitionItem, Bill,
    BillArtifactFile, RecognitionException,
)
from app.modules.recognition.artifact_association import (
    AssociationError, association_key, match_artifacts, parse_processed_stem,
    persist_associations,
)


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        dataset = Dataset(name="synthetic", source_root="staging/demo")
        session.add(dataset)
        session.flush()
        source = SourceFile(
            dataset_id=dataset.id, relative_path="batchA/claim.pdf",
            size=10, sha256="a" * 64,
        )
        session.add(source)
        session.flush()
        task = RecognitionTask(
            dataset_id=dataset.id, recognition_date="2026-12-03",
            status="MOCK_COMPLETED", mode="MOCK",
        )
        session.add(task)
        session.flush()
        item = RecognitionItem(
            task_id=task.id, source_file_id=source.id,
            recognition_date="2026-12-03", status="MOCK_COMPLETED",
            source_hash="a" * 64,
        )
        session.add(item)
        session.commit()
        yield session, item
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_processed_filename_suffixes_and_source_validation():
    assert parse_processed_stem("claim_D1", "claim.pdf") == "_D1"
    assert parse_processed_stem("claim_D1_P2", "claim.pdf") == "_D1_P2"
    assert parse_processed_stem("claim(3)", "claim.pdf") == "(3)"
    with pytest.raises(AssociationError):
        parse_processed_stem("other_D1", "claim.pdf")


def test_association_key_scopes_date_source_path_and_artifact_name():
    first = association_key("2026-12-03", "A/claim.pdf", "claim_D1.png")
    assert first != association_key("2026-12-04", "A/claim.pdf", "claim_D1.png")
    assert first != association_key("2026-12-03", "B/claim.pdf", "claim_D1.png")
    assert first != association_key("2026-12-03", "A/claim.pdf", "claim_D2.png")
    with pytest.raises(AssociationError):
        association_key("12/03/2026", "A/claim.pdf", "claim_D1.png")


def test_match_uses_stem_within_date_and_source_file_scope():
    result = match_artifacts(
        recognition_date="2026-12-03",
        source_relative_path="batchA/claim.pdf",
        images=["page1/claim_D1.png", "page2/claim_D2_P1.jpg"],
        json_files=["page1/claim_D1.json", "page2/claim_D2_P1.json"],
        classifications={
            "claim_d1": "HG02-001",
            "claim_d2_p1": "HE02-001",
        },
    )
    assert len(result.bills) == 2
    assert not result.issues
    assert {b.stem for b in result.bills} == {"claim_D1", "claim_D2_P1"}
    assert all(b.classification_state == "CLASSIFIED" for b in result.bills)


def test_json_and_image_match_by_stem_even_if_export_zip_folders_differ():
    result = match_artifacts(
        recognition_date="2026-12-03",
        source_relative_path="batchA/claim.pdf",
        images=["preprocessed/claim_D1.png"],
        json_files=["result/claim_D1.json"],
        classifications={"CLAIM_D1": "HG02-001"},
    )
    assert len(result.bills) == 1
    assert result.bills[0].json_path == "result/claim_D1.json"
    assert not result.issues


def test_duplicate_json_stem_across_directories_is_ambiguous():
    result = match_artifacts(
        recognition_date="2026-12-03",
        source_relative_path="claim.pdf",
        images=["images/claim_D1.png"],
        json_files=["one/claim_D1.json", "two/claim_D1.json"],
        classifications={"claim_d1": "HG02-001"},
    )
    assert result.bills == ()
    assert "DUPLICATE_RESULT_JSON" in {issue.code for issue in result.issues}


def test_unclassified_and_classified_missing_json_are_distinct():
    result = match_artifacts(
        recognition_date="2026-12-03",
        source_relative_path="claim.pdf",
        images=["claim_D1.png", "claim_D2.png"],
        json_files=[],
        classifications={"claim_d1": None, "claim_d2": "HG02-001"},
    )
    by_stem = {b.stem: b for b in result.bills}
    assert by_stem["claim_D1"].classification_state == "UNCLASSIFIED"
    assert by_stem["claim_D1"].exception_codes == ()
    assert by_stem["claim_D2"].exception_codes == ("CLASSIFIED_JSON_MISSING",)


def test_unknown_classification_is_not_treated_as_unclassified():
    result = match_artifacts(
        recognition_date="2026-12-03",
        source_relative_path="claim.pdf",
        images=["claim_D1.png"], json_files=["claim_D1.json"],
        classifications={},
    )
    assert result.bills[0].classification_state == "UNKNOWN"
    assert result.bills[0].exception_codes == ("CLASSIFICATION_UNKNOWN",)


def test_orphan_json_duplicate_and_invalid_name_become_issues():
    result = match_artifacts(
        recognition_date="2026-12-03",
        source_relative_path="claim.pdf",
        images=["claim_D1.png", "other/claim_D1.jpg", "wrong_name.png"],
        json_files=["orphan_D2.json"],
        classifications={"claim_d1": "HG02-001", "wrong_name": "HG02-001"},
    )
    codes = {issue.code for issue in result.issues}
    assert "DUPLICATE_PREPROCESSED_IMAGE" in codes
    assert "ORPHAN_RESULT_JSON" in codes
    assert any(b.stem == "wrong_name" for b in result.bills) is False


def test_paths_cannot_escape_workspace_or_use_windows_drive():
    for value in ("../outside.png", "C:\\outside.png", "/outside.png", "a/../../b.png"):
        result = match_artifacts(
            recognition_date="2026-12-03",
            source_relative_path="claim.pdf",
            images=[value], json_files=[], classifications={},
        )
        assert result.bills == ()
        assert result.issues[0].code == "INVALID_ARTIFACT_PATH_OR_TYPE"
    with pytest.raises(AssociationError):
        match_artifacts(
            recognition_date="2026-12-03",
            source_relative_path="../claim.pdf",
            images=[], json_files=[], classifications={},
        )


def test_persist_is_idempotent_and_keeps_unclassified_separate(db, tmp_path):
    session, item = db
    (tmp_path / "claim_D1.png").write_bytes(b"image")
    (tmp_path / "claim_D1.json").write_text('{"fields":[]}', encoding="utf-8")
    (tmp_path / "claim_D2.png").write_bytes(b"unclassified image")
    result = match_artifacts(
        recognition_date=item.recognition_date,
        source_relative_path="batchA/claim.pdf",
        images=["claim_D1.png", "claim_D2.png"],
        json_files=["claim_D1.json"],
        classifications={"claim_d1": "HG02-001", "claim_d2": None},
    )
    first = persist_associations(session, item_id=item.id, workspace=str(tmp_path), result=result)
    second = persist_associations(session, item_id=item.id, workspace=str(tmp_path), result=result)
    bills = list(session.scalars(select(Bill).where(Bill.item_id == item.id)))
    assert first["bills_created"] == 2
    assert second["bills_created"] == 0
    assert session.scalar(select(Bill).where(Bill.stem == "claim_D1")).ready == 1
    unclassified = session.scalar(select(Bill).where(Bill.stem == "claim_D2"))
    assert unclassified.annotation_state == "NOT_REQUIRED"
    assert unclassified.ready == 0
    assert len(list(session.scalars(select(BillArtifactFile)))) == 3
    assert len(list(session.scalars(select(RecognitionException).where(
        RecognitionException.status == "OPEN"
    )))) == 0


def test_persist_missing_files_creates_exception_and_not_ready(db, tmp_path):
    session, item = db
    result = match_artifacts(
        recognition_date=item.recognition_date,
        source_relative_path="batchA/claim.pdf",
        images=["claim_D1.png"], json_files=["claim_D1.json"],
        classifications={"claim_d1": "HG02-001"},
    )
    persist_associations(session, item_id=item.id, workspace=str(tmp_path), result=result)
    bill = session.scalar(select(Bill).where(Bill.stem == "claim_D1"))
    assert bill.ready == 0
    errors = list(session.scalars(select(RecognitionException).where(
        RecognitionException.bill_id == bill.id,
        RecognitionException.status == "OPEN",
    )))
    assert {e.code for e in errors} == {"ARTIFACT_FILE_INVALID"}


def test_reimport_does_not_overwrite_changed_artifact(db, tmp_path):
    session, item = db
    image = tmp_path / "claim_D1.png"
    js = tmp_path / "claim_D1.json"
    image.write_bytes(b"image-v1")
    js.write_text('{"fields":[]}', encoding="utf-8")
    result = match_artifacts(
        recognition_date=item.recognition_date,
        source_relative_path="batchA/claim.pdf",
        images=["claim_D1.png"], json_files=["claim_D1.json"],
        classifications={"claim_d1": "HG02-001"},
    )
    persist_associations(session, item_id=item.id, workspace=str(tmp_path), result=result)
    image.write_bytes(b"image-v2")
    persist_associations(session, item_id=item.id, workspace=str(tmp_path), result=result)
    bill = session.scalar(select(Bill).where(Bill.stem == "claim_D1"))
    assert bill.ready == 0
    assert session.scalar(select(BillArtifactFile).where(
        BillArtifactFile.kind == "PREPROCESSED_IMAGE"
    )).sha256 != __import__("hashlib").sha256(b"image-v2").hexdigest()
    assert session.scalar(select(RecognitionException).where(
        RecognitionException.code == "ARTIFACT_CONTENT_CHANGED",
        RecognitionException.status == "OPEN",
    )) is not None


def test_invalid_json_is_not_marked_ready(db, tmp_path):
    session, item = db
    (tmp_path / "claim_D1.png").write_bytes(b"image")
    (tmp_path / "claim_D1.json").write_text("{invalid", encoding="utf-8")
    result = match_artifacts(
        recognition_date=item.recognition_date,
        source_relative_path="batchA/claim.pdf",
        images=["claim_D1.png"], json_files=["claim_D1.json"],
        classifications={"claim_d1": "HG02-001"},
    )
    persist_associations(session, item_id=item.id, workspace=str(tmp_path), result=result)
    bill = session.scalar(select(Bill).where(Bill.stem == "claim_D1"))
    assert bill.ready == 0
    assert session.scalar(select(BillArtifactFile).where(
        BillArtifactFile.kind == "RESULT_JSON"
    )) is None
    assert session.scalar(select(RecognitionException).where(
        RecognitionException.code == "JSON_PARSE_INVALID",
        RecognitionException.status == "OPEN",
    )) is not None


def test_persistence_rejects_association_from_another_source_path(db, tmp_path):
    session, item = db
    result = match_artifacts(
        recognition_date=item.recognition_date,
        source_relative_path="batchB/claim.pdf",
        images=["claim_D1.png"], json_files=["claim_D1.json"],
        classifications={"claim_d1": "HG02-001"},
    )
    with pytest.raises(AssociationError, match="does not belong"):
        persist_associations(session, item_id=item.id, workspace=str(tmp_path), result=result)
    assert list(session.scalars(select(Bill))) == []

def test_real_export_pdf_without_suffix_and_standard_fields_auxiliary_json():
    result = match_artifacts(
        recognition_date="2026-12-02",
        source_relative_path="2026-11/企业微信截图_17960077373437.png",
        images=["preprocessed/企业微信截图_17960077373437.pdf"],
        json_files=["result/企业微信截图_17960077373437.json", "result/standard_fields.json"],
        classifications={"企业微信截图_17960077373437": "HG02-001J"},
    )
    assert len(result.bills) == 1
    bill = result.bills[0]
    assert bill.classification_state == "CLASSIFIED"
    assert bill.image_paths == ("preprocessed/企业微信截图_17960077373437.pdf",)
    assert bill.json_path == "result/企业微信截图_17960077373437.json"
    assert bill.exception_codes == ()
    assert result.issues == ()
    assert parse_processed_stem("企业微信截图_17960077373437", "企业微信截图_17960077373437.png") == ""