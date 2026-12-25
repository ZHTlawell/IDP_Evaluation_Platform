"""B-module-inspired, independent offline HTML report views from immutable C snapshots.

Never reload live RESULT JSON or standard answers. The C-platform matching and
scoring remain authoritative; this module only presents saved results.
"""
from __future__ import annotations

from collections import defaultdict
from html import escape
from typing import Any
import json
import re

from .engine import _counts, _metrics


def contains_ivs(text: str) -> bool:
    return bool(re.search(r"[\U000E0100-\U000E01EF]", text))


REPORT_IVS_CSS = """
@font-face{font-family:'IDP Japanese IVS';src:url('/fonts/NotoSansCJKjp-Regular.otf') format('opentype'),url('../fonts/NotoSansCJKjp-Regular.otf') format('opentype');font-style:normal;font-weight:400;font-display:swap}
td{font-family:'IDP Japanese IVS','Meiryo UI','Yu Gothic',sans-serif}
"""

CSS = """
:root{color-scheme:light}*{box-sizing:border-box}
body{font-family:'Meiryo UI','Yu Gothic','Microsoft YaHei',sans-serif;background:#f8fafc;
color:#1f2937;margin:0;line-height:1.6;font-size:13px}
main{max-width:1440px;margin:24px auto;padding:28px 34px;background:#fff;
border:1px solid #e2e8f0;border-radius:10px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 10px;
padding-bottom:8px;border-bottom:2px solid #1f4e9c}
h3{font-size:15px;margin:20px 0 8px}
a{color:#175cd3;text-decoration:none}a:hover{text-decoration:underline}
nav{display:flex;flex-wrap:wrap;gap:8px;margin:18px 0 22px}
nav a{padding:7px 12px;border:1px solid #d0d5dd;border-radius:6px}
nav a.current{background:#eaf0fa;border-color:#93b4e8;font-weight:600}
small,.muted{color:#667085}.note{background:#fff8e8;border-left:3px solid #db9b27;
padding:10px 12px;color:#854d0e}.stats{display:grid;grid-template-columns:
repeat(auto-fit,minmax(185px,1fr));gap:12px;margin:16px 0}
.stat{border:1px solid #e4e7ec;background:#f8fafc;border-radius:7px;padding:13px}
.stat strong{display:block;font-size:23px;color:#1f4e9c}
.wrap{overflow-x:auto;margin-bottom:22px}
table{border-collapse:collapse;width:100%;font-size:12px;margin:8px 0}
th,td{border:1px solid #c8d0e0;text-align:left;vertical-align:top;
padding:7px 10px;overflow-wrap:anywhere}th{background:#eef2fa;white-space:nowrap}
tr.bad{background:#fde8e8}tr.empty{color:#667085}tr:hover{background:#f3f7ff}
.overview-tools{display:flex;flex-wrap:wrap;align-items:end;gap:12px;margin:14px 0 18px;padding:13px;border:1px solid #e4e7ec;border-radius:8px;background:#f8fafc}
.overview-tools label{display:flex;flex-direction:column;gap:4px;color:#475467;font-size:12px}
.overview-tools select,.overview-tools input{min-height:34px;padding:7px 10px;border:1px solid #cbd5e1;border-radius:5px;background:#fff;font:inherit;min-width:190px}
.overview-tools input{min-width:min(310px,80vw)}.overview-tools button{border:1px solid #cbd5e1;border-radius:5px;background:#fff;padding:8px 12px;cursor:pointer}
.overview-tools output{margin-left:auto;color:#475467}.overview-type-section{margin:22px 0 26px}.overview-type-section h3{margin:0 0 8px;padding:8px 10px;background:#eef2fa;border-left:3px solid #1f4e9c}
.overview-type-section .wrap{margin-bottom:12px}[hidden]{display:none!important}
.comparison{min-width:850px;width:100%}.comparison th.group{text-align:center;
background:#e1eafb;color:#1f4e9c}.comparison .actual{background:#f3f7ff}
.comparison .expected{background:#f6f8fc}
.pill{display:inline-block;padding:2px 7px;border-radius:6px;background:#e5edf9}
.pill.bad{background:#fde8e8;color:#b42318}
details{border:1px solid #e4e7ec;border-radius:7px;padding:9px 12px;margin:12px 0}
summary{cursor:pointer;font-weight:600}
@media(max-width:700px){main{margin:0;padding:16px;border:0}h1{font-size:21px}}
@media print{body{background:white}main{border:0;margin:0}nav{display:none}
details>*{display:block} .wrap{overflow:visible}}
"""


