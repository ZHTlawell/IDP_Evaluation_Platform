# Phase 10 实施记录（2026-12-08）

## 当前已实现：10.1–10.4 配置与任务草稿闭环
- Alembic `0014_phase10_config` 新增六张表：账票类型、业务场景、场景到账票类型绑定、TEST/SAAS 环境、环境 Scene ID 绑定、API 识别任务草稿。
- 系统设置：账票类型新增/编辑/停用；环境地址及凭证环境变量名新增/编辑/停用；业务场景新增/编辑/停用、绑定多个账票类型及分别设置 TEST/SAAS Scene ID。业务场景与账票类型全部手动配置，不请求 IDP 场景列表。
- 识别任务：从已保存配置选择环境、业务场景、文件范围、识别日期、批次大小、并发及案件集约选项，保存数据库快照（包括文件相对路径、SHA256、场景版本、Scene ID、环境和批次配置），后续修改配置不覆盖旧快照。
- 环境仅存凭证环境变量的**名称**，禁止将 Bearer、密码写入数据库；SAAS 强制 HTTPS，TEST HTTP 仅允许原安全配置主机白名单。场景绑定和禁用配置均作后端校验；代码、配置和草稿都**不发起真实请求**。
- 未建立真实 IDP LIVE Worker：原有 Phase2 MOCK 任务继续正常工作；Phase10 草稿 status=VALIDATED 仅表示配置结构校验，不是识别成功，也不占用重复识别的唯一索引。
- X: 访问默认 `customer_source_enabled: false`，外部 IDP 默认 `idp_api_enabled: false`；不触及客户共享盘。
- 原业务分类映射 `帳票ID` 与新增「可选账票类型库」功能相互独立：新增场景绑定不自动覆盖 RESULT JSON 分类，不改变人工标注与历史报表。

## 未完成：10.5–10.10 真实识别执行链路
- IDP 上传、案件查询、导出结果、下载 ZIP、持久化上传意图/断点恢复、进度日志、账票正式入库与真实接口联调均**尚未接入 Phase10 Worker**。不得将任务草稿等同真实 API 任务。
- 后续使用先前已核实的 IDP adapter 和安全配置，须实际确认凭证、场景 ID、导出契约及真实环境限制。真实请求前必须再次执行 X 盘与上传时间门禁；非幂等上传 UNKNOWN 不自动重试；客户 X 盘 OS 只读权限需用户现场验证。

## 验证
- 后端 `PYTHONPATH=backend python -m pytest -q tests`：149 passed、4 skipped、1 StarletteDeprecationWarning。
- 前端 `npm run build`：成功，Vite 大块告警不阻断。
- 隔离 E2E：`scripts/test-isolated.ps1 -Packaged -Spec phase9-ui.spec.ts`：4 passed。
- 本机迁移前 SQLite online backup：`workspace/recovery/before_phase10_migration.db`，quick_check=ok，原 3 个测试集完好；正式 Alembic 升级至 `0014_phase10_config`。
- 本机服务重启并验证：/api/v1/health 与 phase10 4 个 GET API 返回 200；前端配置 Vue 组件返回 200。

## Phase 10.5 — 正式 API 任务准备与唯一性预留（2026-12-08）

