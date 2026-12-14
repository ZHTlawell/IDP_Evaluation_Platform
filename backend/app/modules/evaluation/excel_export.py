from __future__ import annotations

from io import BytesIO
from typing import Any
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_CONTENT = "http://schemas.openxmlformats.org/package/2006/content-types"
ET.register_namespace("", _MAIN)
ET.register_namespace("r", _REL)


def _tag(name: str) -> str:
    return f"{{{_MAIN}}}{name}"


def _column_name(index: int) -> str:
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _cell(row: ET.Element, row_index: int, column_index: int, value: Any) -> None:
    ref = f"{_column_name(column_index)}{row_index}"
    if isinstance(value, tuple) and len(value) == 2 and value[0] == "pct":
        cell = ET.SubElement(row, _tag("c"), {"r": ref, "s": "2", "t": "n"})
        if value[1] is not None:
            ET.SubElement(cell, _tag("v")).text = str(float(value[1]))
        return
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        cell = ET.SubElement(row, _tag("c"), {"r": ref, "t": "n"})
        ET.SubElement(cell, _tag("v")).text = str(value)
        return
    cell = ET.SubElement(row, _tag("c"), {"r": ref, "t": "inlineStr"})
    inline = ET.SubElement(cell, _tag("is"))
    ET.SubElement(inline, _tag("t"), {"{http://www.w3.org/XML/1998/namespace}space": "preserve"}).text = "" if value is None else str(value)


