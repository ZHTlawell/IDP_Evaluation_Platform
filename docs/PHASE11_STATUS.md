# Phase 11 real API execution status (2026-12-09)

## Scope and safety

- A Phase 11 route module now provides explicit preflight, one upload POST,
  one case GET, paired export planning, one export POST plus signed ZIP download,
  and verified local ZIP import.
- No background auto-run was enabled. Every non-idempotent POST must be clicked
  separately. The server still checks security.idp_api_enabled (default false).
- All existing frozen task snapshots, per-batch upload states, per-case polling,
  dual export slots and import matchers are reused; unsafe UNKNOWN never retries.
- X is strictly read-only and prohibited after 21:00 configured customer timezone.
  No newly uploaded POST is permitted after 21:00, including local staging.
- API keys are resolved server-side via DPAPI and never returned. Signed URLs stay
  ephemeral and are not logged or stored. TLS exceptions only for exact test allowlist.
- The task environment endpoint must match its immutable snapshot.
- PENDING/PROCESSING/FAILED export receipt is kept as acknowledged metadata,
  not mistaken for missing/unknown response. No export POST replay.

## New files
- backend/app/modules/recognition/live_execution.py
- backend/app/api/v1/phase11_routes.py
- tests/api/test_phase11_live_controls.py

## Modified
- backend/app/main.py
- backend/app/modules/recognition/upload_orchestrator.py
- backend/app/modules/recognition/case_polling.py
- backend/app/modules/recognition/export_orchestrator.py
- frontend/src/views/recognition/Phase10TaskConfig.vue

## Validation
- PYTHONPATH=backend .venv/Scripts/python.exe -m pytest -q tests:
  194 passed, 4 skipped (1 third-party Starlette deprecation warning)
- frontend npm run build: Vue TypeScript check + Vite build passed.
- No live network request, no service restart, no real ZIP schema verification.
  The customer endpoint and contracts remain unverified. This is offline
  integration acceptance, NOT a successful real end-to-end run.

## Outstanding before formal Phase 11.7 acceptance
- A real one-file TEST round trip with externally authorized upload.
- Verify actual upload/case/export response variants and PREPROCESSED +
  VERIFICATION_RESULTS ZIP structures against IDP, including PROCESSING.
- Add independent task-level scheduler/pause/resume/audit around manual controls;
  current UI is step-by-step rather than a background worker.
- Validate local server restart behaviour and browser interactions.
- Reconcile signed URL expiry and incomplete export using the true upstream
  export-status contract; do not replay non-idempotent export blindly.
- Verify classification/matching with a real redacted sample.


## Phase 11.6.1–11.6.6 (implemented 2026-12-09)

The scheduler is an *opt-in, separately started worker*, never an automatic
part of the FastAPI startup or existing mock runner. The UI starts or pauses
new scheduling, while a dedicated Python process advances at most one step
per iteration. Setting idp_api_enabled=true does **not** alone launch it.

- Persistence: migration 0022_phase11_live_schedules creates a single schedule
  per API task; statuses PAUSED/RUNNING/BLOCKED/COMPLETED. Executing steps
  acquire a committed lease before any request, and release after the step.
- Workflow: plan missing batches → send unconsumed INTENT → poll confirmed
  UPLOADED batches using existing next_poll_at → prepare both export types →
  non-idempotent export POST and signed ZIP download → verified local import.
  NEEDS_REVIEW blocks rather than indicating automatic completion.
- Safety: any SENDING/UPLOAD_UNKNOWN or REQUESTING/REQUEST_UNKNOWN export
  blocks further work; accepted-but-undownloaded exports require manual
  reconciliation. A stale worker lease is changed to BLOCKED (not replayed).
- Controls: GET schedule, POST schedule/start, POST schedule/pause, GET
  schedule/events (last 100). Event records use non-sensitive OperationLog.
  Pausing stops *future* steps, not a request already underway.
- UI: status, uploaded batch count, verified ZIP count, explicit start
  confirmation and pause button. The worker must be launched separately.
- Launcher: PYTHONPATH=backend python -m app.workers.live_runner [--once]
  in the project root, or set working directory to backend and PYTHONPATH=.
- No customer upload was made. Real IDP remains disabled by platform.yaml.

**Verification:** Backend all-tests 198 passed, 4 skipped; frontend npm run
build passed; Alembic upgraded live database to 0022 (new table empty).
Original 20-file task remains PREPARED; all seven historical batches remain
INTENT across two prepared tasks, schedule count is zero. No live service
restart, browser E2E, or actual API exchange was performed.

**Remaining for full Phase 11.7 acceptance:** Confirm single-file TEST upload,
real API response variants, async export completion/status contract, download
URL handling, ZIP classification and real import. Check server restart and
browser navigation with authorized environment before production use.


## Phase 11.8 (2026-12-09) — one-click batch automation

- Code and offline verification implemented: POST /api/v1/phase118/quick-start,
  GET /api/v1/phase118/tasks and /runtime, OneClickTask.vue, CLI launcher,
  independent per-batch scheduler, revised async export contract, production
  and development startup script conditional live worker integration.
