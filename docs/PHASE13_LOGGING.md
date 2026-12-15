# Phase 13 — 全平台统一日志体系（开发机实现及验收）

## 范围与目的

Phase 13.1–13.9 将 API、真实 IDP 传输层、任务调度、Worker、X 盘/本机扫描、标注、评测、质量分析和历史报告统一纳入**固定字段、脱敏的 JSONL 事件日志**。历史异常仍以 SQLite `operation_logs` 和具体任务状态为准；新日志仅辅助定位，不改变数据库或自动重试规则。

## 结构与存储

- 基础设施：`backend/app/core/logging_config.py`，按进程使用独立文件 `workspace/logs/events/events-{pid}-{nonce}.jsonl`；不会让 API 与多个 Worker 争抢同一日志文件。
- 使用 UTF-8 JSONL；UTC 毫秒时间；固定 `timestamp`、`level`、`module`、`event`、`process_id`，可选 `trace_id`、`task_id`、`batch_id`、`slot_id`、`bill_id`、`run_id`、`dataset_id`、`stage`、`status`、`error_code`、`duration_ms`、`http_status`、`file_count`。
- 安全异常元信息：固定类名 `exception_type` 和仅来自 `backend/app/` 下平台源码的相对 `source`、`line_number`、函数名及最多六帧脱敏 `stack`。绝不序列化 `str(exc)`、HTTP body、Headers、Bearer Token、客户文件名/内容、X 盘路径、签名 URL。
- 日志本地滚动：默认单文件 20 MB、保留最多 5 个轮换文件；默认保留 30 天，在服务启动以及运行过程中约每 24 小时清理过期文件。可通过本地环境文件或系统环境变量设置 `C_PLATFORM_LOG_MAX_MB`（1–100）、`C_PLATFORM_LOG_RETENTION_DAYS`（1–365）、`C_PLATFORM_LOG_LEVEL`（INFO/DEBUG 等）。
- 自检拒绝任何日志目录的符号链接/Windows Junction，防止本机写入落入客户 X 盘。全部业务与日志只写在本地 `workspace`。
- 运行入口禁用 Uvicorn 原始 access log（可能包含 query/path），统一记录不包含 URL 和查询参数的安全 HTTP 事件；旧 `backend.log` 是历史格式，不会被新查询接口读取或自动删除。

## 接入的事件

| 模块 | 主要事件 |
| --- | --- |
| application/api | api_initialized、http_request_finished / http_request_unhandled |
| idp_api | request_started/request_finished/request_failed（upload/poll/export）、download_started/download_finished/download_failed、upload_unknown、export_result_unknown |
| task | upload_attempt_started、upload_confirmed、schedule_step_started/schedule_step_finished、schedule_step_failed（error 模块）、schedule_resumed/paused、local_task_deleted |
| worker | local_worker_starting、local_job_finished、live_worker_starting/stopped、live_scheduler_step_processed、live_worker_failed |
| data_source | dataset_scan_completed、HTTP 状态/耗时 |
| annotation | annotation_saved、对应 API 状态/耗时 |
| evaluation | evaluation_created、quality_analysis_created、评测 API 状态/耗时 |
| report | html_report_served、excel_exported、报告 API 状态/耗时 |
| error | 经过安全分类的异常事件，含受控代码位置 |

未记录任何原始业务结果或标准答案内容。日志写入异常是尽力而为，**绝不更改用户操作的成功/失败、SQL 事务和 IDP 非幂等 POST 重试策略**。

## 查询接口与页面

- `GET /api/v1/system/logs`：本机环回读取、过滤、每页 10 条（最大 50 条），可按模块、级别、task_id、batch_id、trace_id、bill_id、run_id、dataset_id、event、error_code 和带时区的时间范围过滤。
- `GET /api/v1/system/logs/export`：输出仅允许字段的 CSV，最多 1000 条；`X-Log-Export-Truncated` 指示是否有未导出数据。响应 `Cache-Control: no-store`，不提供原始文件或日志修改接口。
- 两个 API 都要求来自本机的请求、以及本地 Origin。数据读取严格限制在固定命名文件，每个文件最多读取末尾 256 KiB/300 条、最多 80 个文件，所有限制可能导致 `truncated=true`。超出此范围需查看对应时间的本地历史文件，不能把结果数量当作完整历史总量。
- 前端 `/logs`，侧栏“运行日志”；支持分页、筛选、异常代码/安全调用位置与脱敏 CSV。识别任务详情跳转 `/logs?task_id=...`。
- **安全限制**：当前平台没有独立多用户账户/角色体系。本功能只适用于此前已经授权的 Windows 当前用户、本机回环部署，不应开放 0.0.0.0、反向代理或外网访问；如需要多用户使用，必须先增加身份认证与权限审计。

## 故障排查和恢复规则

1. 从识别任务“异常记录”确认本地 task_id、batch_id；打开运行日志，按 task_id 或 batch_id 筛选错误。
2. 例如 `SSL_ERROR` + `upload` + `UPLOAD_UNKNOWN` 说明上次 POST 的结果未知，**不表示远端未接收**。先对账 IDP 端，再由人工决定是否可以发起新的操作。
3. 运行日志只有在新版安装/启动后开始累积；无法倒推此前的 `TRANSPORT_ERROR` 到具体 SSL/代理异常，亦不能取代 DB 的持久任务状态。
4. 保留既有只读 X 盘门禁（客户时区 21:00 起禁止访问/上传），旧数据库、DPAPI 凭证与业务源文件保持不动。
5. 本次仅在开发机离线模拟，未对真实 IDP / X 盘进行网络或文件访问，未提交或推送 GitHub，也未修改客户电脑。

## 验收

- `tests/api/test_phase13_audit.py`：脱敏、异常源码位置、上下文隔离、滚动、过期清理、过滤、只读 API、CSV、跨域/不安全过滤拒绝、HTTP request_id 关联。
- `frontend/tests/e2e/phase13-logs.spec.ts`：模拟事件在 Web 显示、任务关联、过滤与服务端分页。
- 全量后端 pytest、Vue TypeScript/Vite 构建、Playwright 隔离回归、PowerShell 静态检查以及工作区安全变更检查；结果以最终执行输出为准。

## Phase 13.9 补充：接口定位与查询上限

- 安全 HTTP 事件另带固定的 `operation`（Python 路由函数名），例如 `get_overview`、`annotation_save`、`create_evaluation`；不记录包含客户输入的实际 URL、路径参数和查询字符串。日志页面可按操作名筛选，便于定位同模块内不同接口。
- 查询 API 的 `operation` 过滤值需为小写字母/数字/下划线，最长 64 字符；无效返回 422。
- 进程 PID 和平台源码安全堆栈可帮助区分 API/Worker，但仅辅助定位，不能替代可复核的数据库状态和远端确认。
