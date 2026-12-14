# Phase 8 — PRD AC-01～AC-24 验收追踪矩阵
日期：2026-12-07。仅本地合成数据 / 离线模拟；真实 IDP 与客户 X 盘未访问。本矩阵的「本地通过」**不代表客户环境或真实接口通过**。

状态口径：
- **本地通过**：有相应测试及本地实现，验证范围仅合成/离线。
- **部分通过**：关键行为已覆盖，但真实数据 / 特定分支 / 人工 UI 仍未验。
- **待真实联调**：需要用户另行授权真实环境，保留 fail-closed。
- **待补足**：当前无足够自动化或实现证据，不标记通过。

| AC | 验收主题 | 状态 | 主要证据 / 限制 |
|---|---|---|---|
| 01 | C 独立启动，不依赖 A/B | 本地通过 | tests/api/test_foundation.py；Phase8 packaged 启动、8 路由、24 浏览器测试；真实生产机器部署仍待验 |
| 02 | 多页、多账票展示 | 部分通过 | tests/unit/test_artifact_association.py、tests/api/test_annotation.py；真实多页版式需真实产物 |
| 03 | 日期+相对路径+账票唯一，隔离答案 | 本地通过 | tests/unit/test_artifact_association.py、test_local_export_import.py、tests/api/test_annotation.py |
| 04 | RESULT / PREPROCESSED 双导出且关联失败阻止标注 | 待真实联调 | tests/unit/test_idp_adapter.py、test_export_archiver.py、test_artifact_association.py；真实导出请求与 ZIP 结构未验证 |
| 05 | X 盘只读，21 点门禁 | 部分通过 | tests/unit/test_safety.py、tests/api/test_phase2.py；安全代码与模拟验证，不触碰真实 X 盘 |
| 06 | 非幂等 POST 未知结果不重试、已确认任务恢复 | 部分通过 | tests/unit/test_idp_adapter.py、test_export_state.py、tests/api/test_phase6_recovery_status.py、test_phase7_worker_recovery.py；仅离线状态/模拟 Worker |
| 07 | 未分类只展示图/名称、无需标注 | 本地通过 | tests/api/test_annotation.py、frontend/tests/e2e/annotation.spec.ts |
| 08 | 分类 JSON 缺失和表格零行异常 | 本地通过 | tests/unit/test_artifact_association.py、tests/api/test_annotation.py |
| 09 | 首次原 JSON 与同名答案生成 | 本地通过 | tests/api/test_annotation.py；tests/unit/test_local_export_import.py |
| 10 | 既有答案优先、更新不改原 JSON | 本地通过 | tests/api/test_annotation.py、tests/unit/test_local_export_import.py |
| 11 | 只保存当前账票、其他文件原样 | 本地通过 | tests/api/test_annotation.py（内容哈希及版本保护） |
| 12 | 普通字段修改/清空、不增加字段 | 本地通过 | tests/api/test_annotation.py |
| 13 | 表格改单元格、增删行、Schema 不变 | 本地通过 | tests/api/test_annotation.py、frontend/tests/e2e/annotation.spec.ts |
| 14 | 独立持久化行关联元数据 | 本地通过 | tests/api/test_annotation.py、tests/unit/test_evaluation_engine.py |
| 15 | 未保存切换三选项及保存失败保护 | 本地通过 | frontend/tests/e2e/annotation-unsaved.spec.ts：取消保留、放弃切换、409 保存失败保持当前账票及未保存字段 |
| 16 | 未标注/已标注/无需标注及排除完成率 | 本地通过 | tests/api/test_annotation.py、tests/api/test_phase6_3_overview.py |
| 17 | 全量、指定及联合范围、配置保存 | 本地通过 | tests/api/test_annotation.py、frontend/tests/e2e/evaluation.spec.ts、evaluation-pagination.spec.ts |
| 18 | 允许空白/英数字全半角、不混淆日期前导零 | 本地通过 | tests/unit/test_evaluation_engine.py |
| 19 | 双空与 N/A 分母 | 本地通过 | tests/unit/test_evaluation_engine.py（Phase8 固定样例） |
| 20 | 表格行错位与漏/多识别 | 本地通过 | tests/unit/test_evaluation_engine.py、tests/api/test_annotation.py |
| 21 | TP/FP/FN/TN，缺标记不算 FN | 本地通过 | tests/unit/test_system_review.py（Phase8 固定样例） |
| 22 | 异常排除并可追溯覆盖率 | 本地通过 | tests/api/test_annotation.py、frontend/tests/e2e/evaluation.spec.ts |
| 23 | 离线历史 HTML 与修改答案后不可变 | 本地通过 | tests/api/test_annotation.py、frontend/tests/e2e/offline-report.spec.ts |
| 24 | 报告账票/字段/错误明细、筛选及定位 | 本地通过 | tests/unit/test_report_offline_controls.py、test_phase5_2_table_report.py、frontend/tests/e2e/offline-report.spec.ts、offline-table-report.spec.ts |

## TV 真实环境技术核验边界
| TV | 当前状态 |
|---|---|
| TV-01 PREPROCESSED 实际 /exports 请求与 ZIP | 待真实联调 |
| TV-02 JSON fields/table_list 真正结构、字段 ID | 待真实样本核验 |
| TV-03 needReview 业务语义 | 已由用户确认 true/1 需人工复核；真实 JSON 覆盖率仍需核验 |
| TV-04 实际文件名及重名、分割边界 | 合成规则通过；真实样本待核验 |
| TV-05 表格行保存/再次编辑关系 | 本地通过 |
| TV-06 离线 HTML 和历史快照 | 本地通过 |

## Phase8 本地验收记录
- Pytest 全量初轮：138 passed / 3 skipped / 1 warning；随后新增服务重启/离线恢复测试 1 passed（最终全量结果见 Phase8 状态文档）。
- AC-15 未保存切换专项 Playwright 1 passed：取消、放弃及服务端 409 冲突场景。
- TypeScript + Vite build 成功；入口 JS 1047.22kB，仍有大块告警。
- Packaged 单源 http://127.0.0.1:18000：8 个 SPA 直刷 URL + health 通过；Playwright 24 passed（52.1 秒），脚本退出 0，独立 C workspace/test_runs；未修改真实业务工作区。
- Phase8 全工作区离线快照、SHA256 清单及恢复：本地专项 2 passed、1 skipped（符号链接权限）；SQLite 重启及离线恢复测试 1 passed。
- 最终 Pytest：**139 passed、3 skipped、1 warning**（退出码 0）；最终 packaged 全量浏览器 **25 passed**（47.9 秒、退出码 0，包含 AC-15），8 路由与 health 检查均通过。
- 本阶段不接入真实上传、客户 X 盘、新部署；不代表长时间生产稳定性或客户现场验收已完成。