- New tasks have 10-second / max-360-attempt polling. Existing historical
  batch poll limits and UNKNOWN exports were not reset or retried.
- UI one-click recognizes LOCAL_DIRECTORY only and requires a configured TEST
  or SAAS scene ID. Network/mapped/X paths remain rejected.
- Full backend regression: 203 passed, 4 skipped; frontend TypeScript and Vite
  production build passed; real Edge Playwright synthetic UI smoke 1 passed.
  This is an OFFLINE acceptance, not proof of end-to-end real IDP success.
- PowerShell production preflight passed with current live API flag true,
  customer source false. CLI --help succeeded. The historical SQLite DB still
  has 1 BLOCKED schedule, 4 UPLOADED + 3 INTENT batches, and 2
  VERIFICATION_RESULTS REQUEST_UNKNOWN exports.
- Existing backend API process is NOT restarted/deployed in this development
  pass; the Vite development UI may hot-reload, but the new REST endpoints
  require an authorized API service restart to be accessible.
- Upstream async export status-query contract remains unknown: an acknowledged
  PENDING/PROCESSING receipt is recorded and the batch safely blocks rather
  than inventing a signed URL or repeating a non-idempotent export POST.
  A full real E2E requires confirmed upstream status API/response variants,
  a redacted TEST sample and ZIP/JSON matching verification.
## Phase 11.9 local patch + validation (2026-12-09)

- Paused the existing 13-batch live schedule before modifications; checked no RUNNING schedule/lease. Created SQLite backup `workspace/recovery/pre_phase119_20261209_1124.db`.
- Case status `EXCEPTION` (and other explicit error/cancel statuses) now produces `NEEDS_REVIEW` rather than repeated polling. A legacy WAITING state can be reconciled using only previously saved cases, without a new upload or case API call. No terminal state is automatically exported.
- Export archiver refuses empty 22-byte ZIP archives and validates member count/CRC before marking VERIFIED. Historical ZIPs and records are not overwritten; the dashboard excludes legacy empty ZIPs from its valid ZIP metric.
- Export POST failures now store a bounded error *category* (`HTTP_502`, `CONNECT_ERROR`, `READ_TIMEOUT`, `RESPONSE_CONTRACT_ERROR`, etc.) as an operation log, not response bodies or signed URLs. Existing historical REQUEST_UNKNOWN remains unresolved: no repeat POST and no inferred success.
- GET `/api/v1/phase118/tasks/{task_id}/diagnostics` returns read-only per-batch case, export, legacy ZIP validity, and safe error categories. The Web UI adds an “异常详情” control to inspect the batch table.
- Live app restarted using `scripts/stop.ps1 -Production` then `scripts/start-production.ps1`. Health check OK. Existing 13-batch task remains PAUSED.
- Verified live local diagnostic snapshot: 13 uploaded batches, 2 case COMPLETED, 5 WAITING, 6 EXCEPTION; 8 batches diagnosed problematic (6 case EXCEPTION + 2 empty ZIP/REQUEST_UNKNOWN), valid ZIP count **0/4** rather than misleading 2/4. The other records are unchanged.
- Tests: `208 passed, 4 skipped`; Vue TypeScript + Vite production build passed; Edge Playwright local application read-only diagnostic test passed, as did Phase11.8 smoke. No new uploads or exports during patch and verification.
- **Outstanding upstream issue:** existing `VERIFICATION_RESULTS` requests have `REQUEST_UNKNOWN` and lack a confirmed exportTaskId. No documented query/reconciliation endpoint was verified. Real fully automatic export/import is therefore NOT validated. Manual/server reconciliation is needed before retrying.


## Phase 11.10 — 识别任务页面精简（2026-12-09）

- 正式 `/recognition` 页面只保留「新建识别任务」和「任务列表」两块，取消历史模拟概览、模拟任务、数据源登记、源文件扫描表和重复任务记录的展示；保留原组件逻辑供调试使用，不清除用户数据。
- 核心创建流程仍使用 Phase 11.8 `/api/v1/phase118/quick-start`：文件夹、TEST/SAAS 环境、业务场景、识别日期（默认当日）；批大小及案件集约放入可折叠高级设置。POST 必须经过确认，测试没有执行真实上传。
- 任务列表增加搜索、状态筛选、中文状态、环境与上传/入库进度，以及异常批次数。详情打开右侧抽屉，包含批次明细、异常记录、执行日志；后者来自只读 `/api/v1/phase11/api-tasks/{task_id}/schedule/events`。
- 正式列表在无异常的暂停任务上提供「继续」按钮，先弹确认，后端调度检查仍有效；BLOCKED 或含未知/异常批次的暂停任务不允许直接继续。
- 旧开发能力独立位于 `/recognition/debug`，由「系统配置 → 开发调试（高级）」的折叠链接进入；旧模拟、API 草稿和手动批次控制都没有删除。
- `/api/v1/phase118/tasks` 在不改变数据库结构的前提下只读解析原冻结快照，增加 `environment_code` 字段供列表展示。
- 旧页面与 OneClickTask 的原始文件副本在 `workspace/recovery/phase1110/`。
- 验收：前端 `vue-tsc && vite build` 成功；Edge Playwright 5 项通过，覆盖精简布局、旧 UI 移除、条件按钮、历史批次抽屉、异常/日志、状态搜索与开发调试入口，无真实 POST；后端 `208 passed, 4 skipped`。重启正式本地服务后 API `health=ok`，任务的环境均正确显示 TEST，3 个历史调度仍为 1 PAUSED、2 BLOCKED，无 RUNNING/活动 lease。
- 已知未解决：历史导出 `REQUEST_UNKNOWN`、空 ZIP 和 IDP 服务端案件 EXCEPTION，需要后续安全核对；本阶段不重发、不更改这些记录。