- 新增 Alembic `0015_phase10_api_task_plan`，创建 `phase10_api_task_plans`，一份草稿只能转换成一个正式 API 任务；保留创建时的不可变配置快照。
- 新增 `app.modules.recognition.api_task_plan.prepare_api_task`：先检查上传门禁，然后检查草稿、文件清单的路径/大小/SHA256 与登记记录，逐文件复算哈希，再在同一事务里创建 `recognition_tasks(mode=API,status=PREPARED)` 和 `recognition_items`，以既有唯一约束阻止同源文件同日重复识别。
- 仅生成本地记录，无 `WorkerJob`、无外部 POST 请求，无 X 盘读取测试。每一步重查安全截止时间，截止及源文件变更拒绝准备任务。
- 新接口：`POST /api/v1/phase10/drafts/{draft_id}/prepare`、`GET /api/v1/phase10/api-tasks`、`GET /api/v1/phase10/api-tasks/{task_id}`。识别任务页新增「准备 API 任务」操作。
- 本机数据库升级前备份 `workspace/recovery/before_phase10_5_migration.db`（quick_check=ok）；升级后版本 `0015_phase10_api_task_plan`，原 3 个测试集全部保留。
- 测试：`PYTHONPATH=backend python -m pytest -q tests` => 152 passed、4 skipped、1 warning；`frontend/npm run build` 构建成功。真实上传仍禁用。
- **剩余**：上传请求意图、UPLOAD_UNKNOWN 无盲重试、轮询、双导出、下载及结果入库（10.6–10.10）。此阶段仅 PREPARED，不代表 OCR 完成。

## Phase 10.6 — 上传批次计划与安全模拟执行（2026-12-08）

- 新增 Alembic `0016_phase10_upload_batch_items`，以唯一约束将每个识别 item 映射到唯一的上传批次及序号，避免同一源文件重复分配。
- 新增 `upload_orchestrator.py`：读取 Phase 10.5 的不可变任务快照，按 batch_size 确定性拆分，创建 `upload_batches(INTENT)`，包含请求指纹、Scene ID、源文件关联；重复规划幂等复用。
- 后端只读/规划接口：`POST /api/v1/phase10/api-tasks/{task_id}/upload-batches/plan` 和 `GET /api/v1/phase10/api-tasks/{task_id}/upload-batches`。两者不访问 IDP、不创建 WorkerJob、不访问客户源文件；返回批次状态及 batchNo。
- 模块级 `run_injected_upload_batch`：必须显式传入 adapter 且 `allow_injected_execution=True`，并要求真实 IDP 开关仍为 false，才能在测试中运行。上传前验证文件哈希与客户时间门禁，先持久化 SENDING 才调用适配器；获得 batchNo 后变为 UPLOADED；任何不明确上传结果进入 UPLOAD_UNKNOWN，永久禁止自动重传；明确上传前文件问题标记 FAILED_PRE_SEND。
- Web 识别任务页新增「生成上传批次（不上传）」和分页批次状态列表，显示每批文件数、上传状态和 batchNo；页面没有真实上传按钮。
- 真实 API 凭证、HTTP 请求、生产 Worker 调度、并发上传、源文件上传期间哈希二次保证、真实 X 盘只读权限验证仍未联调/启用；当前执行器仅用于**注入式模拟验证**，不得称为真实端到端上传。
- 升级前 SQLite 在线备份：`workspace/recovery/before_phase10_6_migration.db`，quick_check=ok；迁移后版本 `0016_phase10_upload_batch_items`，原有 3 个测试集保留。
- 测试：`PYTHONPATH=backend python -m pytest -q tests` => 156 passed、4 skipped、1 warning；`frontend/npm run build` => 成功。

## Phase 10.7 — 案件状态轮询持久化与模拟验证（2026-12-08）

