# IDP C Platform — 标准答案标注与精度评测

**当前阶段：Phase 12 客户迁移准备。部署脚本与 X 盘目录选择已完成开发机隔离验收，真实客户环境升级、权限及生产数据仍待批准后验证。客户部署请优先阅读 [客户 Windows 部署操作手册](docs/CUSTOMER_DEPLOYMENT_GUIDE.md) 与 [Phase 12 部署脚本专项说明](docs/PHASE12_DEPLOYMENT_SCRIPTS.md)。下方早期阶段记录仅供历史参考，不作为当前生产部署指令。**

C 平台独立运行，不读取 A/B 模块的产出；客户 X 盘严格只读，且 21:00 起禁止访问 X 盘及新上传。所有开发都必须遵循 AGENTS.md。

## 项目结构

- AGENTS.md：AI 开发红线与工程规范。
- docs/：PRD、架构、数据库、API、评测规则。
- frontend/：Vue 3、TypeScript、Vite、Element Plus、Pinia。
- backend/：FastAPI、SQLAlchemy、Alembic、SQLite、本地模拟 Worker。
- workspace/：本地 SQLite、日志、产物；禁止提交 Git。
- config/：平台配置；安全模板默认禁用客户数据源和外部 IDP，授权后可受控启用本地配置。
- scripts/：Windows 安装、启停、离线全工作区快照、恢复验证与独立 E2E。
- tests/：Pytest API/安全测试和 Playwright 烟雾测试。

Phase 13 已新增统一结构化本地运行日志（侧栏“运行日志” / `/logs`），支持任务/批次关联、脱敏异常位置及受控 CSV 导出。详见 [Phase 13 日志体系说明](docs/PHASE13_LOGGING.md)。

Phase 12.11 新增 Windows 系统 CA 的 HTTPS 兼容和本机连接检测（详见 [HTTPS 优化说明](docs/PHASE1211_TLS.md)），保持证书校验开启。实际客户环境使用前需先完成授权更新、停机备份和远端未知批次对账。

## Windows 安装、修复、升级与启动

使用根目录的批处理入口（在批准的 Windows 环境中运行）：

- `install.bat`：首次安装 Python 虚拟环境、锁定 Python/npm 依赖、编译前端、初始化数据库；若需通过 winget 当前用户级安装 Python 3.13 / Node.js 24，须明确传入 `-InstallTools`。
- `repair.bat`：停机后修复依赖并构建前端，不修改已有数据库和配置。
- `update.bat -DryRun` / `update.bat`：先检查更新前置条件；正式更新要求干净 main、已停服务、经验证的本地备份与快进升级。
- `start.bat`、`stop.bat`、`restart.bat`、`health_check.bat`：客户生产运行入口，浏览 `http://127.0.0.1:8000`。

首次安装不会访问客户 X 盘或发起真实 IDP 请求。已存在数据库时，`install.bat` 会拒绝覆盖，应按停机修复或更新流程处理。依赖离线安装参数、权限安全边界和备份恢复流程参见上述专项文档。

### 开发调试（非客户日常运行）

    powershell -NoProfile -File .\scripts\start.ps1

开发模式浏览 `http://127.0.0.1:5173`，API 使用 8000；启动脚本自动刷新会话 PATH，并校验端口、HTTP 就绪、Worker 心跳。不要在已运行生产服务时同时启动。

## 服务管理说明

生产平台与开发调试使用不同启动入口，不能混用。生产启动使用 `start.bat` 并在服务启动后执行 `health_check.bat`；开发调试可使用 `scripts/start.ps1`，通过 `scripts/stop.ps1` 停止开发服务。API 健康接口为 `http://127.0.0.1:8000/api/v1/health`。真实调度 Worker 只在经授权的配置启用后启动，不会自动创建或重传未知 IDP 上传请求。

## 验证

后端测试：

    cd backend
    ..\.venv\Scripts\python.exe -m pytest -c pytest.ini

前端构建：

    cd frontend
    npm run build