## Phase 11.11 — 系统配置 UI 精简（2026-12-09）

- 统一 `/settings` 主标题为「系统配置」，五个 Tab：API 环境、账票类型、业务场景、分类规则、高级工具。
- 原 `Phase10Configuration.vue` 编辑逻辑保留 API/凭证等已有接口与状态校验，只把环境/账票/场景改为列表优先；新增/编辑在 `el-dialog` 弹窗内，关闭会清除未保存草稿。Scene ID 每环境独立维护。
- 账票类型与环境/业务场景分栏可按代码或名称搜索；「账票默认场景」合并到业务场景管理，具体的账票×环境默认绑定仍通过独立右侧抽屉维护，未改变历史任务快照和绑定接口。
- 分类映射编辑字段、版本保存和版本冲突校验未改；隐藏固定的 RESULT_JSON_FIELD_MAPPING 字符串，版本历史移到抽屉，重新分类与开发调试移入高级工具；重新分类仍先 dry-run 预览、再弹窗确认。
- 首次修改前备份 `workspace/recovery/phase1111/SettingsView.before.vue`、`Phase10Configuration.before.vue` 与 `database.before.db`。
- 构建 `vue-tsc --noEmit && vite build` 成功；后端 `208 passed, 4 skipped`；7 项只读 Edge Playwright 回归通过（新增/编辑弹窗、Scene ID、默认绑定抽屉、分类版本、重新分类入口、旧调试链接、识别任务回归），未发写入 HTTP 请求。
- 本地 API health=ok。对比备份数据库：API 环境2、账票类型1、业务场景2、分类规则版本1、识别任务5、调度3，数量均未变化。调度维持2 BLOCKED、1 PAUSED；无新上传。
- 仅 UI 重构，历史 REQUEST_UNKNOWN 导出/空 ZIP/CASE EXCEPTION 仍待上游对账。


## Phase 11.12 — 质量分析模块优化（2026-12-09）

### 本阶段完成
- `frontend/src/views/quality/QualityView.vue`：页面标题统一为「质量分析」，移除 Phase 3.9 标识、页面锚点导航，四项全局问题统计改为紧凑卡片；报告分析入口保留，问题清单 / 问题趋势改为互斥 Tab。
- 问题列表增加跨全部记录的关键词搜索（标题、问题代码、账票类型、字段或列名）及严重程度筛选；由后端负责筛选后再分页，避免原有仅筛选当前页面的误导行为。原类别和状态筛选继续有效。
- `backend/app/api/v1/evaluation_routes.py` 与 `backend/app/modules/evaluation/quality_analysis.py`：`GET /api/v1/quality/issues` 增加可选的 `q`，长度上限160，SQLAlchemy 参数绑定，`%`、`_`、反斜杠作为字面量转义。保留原有查询条件、分页和数据结构。
- 历史评测报告列表支持分页加载超过 200 项，并在刷新时保留当前已选的历史报告（不误丢失选择）。
- 质量问题详情抽屉改为「问题概况」「受影响账票」「修复验证」「历史记录」四个 Tab；根因和处理状态保留原有接口与校验；修复登记表单默认折叠，原始证据 JSON 默认折叠，关键指标提供可读摘要。
- 每条修复记录单独保存所选择的验证报告，提交验证前弹确认；质量分析动作也加确认，明确其仅写本地质量问题记录，不触发 IDP 识别或上传。
- 受影响账票可跳到人工标注页，但跳转前必须 GET 验证当前账票 ID / 日期 / 文件标识与快照一致；无效或不匹配时停留在质量分析并提示，防止误打开其他账票。历史记录无链接时安全阻止。
- 原隔离写入型端到端用例 `quality.spec.ts` 更新新 UI 的定位，并默认跳过；仅显式设置 `C_PLATFORM_E2E_WRITE_TESTS=1` 且使用可丢弃的隔离数据库时允许运行。

