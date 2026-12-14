# Phase 7 — 本地平台完善与交付准备

开发日期：2026-12-07
范围：仅 C 平台本地仓库；真实 IDP 端到端联调由用户要求暂缓，LIVE 继续 503。
依据：AGENTS.md、PRD.md、EVALUATION_RULES.md、ARCHITECTURE.md、DATABASE.md、API.md。

## 阶段完成情况

| 阶段 | 状态 | 实现与边界 |
| --- | --- | --- |
| 7.1 测试集报告归属 | 本地完成 | 报告只有显式且不重复的 bill_ids 全部属于当前测试集/日期才可归属；如快照含 dataset_id，必须与当前测试集一致；老的整日快照不猜测归属。按现有版本日期过滤报告扫描。 |
| 7.2 任务稳定性 | 本地完成 | Worker 在执行前仅回收租约已过期的 demo_ping / recognition_mock。已完成模拟任务不重放，最多尝试 3 次；非 MOCK、未知上传/未知导出状态不自动恢复或重传。保留操作日志。 |
| 7.3 性能优化 | 本地完成基础优化 | 测试集源文件 API 用 SQL count + limit/offset，而非全表加载后切片；前端路由动态导入；测试集文件表每页展示 100 条；保留原生查询结果及 API 契约。 |
| 7.4 UI 一致性 | 本地完成基础优化 | 测试集文件分页、查找自动重置页码、侧栏滚动、键盘聚焦样式、阶段文案统一。更大范围视觉设计优化仍可另行安排。 |
| 7.5 交付脚本 | 本地完成，待实际生产启动验收 | 增加 preflight.ps1；添加编译后单端口 start-production.ps1 和 stop.ps1 -Production；修复开发启动时 recovery 目录缺失；新建 test-isolated.ps1，独立数据库/端口，停止时仅清理自身进程并保留日志。原始业务工作区不改写。 |
| 7.6 统一回归 | 本地通过 | 运行 Pytest、TS/Vite 构建、隔离 Playwright；真实 IDP 联调、客户现场验收不在此次范围。 |

## 具体修改

- backend/app/modules/data_source/overview.py：增强 dataset_id、日期、bill_ids 唯一性检查；日期范围内读取报告。
- backend/app/workers/runner.py：过期模拟租约安全恢复，拒绝 LIVE 重放。
- backend/app/api/v1/phase2_routes.py：源文件 SQL 分页与总数查询。
- backend/app/core/settings.py：仅接受 C 的 workspace/test_runs 子目录作为显式 E2E 隔离工作区。
- backend/app/main.py：修复测试集 SPA URL 直接刷新返回 index.html。
- frontend/src/router/index.ts：页面动态导入。
- frontend/src/views/DatasetView.vue：文件表 100 条分页、筛选时恢复首页、焦点与响应式样式。
- frontend/src/App.vue：阶段信息更新。
- frontend/vite.config.ts、frontend/playwright.config.ts：只读环境参数允许独立本机端口与隔离代理。
- scripts/preflight.ps1、start-production.ps1、test-isolated.ps1、start.ps1、stop.ps1：配置验证、启动与隔离测试执行。
- README.md、docs/API.md：功能说明和运行指南。
- tests/api/test_phase6_dataset_reports.py、tests/api/test_phase7_worker_recovery.py、tests/api/test_phase7_delivery.py、frontend/tests/e2e/datasets-pagination.spec.ts：新增/补充回归。

## 质量与安全

1. 不访问 X 盘、客户源盘或真实 IDP；真实上传开关和 LIVE 服务保持禁止。
2. 旧报告不可变；只改变归属查询规则，不重写历史报告的 HTML/JSON 或计数公式。
3. 模拟 Worker 恢复受超时租约和模式限制；安全重放仅限本地模拟状态，不得外推至真实 API。
4. 独立 E2E 通过 C_PLATFORM_WORKSPACE 环境变量定位 workspace/test_runs/<run-id>，其他任意目录拒绝；脚本保留每次执行日志和临时 SQLite，避免污染现有业务数据库。
5. 仅使用本地合成测试数据。PowerShell、Python 和 Vite 的运行环境需已按 setup 安装；未执行真实生产部署。

## 验收记录

- `$env:PYTHONPATH='backend'; .\.venv\Scripts\python.exe -m pytest -q tests\api tests\unit`：131 passed、2 skipped、1 warning。
- `npm.cmd run build`：TypeScript / Vite 构建通过；主 JS bundle 仍超过 500 kB，后续可专项拆分 element-plus 等依赖。
- `powershell -ExecutionPolicy Bypass -File .\scripts\test-isolated.ps1`：**最终全量隔离 E2E 19 passed（退出码 0）**，覆盖标注、报告、质量、识别、测试集管理及 121 条文件分页；每次在独立 `workspace/test_runs/` 下创建 SQLite 与日志，仅清理本次进程。
- `preflight.ps1 -Mode Production`：本地安全开关检查通过；真实运行部署未执行。

## 待办／非此次结论

- Phase 6.4 真实上传→案件集约→双导出→下载实联已明确跳过，不作为 Phase 7 阻塞。
- 生产模式未在客户或正式机器上启动验收；后续需要单独验证依赖、端口、长时间稳定性。
- 第三方 Starlette/httpx 弃用警告，Windows 符号链接权限导致 2 项测试跳过；前端 index chunk 仍较大。
- 大量账票的精度公式没有调整；真实 RESULT JSON Schema、客户数据精度验证等待真实样本及联调授权。
