# Phase 5.2 — 表格字段识别值与标准答案对照（AC-24）

日期：2026-12-07
状态：**本地实现与专项测试通过**。真实 IDP JSON 样本和客户环境仍未联调。

## 完成范围

- 评测引擎 `evaluate_json` 新增**展示证据**，对 MATCHED、ADDED、DELETED 行保存 `source_row_index`、`answer_row_index`、`cell_details`；逐单元记录原始 RESULT 值、保存当次的标准答案值、C/W/M/E/Z 和 `scored`。
- 匹配行严格按持久化行关系找原始行/答案行；不按位置强行对应。ADDED 行的原始侧不存在；DELETED 行的答案侧不存在；在报告中明确显示空位来源。
- 与既有精度规则保持一致：新增/删除行仅非空单元格计 M/E，空单元格虽展示 Z 但 `scored=false`，不虚构计数，也不增加 Z 分母；C/W/M/E/Z 总计和行级指标逻辑未改。
- 自定义评测仅展示已选字段列；兼容键值对象和真实 IDP 单元格数组两种结构，采用最终 `value`。
- 新 HTML 增加“表格单元格识别值与标准答案对照”章节，显示账票、表格、稳定行 ID、原始/答案行位置、列、原始值、答案值、结果码和是否计入字段分母；沿用 Phase5.1 搜索/筛选/排序。
- 所有原值和答案值使用 `html.escape` 后展示，不作为 HTML 执行；内嵌报告无需网络访问。
- 新评测报告自动保存带原值/答案值的逐格历史快照。**既有 49 条旧评测报告不回填、不覆盖**；若尝试用旧快照生成新展示，只提示“旧快照未保存单元格原值”，不重新读取当前答案伪造历史数据。

## 变更文件

- `backend/app/modules/evaluation/engine.py`：逐格展示证据快照。
- `backend/app/modules/evaluation/service.py`：逐格报告渲染函数及 HTML 章节。
- `tests/unit/test_phase5_2_table_report.py`：新增匹配/漏行/多行/撤销、索引错位、单元格数组、自定义列、HTML 转义、旧快照缺值测试。
- `tests/api/test_annotation.py`：增强真实 API 完整创建评测、生成报告及历史快照不变的断言。
- `scripts/verify_phase5_2_offline_browser.py`：合成 JSON fixture，输出本地 `workspace/recovery/phase5_2_browser_fixture.html`。
- `frontend/tests/e2e/offline-table-report.spec.ts`：直接在 Edge 中打开 `file://` 报告，验证两侧原值、行关联、M/E/表格筛选和转义。

## 验证结果

- Phase5.2 + 既有评测单元测试：`10 passed`。
- API 真实本机 TestClient 评测闭环专项：`1 passed`（使用临时 in-memory DB 和 tmp workspace）。
- 后端全部 Pytest：`116 passed, 1 skipped, 1 warning`（既有 Starlette/httpx 弃用警告）。
- 离线 Edge Playwright：`1 passed`。
- TypeScript 类型检查与 Vite 构建：通过，既有大 JS chunk 性能警告（本次主 JS 约 1.49 MB）。
- Python `compileall`：通过。
- 正式本地数据库：`0013_quality_issue_closure`，49 条历史 EvaluationRun 保留，`PRAGMA foreign_key_check` 空；未运行会向正式本地 DB 写入演示数据的全量 E2E。

## 已知边界

1. 现有历史 HTML 是生成时冻结的文件，新展示仅出现在新生成报告中；不能声称历史报告自动变更。
2. Phase5.3 的在线账票回跳定位尚未开发。
3. Phase5.4 评测/标注覆盖率总览尚未开发。
4. 表格 JSON Schema、真实需要复核标记及客户环境未完成真实联调验收。
5. 主 JS chunk 体积提示不影响本次报告后端功能，前端构建体积优化按原计划后续处理。

本次没有访问 X 盘或真实 IDP、没有改动 A/B、没有修改原始 RESULT/答案/已有历史报告，没有提交或推送 Git。