### 备份与验收
- 原始 QualityView、原端到端测试、SQLite 数据库备份：`workspace/recovery/phase1112/`；无 X 盘访问或客户真实 API 上传。
- Frontend `npm.cmd run build`：成功（仅原有的大包体警告）。
- Backend `pytest -q tests`：**209 passed, 4 skipped**，新增全局检索/组合筛选/LIKE 通配符安全用例通过。
- Edge Playwright：**12 passed, 1 skipped**，含新 UI、详情分栏、独立修复报告选择、验证取消、原始证据开关、历史账票匹配与不匹配、报告 200 条以上分页、服务器搜索参数及 Phase 11.10/11.11 相邻模块只读回归。
- 本地生产服务已重启，`GET /api/v1/health` 正常，带 `q` 和 `severity` 的质量问题接口返回 200。
- 对照备份数据库：质量问题 0→0、问题观测 0→0、评测报告 0→0、识别任务 5→5、调度任务 3→3；当前 2 BLOCKED、1 PAUSED，无活动 lease。没有重跑识别、导出或创建任何真实质量问题。
- **限制**：由于当前本地工作库没有真实质量问题和评测报告，带数据的抽屉与账票联动使用 Playwright 拦截的模拟快照验证，尚未在真实历史问题数据上完成端到端写入验收。后端模型使用独立内存数据库完成回归；不应宣称真实数据闭环已通过。


## Phase 11.13 标准答案标注 + Phase 11.14 精度评测 UI 优化（2026-12-09）

### Phase 11.13（AnnotationView.vue）
- 保留既有水平账票条、图片与字段拖拽分栏、未保存切换对话框、表格行增删/关联及标准答案版本校验。
- 新增连续标注导航（上一份/下一份，支持跨当前分页）、账票条显示/隐藏、Alt+←/→ 导航（输入框聚焦时不拦截）。
- 普通字段增加字段名/字段键查询、全部/已修改/空值视图、修改数量与高亮；可选展示载入时原值作为对照，不复制识别原始值、不改变提交 JSON。
- 表格新增行使用状态标签/行号摘要/浅色背景区分，保留删除原始行的特殊展示。
- 原「生成合成演示数据」移动到高级工具菜单，避免误触写入演示账票。
- 未改变 `PUT /bills/{id}/annotation` 的版本/values/table_edits 协议，也未增加自动保存或批量确认。

### Phase 11.14（EvaluationView.vue）
- 基础评测范围与高级字段范围配置分离，保留原 scope 构造逻辑、日期和测试集限制及持久化评测配置。
- 新增已加载账票、候选范围、可参与（预估）、待检查（预估）提示；该提示仅依据 annotation_state 和 has_exception 做初步统计，**不是引擎最终排除数**。
- 评测前增加确认对话框，取消不提交；继续使用原 `POST /evaluation/tasks` 请求体。
- 结果分为评测概览/普通字段/表格字段/系统介入与漏检/行级与排除五个标签页。普通字段和表格列可按账票类型、关键字、低于85%筛选并按精度排序；这些筛选仅影响 UI，不改 snapshot 或评测公式。
- 保留历史 HTML / Excel 导出，增加质量分析入口及返回人工标注的入口。暂未实现基于评测明细精准跳到某个错字段的复核链路；当前只能按识别日期/测试集进入标注页面，不应声称字段级精确定位。
- 后端计算、客户 B 模块 HTML 报告版式、needReview 口径与标准答案 JSON 未改动。

### 验证与限制
- 备份：`workspace/recovery/phase1113_1114/{AnnotationView.before.vue,EvaluationView.before.vue,database.before.db}`。
- `frontend/npm.cmd run build` 通过；存在原本的 Vite >500 KB 包体提示。
- `pytest -q tests`：209 passed, 4 skipped，Starlette/httpx 已知弃用警告 1。
- 浏览器真实本地页面+mock 响应回归：17 passed，含2个新交互测试、1个模拟评测结果分栏/低精度字段测试、211份分页筛选测试和之前阶段的识别/质量/设置回归。测试无真实 API 写入，仅 mock 的评测任务 POST。
- 无真实 IDP 上传、下载或 X 盘访问；不产生实际评测报告或新标注。
- 当前本地无成功真实评测报告，**真实样本的标注保存→精度评测→结果定位→版本对比完整闭环仍需另行在隔离测试库执行**。


## Phase 11.13.1 三栏布局重新整改（2026-12-09）

### 整改原因
原 `AnnotationView.vue` 将账票列表显示在上方横向条、原图和字段区显示在下方并列的两栏。这不符合「左侧纵向账票列表、中间原图、右侧字段区域」的真实三栏设计；此前「三栏已完成」的验收判断不准确。

### 已实施
- 账票列表固定为左侧纵向栏，占总宽度约 20%（拖拽允许 15%-32%，最小 190px），使用自身垂直滚动、底部分页。
- 中间原图和右侧字段水平并排，默认均分剩余区域；原有中/右分隔条可拖拽 35%-65%。
- 新增左栏/中栏独立拖拽分隔条，支持鼠标/指针拖动，键盘 Left/Right 调节。
- 折叠账票列表后，原图和字段区占满可用宽度；重新展开恢复设置宽度。
- 工作区采用视口高度约束；左栏、原图预览、字段内容各自独立滚动，字段保存栏仍保留原有底部 sticky。
- 小于720px屏幕降级为纵向堆叠，避免过窄三列造成编辑不可用。
- 保留未分类/分类未知账票右侧为空、保存及版本安全、图片工具、普通字段及表格编辑、跨页导航。
- 未更改后端 API、数据库表、标准答案 JSON、评测算法。