- 新增 Alembic `0017_phase10_case_polling`：轮询状态 `phase10_case_poll_states`、案件最新状态 `phase10_case_records`、轮询历史 `phase10_case_poll_events`；扩展已准备任务状态约束以支持 `READY_FOR_EXPORT`。
- 新模块 `backend/app/modules/recognition/case_polling.py`：只允许 `UPLOADED` 且已有 batchNo 的批次初始化轮询；每次发起 IDP GET 前持久化 `POLLING` 和尝试次数；默认 10 秒间隔/最多 30 次；查询结果验证 caseNo 唯一、状态字段合法，登记最近状态与事件；断线后可从已有 batchNo 继续。
- 完成判定：仅当批次 `aggregationStatus=COMPLETED` 且**所有**非空案件 `caseStatus=COMPLETED`，进入 `READY_FOR_EXPORT`，但不表示已经实际导出；识别异常进入 `NEEDS_REVIEW`，超时进入 `TIMED_OUT`，查询异常登记 `QUERY_ERROR` 并保留最近的案件数据。零案件不能误认为完成。
- `poll_injected_cases` 必须明确注入模拟 adapter 并使用执行许可参数，要求真实 IDP 总开关为 false；公共 API 只支持初始化和读状态，不进行真实 IDP 查询/上传。已上传任务 GET 不读取源文件或 X 盘，也不受新上传 21:00 门禁限制。
- 公共 API：`POST /api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/case-polling` 初始化；`GET /api/v1/phase10/api-tasks/{task_id}/case-polling` 汇总；`GET /api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/case-polling/events` 查看轮询日志。Web 任务页新增案件进度、集约状态、历史批次状态及初始化入口，均不执行真实请求。
- 本机数据库迁移前在线备份：`workspace/recovery/before_phase10_7_migration.db`，quick_check=ok；迁移成功到 `0017_phase10_case_polling`，原 3 个测试集完好。测试：`PYTHONPATH=backend python -m pytest -q tests` => **160 passed, 4 skipped, 1 warning**；`frontend/npm run build` 成功。
- 待完成：正式 Worker 调度、多批次并发 GET、真实 IDP 联调、批次/源文件到案件精确对应关系及下一阶段双 ZIP 导出。

## Phase 10.8 — 双类型导出、ZIP 安全存档（2026-12-08）

- 复用 `export_tasks` 与既有 ZIP 安全模块，新增 Alembic `0018_phase10_export_archive`，为新任务接受 `VERIFICATION_RESULTS`（旧 `RESULT` 继续兼容），增加 ZIP 文件长度元数据。
- 新增 `export_orchestrator.py`：只允许已上传且案件列表非空、全部 COMPLETED 和集约 COMPLETED 的批次规划导出；每个案件建立独立 `PREPROCESSED` / `VERIFICATION_RESULTS` 两类槽位，幂等创建，避免重复请求。真实导出/下载未开启。
- 新只读/规划 API：`POST /api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/export-slots/plan`、`GET /api/v1/phase10/api-tasks/{task_id}/export-slots`；Web 识别任务页可规划导出并查看槽位状态、已验证 ZIP 与本地相对路径，无真实请求按钮。
- 仅供合成测试使用的 `run_injected_export`：导出 POST 前先持久化 REQUESTING，成功取得完整回执后转 ACKNOWLEDGED；不明确或超时转 REQUEST_UNKNOWN，绝不盲重试。签名 URL 仅瞬时驻留内存，不写 DB/日志/API。
- `archive_injected_export`：模拟下载签名 URL 到 C 工作区，验证大小、ZIP 格式、安全解压、CRC 与 SHA256，生成不可覆盖 ZIP 和解压产物，成功后 `VERIFIED`。下载失败保留可追溯的 FAILED 与已下载证据；工作区隔离、无 X 盘文件操作。
- 本次使用虚拟 adapter/downloader 进行 4 条新增测试（双槽规划、模拟成功导出归档、请求未知禁止重放、ZIP 路径穿越拒绝）；全部后端测试 `164 passed, 4 skipped, 1 warning`，前端 `npm run build` 成功。真实 IDP 请求未启用。
- 迁移前 SQLite 在线备份：`workspace/recovery/before_phase10_8_migration.db`，quick_check=ok；数据库版本 `0018_phase10_export_archive`，原有 3 个测试集保留。
- 后续 Phase 10.9：正式案件→源文件唯一关联、多 ZIP 中图片/JSON 关联、原始产物导入既有 API 任务，而不重复生成识别任务；Phase10.10 总体验证。

## Phase 10.9 — 已验证导出产物归入既有 API 任务（2026-12-08）

