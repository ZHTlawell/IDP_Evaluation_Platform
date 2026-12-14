# Phase 9 — Web UI 产品化改造实施记录

日期：2026-12-07
项目：IDP C 平台（Vue 3 + TypeScript + Element Plus）
范围：前端布局、显示与交互；**不修改精度算法、原始数据、API、安全限制或历史 HTML 报告**

## 9.1 审查与基线

- 审查九个业务页面：工作台、测试集、识别、标注、评测、报告、质量、异常、配置。
- 旧页面截图由业务方在会话中提供；前端源码改造前备份：`workspace/backups/phase9_pre_ui_20261207/src`。
- 改造重点：修正早期 Phase 占位信息、统一导航和视觉变量、提高首屏有效信息比例、统一表格/状态/分页、保留数据处理规则。

## 9.2 Design System

- 新增 `frontend/src/design-system.css`：颜色、字体、间距、状态、表格、按钮、断点与焦点状态。
- 继续使用 Element Plus；不增加前端 UI 框架。
- 优先使用 CSS Token，不在每个组件复制视觉常量。

## 9.3–9.4 全局框架与公共组件

- `App.vue`：业务分组导航、可折叠侧栏、小屏菜单、面包屑、API 状态与本地环境标识。
- 新增 `AppIcon.vue`、`StatusTag.vue`、`SectionHeader.vue`、`EmptyState.vue`。
- 继续复用 `ListPagination.vue` 与 `PaginatedTable.vue`，分页默认 10 条并使用中文总数信息。

## 9.5 标准答案标注

- 统计栏紧凑化、常用/高级筛选、横向账票列表优化。
- 图片与字段分栏可拖动宽度；支持键盘方向键调整分栏。
- 新增“专注标注”模式，可收起顶部统计、筛选及提示，优先展示横向账票导航和图像/字段编辑区；退出模式不丢失筛选条件及未保存内容。
- 图片/字段区域独立滚动，保存区固定；新增“保存并下一份”、Ctrl/Cmd+S。
- 保留未保存切换二次确认、标准答案版本保护、表格行关系和未分类空字段行为。

## 9.6 测试集与识别任务

- 表格/卡片/表单的颜色、行距、空白和响应式布局统一。
- 修复测试集文件列表二次客户端分页（此前先在父级切片又传给分页表格）。
- 识别任务统一状态标签，保留仅本地模拟和客户端源盘限制。

## 9.7 精度评测

- 增加结果分区快捷导航；产生结果后可折叠评测配置。
- 保留全部指标、排除规则、行级/字段级计算、报表导出逻辑。

## 9.8 历史报告

- “报告列表 / 版本对比 / 质量趋势”分区；默认显示报告列表。
- 报告编号短展示，仍保留完整值于提示中；统一生成时间展示。
- 不更改已有历史报告 HTML 和 B 模块报告样式。

## 9.9–9.10 质量、异常和设置

- 质量分析、设置页添加分区导航。
- 异常管理中文业务名称优先，保留原错误代码并统一日期格式。
- 仅改展示方式，状态与异常处理流程保持原样。

## 9.11 工作台

- 从“基础验证/待开发”替换为真实测试集、账票、评测报告、待办数据。
- 使用原有只读接口：`/datasets`、`/bills/summary`、`/reports`、`/quality/overview`。
- 任意接口失效均单独提示，其他模块仍可正常展示；不显示伪造数据。
- 快捷入口采用现有路由。

## 9.12 响应式

- 适配 1366×768、1440×900、1920×1080 桌面分辨率。
- 小屏采用可关闭导航抽屉，配置、筛选及指标布局响应式排列。
- 键盘焦点、低动态偏好、分栏键盘交互。
- 业务大表格允许容器内滚动，不允许不必要的页面级横向溢出。

## 9.13 验收

- 前端：`cd frontend && npm run build`、`npx playwright test`。
- 后端：`PYTHONPATH=backend python -m pytest -q tests/api tests/unit`。
- 视觉：`cd frontend && node scripts/phase9-visual-check.mjs`。
- 截图与机器审查：`workspace/recovery/phase9_ui_screenshots/`（目录位于本机，不上传客户原始数据）。
- 核对 0、1、10、11 条分页边界；标注未保存保护；历史报告不可变与离线交互。
- 禁止自动 Git 提交、推送或部署；所有改动保留本地。

## 验收记录

参见本次开发最终回归输出及 `workspace/recovery/phase9_ui_screenshots/audit.json`。
截图审查不能代替业务人工最终视觉确认；严格保留测试失败与遗留风险的记录。

## Phase 9.13 最终检测结果（2026-12-07）

