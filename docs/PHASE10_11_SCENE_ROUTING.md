# Phase 10.11 — 业务场景多绑定、默认场景和按文件自动路由

日期：2026-12-08
状态：**本地配置及离线编排实现，真实 IDP API 仍禁用**。

## 确认需求：方案 C

- 一个账票类型在同一个 API 环境中可绑定多个业务场景，且最多有一个默认业务场景。
- 业务场景 ID 即 IDP 上传请求中使用的 `sceneId`；不是 API 环境的 ID。API 环境只决定服务地址、凭证引用和安全策略。业务场景可以针对 TEST/SAAS 配置不同的远程 `sceneId`。
- 已知账票类型默认使用本环境唯一的默认业务场景；可对单个文件切换至其他已关联、已启用场景。
- 识别前未获知账票类型时，可以在创建任务期间指定一次性的账票类型；也可以保留未知并人工选择对应业务场景。不得因未配置默认场景而猜测。
- 批次先按最终远程 `sceneId` 分组，再按每批文件数量拆分；同一批次不能混合不同远程场景。
- 草稿保存场景版本及**文件级路由快照**。准备任务、规划上传批次后不回查变更后的默认场景；历史任务继续保留旧的手动单场景快照。

## 开发实施

| 阶段 | 实施内容 |
|---|---|
| 10.11.1 | Alembic `0020_phase10_scene_preferences` 新增 `phase10_bill_scene_preferences`；通过 SQLite 部分唯一索引保证每账票类型/环境最多 1 个默认场景 |
| 10.11.2 | 系统配置：`业务场景管理` 手工维护 sceneId，`账票默认场景` 按账票类型与环境指定默认项 |
| 10.11.3 | 业务场景多对多绑定，对新增或修改场景同步绑定关系；老场景绑定自动迁入但默认标记保持 false |
| 10.11.4 | 识别任务：逐文件指定账票类型、选择默认或备用业务场景；提供无上传路由预览 |
| 10.11.5 | `file_routes` 按 `source_file_id` 冻结 `scene_id/scene_version/remote_scene_id/bill_type_code`；批次按远程 sceneId 分组且每批只用一个场景 |
| 10.11.6 | 旧版 `MANUAL` 单场景任务兼容不变；旧版草稿保持既有快照；文件级类型选择不会写入源文件 `SourceFile.form` |
| 10.11.7 | 单元/API、Alembic 旧绑定迁移、Vue 构建及隔离 Playwright 业务操作回归 |

## API

- `GET /api/v1/phase10/scene-bindings`：返回账票/环境/业务场景关联及默认标记。
- `PUT /api/v1/phase10/bill-types/{code}/environments/{environment_code}/default-scene`：只接受已关联、已启用场景，原默认标记原子清除。
- `POST /api/v1/phase10/routes/preview`：提交 `dataset_id, environment_code, source_file_ids?, file_bill_types?, file_scene_overrides?`，仅依据本地 metadata 预览每个文件的最终 Scene ID。
- `POST /api/v1/phase10/drafts`：新增可选 `auto_route=true` 和对应文件级选项；手动模式继续使用原 `scene_id`。两种模式都不发出真实上传请求。
- `POST /api/v1/phase10/api-tasks/{task_id}/upload-batches/plan`：复用既有离线批次意图管理；路由模式自动按最终远程 sceneId 分组。

## 验收与安全

- 本地数据库在迁移前备份：`workspace/recovery/before_phase10_11_migration.db`，新版本 `0020_phase10_scene_preferences`。
- 除本地数据库及合成测试目录外，不读取客户 X 盘、不写客户文件、不访问真实 IDP、不记录凭证或签名下载地址。
- 仍未启用真实上传、真实轮询/导出/下载、生产 Worker，也没有使用真实客户样本校验场景映射；不宣称真实联调通过。

## 最终测试验证

- 后端：`179 passed / 4 skipped / 1 warning`。
- 前端：`vue-tsc --noEmit && vite build` 成功。
- 打包版隔离 Web E2E：`scripts/test-isolated.ps1 -Packaged`，`33 passed`；覆盖默认场景保存、按文件临时指定账票类型、手工切换备用场景、路由预览、双 sceneId 批次、无真实外部请求。其他 32 条原有页面 E2E 继续通过。
- 已修复后台周期刷新导致文件选择下拉重新渲染的问题。
- 已确认老版手动单场景功能兼容，新版路由可按文件组装多 Scene ID 的快照。
- SQLite 版本：`0020_phase10_scene_preferences`，升级前备份 `workspace/recovery/before_phase10_11_migration.db`，quick_check=ok，3 datasets、1 bill preserved。
- 未进行真实 IDP 和客户 X 盘联调，自动路由仍以手工配置账票类型、Scene ID 的正确性为前提。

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
