# Phase 12.6 — 业务任务稳定性（离线开发验收）

## 执行边界
本阶段仅修改本机 C 平台代码；不启动现有真实 LIVE Worker、不读取 X 盘、不访问 IDP 接口。全部合成测试使用独立内存数据库或 workspace/test_runs 隔离目录。未经现场授权不得对客户真实任务做重跑或手动清库。

## 12.6.1 任务调度审查
复用 live_scheduler、upload_window、case_polling、export_orchestrator、task_diagnostics 现有持久化状态机。批次独立推进。SQLite 预占并发为单 SQL 更新；非幂等 POST 的未知状态不重试。

## 12.6.2 同环境最多五个在途批次
MAX_ACTIVE_BATCHES=5；即使旧任务快照设置 20 也回退到 5。Phase11.8 新任务 API 和 Web 表单允许 1～5。已完成集约及案件完成后可补进一个批次；SENDING/UPLOAD_UNKNOWN 始终占用名额。并发窗口表示本地准入，不保证远端实际并发数与之完全一致。

## 12.6.3 集约、等待超时
持续 WAITING 依据成功 GET 记录计 30 秒默认超时；处理中、查询出错重置等待计时。已确认成功轮询且本地预算耗尽 TIMED_OUT、集约未 COMPLETED 时，即使已出现 PROCESSING 案件也释放本地准入名额，同时保留远端案件原状态并提示人工核对，不能声明远端停止。没有有效成功轮询记录或返回失败不得释放此名额。

## 12.6.4 多文件部分超时
多文件共用案件时不能根据案件状态推断每个源文件的结局。已有 partial_cases、import_partial、local_batch_completion 的规则继续生效；尚未处理完的源文件不得因为一条 WAITING 超时而释放整个混合批次。迟到 COMPLETED 重新产生导出槽，保留原始 ZIP/JSON。

## 12.6.5 暂停/继续
原有任务页已支持暂停和继续，暂停只阻止新步骤，不能撤销远端请求。页面默认开启案件集约；进度展示等待名额和下一安全动作。

## 12.6.6 Worker 中断恢复
每一步在调用任何外部请求前持久化 last_action。租约过期仍先 BLOCKED，不自动重放 POST。
新增 `POST /api/v1/phase11/api-tasks/{task_id}/schedule/recover-poll`：仅当状态 BLOCKED、原因为 INTERRUPTED_STEP_RECONCILE、最近一步为已持久化的 poll、存在唯一 POLLING 检查点，且没有 SENDING/UPLOAD_UNKNOWN 或不完整导出时，允许把该 GET 恢复为 QUERY_ERROR 并将任务置为 PAUSED。此动作只修改本地状态，不主动继续；必须由用户查看后再次选择继续。其他中断仍需人工核对远端。

## 12.6.7 重复保护
继承上传 INTENT→SENDING→UPLOADED/UPLOAD_UNKNOWN、导出 PLANNED→REQUESTING→ACKNOWLEDGED/REQUEST_UNKNOWN→VERIFIED 单次提交规则；不重发未知 POST。重复导出槽按 (batch_id,case_no,content_type) 唯一约束，下载原始文件的 SHA256 校验和不可变落盘规则维持原实现。

## 12.6.8 异常隔离
保留已有单批 step_failed 隔离机制，可继续安全批次处理；容量被未知上传占满时展示 BLOCKED，不能声称执行中持续有进度。

## 12.6.9 进度与异常诊断
schedule_status 返回 next_safe_action、waiting_for_capacity；diagnose_task 显示 AGGREGATION_WAIT_BUDGET_EXHAUSTED、SCHEDULER_STEP_FAILED、EXPORT_REQUEST_IN_FLIGHT、EXPORT_DOWNLOADED_UNVERIFIED。前端提供中文说明，不展示签名下载 URL 或 API Key。

## 12.6.10 验收依据
新测试 tests/api/test_phase126_stability.py：并发上限、动态补位、集约计时超时、本地超时与远端原状态隔离、未知上传占槽、暂停继续、持久化动作检查点、安全 GET 恢复及拒绝条件、API 恢复端点、异常诊断。
既有 tests/api/test_phase1118_window.py、test_phase11_scheduler.py、test_phase118_independent.py、test_phase119_recovery.py 覆盖多文件、WAITING、迟到完成、异常批次、非幂等请求保护。
需同时运行 `PYTHONPATH=backend python -m pytest -q tests`，以及 `frontend: npm run build -- --outDir <workspace/test_runs/隔离路径>`。

## 不得误判的验收边界
离线自动化只能证明在模拟的 IDP 状态/响应下调度安全；不能证明当前真实远端批次已经恢复，也不能证明 SAAS/TEST 上传、PREPROCESSED 导出任务状态查询、实时网络超时、现有业务数据完整恢复。历史 REQUEST_UNKNOWN 和空 ZIP 等必须人工核对，不能通过该阶段自动重发或删除。未执行真实端到端验收时，阶段标记为“代码与离线回归完成；客户现场联调待验证”。

## 离线验收结果（2026-12-14）
- 后端完整测试：247 passed，4 skipped，1 条第三方 Starlette/httpx 弃用提示；退出码 0。测试目录为 workspace/test_runs/ 下隔离环境，不操作原有平台业务数据库。
- 新增 Phase12.6 专项 API 测试：10 passed；原有并发窗口、异常批次、租约、导出和多文件回归纳入上述完整测试。
- 前端生产构建（隔离输出目录）：成功；vue-tsc 检查通过。存在原有 >500 kB JS chunk 的打包体积提示，不影响构建成功。最新前端代码另执行 npm.cmd run typecheck：退出码 0。
- 独立 Playwright：phase126-safe-poll.spec.ts（安全恢复确认、取消及无上传/导出）、phase1118-window.spec.ts（集约默认开启、五槽上限、显式关闭）、phase1119-resume.spec.ts（暂停后继续与异常批次）各 1 passed；共 3 passed，独立端口、独立数据库及测试工作目录。
- 本阶段无真实 IDP API 请求、无真实 LIVE Worker 重启、无 X 盘操作、无 Git 提交/推送、无客户现场环境验收。

**阶段结论：12.6.1～12.6.10 代码开发和隔离自动化验收完成；真实客户环境的远端接口联调与历史问题对账仍待单独授权验证，不宣称线上识别已恢复。**