- **生产构建及 TypeScript 检查**：`cd frontend && npm run build`，EXIT 0。Vite 提示存在 >500 kB 的代码块（性能优化提示，不阻止构建）。
- **前端浏览器功能回归**：`cd frontend && npx playwright test --timeout=90000`，29 passed，EXIT 0，包含新增 Phase 9 导航、报告分区、标注高级筛选与分栏、移动导航、标注专注模式及旧有核心业务回归。
- **后端 API 与单元测试**：`PYTHONPATH=backend python -m pytest -q tests/api tests/unit`，139 passed、3 skipped、1 StarletteDeprecationWarning，EXIT 0。
- **浏览器视觉审查**：`cd frontend && node scripts/phase9-visual-check.mjs`，对 9 个页面分别以 1366×768、1440×900、1920×1080 执行浏览器导航、截图和 JS 错误/页面横向溢出检查：27/27 成功、0 浏览器错误、0 页面横向溢出，EXIT 0。
- **专注模式专项**：1440×900 截图 `annotation-focus-1440.png`，标注工作区距视口顶端 301.875px；已人工查看该截图与工作台截图。其余截图供后续人工视觉验收。
- **保留的数据约束**：仅编辑前端、测试及文档；不修改后端精度算法、B 模块、客户数据、历史报告或外部接口安全边界。
- **变更范围**：前端 17 个新增/编辑文件（含 App.vue、9 业务页面、设计系统与公共组件）；另有测试、视觉审查脚本、AGENTS.md 与本文档。
- **回滚基线**：`workspace/backups/phase9_pre_ui_20261207/src` 和 `e2e`。未提交 Git、未推送、未部署。
- **后续可优化项**：Vite 大块代码拆分与懒加载细化；原图片缩略图的真实性和最终业务可视体验需使用授权数据人工确认。本次自动化截图不代替人工产品验收。

## Phase 9.1.1 — Windows 原生本机目录选择（2026-12-07）

- 新增「测试集管理 → 新增测试集 → 本机电脑目录 → 选择目录」，由本机 Windows 交互式 FastAPI 进程调用 tkinter 原生文件夹对话框，取消时保留已填写路径。
- POST /api/v1/datasets/pick-local-folder 仅接受环回请求及本机 Origin，禁止从远程触发桌面对话框。必须由同一登录用户在本机交互式会话启动服务。
- POST /api/v1/datasets 新增可选 source_kind=LOCAL_DIRECTORY，source_root 为本地绝对路径；原有 LOCAL_STAGING 相对路径继续兼容，旧记录不迁移。
- 本机目录仅允许 Win32 固定或可移动本地盘，拒绝 X:、网络映射盘、UNC、重解析点、符号链接和 .. 路径穿越。源文件只读，以原相对路径及 SHA256 入库；扫描目录遇权限错误或可疑链接整体回滚。
- 原生窗口可能显示已映射的网络盘，但选中后服务端直接拒绝；不应主动浏览客户共享盘，21:00 后禁止访问 X 盘。本功能不支持共享目录读取或真实 IDP 上传。
- 后端全量 Pytest：141 passed / 4 skipped / 1 warning。隔离的 Playwright 4 passed。Vue/TypeScript/Vite 构建通过。Windows tkinter 版本及活动桌面会话检测通过；尚未通过人工点击实际确认系统对话框是否出现在浏览器前台。

## Phase 9.1.2 — X 盘访问门禁（代码完成，真实验收待用户执行）

- 新增 `backend/app/modules/data_source/customer_guard.py`，`CUSTOMER_X` 数据源仅允许明确配置 `security.customer_source_enabled: true` 后使用 X: 绝对路径。默认配置仍为 false；其他网络映射盘及 UNC 禁止。
- 授权和客户时区 `Asia/Shanghai` + `access_cutoff: 21:00:00` 在原生窗口启动前校验；获授权选择模式最长 90 秒并受截止剩余秒数限制，超时杀子进程，返回值二次校验。原生窗口本身不可强制只读，必须以操作系统权限保证 X 盘不可写。
- 数据源登记、扫描入口、目录解析、每个目录与文件、每 1MiB 哈希读取、扫描提交前和 MOCK 识别任务检查均重新校验授权/门禁；跨时段异常扫描回滚本次 DB 新记录。21:00 后严禁新的客户源访问和新上传。真实 LIVE 上传仍禁用，不能将此开发视为已完成真实上传或端到端识别。
- 原始 X 文件不写入，不复制到 X；平台数据库及报告等产物仍在 C workspace。窗口本身可能展示其他映射位置，不应主动浏览未授权共享盘。
- 本阶段采用模拟时钟和本地 fixture，未访问真实 X；客户环境浏览及 OS 只读权限由用户验收。
- 后端全量 146 passed / 4 skipped / 1 warning；前端 Vue TypeScript/Vite 构建通过；隔离 Playwright 4 passed。