- 新增 `api_artifact_import.py`，针对 `upload_batches` 仅消费经 `VERIFIED` 验证的 `PREPROCESSED` 和 `VERIFICATION_RESULTS` 成对 ZIP，验证原始 ZIP SHA256/长度及解压后的字节与 ZIP 内容一致，文件操作仅在本地 C workspace 内。
- 通过已持久化的上传批次源文件清单与原文件名、`_Dn`/`_Dn_Pn`/`(n)` 后缀进行唯一归属判定，不按 ZIP 顺序或案件顺序猜测文件归属；无法唯一匹配则记录 `API_ARTIFACT_IMPORT/SOURCE_MATCH_AMBIGUOUS` 待确认。多文件上传匹配需更多真实样本检验。
- 对已存在 `RecognitionItem` 直接调用 `match_artifacts` 与 `persist_associations` 创建/复用账票及不可变图片/JSON 引用。不会新增 `RecognitionTask` 或重复预留源文件日期，不会创建/覆盖标准答案，沿用 C 平台配置的 `帳票ID` 字段映射，未匹配值保留 UNKNOWN。
- 新接口：`POST /api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/import-verified`、`GET /api/v1/phase10/api-tasks/{task_id}/import-status`。前端识别任务页展示导入进度、账票数和待核对数，只允许两个导出槽位都 VERIFIED 的批次发起本地导入；无外部 API 请求。
- Alembic `0019_phase10_imported_status` 扩展任务状态；备份 `workspace/recovery/before_phase10_9_migration.db` quick_check=ok，版本迁移到 0019，原有 3 个测试集、1 张账票保留。
- 新增 3 条本地合成用例，涵盖唯一匹配+幂等、ZIP 哈希错误拒绝、无法关联源文件进入待确认。全量后端回归 `167 passed, 4 skipped, 1 warning`；前端 `npm run build` 成功。
- **未完成/待核实**：真实 API 联调、跨案件/跨源文件多 ZIP 真实关联、高质量客户映射样本及 Phase10.10 综合验收。真实 IDP 总开关保持 false，未访问客户 X 盘。

## Phase 10.10 — 离线整体集成验收（2026-12-08）

- 修复多批次任务过早标记 `EXPORTS_IMPORTED`，改为依据同任务所有上传批次和全部识别项的状态聚合。
- 新增跨案件同 stem 导出防混关联：`CROSS_CASE_ARTIFACT_MISMATCH` 异常人工核对；不能将不同 caseNo 的图片/JSON 自动拼接。
- 新增 `tests/api/test_phase10_acceptance.py`，验证双批次模拟上传→案件轮询→双 ZIP 导出和下载校验→既有 API 任务账票入库，覆盖多批次、跨案件异常、重复导入、无 WorkerJob。
- 新增 `frontend/tests/e2e/phase10-offline.spec.ts`：页面实际保存配置、转换任务及拆分两个 INTENT 批次，不访问真实 IDP。
- **后端全量：172 passed、4 skipped、1 warning；Vue TypeScript/Vite 构建成功；打包版隔离 Playwright：32 passed。** 本阶段无数据库结构变更，沿用 Alembic 0019。
- 详细验收矩阵、风险与未完成项参见 `docs/PHASE10_FINAL_ACCEPTANCE.md`。**仅离线模拟链路验收通过，真实客户 IDP 和 Worker 仍未启用、未联调。**

## Phase 10.11 完成与回归记录（2026-12-08）

