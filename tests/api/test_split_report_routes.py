from __future__ import annotations

import json
from sqlalchemy.orm import Session

from app.models.phase2 import EvaluationRun
from test_phase2 import setup_phase2


def test_historical_report_html_views_are_independent_and_legacy_preserved(setup_phase2):
    client, engine, root = setup_phase2
    snapshot = {
        "run_id":"snapshot-run", "recognition_date":"2026-12-10", "rule_version":"3.6.0",
        "bills":[{
            "bill_id":"some-bill", "bill_type":"HG02-001", "stem":"example",
            "evaluation":{
                "ordinary_fields":[{"name":"氏名", "result":"W", "actual":"错误", "expected":"正确"}],
                "tables":[{"table_name":"診療", "columns":["点数"],
                           "row_metrics":{"matched_rows":1,"added_rows":0,"deleted_rows":0,"row_exact_accuracy":0},
                           "rows":[{"row_id":"r1","row_status":"MATCHED",
                                    "source_row_index":0,"answer_row_index":0,
                                    "cell_details":{"点数":{"actual":"150","expected":"180","result":"W"}}}]}],
            },
        }],
        "summary":{
            "evaluated_bills":1,"fully_correct_bills":0,"candidate_bills":1,
            "metrics":{"valid_accuracy":0,"all_accuracy":0,"counts":{"C":0,"W":2,"M":0,"E":0,"Z":0}},
            "row_metrics":{"row_exact_accuracy":0},
            "system_review_metrics":{"coverage":None, "system_intervention_rate":None},
            "table_column_metrics":[{"bill_type":"HG02-001","table":"診療","column":"点数",
                                     "counts":{"C":0,"W":1,"M":0,"E":0,"Z":0},
                                     "valid_accuracy":0,"all_accuracy":0}],
        },
        "exclusions":[],
    }
    with Session(engine) as db:
        run = EvaluationRun(
            recognition_date="2026-12-10",status="SUCCEEDED",rule_version="3.6.0",
            scope_json=json.dumps({}),summary_json=json.dumps(snapshot["summary"]),
            result_json=json.dumps(snapshot,ensure_ascii=False),
            report_relative_path="reports/original.html",
        )
        db.add(run)
        db.commit()
        run_id = run.id
    for view, text in (
        ("overview","精度与介入统计总览"),
        ("fields","单值字段异常明细"),
        ("tables","表格字段对照明细"),
    ):
        response = client.get(f"/api/v1/reports/{run_id}/html?view={view}")
        assert response.status_code == 200, response.text
        assert text in response.text
        assert "href=\"?view=overview\"" in response.text
        assert "Cache-Control" in response.headers
    assert "150" in client.get(f"/api/v1/reports/{run_id}/html?view=tables").text
    assert "180" in client.get(f"/api/v1/reports/{run_id}/html?view=tables").text
    assert client.get(f"/api/v1/reports/{run_id}/html?view=bad").status_code == 422
    assert client.get("/api/v1/reports/00000000-0000-0000-0000-000000000000/html").status_code == 404
