# Phase 8 — 本地验收与剩余边界

日期：2026-12-07
范围：C 平台独立离线/合成数据；不触碰客户 X 盘及真实 IDP，不启用 LIVE、不修改 A/B，不提交/推送/部署。

## 阶段结果

| Phase | 本地结果 | 证据及边界 |
|---|---|---|
| 8.1 PRD 验收追踪 | 已归档 | 详见 PHASE8_AC_MATRIX.md；24 个 AC 均逐项标明本地结果或真实联调依赖；不能把部分通过当正式交付 |
| 8.2 本地业务闭环 | 通过 | test_phase8_import_annotation_evaluation_chain，真实外部接口仍禁用 |
| 8.3 精度边界/固定规则 | 通过 | test_phase8_fixed_prd_field_denominators、test_phase8_fixed_prd_review_denominators；表格/报告已有专项回归 |
| 8.4 持久化、恢复与安全 | 本地通过（有约束） | SHA256 全目录+SQLite 停机快照、校验与恢复到新路径，服务重启重开数据库；未知上传始终不自动重传。未测断电一致性/热备/多 Worker 并发 |
| 8.5 编译单源应用 | 本地通过 | TypeScript/Vite 成功，8 个 SPA 路由直刷+health，通过 24/24 浏览器 E2E；独立端口和工作区。不代表客户环境部署 |
| 8.6 全量回归与交付归档 | 本地通过 | 见末尾最终回归数字；真实业务联调、现场部署另行验收 |

## 变更范围

- backend/app/core/backup.py：由数据库单文件备份扩展为**停机状态整个 C 工作区**的 SQLite backup API、答案/导出 ZIP 和 JSON/图片、报告及暂存文件的 SHA256 清单；拒绝 symlink/junction、目录穿越和清单差异；验证后只恢复到不存在的目标文件夹，不覆盖生产工作区。
- scripts/backup.ps1：执行离线快照，增加 -Verify 和 -RestoreTo 选项；创建快照前检查本机 C 平台生产/开发进程登记文件。不承诺检测未登记的外部写入者：操作人员仍须先关闭相关服务。
- scripts/test-isolated.ps1：增加 -Packaged，直接启动单服务编译包并检查 8 个 Vue 路由刷新与健康接口，再跑浏览器 E2E；无需 Vite，其他测试脚本模式仍保留。
- tests/unit/test_phase8_backup.py、tests/api/test_phase8_restart.py：快照哈希、完整性、隔离恢复、不覆盖目标、重启状态持久化测试。
- frontend/tests/e2e/annotation-unsaved.spec.ts：AC-15 未保存修改取消/放弃/模拟 409 保存失败原地保留测试。
- tests/unit/test_local_export_import.py、test_evaluation_engine.py、test_system_review.py、tests/api/test_phase7_delivery.py：Phase8 本地闭环、精度固定计算、路径穿越/不探查外部路径测试。
- docs/PHASE8_AC_MATRIX.md：24 项逐项测试证据和技术核验边界。

## 快照使用（关闭 C 的服务和 Worker 后）

从项目根目录：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\backup.ps1
# 根据创建时输出的 workspace/recovery/snapshots/<id>，校验快照
powershell -ExecutionPolicy Bypass -File .\scripts\backup.ps1 -Verify "<snapshot-absolute-path>"
# 仅恢复至全新、尚不存在的本地目录（不会就地覆盖现有业务数据）
powershell -ExecutionPolicy Bypass -File .\scripts\backup.ps1 -Verify "<snapshot-absolute-path>" -RestoreTo "<new-local-folder>"
```

**安全边界：** 备份为停机快照，不支持运行中的热备一致性，也不会自动切换正在使用的工作区。不要将快照目录放在外部共享盘上，不要恢复到 X 盘/客户挂载点；新目录必须事先确认属于 C 本地受控路径。备份不包含 logs、recovery 中其他旧备份以及 test_runs，避免递归复制；日志不在这份业务快照中，另按安全规范归档。

## 已知遗留风险
1. AC-04：真实双导出链路及 PREPROCESSED ZIP 结构仍待客户环境授权验证，无法作为完全通过。
2. AC-05：真实 X 盘只读与 21:00 门禁仅代码模拟验收；不得为测试主动触碰真实盘。
3. AC-06：未知 POST 恢复只读/本地模拟，真实服务端对账与断点恢复未验证。
4. AC-02、TV-02/TV-04：真实多页、多账票及字段 Schema/命名仍需真实样本。
5. 备份非热备，文件与 SQLite 需在服务停止后进行一致性快照；离线回放已测试，现场灾难恢复未演练。
6. 第三方 Starlette/httpx 弃用警告；部分 Windows symlink 测试因当前权限跳过。
7. 入口 index JS 约 1,047kB（minify），存在大块提示；计划后续阶段专项拆分，不阻碍本地功能。
8. 客户环境部署、长时压测、权限策略和真实 IDP 性能不在当前验收范围。

## 验收执行记录

- Pytest 全量（初轮）：138 passed、3 skipped、1 warning；随后新增重启测试 1 passed。
- npm.cmd run build：退出码 0，TypeScript 检查及 Vite 编译通过。
- scripts/test-isolated.ps1 -Packaged：8 SPA routes + health OK；Playwright **24 passed**，退出码 0。
- scripts/test-isolated.ps1 -Packaged -Spec annotation-unsaved.spec.ts：AC-15 1 passed，退出码 0。
- 最终 Pytest 全量：**139 passed、3 skipped、1 warning**，退出码 0（8.13 秒）。
- **最终 packaged 浏览器全量：25 passed（47.9 秒），退出码 0**，包括 AC-15 新增测试；8 SPA routes + health OK。独立 workspace/test_runs/phase8-20261207T202749-812c2c86，完成后停止当前测试进程。