### 验证
- 原源文件和 DB 备份：`workspace/recovery/phase11131_redo/AnnotationView.before.vue`、`database.before.db`。
- `frontend/npm.cmd run build` 成功（仅存在既有 Vite 大体积包提醒）。
- 本机 Edge Playwright 在 1600x940 使用模拟 GET 数据实际测量 bounding boxes、左栏默认宽度比例、两种拖拽、折叠后扩展、中/右水平并列以及独立滚动，已通过。截图存于 `frontend/test-results/phase11131-three-column.png`。
- 与其它模块联合浏览器回归：18 passed（无实际 API 写入）。
- 与客户 X 盘无访问、无真实 IDP 上传、无识别重跑。

### 限制
- 当前本地真实账票为分类未知，右侧无字段；三栏几何、字段面板滚动和拖拽使用模拟已分类账票来验收。
- 真实账票字段编辑保存与完整评测闭环仍应在隔离测试库验证。


## JSON-only 导出专项处理（2026-12-09 22:06-22:20 UTC+8）

- 用户授权：仅对原任务 `69d3d612-c804-48e1-a247-a896a8945ec4` 的 5 个完成案件请求 VERIFICATION_RESULTS JSON，不重新上传、不重试 PREPROCESSED、不恢复整体调度。当地已过 21:00，禁止接触 X 盘和新上传。原始数据库备份位于 `workspace/recovery/json_only_20261209/database.before.db`。
- 后端允许 PREPROCESSED=FAILED 时独立执行 PLANNED JSON 导出；JSON 已 VERIFIED 的情况下允许仅 JSON 入库，同时仍校验 ZIP 哈希/解压结果、文件名唯一关联、分类映射、JSON 格式。若本身有图片却校验失败，不得因 JSON 存在而忽略错误；分类未知仍不可创建可编辑标准答案。
- 离线测试：新增无图片已分类 JSON 可以创建 ready 账票的测试、无效或未分类 JSON 不可 ready 的测试、图片失败不阻断独立 JSON 导出的调度测试。后端完整回归 **212 passed, 4 skipped**；没有调整原始标准答案 JSON 结构、评测公式。
- 真实执行：在严格核对任务 PAUSED、无 lease、5 个 JSON 槽 PLANNED、5 个 PREPROCESSED 槽 FAILED、5 个案件全 COMPLETED 后，对案件 CLAIM-20261209000052 ~ CLAIM-20261209000056 各发起了一次 VERIFICATION_RESULTS 导出请求。5 次全部得到 HTTP_400，平台将其持久化为 REQUEST_UNKNOWN（为了防止非幂等 POST 重放），没有外部导出任务号、没有 ZIP、没有入库。**不可自动重试**，也不得标记为真正失败后重新请求；须先根据 IDP 服务端日志 / 安全脱敏的 HTTP 400 响应确认原因并进行人工对账。
- 5 个图片槽仍是 FAILED/EMPTY_ZIP；识别批次仍 10 UPLOADED，5 WAITING，5 READY_FOR_EXPORT；任务调度保持 PAUSED，其他 5 个未完成案件未操作。
- 当前平台分类 `帳票ID` 映射为空，未来即使 JSON 导出成功也必须先建立可信分类映射，才能编辑标准答案；禁止从文件名猜测账票类型。
- 未访问 X 盘、未上传新文件、未复用/重试任何原有失败请求；图片区域缺图时使用原有空态提示。后续可对已确认成功的 JSON ZIP 做本地独立入库，不覆盖原始 ZIP/JSON。

## Phase 11.15：待确认字段筛选与多模型候选（2026-12-09）

- 真实本地 JSON：普通 fields 在当前 7 份样本中无 needReview/valueList；表格单元格有 needReview（整数 0/1）、valueList（数组；元素 model/value/orgValue/confidence/isMainModel），当前样本的 valueList 长度均为 1，没有多模型的真实样本。
- 后端 annotation/service.py：从不可变 RESULT JSON 提供普通字段 needReview/candidates 及表格行 review_columns/candidates，保存标准答案后仍使用原始识别元数据，空值及重复的多模型选项全部保留。
- 前端 AnnotationView.vue：仅展示待确认字段开关；普通字段筛选、表格待确认行筛选和单元格高亮；多候选输入框下方显示全部模型名称/值，空值以 ____ 展示，选择值后收起，重新点击保留所有原始候选。无多模型则普通编辑。分类未知仅只读显示。
- 过滤表格行的新增/删除操作使用原始数组下标，避免误操作其他行；开关不会删除非当前显示的草稿，原始结果 JSON 和标准答案 JSON 保存结构不变。
- 验证：Python 全量 217 passed、4 skipped，前端构建通过；Playwright phase1115-review-candidates.spec.ts 通过。真实本地 API 返回 7 份账票、74 个普通字段、0 个普通字段待确认、19 个表格单元格待确认、0 个多模型字段/单元格。
- 生产服务重新启动，健康检查正常。原始数据和变更前数据库备份见 workspace/recovery/review_candidates_20261209。未访问 X 盘、未上传文件、未执行 IDP 导出。重启前 2 BLOCKED + 2 PAUSED 调度，无 lease，worker_jobs 已完成。

## Phase 11.16 — 按文件夹分组筛选标准答案账票（2026-12-10）