数据库迁移检查（在 backend 目录）：

    ..\.venv\Scripts\python.exe -m alembic current

离线完整工作区备份（项目根目录；**请先关闭 C 后端与 Worker，禁止运行中热备**）：

    powershell -ExecutionPolicy Bypass -File .\scripts\backup.ps1

生成到 workspace/recovery/snapshots/ 后，可使用 `-Verify <快照目录>` 逐文件 SHA256 校验；`-Verify <快照目录> -RestoreTo <全新本地目录>` 只恢复到不存在的路径，不覆盖业务工作区。备份包含 SQLite、标准答案、导入/导出、报告、暂存数据，不含日志/旧备份/test_runs。详细约束见 docs/IMPLEMENTATION_STATUS_PHASE8.md。

隔离测试正式编译后的单源应用：

    powershell -ExecutionPolicy Bypass -File .\scripts\test-isolated.ps1 -Packaged

Playwright 已配置使用本机 Microsoft Edge（channel=msedge）。**推荐使用 scripts/test-isolated.ps1**：独立临时 SQLite 与 C 本地工作区、独立 18000/15173 端口，不向现有业务数据库写入演示数据；日志与测试数据保留在 workspace/test_runs/<run_id>。直接在 frontend 中运行 npm run test:e2e 会访问既有 5173/8000 服务，可能修改正在使用的本地数据库，不作为默认验收方式。

## 当前功能边界

当前已实现：本地识别任务模拟、账票产物关联、账票标注与标准答案保存、字段/表格行级精度评测、自定义评测范围、系统介入/漏检分析、Excel 导出、历史版本对比、质量趋势、自动化质量问题发现与跟踪。详情见 docs/IMPLEMENTATION_STATUS_PHASE3.md。

当前仍未实现：真实 IDP 自动化端到端调用、真实客户 RESULT JSON Schema 全量联调、write-intent 崩溃恢复。任何真实客户访问和上传仍默认禁用。

所有标注和表格编辑仅在 C 本地 workspace 运行；原始 RESULT JSON 与 PREPROCESSED 图片只读，行关系保存在 C 数据库，不写入标准答案 JSON。

## 安全配置

- config/platform.yaml 中 customer_source_enabled=false、idp_api_enabled=false。
- 禁止关闭 TLS 校验或把密钥写入仓库。
- 上传 POST 非幂等，不得对未知结果盲目重传。
- 日期格式差异按精度规则判为内容错误，不得自行变更。
- 模块仅参考历史 A/B 代码，不依赖这些模块运行。

## Phase 2：本地模拟识别管理

当前已完成 Phase 2 的本地子阶段。进展详情：docs/IMPLEMENTATION_STATUS_PHASE2.md。

打开“识别任务”页面后，点击“生成合成演示数据包”，只会在本项目 workspace/staging/source_files/demo 内创建两个合成 PNG。也可以把脱敏测试文件放进 workspace/staging/source_files 下的子目录，再输入子文件夹的相对路径并扫描。绝对路径、X 盘和工作区外路径会被拒绝。

选择识别日期和文件后创建 MOCK 任务，由 Worker 更新至 MOCK_COMPLETED。此状态不意味着真实识别、生成 JSON 或前处理图片。同一天同源文件不能重复创建识别任务。

新增模拟导出文件名校验接口：POST /api/v1/recognition/mock-artifact-preview。仅校验显式分类信息、图片名和 JSON 名，不实际读取导出内容或生成标准答案。真实 RESULT/PREPROCESSED 仍待联调。

本地模拟验收命令（先启动 scripts/start.ps1）：

    .\.venv\Scripts\python.exe scripts\phase2_smoke.py

该命令会创建并检查一次本地模拟任务；重复运行将检查既有同日期任务，不做重复上传。

config/platform.yaml 默认禁用客户数据源及 IDP API。即使手工修改配置，现有 IDP 集成边界仍拒绝未经验证的真实调用。

## Phase 2 IDP 外部接口适配（离线阶段）