- **10.11.1–10.11.3**：新增账票/环境/业务场景偏好关系、部分唯一索引保证最多一个默认场景；旧关联迁入为可选但不擅自设为默认；页面提供独立“账票默认场景”管理，Scene ID 与 API 环境含义区分。
- **10.11.4–10.11.5**：识别任务支持逐文件账票类型临时指定、默认场景匹配与手工覆盖，生成独立不可变 file_routes 快照，批次按 Scene ID 先分组，再按 batch_size 拆分。
- **10.11.6**：老版 MANUAL 单场景任务兼容，旧场景和 ID 保留；历史快照不受新场景和默认变更影响；新增迁移回归用例从 0019 升级至 0020 验证旧 sceneId 保留、默认 false。
- **10.11.7**：全量后端 **179 passed, 4 skipped, 1 warning**；前端 TypeScript + Vite 构建成功（仅原有大 chunk 性能提示）；Windows 隔离打包版 Playwright **33 passed**，包括新增 Phase 10.11 逐文件场景路由完整页面链路，外部请求数 0。
- 现场数据库迁移之前做 SQLite 在线备份至 `workspace/recovery/before_phase10_11_migration.db`；`0020_phase10_scene_preferences` 已成功部署本地数据库，quick_check=ok，原 3 个测试集、1 张账票未损坏。
- 本阶段测试未访问客户 X 盘，未使用真实 IDP API 上传/轮询/导出、未提交/推送 Git。真实客户 Scene ID 需要人工配置并在获授权环境独立联调。

## Phase 10.11.1 UI 补丁 — Scene ID 输入区域前置条件与可发现性（2026-12-08）

- 触发：业务场景管理未配置 API 环境时，之前会直接隐藏所有 sceneId 输入框，导致用户误以为业务场景 ID 没有配置入口。
- 前端 `frontend/src/views/settings/Phase10Configuration.vue`：明确展示“业务场景 ID（sceneId）”区块，无已启用环境时提供禁用占位输入框、缺失原因及“前往配置/启用 API 环境”快捷按钮；点击直接切换同卡片的 API 环境标签。新增环境后自动显示该环境的独立 sceneId 输入框；未配置环境不能提交场景。
- 保留：环境只是接口 Base URL 与凭证环境变量引用，sceneId 是 API 上传需要的业务场景标识；各环境可以单独配置 sceneId；不变更原有多场景绑定、默认场景规则或历史快照。
- 验收：`npm.cmd run build` TypeScript/Vite 成功；打包版隔离 Playwright `scripts/test-isolated.ps1 -Packaged` **35 passed**，覆盖无环境引导、快捷标签切换、新增环境后可填写 sceneId，以及此前的业务场景路由、分类页等；原有分类测试定位改为明确的分类区块以避免页面增加输入框时误选。
- 本次没有后端/API/数据库改动，无 Alembic 迁移；真实 IDP 仍禁用，未访问 X 盘或真实客户数据。

## Phase 10.12 — 页面直接配置 API Key（2026-12-08）

- 现有「系统配置 / API 环境」改为 **API Key / Token** 密码输入框；用户直接填写。新增环境必须填写，编辑时留空表示保留原密钥，输入新值表示替换。
- Windows 运行环境使用 DPAPI（当前 Windows 用户作用域）加密后写入本地 SQLite `phase10_api_environments.credential_ciphertext`；不安装额外加密服务，SQLite 数据库不存明文 API Key。
- 列表和新增/更新 API 的返回值只提供 `api_key_configured` 和凭证来源状态，不返回密钥及密文；禁止写入任务快照、日志或报告。后端 `resolve_environment_api_key` 优先解密页面保存的密钥，旧版环境变量引用作为回退兼容。
- 数据库迁移 `0021_phase10_encrypted_api_key` 增加可空密文字段，保留旧版环境变量引用字段；迁移前备份 `workspace/recovery/before_phase10_12_api_key.db`。
- 重要限制：DPAPI 加密密钥与运行后端的 Windows 用户相关；若更换 Windows 账户运行后台，须重新在页面填写 API Key。勿将明文 Token 复制到异常日志或终端命令。
- 测试：新增 `tests/api/test_phase10_api_credentials.py`，验证加密往返、保存/更新/留空保留、旧配置兼容、API 响应不泄露密钥。新增 `frontend/tests/e2e/phase10-api-key.spec.ts`，验证密码框保存、API 不返回明文、编辑不回显。
- 真实 IDP 总开关仍禁用；不访问 X 盘、不主动向客户 API 发送请求。