- 后端新增 GET /api/v1/bills/folders，使用已入库 SourceFile.relative_path 和 Dataset 名称生成每个测试集下的层级文件夹树及累计账票数，不读取实际磁盘。相同文件夹名在不同 dataset_id 下独立。
- GET /api/v1/bills、GET /api/v1/bills/summary 支持 folder_path，并与现有日期、账票类型、状态、关键词、dataset_id 筛选组合。父文件夹包含子目录、前缀不会错误匹配兄弟目录；对 SQL LIKE 特殊字符转义，兼容 Windows 路径分隔符。
- 前端 AnnotationView 左侧列表增加源文件夹树形选择；根测试集和多级子目录可选；筛选后刷新列表、分页、统计、连续标注范围。选择新目录有未保存修改时弹框：取消、放弃修改并切换、保存后切换。刷新按钮也更新目录树；查询与重置、按日期筛选维持原逻辑。
- 确认服务及真实数据：生产本地 API 健康通过，文件夹 API 与列表/统计一致。当前 2 个测试集，7 张账票；其中 6 张源路径只有文件名，无子文件夹层级，故只能作为测试集根目录筛选；另外 1 张有目录层级。此差异属于已有导入路径信息，并非文件夹扫描故障。
- 测试：Python 219 passed/4 skipped；前端 TypeScript 和构建成功；Playwright Phase 11.15 + Phase 11.16 两项通过。Phase 11.16 浏览器验证：真实选择节点、父目录过滤、统计联动、未保存确认、取消/放弃及连续标注范围。人工保存标准答案的端到端不在本次真实客户数据上执行。
- 数据安全：无客户 X 盘访问、无 IDP 上传/导出、无真实标准答案修改。启动前 active lease 0、调度 2 BLOCKED/2 PAUSED、worker job 已完成。备份：workspace/recovery/phase1116_folder_filter/。

## Phase 11.17 — 独立标准答案集及跨识别日期评测（2026-12-10）
- 新增 answer_sets.py：从选定数据集、目录、识别日期的已标注且就绪、无未关闭异常账票创建独立答案快照，逐份复制经哈希验证的答案 JSON，记录源文件指纹、相对路径、导出账票名、账票类型、原识别哈希、答案版本及原表格关联；每次新建唯一 UUID 目录，既有答案不覆盖。清单保存在 workspace/answer_sets/<id>/manifest.json。
- 新增 GET/POST /api/v1/answer-sets、GET /answer-sets/recognition-dates、POST /answer-sets/preview；旧评测模式保留。跨日期评测指定数据集、目录、识别日期和答案集，按相对路径、账票 stem、源文件指纹、账票类型及源文件的逻辑账票名集合校验。不同分割结构、缺失答案、未就绪、异常、结构不一致等列出排除原因，答案无匹配识别记录单列。默认禁止不完整评测，显式确认部分评测后才允许执行且至少一份成功匹配。
- 表格：原 RESULT JSON 哈希一致时复用快照已验证的关系；否则重新建立唯一完全相同行匹配，无法确认时提供人工逐行匹配（多识别/漏识别），校验索引唯一性和双方 JSON 哈希。关系仅写入评测报告快照，不覆盖源 JSON 或标准答案。
- AnnotationView 新增创建标准答案集；EvaluationView 新增独立答案模式、目录/可用日期/答案集选择、匹配预检、行映射确认、部分评测确认。旧配置保存/加载在独立模式暂禁用，避免错误使用旧式配置。独立答案集以快照方式管理；外部任意 JSON 目录导入、独立答案集内直接修改、复杂分割合并映射及跨版本报告比较专项验证尚未实施。
- 报告记录答案集 ID、名称、来源日期、清单哈希、答案版本、匹配排除、实际行关系。HTML 和 Excel 增加答案来源与未匹配提示/明细。
- 最终回归：221 passed, 4 skipped, 1 warning；前端类型检查与构建通过（chunk size warning）；6 项 Playwright 通过（独立答案创建与跨日期选择、人工表格行映射、预检及取消确认，旧标注/评测/文件夹筛选）。使用隔离合成数据与模拟接口，未写真实答案或生成真实评测报告，未访问 X 盘、未调用 IDP。
- 备份：workspace/recovery/phase1117_answer_sets/（源码、数据库备份、修改脚本）。生产 DB 只读检查：1 条标注、调度 BLOCKED 2/PAUSED 2、活动 lease 0、worker COMPLETED 1。现行生产后端 GET /api/v1/answer-sets 返回 404，尚未重启后端以部署；前端已构建，须经用户确认后重启并进行真实业务验收。

### Phase 11.17 部署验收（2026-12-10）
- 用户授权后重启本地服务，重启前无运行中调度、无 lease；健康及答案集接口通过。实际目录日期 API 通过：两个测试集分别 2026-12-09 6张、2026-12-02 1张。共1份已标注、6份未知分类；尚无跨日期相同源文件/账票身份的真实样本。
- 使用本地真实已标注账票、复制数据库及对应两个 JSON，在 workspace/recovery/phase1117_answer_sets/acceptance_66ddb4e28b 隔离验证：创建1份答案快照（跳过5份），目录匹配1份，生成1份 HTML 报告及验证 Excel ZIP 完整性成功；原始 JSON 哈希未变化。未将隔离数据写回正式库。
- 正式服务浏览器只读验证：标准答案创建弹框、独立答案目录模式、目录日期接口、无答案集禁止执行，全部通过，拦截非 GET 请求，无页面错误。
- 真实跨日期评测待取得同一源文件不同日期的已导入 RESULT JSON 后验收；本次未启动识别、未访问 X 盘、未覆盖原标准答案。