def esc(value: Any) -> str:
    if value is None or value == "":
        return '<span class="muted">(空)</span>'
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    return escape(str(value))


def rate(value: Any) -> str:
    return "N/A" if value is None else f"{value:.2%}"


def metrics_from_fields(fields: list[dict[str, Any]]) -> dict[str, Any]:
    counts = _counts()
    for field in fields:
        result = field.get("result")
        if result in counts:
            counts[result] += 1
    return _metrics(counts)


def table_counts(table: dict[str, Any]) -> dict[str, Any]:
    # Each saved table contains immutable aggregated metrics.
    return table.get("metrics", _metrics(_counts()))


def page(snapshot: dict[str, Any], title: str, view: str, body: str, *, offline: bool = False) -> str:
    date = esc(snapshot.get("recognition_date"))
    run_id = esc(snapshot.get("run_id"))
    links = [("overview", "精度与介入统计总览"),
             ("fields", "单值字段异常明细"),
             ("tables", "表格字段对照明细")]
    def href(key: str) -> str:
        if offline:
            base = f'evaluation_{snapshot.get("run_id", "")}'
            return f"{base}_{key}.html"
        return f"?view={key}"
    nav = "".join(f'<a class="{"current" if key == view else ""}" '
                  f'href="{escape(href(key), quote=True)}">{escape(name)}</a>' for key, name in links)
    font_css = REPORT_IVS_CSS if contains_ivs(body) else ""
    if offline:
        font_css = font_css.replace("url('/fonts/NotoSansCJKjp-Regular.otf') format('opentype'),", "")
    script = OVERVIEW_FILTER_SCRIPT if view == "overview" else ""
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(title)} - IDP</title><style>{CSS}{font_css}</style></head>'
            f'<body><main><h1>{escape(title)}</h1>'
            f'<p class="muted">识别日期：{date}　评测编号：{run_id}　'
            f'规则版本：{esc(snapshot.get("rule_version"))}　数据来源：历史评测快照</p>'
            f'<nav aria-label="独立报告切换">{nav}</nav>{body}'
            f'<p class="muted">本报告由原始评测快照生成，不读取或修改现有标准答案。</p>'
            f'</main>{script}</body></html>')


OVERVIEW_FILTER_SCRIPT = r"""<script>
(function(){
  'use strict';
  const type = document.getElementById('overview-type');
  const search = document.getElementById('overview-search');
  const reset = document.getElementById('overview-reset');
  const counter = document.getElementById('overview-visible');
  const empty = document.getElementById('overview-no-results');
  if (!type || !search || !reset || !counter || !empty) return;
  const sections = Array.from(document.querySelectorAll('.overview-type-section'));
  const normalized = value => String(value || '').toLocaleLowerCase();
  function update(){
    const target = type.value;
    const words = normalized(search.value).trim().split(/\s+/).filter(Boolean);
    let shown = 0, total = 0, visibleSections = 0;
    for (const section of sections){
      const selected = !target || section.dataset.billType === target;
      let visibleRows = 0;
      for (const row of section.querySelectorAll('tr[data-search]')){
        total++;
        const haystack = normalized(row.dataset.search);
        const match = selected && words.every(word => haystack.includes(word));
        row.hidden = !match;
        if(match){ shown++; visibleRows++; }
      }
      section.hidden = !selected || (words.length > 0 && visibleRows === 0);
      if (!section.hidden) visibleSections++;
    }
    counter.textContent = '匹配 ' + shown + ' / ' + total + ' 条字段（' + visibleSections + ' 类账票）';
    empty.hidden = shown !== 0;
  }
  type.addEventListener('change',update);
  search.addEventListener('input',update);
  reset.addEventListener('click',()=>{type.value='';search.value='';update();search.focus();});
  update();
})();
</script>"""