def _worksheet(rows: list[list[Any]]) -> bytes:
    root = ET.Element(_tag("worksheet"))
    views = ET.SubElement(root, _tag("sheetViews"))
    ET.SubElement(views, _tag("sheetView"), {"workbookViewId": "0"})
    sheet_data = ET.SubElement(root, _tag("sheetData"))
    for row_index, values in enumerate(rows, 1):
        row = ET.SubElement(sheet_data, _tag("row"), {"r": str(row_index)})
        for column_index, value in enumerate(values, 1):
            _cell(row, row_index, column_index, value)
            if row_index == 1:
                cell = row[-1]
                cell.set("s", "1")
    if rows:
        max_columns = max((len(row) for row in rows), default=1)
        ET.SubElement(root, _tag("autoFilter"), {
            "ref": f"A1:{_column_name(max_columns)}{len(rows)}"
        })
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _styles() -> bytes:
    root = ET.Element(_tag("styleSheet"))
    fonts = ET.SubElement(root, _tag("fonts"), {"count": "2"})
    ET.SubElement(fonts, _tag("font"))
    bold = ET.SubElement(fonts, _tag("font"))
    ET.SubElement(bold, _tag("b"))
    fills = ET.SubElement(root, _tag("fills"), {"count": "2"})
    ET.SubElement(ET.SubElement(fills, _tag("fill")), _tag("patternFill"), {"patternType": "none"})
    ET.SubElement(ET.SubElement(fills, _tag("fill")), _tag("patternFill"), {"patternType": "gray125"})
    borders = ET.SubElement(root, _tag("borders"), {"count": "1"})
    border = ET.SubElement(borders, _tag("border"))
    for side in ("left", "right", "top", "bottom", "diagonal"):
        ET.SubElement(border, _tag(side))
    style_xfs = ET.SubElement(root, _tag("cellStyleXfs"), {"count": "1"})
    ET.SubElement(style_xfs, _tag("xf"), {"numFmtId": "0", "fontId": "0", "fillId": "0", "borderId": "0"})
    ET.SubElement(root, _tag("cellXfs"), {"count": "3"})
    xfs = root.find(_tag("cellXfs"))
    for font_id, num_fmt in ((0, 0), (1, 0), (0, 10)):
        attrs = {"numFmtId": str(num_fmt), "fontId": str(font_id), "fillId": "0",
                 "borderId": "0", "xfId": "0"}
        if num_fmt:
            attrs["applyNumberFormat"] = "1"
        if font_id:
            attrs["applyFont"] = "1"
        ET.SubElement(xfs, _tag("xf"), attrs)
    num_fmts = ET.Element(_tag("numFmts"), {"count": "1"})
    ET.SubElement(num_fmts, _tag("numFmt"), {"numFmtId": "164", "formatCode": "0.00%"})
    root.insert(0, num_fmts)
    # Use custom percentage format id 164 for stable Excel rendering.
    xfs[2].set("numFmtId", "164")
    cell_styles = ET.SubElement(root, _tag("cellStyles"), {"count": "1"})
    ET.SubElement(cell_styles, _tag("cellStyle"), {"name": "Normal", "xfId": "0", "builtinId": "0"})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def build_evaluation_workbook(snapshot: dict[str, Any]) -> bytes:
    summary = snapshot.get("summary") or {}
    result = snapshot.get("result") or {}
    sheets: list[tuple[str, list[list[Any]]]] = []

    metrics = summary.get("system_review_metrics", {})
    counts = metrics.get("counts", {})
    marker = summary.get("system_review_marker_distribution", {})
    overall_marker = marker.get("overall", {})
    overview = [
        ["IDP 精度评测 - 系统介入分析", ""],
        ["评测任务 ID", snapshot.get("run_id", "")],
        ["识别日期", snapshot.get("recognition_date", "")],
        ["规则版本", snapshot.get("rule_version", "")],
        ["导出来源", "EvaluationRun 历史快照；不重新读取 RESULT JSON"],
        ["指标", "数值"],
        ["系统介入率", ("pct", metrics.get("system_intervention_rate"))],
        ["系统漏检率", ("pct", metrics.get("miss_rate"))],
        ["系统误检率", ("pct", metrics.get("false_positive_rate"))],
        ["有效标记覆盖率", ("pct", metrics.get("coverage"))],
        ["TP 正确检出", counts.get("TP", 0)],
        ["FP 误触发", counts.get("FP", 0)],
        ["FN 系统漏检", counts.get("FN", 0)],
        ["TN 正常通过", counts.get("TN", 0)],
        ["原始标记 true", overall_marker.get("true_count", 0)],
        ["原始标记 false", overall_marker.get("false_count", 0)],
        ["原始标记缺失", overall_marker.get("missing_count", 0)],
        ["原始标记 null", overall_marker.get("null_count", 0)],
        ["原始标记非法", overall_marker.get("invalid_count", 0)],
        ["预警阈值", ("pct", summary.get("system_review_coverage_threshold"))],
        ["覆盖率预警账票数", len(summary.get("system_review_coverage_warnings", []))],
    ]
    scope = snapshot.get("scope") or result.get("scope") or {}
    if scope.get("answer_set"):
        answer = scope["answer_set"]
        overview[5:5] = [
            ["标准答案集", answer.get("name")],
            ["答案集 ID", answer.get("id")],
            ["答案来源日期", answer.get("recognition_date")],
            ["目标目录", scope.get("folder_path") or "测试集根目录"],
            ["未匹配答案数", summary.get("unmatched_answers", 0)],
            ["是否允许部分评测", "是" if scope.get("allow_partial") else "否"],
        ]
    sheets.append(("汇总", overview))
    if scope.get("answer_set"):
        excluded = [["类型", "账票/相对路径", "原因"]]
        excluded.extend(["识别账票", r.get("stem"), r.get("reason")] for r in result.get("exclusions", []))
        excluded.extend(["标准答案", str(r.get("source_relative_path")) + " / " + str(r.get("stem")),
                         "没有对应识别账票"] for r in scope.get("unused_answers", []))
        sheets.append(("答案匹配排除", excluded))

    type_rows = [["排名", "账票类型", "账票数", "TP", "FP", "FN", "TN", "系统介入率", "系统漏检率",
                  "总体覆盖率", "普通字段覆盖率", "表格单元格覆盖率", "true", "false", "missing", "null", "invalid"]]
    for item in summary.get("system_review_bill_type_metrics", []):
        overall = item.get("overall", {})
        c = overall.get("counts", {})
        dist = item.get("marker_distribution", {})
        all_dist = dist.get("overall", {})
        ordinary = dist.get("ordinary_fields", {})
        tables = dist.get("table_cells", {})
        type_rows.append([
            item.get("rank"), item.get("bill_type"), item.get("bill_count"),
            c.get("TP", 0), c.get("FP", 0), c.get("FN", 0), c.get("TN", 0),
            ("pct", overall.get("system_intervention_rate")), ("pct", overall.get("miss_rate")),
            ("pct", all_dist.get("coverage")), ("pct", ordinary.get("coverage")),
            ("pct", tables.get("coverage")), all_dist.get("true_count", 0),
            all_dist.get("false_count", 0), all_dist.get("missing_count", 0),
            all_dist.get("null_count", 0), all_dist.get("invalid_count", 0),
        ])
    sheets.append(("账票类型对比", type_rows))

    field_rows = [["排名", "账票类型", "字段", "字段键", "介入次数", "漏检次数", "误触发次数",
                   "系统介入率", "系统漏检率", "标记覆盖率", "有效样本", "候选样本", "TP", "FP", "FN", "TN"]]
    for item in summary.get("system_review_field_rankings", []):
        c = item.get("counts", {})
        field_rows.append([
            item.get("rank"), item.get("bill_type"), item.get("name"), item.get("field_key"),
            item.get("review_trigger_count"), item.get("miss_count"), item.get("false_alarm_count"),
            ("pct", item.get("system_intervention_rate")), ("pct", item.get("miss_rate")),
            ("pct", item.get("coverage")), item.get("valid_samples"), item.get("candidate_samples"),
            c.get("TP", 0), c.get("FP", 0), c.get("FN", 0), c.get("TN", 0),
        ])
    sheets.append(("字段TOP10", field_rows))

    warning_rows = [["预警类型", "是否产品缺陷", "账票ID", "账票类型", "账票文件名", "维度",
                     "覆盖率", "有效数量", "候选数量", "true", "false", "missing", "null", "invalid"]]
    for warning in summary.get("system_review_coverage_warnings", []):
        for dimension in warning.get("dimensions", []):
            warning_rows.append([
                warning.get("warning_type"), "否" if warning.get("is_product_defect") is False else "待确认",
                warning.get("bill_id"), warning.get("bill_type"), warning.get("stem"),
                dimension.get("dimension"), ("pct", dimension.get("coverage")),
                dimension.get("valid_count"), dimension.get("candidate_count"),
                dimension.get("true_count"), dimension.get("false_count"),
                dimension.get("missing_count"), dimension.get("null_count"),
                dimension.get("invalid_count"),
            ])
    sheets.append(("覆盖率预警", warning_rows))

    ordinary_rows = [["账票类型", "字段", "字段键", "TP", "FP", "FN", "TN", "系统介入率", "系统漏检率", "覆盖率"]]
    for item in summary.get("system_review_field_metrics", []):
        c = item.get("counts", {})
        ordinary_rows.append([
            item.get("bill_type"), item.get("name"), item.get("field_key"),
            c.get("TP", 0), c.get("FP", 0), c.get("FN", 0), c.get("TN", 0),
            ("pct", item.get("system_intervention_rate")), ("pct", item.get("miss_rate")),
            ("pct", item.get("coverage")),
        ])
    sheets.append(("普通字段明细", ordinary_rows))

    column_rows = [["账票类型", "表格", "字段列", "TP", "FP", "FN", "TN", "系统介入率", "系统漏检率", "覆盖率"]]
    for item in summary.get("system_review_column_metrics", []):
        c = item.get("counts", {})
        column_rows.append([
            item.get("bill_type"), item.get("table"), item.get("column"),
            c.get("TP", 0), c.get("FP", 0), c.get("FN", 0), c.get("TN", 0),
            ("pct", item.get("system_intervention_rate")), ("pct", item.get("miss_rate")),
            ("pct", item.get("coverage")),
        ])
    sheets.append(("表格列明细", column_rows))

    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        content_types = ET.Element(f"{{{_CONTENT}}}Types")
        ET.SubElement(content_types, f"{{{_CONTENT}}}Default", {"Extension": "rels", "ContentType": "application/vnd.openxmlformats-package.relationships+xml"})
        ET.SubElement(content_types, f"{{{_CONTENT}}}Default", {"Extension": "xml", "ContentType": "application/xml"})
        ET.SubElement(content_types, f"{{{_CONTENT}}}Override", {"PartName": "/xl/workbook.xml", "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"})
        ET.SubElement(content_types, f"{{{_CONTENT}}}Override", {"PartName": "/xl/styles.xml", "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"})
        for index in range(1, len(sheets) + 1):
            ET.SubElement(content_types, f"{{{_CONTENT}}}Override", {"PartName": f"/xl/worksheets/sheet{index}.xml", "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"})
        archive.writestr("[Content_Types].xml", ET.tostring(content_types, encoding="utf-8", xml_declaration=True))

        rels = ET.Element(f"{{{_PKG_REL}}}Relationships")
        ET.SubElement(rels, f"{{{_PKG_REL}}}Relationship", {"Id": "rId1", "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "Target": "xl/workbook.xml"})
        archive.writestr("_rels/.rels", ET.tostring(rels, encoding="utf-8", xml_declaration=True))

        workbook = ET.Element(_tag("workbook"))
        book_views = ET.SubElement(workbook, _tag("bookViews"))
        ET.SubElement(book_views, _tag("workbookView"))
        book_sheets = ET.SubElement(workbook, _tag("sheets"))
        book_rels = ET.Element(f"{{{_PKG_REL}}}Relationships")
        for index, (name, rows) in enumerate(sheets, 1):
            ET.SubElement(book_sheets, _tag("sheet"), {
                "name": name, "sheetId": str(index), f"{{{_REL}}}id": f"rId{index}"
            })
            ET.SubElement(book_rels, f"{{{_PKG_REL}}}Relationship", {
                "Id": f"rId{index}",
                "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet",
                "Target": f"worksheets/sheet{index}.xml",
            })
            archive.writestr(f"xl/worksheets/sheet{index}.xml", _worksheet(rows))
        ET.SubElement(book_rels, f"{{{_PKG_REL}}}Relationship", {
            "Id": f"rId{len(sheets) + 1}",
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
            "Target": "styles.xml",
        })
        archive.writestr("xl/workbook.xml", ET.tostring(workbook, encoding="utf-8", xml_declaration=True))
        archive.writestr("xl/_rels/workbook.xml.rels", ET.tostring(book_rels, encoding="utf-8", xml_declaration=True))
        archive.writestr("xl/styles.xml", _styles())
    return output.getvalue()