## Phase 11.18 — 并发窗口与案件等待超时（2026-12-10）
- OneClickTask、Phase10TaskConfig、QuickStartInput、DraftInput 及 CLI 默认关闭案件集约；上传依据历史任务快照发送 preAggregated；新任务成功创建后开关复位，未改旧任务参数。
- upload_window.py：同 API 环境最多5个在途批次；SENDING/UPLOAD_UNKNOWN 或已上传但未确认远端终止均占用，包含暂停、阻塞任务；仅已知聚合完成、全部案件终态才释放。scheduler 在有名额时补充批次；发送前用单条条件 SQL 原子保留名额，手动单批上传同样受限，满时不发送。固定上限5，未开放可调上限；未对平台以外直接提交的远端工作负载计数。
- 依据当前已验证的 caseNo/caseStatus 仅实现案件级 WAITING 计时，严格超过30秒持久化记录；PROCESSING 或查询失败重置观察计时，不猜测分类失败；迟到完成记录。已知接口持久化信息无源文件与案件明确映射，无已确认取消接口；因此本地跳过不释放未结束的远端名额。历史记录首次重新成功轮询才开始计时。
- 聚合完成、所有其他案件已终止或确认等待超时后，已完成案件可独立建导出槽并导入；未匹配源文件保持 NEEDS_REVIEW，不猜测归属；迟到完成可补建导出槽，部分导入记录避免重复调度，既有导入异常保留待核对。单个结果导出失败仍按原安全策略处理。
- UI 增加固定5批上限、等待超时说明、环境容量占用警告、任务详情等待超时与迟到完成状态。
- 测试：全量 225 passed/4 skipped（最后新增部分导入专项测试前），最终专项5/5通过；前端类型检查和构建通过，3项浏览器测试通过（模拟接口，默认关闭/开启传参、创建后复位、历史容量提示、旧页面回归）。未调用真实 IDP。
- 部署前本地数据库备份只读检查：TEST 13 个在途或未知批次，27 UPLOADED/1 UPLOAD_UNKNOWN/3 INTENT；SAAS 0。历史本地状态不等同当前远端运行数量；需核对旧批次，未清空或释放任何未确认名额。尚未重启正式后端；不得以旧服务继续进行批量上传。
- 备份及脚本 workspace/recovery/phase1118_window/。未访问 X 盘、未新增真实任务、未修改客户数据；下一步确认历史批次并安全部署，真实接口验证单源文件状态/终止能力。

### Phase 11.18 配置化及本地清零（2026-12-10）
- 用户要求四项可配置：max_active_batches 5（1–20）、wait_timeout_seconds 30（1–3600）、poll_interval_seconds 10（1–3600）、max_poll_attempts 360（1–10000）。QuickStartInput/DraftInput 校验，任务快照冻结参数，调度容量原子校验采用同环境在途任务及当前任务中最小配置，轮询初始化及 WAITING 计时使用快照。旧任务缺失参数兼容默认值。
- 已重置本地业务数据库：6任务/57识别记录/31批次/7账票/1标注/2评测报告等清零；保留全部系统配置，源文件目录不动。数据库和生成产物归档 workspace/recovery/reset_20261210_182942_5708fd/；第一次因日志目录锁定事务回滚，第二次保留运行日志目录成功。旧远端批次未取消，清零后本地不再计入旧批次容量，真实远端负载需用户确认。
- 后端 226 passed/4 skipped，前端构建通过，重启健康检查通过，识别任务与独立答案集列表为空。浏览器验证使用模拟请求，未真实上传、未访问X盘。
### Phase 11.18 多文件案件超时后名额释放规则（2026-12-10）
- 用户要求：一个案件含多个文件，其中部分文件等待超时，其他非超时文件处理完成后才能释放该批次本地在途名额并补充下一批次。
- 实地只读核对 TEST 案件查询 GET：case snapshot 只有 businessKey、caseNo、caseStatus、sceneId、sceneName、updateTime；没有文件级 fileStatus/fileId/工作流状态。没有远端取消确认，不能把案件 WAITING 超时当作内部所有源文件结束。
- backend/app/modules/recognition/upload_window.py 使用数据库可验证状态决定本地名额：全部案件远端终态时沿用原规则；存在 WAITING 超时案件时，需聚合 COMPLETED、成功轮询记录、所有其他案件已终态或已有效超时，且上传批次每一个源 RecognitionItem 均为 EXPORTS_IMPORTED 或 NEEDS_REVIEW，才释放本地容量。超时标记必须是最新 WAITING 事件，查询失败或恢复等待则继续占用。原始案件远端状态保持不变，不自动重传/取消。
- backend/app/modules/recognition/local_batch_completion.py 提供等价的可测试业务判定。新增专项测试：单案件多个源文件未处理完保持占用；部分完成仍占用；所有源文件本地已终态才释放；释放后可自动选中待上传批次；PROCESSING 阻断；WAITING 状态重置后重新占用。
- 测试：228 passed, 4 skipped；专项 7 passed。线上活跃任务只读检查：17批次（14 UPLOADED、3 INTENT），新算法 5/5；9个批次的本地源状态已完成或评审，5个等待批次没有充分文件级终止证据，所以不冒然释放。
- 当前 RUNNING 调度不能中断，本次未重启生产 API/worker，因此新逻辑尚未部署到运行进程。没有客户 X 盘写入，没有真实上传、导出或任务状态修改；仅执行一次读取 IDP 案件字段名的 GET。
- 明确尚未实现：利用 IDP 真正的文件级完成状态自动判定一份多文件案件内非超时文件全部完成。需要 IDP 提供文件/工作流状态接口或足够的文件级事件数据；不建议仅凭 caseStatus 放宽到跳过释放。
- 备份路径：workspace/recovery/phase1118_local_release/。