def overview(snapshot: dict[str, Any], *, offline: bool = False) -> str:
    summary = snapshot.get("summary", {})
    bills = snapshot.get("bills", [])
    m = summary.get("metrics", {})
    system = summary.get("system_review_metrics", {})
    body = '<p class="muted">全局统计 · 系统介入率与漏检率按实际系统标记 needReview 计算</p>'
    stats = [("全部字段精度", rate(m.get("all_accuracy"))),
             ("系统介入率", rate(system.get("system_intervention_rate"))),
             ("系统漏检率", rate(system.get("miss_rate")))]
    body += '<div class="stats">' + "".join(
        f'<div class="stat">{esc(label)}<strong>{esc(value)}</strong></div>'
        for label, value in stats) + '</div>'
    body += '<h2>置信度阈值模拟</h2>'
    thresholds = summary.get("confidence_thresholds")
    if thresholds:
        body += ('<div style="overflow-x:auto"><table><thead><tr><th>置信度阈值</th>'
                 '<th>自动通过精度</th><th>模拟介入率</th><th>模拟漏检率</th></tr></thead><tbody>')
        for row in thresholds:
            body += (f'<tr><th scope="row">{row["threshold"]:.0%}</th>'
                     f'<td>{rate(row["accepted_accuracy"])}</td>'
                     f'<td>{rate(row["intervention_rate"])}</td>'
                     f'<td>{rate(row["miss_rate"])}</td></tr>')
        body += ('</tbody></table></div><p class="muted">置信度达到阈值即自动通过，'
                 '低于阈值、缺失或无效时模拟人工介入。分母为零时显示 N/A。</p>')
    else:
        body += '<p class="note">当前报告不包含置信度快照，请重新评测。</p>'
    if system.get("coverage") is not None and system["coverage"] < 1:
        body += ('<p class="note">needReview 存在缺失/无效标记：介入率和漏检率仅针对标记有效的样本，'
                 '不能用于推断全部字段。N/A 并不等于不存在漏检。</p>')
    body += '''<details class="metric-guide"><summary>指标说明 · C/W/M/E/Z、TP/FP/FN/TN、介入率与漏检率</summary>
      <p>本次 needReview 覆盖率为 ''' + rate(system.get("coverage")) + '''。</p>
      <p><strong>阈值模拟：</strong>统计可比较的普通字段与匹配原始行的单元格，不依赖 needReview。
      自动通过精度 = 通过且正确数 / 通过数，模拟介入率 = 未通过数 / 样本数，模拟漏检率 = 通过且错误数 / 错误数。</p>
      <p><strong>识别准确性：</strong>C 正确；W 有值但内容错误；M 漏识别；E 多识别；Z 双方为空。</p>
      <p>有效字段精度 = C/(C+W+M+E)；全部字段精度 = (C+Z)/(C+W+M+E+Z)。</p>
      <p><strong>系统复核判断：</strong>TP 错误且触发复核；FP 正确但误触发；FN 错误却未触发；TN 正确且未触发。</p>
      <p>介入率 = (TP+FP)/(TP+FP+FN+TN)；漏检率 = FN/(TP+FN)；needReview 覆盖率 = 有效标记数/候选样本数。</p>
      <p class="muted">实际系统指标仅统计有有效 needReview 标记的可比较单元；缺失、null、非法标记不推断为未触发；分母为 0 显示 N/A。筛选不影响全局指标。</p>
    </details>'''
    body += '<h2>按账票与单项字段统计</h2>'
    body += ('<p class="muted">按账票类型分组查看单值字段及表格列；搜索仅筛选明细展示，'
             '顶部全局指标保持不变。Z 为双方空；有效精度=C/(C+W+M+E)，'
             '含空精度=(C+Z)/(C+W+M+E+Z)。</p>')
    groups: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    stems: dict[str, set[str]] = defaultdict(set)
    for bill in bills:
        bill_type = str(bill.get("bill_type") or "未分类")
        for field in bill.get("evaluation", {}).get("ordinary_fields", []):
            name = str(field.get("name") or field.get("field_key") or "")
            groups[bill_type][name].append(field)
            stems[bill_type].add(str(bill.get("stem") or ""))
    columns_by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for column in summary.get("table_column_metrics", []):
        columns_by_type[str(column.get("bill_type") or "未分类")].append(column)
    bill_types = sorted(set(groups) | set(columns_by_type) |
                        {str(bill.get("bill_type") or "未分类") for bill in bills})
    body += '<div class="overview-tools" role="search" aria-label="字段统计筛选">'
    body += '<label for="overview-type">账票类型<select id="overview-type"><option value="">全部类型</option>'
    body += "".join(f'<option value="{escape(t, quote=True)}">{esc(t)}</option>' for t in bill_types)
    body += '</select></label><label for="overview-search">搜索账票 / 字段 / 表格 / 列'
    body += '<input id="overview-search" type="search" placeholder="输入账票类型、字段名称或列名" autocomplete="off"></label>'
    body += '<button id="overview-reset" type="button">重置</button>'
    body += '<output id="overview-visible" aria-live="polite"></output></div>'
    body += '<p id="overview-no-results" class="muted" hidden>没有匹配的账票或字段。</p>'
    if not bill_types:
        body += '<p class="muted">无可统计字段</p>'
    for bill_type in bill_types:
        fields = groups.get(bill_type, {})
        columns = columns_by_type.get(bill_type, [])
        bill_count = sum(1 for bill in bills if str(bill.get("bill_type") or "未分类") == bill_type)
        body += (f'<section class="overview-type-section" data-bill-type="{escape(bill_type, quote=True)}">'
                 f'<h3>{esc(bill_type)}　<small>{bill_count} 份账票 · {len(fields)} 个普通字段 · {len(columns)} 个表格列</small></h3>')
        if fields:
            body += ('<div class="wrap"><table><thead><tr><th>字段</th><th>C</th><th>W</th><th>M</th>'
                     '<th>E</th><th>Z</th><th>有效字段精度</th><th>含空精度</th></tr></thead><tbody>')
            for name, field_list in sorted(fields.items()):
                metric = metrics_from_fields(field_list)
                c = metric["counts"]
                searchable = ' '.join([bill_type, name, *sorted(stems[bill_type])])
                body += (f'<tr data-search="{escape(searchable, quote=True)}"><td>{esc(name)}</td>'
                         + "".join(f'<td>{c[k]}</td>' for k in ("C","W","M","E","Z"))
                         + f'<td>{rate(metric["valid_accuracy"])}</td>'
                         + f'<td>{rate(metric["all_accuracy"])}</td></tr>')
            body += '</tbody></table></div>'
        if columns:
            body += '<h4>表格字段列统计</h4>'
            body += ('<div class="wrap"><table><thead><tr><th>表格</th><th>列</th>'
                     '<th>C/W/M/E/Z</th><th>有效精度</th><th>含空精度</th></tr></thead><tbody>')
            for item in sorted(columns, key=lambda x: (str(x.get("table") or ""), str(x.get("column") or ""))):
                c = item.get("counts", {})
                searchable = ' '.join([bill_type, str(item.get("table") or ""), str(item.get("column") or ""),
                                       *sorted(stems[bill_type])])
                body += (f'<tr data-search="{escape(searchable, quote=True)}"><td>{esc(item.get("table"))}</td>'
                         f'<td>{esc(item.get("column"))}</td><td>'
                         + "/".join(str(c.get(k, 0)) for k in ("C", "W", "M", "E", "Z"))
                         + f'</td><td>{rate(item.get("valid_accuracy"))}</td>'
                         f'<td>{rate(item.get("all_accuracy"))}</td></tr>')
            body += '</tbody></table></div>'
        if not fields and not columns:
            body += '<p class="muted">本类型没有字段明细。</p>'
        body += '</section>'
    body += '<h2>系统标记介入与漏检</h2>'
    body += '<p>系统指标仅基于 RESULT 中有效 needReview 标记，不将缺失值视为 false。</p>'
    body += '<div class="wrap"><table><thead><tr><th>维度</th><th>样本量</th><th>覆盖率</th><th>介入率</th><th>漏检率</th><th>TP/FP/FN/TN</th></tr></thead><tbody>'
    for label, key in (("总体", None), ("单值字段", "ordinary_fields"), ("表格单元格", "table_cells")):
        entry = system if key is None else _combine_system_by_dimension(summary, key)
        c = entry.get("counts", {})
        body += (f'<tr><td>{esc(label)}</td><td>{entry.get("valid_samples", 0)} / {entry.get("candidate_samples", 0)}</td>'
                 f'<td>{rate(entry.get("coverage"))}</td>'
                 f'<td>{rate(entry.get("system_intervention_rate"))}</td>'
                 f'<td>{rate(entry.get("miss_rate"))}</td><td>'
                 + "/".join(str(c.get(k,0)) for k in ("TP","FP","FN","TN")) + '</td></tr>')
    body += '</tbody></table></div>'
    body += '<p class="muted">表格字段列统计已归入上方对应账票类型，沿用 C 平台行映射及单元格口径。</p>'
    return page(snapshot, "精度与介入统计总览", "overview", body, offline=offline)