已新增 transport/contracts/operations 接口基础模块、上传未知状态及双导出独立槽的持久化结构。真实 IDP API **仍被 fail-closed 禁用**，不提供直接上传命令。详细说明参见 docs/IMPLEMENTATION_STATUS_PHASE2_IDP.md。未掌握 PREPROCESSED 实际请求体或导出结果结构前，禁止将 RESULT 参数套用至 PREPROCESSED，也不要在没有对账机制时再次发送失败上传 POST。

## 测试环境网络配置

当前 `config/platform.yaml` environment=test，测试环境 HTTP/TLS 策略仅作用于明确 allowlist 的内网 host：192.0.2.10（IDP API）和 192.0.2.20（签名下载）。测试 HTTP 允许，allowlist 内 HTTPS 可按 test 配置跳过证书验证；生产环境必须 verify TLS 并拒绝 HTTP。IDP API 与客户源开关仍关闭，尚未发起真实网络请求。禁止将签名 downloadUrl 写日志或数据库。

## Phase 3 账票关联后端子阶段

已实现后端模块级账票产物关联：按识别日期 + 源文件相对路径 + 处理后文件名 stem 建立唯一业务身份；支持 `_Dn`、`_Dn_Pn`、`(n)` 命名；RESULT JSON 与 PREPROCESSED 图片按单个 RecognitionItem 内唯一 stem 关联，允许两个 ZIP 内部目录不同。新增不可变多文件产物引用表 `bill_artifact_files`，记录 workspace 相对路径、SHA256、size；未分类/未知分类/缺 JSON/重复/孤立/非法命名等异常有明确处理。该模块尚未接入真实 IDP Worker 或前端，分类字段解析仍待真实 JSON 样本验证。详见 docs/IMPLEMENTATION_STATUS_PHASE3.md。

## Phase 3.2 — 账票管理与普通字段标注

已实现账票列表筛选、状态汇总、账票详情、PREPROCESSED 图片预览、普通字段标注、独立标准答案保存及异常查询定位。标准答案保存在 workspace/standard_answers，原始 RESULT JSON 和图片只读。

## Phase 3.3 — 表格字段标注与行关系管理

已实现表格单元格修改、原始行删除、人工新增行、行 ID 持久化和操作历史。原始 R001/R002 等 ID 保留；新增 N001/N002 等 ID 仅保存在 C 内部，不写入标准答案 JSON。未分类账票不加载字段；分类未知、JSON 缺失、哈希变化或行映射异常会阻止编辑。可点击“生成合成演示数据”进行本地验收，不调用真实 IDP。

AC-13、AC-14、AC-20 的本地合成数据验收已完成；Phase 3.4 已实现行级精度指标与报告。Phase 3.6 已实现系统介入/漏检指标，needReview=true/1 表示需要人工复核、false/0 表示不需要人工复核，业务定义已确认。


## Phase 3.4 — 表格行级精度评测

当前已具备本地 JSON 对 JSON 评测：按稳定行关联判断 MATCHED/ADDED/DELETED/CANCELLED；统计普通字段、表格列、漏行/多行、行完全正确率和账票完全正确率。评测 API 支持按日期全量或指定账票；每次评测保存独立快照和离线 HTML 报告，历史结果不受后续答案修改影响。

前端入口：精度评测、历史报告。Phase 3.4 完成字段精度及表格行级评测；Phase 3.5 完成自定义字段/表格列选择与评测配置保存；当前规则版本为 3.6.0。系统介入指标已接入评测与报告，needReview=true/1 表示需要人工复核、false/0 表示不需要人工复核，业务定义已确认。详见 docs/IMPLEMENTATION_STATUS_PHASE3.md、docs/EVALUATION_RULES.md。

## Phase 3.5 — 评测配置与自定义字段纳入

