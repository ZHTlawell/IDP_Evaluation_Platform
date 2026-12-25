# Phase 18 — 报告与标准答案目录管理

## 18.1 报告结构
总览按账票类型聚合普通字段与表格列，支持类型和关键词筛选，顶部全局指标不随筛选重新计算。
总览移除“账票纳入与排除”；正式入口保留总览、单值字段异常、表格字段对照三份。
增加折叠指标说明 C/W/M/E/Z、TP/FP/FN/TN、介入率、漏检率。公式沿用 EVALUATION_RULES.md。
HTML 默认打开总览，旧版 legacy 入口下线，但旧 HTML 文件保留。

## 18.2 历史报告移除
历史列表支持单条和分页内批量移除，均二次确认。
接口：DELETE /api/v1/reports/{run_id}；POST /api/v1/reports/delete-batch，run_ids 最多 200 条。
evaluation_runs.deleted_at 为逻辑删除；列表、报表详情、导出、趋势和对比不再展示已移除报告。
质量管理外键引用、已有不可变快照和离线文件保留，不破坏证据。
迁移：0023_phase18_report_soft_delete，必须备份本地数据库后迁移。

## 18.3 标准答案目录关联
支持解除关联、恢复已解除关联。解除仅更新工作区 answer_sets/.detached.json，原 JSON、manifest、实际目录均不删除或编辑。
接口：DELETE /api/v1/answer-sets/{set_id}；GET /api/v1/answer-sets?include_detached=true；POST /api/v1/answer-sets/{set_id}/restore。
解除后禁止新评测任务使用已解除的答案集；恢复直接复用文件。

## 18.4 验收
使用隔离工作区迁移及执行完整 pytest；前端 Vue 类型检查与 Vite 构建；离线 HTML Playwright 搜索测试。
专项覆盖删除原子性、快照保留、失效的报告 URL、答案文件 SHA256 不变及恢复。
生产库先在停止服务状态备份，后执行迁移和健康检查。

## Phase 18.1 置信度阈值模拟

在线与离线总览顶部仅展示全部字段精度、系统介入率、系统漏检率及三档置信度模拟。明细筛选不改变全局值。旧快照缺少模拟结果时提示重新评测，不回写历史文件。