### Phase 11.19 暂停任务继续入口（2026-12-10）
- 已确认后端存在安全的 POST /api/v1/phase11/api-tasks/{task_id}/schedule/start，且后端在 PAUSED 无 lease 时可恢复；已完成和 BLOCKED 任务受到服务端保护。
- 前端 OneClickTask.vue 原来对有 manual_reconciliation 或 blocked_batches>0 的 PAUSED 任务隐藏“继续”按钮；改为所有 PAUSED 任务展示“继续”，如果有异常则提示风险、弹出确认，用户点击确认才调用原任务 start 接口。状态继续、暂停按钮联动。暂停任务不会重新上传已上传或结果未知的批次。
- 完整备份：workspace/recovery/phase1119_resume_ui/ 源码及 SQLite 数据库快照。
- 本次 Vue TypeScript/前端构建成功，Playwright 2/2（其中 Phase11.19 1项，Phase11.18 1项），后端 228 passed, 4 skipped。测试使用模拟 API，不会发真实上传。
- 本地生产服务健康；正式业务库原任务 PAUSED、无 lease、17个 UPLOADED；未执行恢复动作、未重启后端或修改任务业务数据。前端构建已更新，需要刷新页面。若本地生产服务缓存旧版前端，应检查静态资产版本。

### Phase 11.20 — 标准答案预览滚轮缩放和拖拽（2026-12-11）
- 新增 frontend/src/views/annotation/PanZoomViewport.vue，作为 PNG/JPG 和 PDF 渲染图片的统一缩放/拖动视口。图片按旋转后的几何尺寸及容器计算适应比例，实际滚动区域随缩放变大，解决旧 CSS transform 放大后内容无法滚动查看的问题。
- 鼠标移入图片区域滚轮缩放（25%–500%，鼠标位置为缩放锚点），左键拖拽平移；顶部加减、旋转、适应、全屏继续保留；切换独立图片时重置，PDF 缩略页切换时也重置。视口固定边界，图像在内部平移，不影响右侧字段编辑。
- 修改 AnnotationView.vue 与 PdfPreview.vue，PDF canvas 图片支持同样交互。PDF 多页继续使用原 PDF.js 渲染策略，修复切页时尺寸注册及后续页加载时误重置的风险。
- Vue TypeScript 与 Vite 构建通过（原有 chunk size warning）。Playwright 3/3 通过：图片鼠标缩放、实际可滚动边界、拖拽、旋转、适应、切换；合成两页 PDF 滚轮缩放与切页重置；已有三栏布局。所有端到端测试模拟 API，不提交标注。
- 正式服务本地健康正常；只读浏览器巡检无上传/保存请求。在当前所浏览的列表范围未定位到可供鼠标交互的真实图像，因此尚未对用户截图中的具体原图做人工视觉验收。
- 备份位于 workspace/recovery/phase1120_image_viewer/；无数据库、识别任务或标准答案修改，未调用 IDP 上传/导出，未访问客户 X 盘。前端 dist 已构建并可在本地服务刷新加载，无后端重启。

### 2026-12-11 · 多模型预览样本与滚轮缩放灵敏度修正
- PanZoomViewport.vue 单次滚轮事件缩放增量限制为 ±0.05（默认 5 个百分点），保留鼠标位置缩放、拖动和边界滚动；frontend npm run build 通过，Playwright 2/2 验证单次 100%→105%、累计至 205%、拖动及 PDF 翻页重置。
- 使用本地授权样本验证多模型候选；样本路径及业务标识不随代码发布。未创建正式标准答案或触发 IDP。
- 样本包含 12 个普通字段，全部有 2 个候选，模型 gemini-3.6-flash 与 Neoseeo，存在空值但 needReview 均为 0。前端真实服务只读 Playwright 检查：12字段、2个候选模型、空值下划线____展示，0 POST/PUT、0页面异常。没有图像文件随这份 JSON 提供，因此左侧图像为空。
- 不将原始识别值冒认为人工标注标准答案。