精度评测支持全部业务字段或按账票类型选择普通字段/表格列；支持保存、修改和加载评测配置。字段目录由 C 本地已分类账票的 RESULT JSON 动态生成。自定义范围只统计选中字段/列，配置及字段选择随每次评测固化到历史快照。接口与验收记录见 docs/API.md、docs/IMPLEMENTATION_STATUS_PHASE3.md。



## Phase 3.6 — 系统介入率与漏检率统计

已接入 Actual 原始 RESULT JSON 的 needReview 标记与标准答案对照，按 TP/FP/FN/TN 计算系统介入率、系统漏检率、误检率、错误检出率和告警准确率，并统计原始 RESULT 中 true、false、缺失、null、非法标记的分布及覆盖率，支持普通字段、表格单元格和账票类型拆分。缺失/null 不会默认视为未触发；表格按持久化 ACTIVE ORIGINAL 行关系评估，结构性漏行/多行不虚构系统 FN。评测页面、离线 HTML 和历史报告均展示对应指标；评测结果和 HTML 还提供按普通字段、表格列拆分的系统介入率/漏检率明细。

**统计口径：** needReview=true/1 表示字段需要人工复核，false/0 表示不需要人工复核；缺失/null/非法值单独统计，不默认视为 false。API 快照标记 semantic_status=CONFIRMED。当前本地抽查 1 份 RESULT：普通字段 13/13 缺少标记；表格单元格 42/42 有效，true=15、false=27。未访问客户源盘、未调用真实 IDP、未修改 A/B。

新增账票类型横向对比、系统介入高发字段 TOP 10、逐账票标记覆盖率数据完整性预警（默认阈值 95%，不等同于产品缺陷，不自动创建 Bug）。本地 RESULT JSON 盘点仅有 1 份唯一真实样本（工作区副本及 ZIP 内副本 SHA256 相同）；演示 JSON 不作为真实样本。当前数据不足以完成多账票类型真实横向验证。

完整后端测试 101 passed / 1 skipped；前端 TypeScript/Vite 构建通过；Playwright E2E 7 passed。Vite 主 JS chunk 约 1.12 MB，仍有体积警告。详见 docs/EVALUATION_RULES.md、docs/API.md 与 docs/IMPLEMENTATION_STATUS_PHASE3.md。

### Phase 3.6 统计可视化与 Excel 导出
- 精度评测结果页展示账票类型介入率/漏检率对比图，以及字段 TOP 10 介入率/漏检率对比图；无有效分母时显示 N/A，不绘制为 0%。
- 当前评测结果页和历史报告页均可导出 Excel。Excel 基于不可变历史快照，包含汇总、账票类型对比、字段 TOP 10、覆盖率预警、普通字段明细、表格列明细六个工作表。
- Excel 使用标准 OOXML 工作簿结构和 Python 标准库生成，无需额外 Excel 依赖；百分比为数值单元格格式，缺失指标保持空值。
- 接口：GET /api/v1/reports/{run_id}/excel。


## Phase 3.7 — 历史评测对比与质量趋势
- 历史报告支持选择基线版本和目标版本，严格核验日期、规则版本、评测范围、候选/实际账票集合及原始 RESULT JSON 哈希。
- 对比标准答案修订前后的有效/全部精度、账票完全正确率、行级指标、系统介入指标、字段与表格列变化；百分比差异使用百分点。
- 质量趋势以某一报告为基准，仅聚合满足完全相同可比条件的历史版本，其他报告显示排除数量，不混合不同样本或口径。
- 仅消费 EvaluationRun 不可变快照，无数据库迁移，不重新读取或修改原始 RESULT JSON；评测规则版本保持 3.6.0。

## Phase 3.8 — 自动化质量分析与问题趋势管理

前端新增“质量分析”菜单。选择一份历史评测报告后，系统使用 Phase 3.7 严格可比规则寻找最近基线，分析普通字段、表格列、表格行、needReview 系统漏检和标记覆盖率，并将同一维度的重复问题聚合为可追踪记录。

