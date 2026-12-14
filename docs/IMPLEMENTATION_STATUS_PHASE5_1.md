# Phase 5.1 — 离线 HTML 报告搜索、筛选、排序（AC-24）

日期：2026-12-07
状态：**本地实现与浏览器离线验收通过**；未联调真实客户 RESULT，不代表整个 AC-24 完成。

## 实现范围

- `backend/app/modules/evaluation/service.py::_render_html` 为新生成的独立 HTML 报告添加三个离线控件：全文关键词搜索、错误类型筛选（W/M/E/表格行异常/排除账票）和文本排序（原顺序/升序/降序）。
- 本地内嵌 JS 仅对报告中带 `data-report-filter` 的普通字段错误、表格行异常与排除账票明细操作，不读取客户文件、不调用网络、不改动指标或源数据。
- 搜索内容使用 `textContent`，未将用户输入拼接到 DOM HTML；原有字段值继续 `html.escape` 后插入报告。改变排序不会混合不同表格的行。
- 既有历史 HTML 保持不变；新功能仅用于新生成的报告，不能误称旧报告被升级。

## 修改文件

- `backend/app/modules/evaluation/service.py` — HTML 控件、行数据类型、内嵌筛选/排序逻辑
- `tests/unit/test_report_offline_controls.py` — 控件/转义/无外链测试
- `scripts/verify_phase5_1_offline_browser.py` — 生成本地合成离线报告测试文件到 `workspace/recovery/`
- `frontend/tests/e2e/offline-report.spec.ts` — 使用 Edge 直接访问 `file://`，验证本地筛选、搜索、排序与恢复原序

## 测试结果

- 新增专项单元测试：`1 passed`
- 后端完整 pytest：`113 passed, 1 skipped, 1 warning`（原有 Starlette/httpx 弃用警告）
- 前端 `npm run build`：通过（既有 1.15 MB chunk 提示）
- 独立离线浏览器测试：`1 passed`（真实 Edge，使用 `file://` 路径，不依赖 API）
- `compileall`：通过；SQLite 迁移 `0013_quality_issue_closure`、原有历史评测 49 条、外键检查通过；未修改业务库、未运行有副作用的全量 UI E2E。

## 尚未完成的核心要求

- Phase 5.2：表格逐单元格原值、标准答案及行关联状态对照（AC-24）
- Phase 5.3：从在线 HTML 报告定位回 C 平台对应账票（AC-24）
- Phase 5.4：评测覆盖率与标注覆盖率、排除分母说明（AC-22）
- Phase 5.5：完整离线 HTML、历史哈希不变与真实数据专项验收（AC-23）

安全约束：未访问 X 盘、未调用真实 IDP、未修改原始 RESULT 或答案、未修改 A/B、未自动提交 Git。