def _combine_system_by_dimension(summary: dict[str, Any], key: str) -> dict[str, Any]:
    # Use saved per-bill-type system metrics, not a fresh scan of RESULT files.
    totals = {k:0 for k in ("TP","FP","FN","TN")}
    valid = candidate = 0
    for item in summary.get("system_review_bill_type_metrics", []):
        d = item.get(key, {})
        counts = d.get("counts", {})
        for k in totals:
            totals[k] += counts.get(k,0)
        valid += d.get("valid_samples",0)
        candidate += d.get("candidate_samples",0)
    tp,fp,fn,tn = (totals[k] for k in ("TP","FP","FN","TN"))
    return {"counts":totals, "valid_samples":valid, "candidate_samples":candidate,
            "coverage":valid/candidate if candidate else None,
            "system_intervention_rate":(tp+fp)/valid if valid else None,
            "miss_rate":fn/(tp+fn) if tp+fn else None}


def field_errors(snapshot: dict[str, Any], *, offline: bool = False) -> str:
    bills = snapshot.get("bills", [])
    grouped: dict[tuple[str,str], list[tuple[dict[str, Any],dict[str, Any]]]] = defaultdict(list)
    for bill in bills:
        for field in bill.get("evaluation", {}).get("ordinary_fields", []):
            if field.get("result") in ("W","M","E"):
                grouped[(str(bill.get("bill_type") or ""),str(field.get("name") or field.get("field_key") or ""))].append((bill,field))
    body = ('<p class="muted">按账票类型、单值字段展示 W 内容错误、M 漏识别、E 多识别。'
            '字段识别值与标准答案来自本次历史快照。</p>')
    for (bill_type,name), items in sorted(grouped.items()):
        body += f'<h2>账票：{esc(bill_type)}</h2><h3>{esc(name)}（{len(items)} 件）</h3>'
        body += '<div class="wrap"><table><thead><tr><th>结果</th><th>账票</th><th>字段键</th><th>IDP 识别值</th><th>标准答案</th></tr></thead><tbody>'
        for bill,field in items:
            body += (f'<tr class="bad"><td>{esc(field.get("result"))}</td><td>{esc(bill.get("stem"))}</td>'
                     f'<td>{esc(field.get("field_key"))}</td><td>{esc(field.get("actual"))}</td>'
                     f'<td>{esc(field.get("expected"))}</td></tr>')
        body += '</tbody></table></div>'
    if not grouped:
        body += '<p>当前没有普通字段的 W/M/E 异常。</p>'
    return page(snapshot, "单值字段异常明细", "fields", body, offline=offline)