默认阈值：最小样本量 5；有效字段精度低于 85%；字段漏识别/多识别率达到 20%；系统漏检率达到 10%、误检率达到 20%；needReview 标记覆盖率低于 95%；表格漏行/多行率达到 15%；跨版本精度下降或错误率上升 5 个百分点。阈值只用于排查线索，不等于产品 Bug 判定。

质量问题支持待确认、已确认、处理中、已解决、已忽略及处理备注。每个评测版本的证据独立保存，重复分析同一报告幂等。数据库迁移为 0012_quality_issues。详细 API、数据结构和限制见 docs/API.md、docs/DATABASE.md、docs/IMPLEMENTATION_STATUS_PHASE3.md。

## Phase 3.9 — 根因分析、账票证据关联与修复闭环

质量分析详情新增人工根因分类：模型识别、Prompt 规则、标准答案/人工标注、系统校验、数据质量、源文件质量、数据处理链路及其他。根因由人工确认，系统不根据精度异常自动归因。

问题会关联到产生异常的历史评测版本及受影响账票，保留账票 stem、类型、源相对路径、答案版本、RESULT/答案哈希和错误计数；不复制字段 actual/expected 原始值，不回查实时账票。

可登记模型、Prompt、系统规则、标准答案、数据处理等修复记录，填写版本/变更引用。修复后选择一份评测报告进行验证：要求满足 Phase 3.7 严格可比条件，比较目标指标是否恢复，并检查其他字段/表格/系统指标是否产生新回归。结果分为验证通过、部分改善、验证未通过、无法判定。验证通过不会自动关闭问题，仍需人工确认。

迁移版本：0013_quality_issue_closure。备份及实现状态见 docs/IMPLEMENTATION_STATUS_PHASE3.md；接口见 docs/API.md 第 21 节。


## Phase 7：本地运行、隔离回归与交付准备（2026-12-07）

**真实 IDP 联调暂缓。** 以下流程仅针对本地 C 平台，不会访问 X 盘或上传客户数据。

- 开发模式（前后端分开端口）：
  `powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1`
- 本地编译后的单端口模式：先在 frontend 执行 `npm.cmd run build`，再运行
  `powershell -ExecutionPolicy Bypass -File .\scripts\start-production.ps1`
  浏览 `http://127.0.0.1:8000`。使用 `powershell -ExecutionPolicy Bypass -File .\scripts\stop.ps1 -Production` 终止该模式。
- 本地预检查（只读）：`powershell -ExecutionPolicy Bypass -File .\scripts\preflight.ps1 -Mode Production`，拒绝客户源盘或真实 IDP 开关被启用的配置。
- **隔离浏览器回归**：`powershell -ExecutionPolicy Bypass -File .\scripts\test-isolated.ps1`。它在 `workspace/test_runs/phase7-...` 下创建独立数据库、临时日志和 fixture，使用端口 18000（API）和 15173（Vite），测试结束仅终止本次创建的进程并保留记录。可附加 `-Spec smoke.spec.ts` 只跑一项。不会覆盖现有业务库。
- 后端回归：在根目录运行 `$env:PYTHONPATH='backend'; .\.venv\Scripts\python.exe -m pytest -q tests\api tests\unit`。
- 报告归属只统计具有明确且唯一的 bill_ids、且账票全部属于本测试集/识别日期的历史快照；明确 dataset_id 与账票真实归属不一致的快照拒绝归属。历史无显式范围的报告不做猜测。
- 过期租约恢复**仅处理本地 demo_ping 与 recognition_mock**；LIVE、未知上传与未知导出绝不自动重放。最大执行次数 3，异常任务须人工核对。

详见 `docs/IMPLEMENTATION_STATUS_PHASE7.md`。

## Phase 12 客户环境迁移

部署前请阅读 [迁移说明](docs/PHASE12_DEPLOYMENT.md)。首次初始化会从 `config/platform.example.yaml` 创建缺失的本地 `config/platform.yaml`，不会覆盖现有配置。真实 API 和客户数据源默认关闭；现有开发配置、数据库及 workspace 不随 Git 发布。