def table_comparison(snapshot: dict[str, Any], *, offline: bool = False) -> str:
    body = ('<p class="muted">按原 B 模块的左右并排方式展示 IDP 与标准答案。'
            'MATCHED 按本平台保存的行映射对齐；ADDED 为答案补行，DELETED 为原始多行。'
            '缺失旧快照原值时不重新读取现有标准答案，也不推测历史值。</p>')
    found = False
    for bill in snapshot.get("bills", []):
        for table in bill.get("evaluation", {}).get("tables", []):
            found = True
            columns = list(table.get("columns", []))
            if not columns:
                for row in table.get("rows", []):
                    for col in row.get("cell_details", {}):
                        if col not in columns:
                            columns.append(col)
            body += (f'<h2>账票：{esc(bill.get("bill_type"))}　{esc(bill.get("stem"))}</h2>'
                     f'<h3>{esc(table.get("table_name"))}</h3>')
            rm = table.get("row_metrics", {})
            body += (f'<p>匹配行 {rm.get("matched_rows",0)}　漏行 {rm.get("added_rows",0)}　'
                     f'多行 {rm.get("deleted_rows",0)}　行完全正确率 {rate(rm.get("row_exact_accuracy"))}</p>')
            if not columns:
                body += '<p class="muted">此表格未包含可对照列。</p>'
                continue
            body += ('<div class="wrap"><table class="comparison"><thead><tr>'
                     f'<th rowspan="2">#</th><th rowspan="2">行状态</th>'
                     f'<th class="group" colspan="{len(columns)}">IDP 识别结果</th>'
                     f'<th class="group" colspan="{len(columns)}">标准答案</th>'
                     '<th rowspan="2">差异分类</th></tr><tr>')
            body += "".join(f'<th>IDP {esc(col)}</th>' for col in columns)
            body += "".join(f'<th>标准答案 {esc(col)}</th>' for col in columns)
            body += '</tr></thead><tbody>'
            rows = table.get("rows", [])
            for index, row in enumerate(rows,1):
                details = row.get("cell_details")
                if not isinstance(details, dict):
                    body += (f'<tr><td>{index}</td><td>{esc(row.get("row_status"))}</td>'
                             f'<td colspan="{len(columns)*2+1}">历史快照未保存单元格原值，无法重建</td></tr>')
                    continue
                bad = any(d.get("result") in ("W","M","E") for d in details.values())
                body += f'<tr class="{"bad" if bad else ""}"><td>{index}</td><td>{esc(row.get("row_status"))}</td>'
                for side in ("actual","expected"):
                    for col in columns:
                        cell = details.get(col, {})
                        if side == "actual" and row.get("source_row_index") is None:
                            val = "—"
                        elif side == "expected" and row.get("answer_row_index") is None:
                            val = "—"
                        else:
                            val = cell.get(side)
                        body += f'<td class="{side}">{esc(val)}</td>'
                body += ('<td>' + " / ".join(f'{esc(k)}:{esc(v.get("result"))}'
                          for k,v in details.items() if v.get("result") in ("W","M","E"))
                         + '</td></tr>')
            body += '</tbody></table></div>'
    if not found:
        body += '<p>当前评测范围没有表格字段。</p>'
    return page(snapshot, "表格字段对照明细", "tables", body, offline=offline)


def render(snapshot: dict[str, Any], view: str, *, offline: bool = False) -> str:
    if view == "overview":
        return overview(snapshot, offline=offline)
    if view == "fields":
        return field_errors(snapshot, offline=offline)
    if view == "tables":
        return table_comparison(snapshot, offline=offline)
    raise ValueError(f"Unknown report view: {view}")
