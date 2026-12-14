# Phase 3 开发进展：IDP 双导出契约与测试环境网络策略

日期：2026-12-03
状态：导出契约已按用户提供的 Apifox 样例实现；下载仅完成传输策略与安全基础，未执行真实 IDP 请求。

## 1. 已确认的真实导出接口

POST `/ai/open/v1/idp/exports`

请求 JSON：
```json
{
  "caseNos": ["CLAIM-20261203000003"],
  "contentType": "PREPROCESSED",
  "format": "JSON"
}
```

`contentType` 取值为 `RESULT` 或 `PREPROCESSED`。同一案件两种类型分别发起独立导出任务；`format` 均为 `JSON`。

响应：
- 外层 `code=0` 表示 API 成功。
- `data.exportTaskId`：导出任务 ID。
- `data.status`：任务级状态。
- `data.downloadUrl`：临时签名下载 URL，属于敏感凭证，不得日志输出或明文持久化。
- `data.expireAt`：Unix 毫秒时间戳，持久化为 `expire_at_ms`。
- `data.cases[]`：每个案件的 `caseNo/exportStatus/failReason`。

## 2. 本次代码变更

- `backend/app/integrations/idp/contracts.py`：构建精确请求体；解析 exportTaskId、status、downloadUrl、expireAt 毫秒值、cases；校验请求案件集合与响应案件集合完全一致，拒绝重复/缺失/多余 caseNo；检查外层状态与案件状态冲突。
- `backend/app/integrations/idp/operations.py`：RESULT/PREPROCESSED 使用相同请求结构和不同 contentType，向已确认的 exports 路径发送 JSON。
- `backend/app/integrations/idp/transport.py`：网络策略按环境限制；HTTP 和 TLS 绕过只允许 test 环境配置的精确 host allowlist；无重定向、超时、流式下载大小上限；签名 URL 下载不带 Bearer。
- `backend/app/core/settings.py`：生产环境强制 TLS 校验并禁止 HTTP；测试环境仅在显式 host allowlist 时允许临时测试策略。
- `config/platform.yaml`：当前标记为 test；允许 HTTP 测试 API host `192.0.2.10` 和签名下载 host `192.0.2.20`；`verify_tls=false` 仅在 test 环境和 allowlist 组合下有效。IDP API 与客户源开关仍为 false，未启用真实调用。
- `backend/app/modules/recognition/export_state.py`：保存 exportTaskId、案件级状态、failReason、expireAt 毫秒值；不保存 downloadUrl。
- Alembic `0005_export_receipt`：为 export_tasks 增加 case_export_status、fail_reason、expire_at_ms。

## 3. 测试环境 HTTP/TLS 规则

当前用户指定使用测试环境且暂不校验 TLS。示例下载地址使用 HTTP，因此该下载本身没有 TLS 证书可校验。测试环境只允许访问配置的两个内网主机；其他 HTTP 主机拒绝。若 allowlist 中的测试主机使用 HTTPS，当前 test 配置允许该主机跳过证书验证。生产环境无论如何必须 verify=True，且禁止 HTTP。

安全限制仍然保留：下载 URL 不带 Bearer；签名 URL 不落日志、不写入数据库；禁止重定向；保留超时、最大下载字节数、SHA256 与 ZIP 安全检查。HTTP 明文传输只限测试网络，不能推广到生产。

## 4. 数据库与测试

- 迁移前备份：`workspace/recovery/platform-db-20261203T115000Z.sqlite`。
- 数据库迁移：`0005_export_receipt (head)`。
- 后端 pytest：35 passed，1 skipped；跳过项仍为 Windows 符号链接权限测试。
- 覆盖：精确请求体、RESULT/PREPROCESSED 两种类型、响应解析、expireAt 毫秒、案件集合不匹配、状态冲突、HTTP host allowlist、生产环境禁止 TLS bypass、签名 URL 不带 Bearer、上传未知结果不重传、导出回执敏感 URL 不持久化。

## 5. 尚未完成

- 未调用真实 IDP；`idp_api_enabled=false`，真实调用入口仍 fail-closed。
- 尚未执行真实 ZIP 下载和文件归档；用户提供的样例签名 URL 不应复用，可能已过期。
- 尚未完成 ZIP 内 RESULT JSON 与 PREPROCESSED 图片的日期+相对路径+文件名唯一关联及 bills/bill_artifacts 持久化。
- 尚未接通真实案件轮询、导出 Worker、断点恢复和 UI 任务流程。
- 没有访问客户 X 盘，没有上传真实文件，没有改动 A/B 模块。

## 6. 后续

下一步应在用户明确授权后，使用测试环境的一份脱敏测试文件完成单文件上传、轮询、RESULT/PREPROCESSED 导出和签名 URL 下载；之后再实现 ZIP 文件落盘、唯一账票关联、异常项持久化。不能使用本次响应中的历史签名 URL 直接下载。

## 7. 后续增量：导出 ZIP 本地归档基础

- 新增 `backend/app/modules/recognition/export_archiver.py`：校验签名 URL 未过期；通过注入 downloader 下载到 C workspace 临时文件；校验实际字节数与 ZIP 格式；原子改名保存原始 ZIP；调用安全解压器解压至独立目录；同一 exportTaskId 已存在时拒绝覆盖；下载 URL 不持久化。
- 新增 `tests/unit/test_export_archiver.py`：合成 ZIP fixture 验证下载、解压、过期链接拒绝、禁止覆盖。未访问真实下载地址。
- 导出状态支持回执 -> ACKNOWLEDGED -> DOWNLOADED -> VERIFIED；仅持久化 exportTaskId、caseExportStatus、failReason、expireAt(ms)、ZIP 相对路径和 SHA256。
- 最新后端测试：37 passed、1 skipped（Windows symlink 权限）。前端 build 通过；无前端代码改动。

## 8. Phase 3 账票归档与唯一关联（本地后端子阶段）

本次在本机仓库新增：

- `backend/app/modules/recognition/artifact_association.py`：校验识别日期、源文件相对路径和处理后文件名；支持 `原文件名_Dn`、`原文件名_Dn_Pn`、`原文件名(n)`；按单个 RecognitionItem 范围内的唯一 stem 关联 RESULT JSON 与 PREPROCESSED 图片。两个 ZIP 内部目录不同也可关联；同 stem 多文件不猜测，登记异常。
- 分类状态严格区分：映射存在且值为类型字符串 → CLASSIFIED；映射存在且值为 null → UNCLASSIFIED；映射缺失/非法 → UNKNOWN。未分类账票 NOT_REQUIRED；分类账票 JSON 缺失、文件无效、孤立 JSON、重复图片/JSON、非法命名等登记异常。
- 持久化从 RecognitionItem 关联 SourceFile，完整逻辑身份为识别日期 + 源文件相对路径 + 处理后账票文件名。Bill 仍以 item_id + stem 唯一；同日不同源路径与不同日期天然隔离。
- 新增 `bill_artifact_files`，保存多图片/JSON 的 workspace 相对路径、SHA256、文件大小；原始文件只读，重复关联幂等，内容发生变化时不覆盖原记录并登记异常。
- 新增 Alembic `0006_bill_artifact_files`。迁移前数据库备份：`workspace/recovery/platform-db-20261203T122006Z.sqlite`。
- 新增 `tests/unit/test_artifact_association.py`，覆盖文件名规则、日期/源路径隔离、跨 ZIP 目录匹配、未分类与 UNKNOWN 区分、缺 JSON、重复文件、孤立 JSON、路径穿越、持久化幂等和哈希变化异常。
- 最新后端测试：48 passed、1 skipped；跳过项为 Windows 当前账户不允许创建符号链接的既有安全测试。Alembic 当前版本为 `0006_bill_artifact_files`。

### 当前边界 / 未完成

- 未读取或解析真实 RESULT JSON 的分类字段；classification map 必须来自可信 IDP 导出元数据，实际字段路径待脱敏样本确认，不能自行猜字段。
- 尚未接入真实 IDP 导出 Worker、ZIP 自动归档调用、账票查询 HTTP API、标注页面。
- 当前关联服务已经可单元测试及由后端代码调用，但尚未真实 IDP 端到端联调。
- 没有访问 X 盘，没有真实上传/下载，没有修改 A/B，没有 Git commit。

### 8.1 关联逻辑补充核验

后续边界修订：业务唯一键严格为 `recognition_date + SourceFile.relative_path + processed filename stem`；ZIP 内部目录不属于业务主键，RESULT/PREPROCESSED ZIP 内目录可以不同，按同一 RecognitionItem 内唯一 stem 关联。若同一源文件内同 stem 存在多个图片或多个 JSON（即使位于不同 ZIP 子目录），均判为歧义并登记异常，不按目录或顺序选择。持久化前再次校验 AssociationResult 的日期和源路径必须与目标 RecognitionItem/SourceFile 一致，阻止跨文件、跨日期写入。

持久化会计算图片/JSON SHA256 与大小，检查文件在 workspace 内且无符号链接/ junction；RESULT JSON 先做 UTF-8 JSON 语法解析，解析失败不登记为可用产物且账票 ready=0。业务 JSON Schema 与分类字段路径尚未确认，因此语法通过不等于业务 Schema 验证通过。

最新回归结果更新为：52 passed、1 skipped、1 warning；warning 为现有 Starlette/httpx 测试依赖弃用提示，不影响测试通过。Alembic 当前仍为 `0006_bill_artifact_files`。

## 9. Phase 3.2 账票数据管理 API 与标注中心

### 已完成

- 新增 `bill_annotations` 和 Alembic `0007_bill_annotations`，保存每张账票当前标准答案的相对路径、原始 JSON 哈希、答案哈希、版本及保存时间。
- 新增后端标注服务：账票分页/多条件筛选、标注状态汇总、异常分页、账票详情、图片文件安全访问、普通字段答案保存。
- 标准答案独立存放于 `workspace/standard_answers`；首次从原始 RESULT JSON 深拷贝，后续覆盖同一答案文件。保存前检查原始 JSON 哈希，读取答案时检查答案哈希，保存使用乐观版本号和临时文件原子替换。
- 普通字段只更新既有字段的 value，不允许新增字段；字段 key 优先使用稳定 id，否则使用字段名；重复身份拒绝安全编辑。
- 未分类账票仅展示图片和文件名；分类未知、分类账票 JSON 缺失、JSON 哈希变化时阻止标注；异常状态独立于标注状态。
- 图片 API 只提供当前账票已登记的 PREPROCESSED_IMAGE，检查 workspace 边界、symlink/junction 和 SHA256。
- 新增标注中心 Vue 页面：日期/文件夹/上传文件/账票类型/标注状态/关键词/异常筛选；账票列表；左侧图片预览（缩放/旋转/适应/全屏）；右侧普通字段编辑和表格结构预览；保存及未保存切换三选项。
- 新增异常管理页面，支持状态、日期、异常代码、关键词筛选及定位账票。
- 新增显式合成演示数据 API 与 UI 按钮：生成一张已分类账票和一张未分类账票，供本地验证，不调用 IDP、不访问客户数据。
- 数据库迁移前备份：`workspace/recovery/platform-db-20261203T124301Z.sqlite`；Alembic 当前版本 `0007_bill_annotations`。

### 当前边界 / 后续工作

- 表格字段本阶段只读展示；表格行编辑、新增/删除、rowId 映射及多次编辑留痕未完成。
- 当前答案版本表只保存最新版本号与当前答案路径；历史版本/变更明细、write-intent 崩溃恢复尚未实现。
- JSON 字段读取依据 PRD 已知的 `fields[*].name/value` 和 `table_list` 结构；实际客户 JSON Schema 尚待脱敏样本确认。未知/重复字段身份会阻止编辑。
- PREPROCESSED 图片多页可按已登记 artifact 列表展示；实际导出文件结构尚未与客户 IDP 联调。
- 没有访问 X 盘，没有真实上传/导出，没有修改 A/B，没有 Git commit。

### 验证结果

- 后端完整测试：63 passed、1 skipped、1 warning（含标准答案二次保存覆盖与版本递增测试）。跳过项为 Windows 当前账户无法创建符号链接的既有安全测试；warning 为现有 Starlette/httpx 测试依赖弃用提示。
- Python `compileall`：通过。
- 前端 `npm run build`：通过；Vite 提示主 JS chunk 超过 500 KB（性能优化项，不影响构建）。
- 前端 `npm run test:e2e`：4 passed，覆盖工作台/识别任务既有 smoke、标注中心已分类/未分类切换、图片显示和异常中心路由。
- Alembic：`0007_bill_annotations (head)`。


## 10. Phase 3.3 表格字段编辑与行关系管理（2026-12-03）

### 已完成

- 新增 Alembic 0008_table_row_relations，数据库新增 bill_table_row_relations、bill_table_row_events。
- 表格详情返回 table_key、列、活动行、已删除原始行及编辑状态。
- 支持表格单元格修改、指定行下方插入新行、末尾新增行、删除原始行、删除人工新增行。
- 原始行有 rowId 时保留 R001/R002；无 rowId 时使用 O000001 等内部标识，通过行内容哈希及重复项出现次序建立初始映射。
- 新增行分配 N001/N002 等稳定内部 ID；不把 N ID 注入标准答案 JSON；删除新增行标记 CANCELLED，不复用 N 编号。
- 行关系保存原始行位置/ID/哈希、当前答案行位置/哈希及 ACTIVE/DELETED/CANCELLED 状态。答案数组下标只是定位符，每次读写均做哈希与映射完整性校验。
- 每次行更新/新增/删除写入 before/after 事件；同一答案版本内以 event_order 固定操作顺序。新增 GET /api/v1/bills/{bill_id}/table-row-events 查询历史。
- 零行表格登记 TABLE_ZERO_ROWS，不虚构列或行；映射冲突/哈希错误登记 ROW_MAPPING_INVALID 并阻止继续标注。
- 前端标注中心支持表格单元格编辑、新增行、下方插入、删除、显示原始已删除行；表格修改纳入 dirty 状态，切换账票前仍需保存/放弃。
- 标准答案继续使用同名 JSON 文件覆盖与版本递增；原始 RESULT JSON、PREPROCESSED 图片只读。
- 新增 API 回归测试：R001 修改、N001 新增、R002 删除、重复保存后新增行取消、N002 再新增、未知列拒绝、无 rowId 哈希映射、零行异常。
- 迁移前备份：workspace/recovery/platform-db-20261203T131731Z.sqlite；Alembic 当前版本 0008_table_row_relations。

### 验证结果

- 后端完整测试：68 passed、1 skipped、1 warning。跳过项仍为 Windows 当前账户无法创建符号链接的安全测试；warning 为 Starlette/httpx 测试依赖弃用提示。
- 前端 npm run build：通过；Vite 提示主 JS chunk 超过 500 KB。
- 前端 npm run test:e2e：5 passed，包含标注中心表格单元格修改、新增行、保存后回读验证。
- Python compileall：通过。
- Alembic：0008_table_row_relations (head)。

### 验收边界 / 后续工作

- AC-13（表格单元格修改）与 AC-14（表格新增/删除行、禁止新增列、原始 JSON 不变）本地合成数据验收通过。
- AC-20 已具备稳定行关系、DELETED/ADDED/CANCELLED 状态和事件快照，但行级精度计算、漏行/多行指标及报告尚未实现，因此 AC-20 尚未完整验收。
- 真实客户 RESULT JSON 的表格 Schema 尚未以脱敏样本核验；零行表格不推断列。
- 尚未实现 write-intent 崩溃恢复及完整历史答案快照；文件/数据库跨资源崩溃时哈希保护会阻止继续编辑，需人工恢复。
- 未访问 X 盘、未调用真实 IDP、未修改 A/B、未执行 Git commit/push。


## 11. Phase 3.4 表格行级精度评测（2026-12-03）

### 已实现

- 新增纯计算模块 backend/app/modules/evaluation/engine.py：普通字段与表格单元格 C/W/M/E/Z 分类；按 PRD 规则执行空白与全角英数字标准化，不做日期、金额千分位、前导零或日文异体字转换。
- 表格行以 Phase 3.3 持久化 row_key/row_kind/status/source_row_index/answer_row_index 关系匹配，不使用当前数组位置推断。
- MATCHED 行逐列比较；ACTIVE ADDED 行非空单元格计漏识别 M；DELETED 原始行非空单元格计多识别 E；CANCELLED 新增行撤销，不计漏行。
- 输出行检出率、漏行率、多行率、行完全正确率；输出表格列级精度、普通字段精度、总体有效/全部字段精度及账票完全正确率。
- 同名字段和表格列按账票类型隔离汇总。
- 新增 evaluation_runs 表和 Alembic 0009_evaluation_runs，保存评测范围、规则版本、汇总、逐账票结果、答案完整内容快照、源/答案哈希、答案版本、行关系快照和报告路径。
- 新增 POST /api/v1/evaluation/tasks、GET /api/v1/evaluation/tasks/{run_id}、GET /api/v1/reports、GET /api/v1/reports/{run_id}/html。
- 新增精度评测页面与历史报告页面；支持按识别日期全量或指定账票评测，展示字段/列级指标、行级指标、排除原因及离线 HTML 报告。
- HTML 报告包含总体指标、账票明细、表格列级精度、普通字段错误明细、表格行异常明细和排除账票；HTML 输出对业务值转义。
- 行关系或 JSON Schema 错误的账票排除并记录 EVALUATION 阶段异常；未关闭异常账票整张排除。

### 数据库与备份

- 迁移前备份：workspace/recovery/platform-db-20261203T134055Z.sqlite。
- Alembic 当前版本：0009_evaluation_runs (head)。

### 验证

- 后端完整测试：75 passed、1 skipped、1 warning。跳过项为 Windows 当前账户无法创建符号链接的安全测试；warning 为 Starlette/httpx 测试依赖弃用提示。
- Python compileall：通过。
- 前端 npm run build：通过；仍有 Vite 主 JS chunk 大于 500 KB 的体积警告。
- 前端 Playwright E2E：5 passed。
- 新增固定评测样例覆盖全角英数字/空白、日期/千分位/前导零差异、普通字段 C/W/Z、错位行关联、漏行/多行、撤销新增行、历史报告快照。

### 未完成 / 验收边界

- AC-20 行关系评测核心已完成合成数据验收；真实客户 JSON Schema 尚未联调。
- 当前仅支持按日期全量或指定账票评测；普通字段/表格列自定义选择和可保存评测配置待后续阶段。
- 系统 needReview/triggerRules 实际语义未核实，TP/FP/FN/TN 系统介入指标尚未实现。
- 报告历史快照已持久化；字段/表格错误报告尚未提供逐条点击回标注页面的定位跳转。
- 未访问 X 盘、未调用真实 IDP、未修改 A/B、未执行 Git commit/push。

## 12. Phase 3.4.1 本地真实 ZIP 导入与账票落库（2026-12-03）

### 本阶段实现
- 新增 `backend/app/modules/recognition/local_export_import.py`：仅从 C workspace 读取已存在的源文件、PREPROCESSED ZIP、RESULT ZIP；校验相对路径、路径边界、symlink/junction、源文件 SHA256；调用既有 ZIP 安全解压与账票关联服务。
- 新增 `POST /api/v1/recognition/import-local-exports`。请求显式提供识别日期、数据集名、源文件 workspace 路径、客户原始相对路径、两个 ZIP workspace 相对路径及可选可信分类映射。
- 导入任务 mode 为 LOCAL_EXPORT_IMPORT；成功后任务和 RecognitionItem 状态为 EXPORTS_IMPORTED。创建 Dataset/SourceFile/RecognitionTask/RecognitionItem/Bill/BillArtifactFile，图片与 JSON 均保留 workspace 相对路径、SHA256、size。
- 原始 ZIP 不修改；解压副本按 `workspace/imports/{YYYY-MM-DD}/{task_id}/preprocessed|result` 隔离保存；重复导入同一 source_file + date 返回 409，不重复解压、不覆盖。
- 未提供分类 key 时保留 UNKNOWN 并生成 CLASSIFICATION_UNKNOWN 异常；显式 null 才是确认 UNCLASSIFIED。不会把 JSON 的“帳票ID”当成账票分类。
- 更新 `frontend/src/views/annotation/AnnotationView.vue`，列表及详情页明确显示“分类未知”，不将 UNKNOWN 文案误显示成“未分类”。PDF 已通过现有 iframe 展示路径。
- 更新 `docs/API.md`，记录接口请求结构、分类语义、安全边界。

### 真实样本导入记录
- 数据集：CLAIM-20000101000001_REAL_IMPORT
- 识别日期：2026-12-02
- 源文件相对路径：2026-11/企业微信截图_17960077373437.png
- 源文件、PREPROCESSED ZIP、RESULT ZIP 均从 C workspace 的既有测试样本目录读取；没有访问微信缓存源路径，没有访问客户 X 盘。
- HTTP 导入返回 201：1 个账票、2 个产物引用（1 PDF + 1 RESULT JSON）、1 条分类未知异常；standard_fields.json 被排除为包级辅助文件。
- 标注查询 API 返回 1 条账票；详情返回 PDF 文件名、正确的 SHA256/size，字段数/表格数为 0（因为分类未知，按规则阻止字段加载）；PDF 内容接口返回 200、Content-Type application/pdf、84,448 bytes。
- 异常中心查询返回 OPEN / CLASSIFICATION_UNKNOWN；同源文件同日期再次导入返回 409 DUPLICATE_RECOGNITION。
- JSON 中观测到的 `帳票ID=HG02-001J` 尚未被映射为 bill_type，需业务确认分类元数据来源及映射规则后再补充分类，不允许在本阶段猜测。

### 测试
- 新增 `tests/unit/test_local_export_import.py`：覆盖真实导入记录创建、UNKNOWN 分类保留、PDF/JSON 产物落库、重复日期导入拒绝、workspace 路径越界拒绝。
- 本轮后端完整 pytest：通过（1 skipped、1 warning；warning 为 Starlette/httpx 测试依赖弃用提示）。
- 前端 npm run build：通过；仍有 Vite 主 JS chunk 约 1.1 MB 的体积警告。
- Playwright E2E：6 passed。
- API 实际联调：导入 201、账票列表/详情 200、PDF 内容 200、重复导入 409、异常列表 200。
- Alembic 维持 `0009_evaluation_runs (head)`，本阶段无数据库结构变更。

### 未完成与边界
- 当前实现的是“已有 ZIP 本地导入”，不是自动从 IDP 导出接口下载 ZIP；真实上传、轮询、RESULT/PREPROCESSED 导出与下载仍受现有 IDP 开关禁用。
- 当前唯一真实样本分类未知，无法进入字段标注/精度评测；需确认分类来源，不能自行将“帳票ID”作为分类字段。
- 已验证 PDF HTTP 内容服务，但尚未用真实浏览器截图验证 Chromium PDF 内嵌查看器的视觉效果。
- 当前导入接口只支持一个原始上传文件对应的一对 ZIP；多原始文件批次导入和 ZIP 包级多案件拆分后续扩展。
- 未修改 A/B 模块；未访问客户 X 盘；未调用真实 IDP；未提交 Git。

## 13. Phase 3.4.2 真实 IDP 表格结构兼容与标注保存（2026-12-04）

### 本阶段真实样本复核
- 重新读取已导入的 RESULT ZIP 解压副本；原始 ZIP、PDF、JSON 未修改。
- 实际账票 JSON 根结构为 `fields + table_list`；普通字段 13 个。
- `table_list` 共 3 张：診療費明細 9×3、手術情報 1×3、調剤情報 1×12。
- 真实表格 `table_fields` 的每行是 cell object 数组，每个 cell 至少包含 `name/value`，并可能带 confidence、llmConfidence、needReview、valueList、dictMatchInfo 等识别元数据。
- `standard_fields.json` 是独立包级配置，不是账票识别结果；此前导入关联器已将其排除。

### 代码修复
- `backend/app/modules/annotation/service.py` 的 `_table_specs` 同时支持旧式对象行和真实 IDP cell-array 行。
- cell-array 行按 cell.name 生成列、按 cell.value 生成编辑值；校验每行列名唯一、各行列顺序及结构一致，异常结构阻止安全编辑。
- 内部行关系及哈希基于规范化的列值映射，保留既有 rowId 对象行的兼容。
- 编辑原有 cell-array 行时只更新 value，保留原 confidence、llmConfidence、needReview、valueList、dictMatchInfo 等元数据。
- 新增行按真实 cell-array 结构写回；不复制旧行的识别结果，confidence/llmConfidence 初始化 null，needReview 初始化 0，valueList/dictMatchInfo 初始化 null。
- 标准答案仍以原始 JSON schema 保存；原始 RESULT JSON 只读不变。
- 前端 API 继续使用统一的 columns/rows/cells 数据结构，无需按 JSON 行格式增加 UI 分支。

### 测试与核验
- 实际导入样本通过 C 的 `_field_index` 解析出 13 个普通字段。
- 实际导入样本通过 C 的 `_table_specs` 成功解析 3 张表：9×3、1×3、1×12；识别格式均为 CELL_ARRAY。
- 新增 API 回归测试覆盖 13 个普通字段、三张不同列数表格、首行单元格修改、原始行删除、人工新增行、元数据保留/重置、答案回读、原始 JSON 哈希/字节不变。
- 现有旧式对象行测试继续覆盖 rowId、行编辑/新增/删除、重复保存和精度评测行关系，保持兼容。
- 当前后端完整 pytest：80 passed、1 skipped、1 warning；跳过项为 Windows 当前账户无法创建符号链接的既有安全测试；warning 为 Starlette/httpx 测试依赖弃用提示。
- 当前阶段没有数据库结构变化，Alembic 仍为 `0009_evaluation_runs`。

### 分类与真实账票标注边界
- 真实样本账票在正式数据库中的分类仍为 UNKNOWN；本阶段没有修改它，也没有创建真实标准答案。
- JSON 普通字段中存在“帳票ID”值，但仍未确认该字段是否等同 IDP 可信分类元数据，不能自动将其作为 bill_type。
- 新增的 cell-array API 测试使用隔离的合成数据验证完整保存流程；它不代表客户真实账票已通过分类或标注验收。
- 后续需要从可信 IDP 案件/账票分类元数据或用户确认的分类映射取得类型，再验证真实账票详情、标准答案保存及精度评测。
- 未访问 X 盘、未调用/上传真实 IDP、未修改 A/B、未执行 Git commit/push。

### 13.1 回归测试稳定性修复
- 本轮完整 E2E 复测发现演示数据使用固定 artifact 路径，跨自然日执行时会与历史演示账票的全局文件唯一约束冲突。
- 演示源文件、图片、JSON 路径现按识别日期分区，避免不同日期互相覆盖或误关联；同一天重复点击仍保持幂等。
- E2E 账票选择器改为选取列表中最新的同名演示账票，避免历史日期演示数据残留导致 Playwright strict-mode 冲突。
- 修复后 Playwright E2E：6 passed；后端完整测试通过，1 skipped、1 warning。

## 14. Phase 3.4.3 双分类依据框架与第一依据接入（2026-12-04）

### 设计决定
- C 平台分类支持两个依据策略：当前第一依据为 RESULT JSON 的 `帳票ID` 字段；第二依据只预留扩展位，尚未确定/实现。
- 明确区分“分类依据字段值”和“C 平台 bill_type”：字段值只用于查映射，绝不直接作为 bill_type。
- 只有配置中的显式映射结果才可产生 CLASSIFIED；映射值显式 null 表示经配置确认 UNCLASSIFIED；缺失/空值/重复/未映射均为 UNKNOWN 并记录异常。

### 已实现
- 新增 `backend/app/modules/recognition/classification.py`，提供可扩展分类策略解析器。
- 当前策略 `RESULT_JSON_FIELD_MAPPING`：从每个 RESULT JSON 的 `fields[]` 精确读取 `name == 帳票ID` 的唯一字段，提取 value 并按显式映射解析。
- `config/platform.yaml` 新增 classification 配置：当前字段名为 `帳票ID`，mapping 暂为空；第二策略仅有 disabled 预留声明。
- 本地 ZIP 导入流程已接入分类解析；不再接受请求体 classifications 覆盖分类。
- association 层新增分类错误码及错误信息透传，异常记录包含未映射的字段值，且 UNKNOWN 账票 ready=0、不能标注/评测。
- 导入响应返回 classification_strategy 和 classification_basis（strategy、field_name、field_value），便于排查分类来源。
- 不修改 RESULT JSON 中的帳票ID，也不修改 A/B 模块；未调用 IDP、未访问客户 X 盘。

### 异常码
- `CLASSIFICATION_JSON_INVALID`：分类来源 JSON 无法读取/解析。
- `CLASSIFICATION_FIELD_MISSING`：未找到帳票ID字段。
- `CLASSIFICATION_FIELD_EMPTY`：字段值为空。
- `CLASSIFICATION_FIELD_DUPLICATED`：同一 JSON 中出现多个同名分类字段。
- `CLASSIFICATION_VALUE_UNMAPPED`：字段值没有显式映射；异常消息保留实际字段值。

### 测试
- 新增分类解析单元测试，覆盖显式映射、未映射不直通 bill_type、字段缺失/空值/重复、显式未分类和 standard_fields.json 排除。
- 新增本地导入测试，覆盖分类策略接入、未映射异常、禁止请求级分类覆盖。
- 分类映射配置暂为空，因此真实样本当前仍保持 UNKNOWN；需要业务确认帳票ID值到 C bill_type 的映射表后，才可使真实样本进入标注。

### 14.1 真实样本分类依据核验与回归结果
- 直接检查当前已导入的真实 RESULT JSON：`fields` 中唯一 `name=帳票ID` 的值为 `HG02-001J`。
- 当前 `config/platform.yaml` 的 `classification.mapping` 为空，因此该值按预期产生 `CLASSIFICATION_VALUE_UNMAPPED`，不会直接写入 bill_type；需补充业务确认的映射表后才能分类。
- 新分类策略单元测试 + 导入/关联专项测试通过；完整后端测试：87 passed、1 skipped、1 warning。
- Python compileall：通过；前端构建：通过（仍有 Vite 主 JS chunk 大于 500 KB 的体积警告）；Playwright E2E：6 passed。
- E2E 首次单独运行时因本地前端 Vite 服务未启动而连接拒绝；启动已有后端（8000 端口已有服务）及 Vite（5173）后重跑，6 项全部通过。
- 未修改现有真实导入数据库记录；原始 ZIP/PDF/JSON 未修改。现有真实账票记录仍保留此前 UNKNOWN 状态，后续映射表确认后需通过受控的重新分类流程更新，不能同日重复识别或重复导入。

## 15. Phase 3.4.4 分类配置管理与重新分类（2026-12-04）

### 已实现
- 新增 Alembic 迁移 `0010_classification_management`。
- 分类配置按版本保存在 `classification_config_versions`，配置更新采用 expected_version 乐观锁。
- 新增系统配置页面：维护分类字段名、RESULT JSON 字段值到 C 平台 bill_type 的映射；允许显式设置无需标注（null）；保存时生成新版本。
- 新增重新分类预览与执行：按识别日期或账票 ID 限定范围；默认 dry_run；确认后才更新。
- 重新分类前校验原始 RESULT JSON 和 PREPROCESSED 文件 SHA256；不修改任何原始文件。
- 已标注账票或已存在标准答案索引的账票自动跳过，不允许强制覆盖。
- 新增分类依据快照、配置版本和时间字段；新增追加式分类审计表。
- 重新分类时解决旧分类异常并写入当前异常；UNKNOWN 账票仍不可标注/评测。
- 本地导入时读取数据库当前配置版本，保存分类版本与依据快照。
- 历史评测报告表和报告文件不参与重新分类写入。

### 安全边界
- 当前业务映射仍为空；没有擅自填入 HG02-001J 等真实业务映射。
- 第二分类依据仍仅预留，不启用。
- 重新分类仅处理 C workspace 已导入数据，不访问客户源盘，不调用 IDP。

### 补充验证
- `GET /classification/config/versions` 已提供最近配置版本查询；配置页面展示版本历史。
- 重新分类执行时，已标注账票的跳过动作也写入 `bill_classification_events`（`SKIPPED_ANNOTATED`），只读预览不写审计。
- 配置更新使用版本号乐观锁；并发版本冲突返回 409。
- 已有账票重新分类必须指定日期或账票 ID；日期格式和有效日期均校验。

## 16. Phase 3.5 评测配置管理与自定义字段纳入（2026-12-04）

### 本阶段目标
补齐 PRD 6.1、8.1 已确认但 Phase 3.4 尚未实现的评测范围细化和配置复用能力；不改变原有精度计算规则。

### 已实现
- 新增 Alembic 迁移 `0011_evaluation_configs`，保存命名评测配置及其范围快照。
- 新增字段目录 API：按识别日期读取 C 本地已分类、ready 账票 RESULT JSON，按账票类型归并普通字段、表格和列；不访问客户源盘、不调用 IDP。
- 精度评测页面增加账票类型多选、普通字段与表格列多选；默认全部业务字段。
- 支持评测配置创建、更新、列表读取、删除；支持加载已保存配置回填筛选条件。
- 评测 API 支持账票类型筛选及自定义字段范围；bill_ids 与 bill_types 联合时取交集。
- 自定义范围按账票类型分别指定普通字段 key 和表格列；未选择的字段/列不进入 C/W/M/E/Z 分母。
- 评测前验证字段、表格、列选择是否存在于当前账票 RESULT JSON；拒绝无效选择。
- 每次评测将自定义范围写入 EvaluationRun scope 和 result 快照，历史报告不受配置后续修改影响。
- 原始 JSON、标准答案、行关联和历史报告快照机制保持不变；不修改客户数据、不改 A/B。

### API
- GET `/api/v1/evaluation/fields`
- GET/POST `/api/v1/evaluation/configs`
- PUT/DELETE `/api/v1/evaluation/configs/{config_id}`
- POST `/api/v1/evaluation/tasks` 新增 `bill_types`、`selection` 参数。
详细请求/响应见 docs/API.md。

### 验证
- 后端完整 Pytest：本阶段新增字段目录、配置 CRUD、自定义字段计数及快照测试；完整测试通过，1 项既有 Windows 符号链接权限测试跳过。
- Python compileall：通过。
- 前端 TypeScript 检查及 Vite build：通过；仍有约 1.1 MB 主 JS chunk 体积警告。
- Playwright E2E：7 passed，覆盖自定义字段选择、配置保存、执行评测、HTML 报告和既有页面回归。
- Alembic：`0011_evaluation_configs (head)`。

### 验收边界
- 自定义字段按账票类型和 JSON 字段 key 选择；当前字段目录由已导入数据动态生成，不提供脱离样本的人工字段定义。
- Phase 3.6 已实现系统介入率/漏检率（TP/FP/FN/TN）；needReview 语义已由用户确认。当前仍需通过真实导入数据验证各普通字段/表格单元格的标记覆盖情况，缺失值不默认视为 false。
- 报告错误明细回跳到标注页面尚未实现。
- 未访问 X 盘、未调用真实 IDP、未修改 A/B、未提交 Git。


## 17. Phase 3.6 系统介入率与漏检率统计（开发中）

### 本轮已实现
- 新增 `backend/app/modules/evaluation/system_review.py`，从 Actual 原始 RESULT JSON 读取 `needReview`，与人工标准答案对比结果组合生成 TP/FP/FN/TN。
- 仅接受明确的布尔值或整数 0/1；缺失、null、非法类型分别统计，均不默认视为 false。
- 新增原始 RESULT 标记分布，分别统计 true、false、缺失、null、非法，并按普通字段/表格单元格、账票类型拆分；自定义范围下仅统计所选字段/列。
- 精度引擎补齐 IDP cell-array 表格行兼容：评测时仅将单元格 name/value 归一化为内部行映射，不改写原始 JSON，needReview 元数据由独立系统标记分析读取。
- 普通字段按稳定字段 key 比较；表格支持 IDP cell-array 单元格的 needReview 标记，按持久化 ACTIVE ORIGINAL 行关系配对；自定义字段/表格列范围同步生效。
- 原始行删除和人工新增行没有可验证的单元格级系统标记，不虚构 FN；结构性漏行/多行仍由既有行指标统计。
- 系统指标纳入每张账票评测结果快照、总体 summary 和离线 HTML 报告；summary 按账票类型汇总 TP/FP/FN/TN、系统介入率、漏检率，并独立展示原始标记分布与普通字段/表格单元格覆盖率。
- 规则版本更新为 3.6.0；无数据库迁移，系统指标随 EvaluationRun 的既有 JSON 快照持久化。

### 公式
- TP：字段错误且 needReview=1；FN：字段错误且 needReview=0。
- FP：字段正确（含双方空 Z）且 needReview=1；TN：字段正确且 needReview=0。
- 系统介入率=(TP+FP)/(TP+FP+FN+TN)。
- 系统漏检率=FN/(TP+FN)；系统误检率=FP/(FP+TN)；错误检出率=TP/(TP+FN)；告警准确率=TP/(TP+FP)。
- 所有分母为 0 时返回 null，前端显示 N/A。标记覆盖率=有效 0/1 标记数/候选比较单元数。

### 业务语义确认
- 用户已确认 `needReview` 为字段人工复核状态：true/1 表示需要人工复核，false/0 表示不需要人工复核。API 快照输出 `semantic_status=CONFIRMED`，前端及 HTML 报告展示已确认定义。
- 当前已观察到部分普通 fields 节点和旧式对象行未携带 needReview；这些候选单元会计入缺失标记数，但不进入 TP/FP/FN/TN。业务含义虽已确认，仍需在真实导入数据中核对各字段/单元格的标记覆盖情况；不能把标记缺失解释为 false。
- 当前仅按字段/单元格级标记计算；没有结构级行漏检标记时不将漏行/多行纳入系统 FN。
- 真实导入账票目前仍因分类映射未确认保持 UNKNOWN，尚未执行真实数据的系统介入指标验收。

### 本轮测试
- 新增 `tests/unit/test_system_review.py`：覆盖四格公式、缺失/null/非法标记排除、cell-array 标记、行关系与自定义列范围、结构性新增/删除行不虚构 FN。
- 追加 API 断言：评测响应和历史报告包含系统指标及已确认状态。
- 完整后端 Pytest：101 passed、1 skipped、1 warning（既有 Starlette/httpx 测试依赖弃用提示）。
- 前端 TypeScript 检查及 Vite build：本轮通过；仍有主 JS chunk 约 1.11 MB 的体积警告。
- Playwright E2E：7 passed，覆盖系统介入统计区块、按账票类型汇总、评测执行、离线报告及历史报告。
- 本轮首次 E2E 曾连接到旧版未重启的本地 API 进程，导致评测请求未完成；重启 API 加载最新代码后，专项与完整 E2E 均通过。

### 本地真实 RESULT JSON 标记覆盖抽查（2026-12-05）
- 当前 workspace/imports 有 1 份真实 RESULT JSON（另有 standard_fields.json 配置文件，不计入账票样本）。
- 抽查样本普通字段 13 个：needReview 缺失 13 个，原始标记覆盖率 0%。
- 抽查样本表格单元格 42 个：needReview=1 为 15 个，needReview=0 为 27 个；缺失/null/非法均为 0，原始标记覆盖率 100%。
- 该结果说明普通字段与表格单元格必须分开呈现覆盖率；不能把普通字段缺失值推断为 false。
- 当前样本只有 1 份，且账票分类映射/标准答案尚未完成真实数据验收，因此这只是本地样本结构抽查，不代表所有账票类型的总体情况。

## Phase 3.6 分析增强（2026-12-05）
- 新增账票类型横向对比，按系统介入率降序展示 TP/FP/FN/TN、介入率、漏检率及分维度标记覆盖率。
- 新增系统介入高发字段 TOP 10，按介入次数、漏检次数、介入率排序；不将有效标记为 0 的字段排入高发榜。
- 新增逐账票覆盖率预警，默认阈值 95%，分别检查总体、普通字段、表格单元格。预警类型为 DATA_COMPLETENESS，is_product_defect=false，不自动创建产品异常/缺陷。
- 预警展示有效/候选数量及 true/false/missing/null/invalid 分布；0 分母显示 N/A，不告警。
- 前端评测结果和离线 HTML 报告均展示类型对比、字段 TOP 10 和覆盖率预警。
- 本地 RESULT 数据盘点：workspace/imports 与 workspace/test-data 中同一份真实 RESULT JSON，以及其 ZIP 内副本 SHA256 一致，合计仅 1 份唯一真实 RESULT 样本；standard_fields.json 为字段配置，annotation_demo 下的 JSON 为演示数据，不纳入真实样本量。当前数据不足以开展多账票/多账票类型的真实横向效果验证。
- 本轮未新增真实样本，未修改任何真实 RESULT JSON；未访问客户 X 盘、未调用真实 IDP、未修改 A/B、未提交 Git。

### 分析增强回归结果
- 后端完整 Pytest：101 passed、1 skipped、1 warning（既有 Starlette/httpx 弃用提示）。
- 前端 TypeScript 检查及 Vite build：通过；主 JS chunk 约 1.12 MB，存在既有体积优化警告。
- Playwright E2E：7 passed，覆盖账票类型对比、字段 TOP 10、覆盖率预警及历史 HTML 报告。
- git diff --check：通过；未执行 Git 提交。

## Phase 3.6 统计可视化与 Excel 导出（2026-12-05）
- 评测结果页新增账票类型系统介入率/漏检率横向条形图，及系统介入高发字段 TOP 10 介入率/漏检率条形图。N/A 指标不绘制成 0%。
- 当前评测结果页和历史报告页均新增 Excel 导出入口。
- 新增 backend/app/modules/evaluation/excel_export.py，使用 Python 标准库生成 OOXML .xlsx，无须新增第三方依赖。
- 新增 GET /api/v1/reports/{run_id}/excel，只读取 EvaluationRun.summary_json/result_json 历史快照，不重新读取或修改 RESULT JSON、标准答案或当前标注数据。
- Excel 包含 6 个工作表：汇总、账票类型对比、字段TOP10、覆盖率预警、普通字段明细、表格列明细；百分比以数值格式保存，N/A 留空。
- API 测试验证 XLSX ZIP 结构、工作表名称、中文内容，并在后续修改标准答案后再次导出，对比历史快照工作表内容保持一致。
- E2E 覆盖评测页和历史报告页 Excel 下载。

### 本轮回归结果
- 后端完整 Pytest：101 passed、1 skipped、1 warning（既有 Starlette/httpx 测试依赖弃用提示）。
- 前端 TypeScript 检查及 Vite build：通过；主 JS chunk 约 1.12 MB，仍有体积优化警告。
- Playwright E2E：7 passed；覆盖当前评测结果页 Excel 下载、历史报告 Excel 下载、图表展示及既有流程。
- Excel API 测试：XLSX ZIP 结构正常，6 个工作表名称与中文字段可读；后续修改标注答案后重新导出，历史汇总和账票类型工作表内容保持一致。
- git diff --check：通过；未执行 Git 提交。
- 未访问客户 X 盘、未调用真实 IDP、未修改 A/B；未改动原始 RESULT JSON。
- Python compileall：通过（backend/app 与 tests）。


## Phase 3.7 历史评测对比与质量趋势（2026-12-05）

### 已实现
- 新增 backend/app/modules/evaluation/comparison.py：对比可比性校验、总体/行级/系统指标变化、普通字段/表格列变化、答案版本修订明细及趋势点构建。
- 新增 GET /api/v1/reports/compare：选择基线与目标历史报告，先校验比较条件；不兼容时返回明确原因，不生成精度升降结论。
- 新增 GET /api/v1/reports/{run_id}/trend：以某份历史报告为基准，只返回严格可比的历史评测版本，按生成时间排序并统计排除报告数量。
- 历史报告列表响应增加 scope 快照；前端历史报告页面增加双版本选择、对比结果、字段/表格列差异、答案版本修订明细和质量趋势图。
- 比较允许标准答案版本不同，但要求实际 RESULT JSON 路径/类型/哈希一致；因此可观察人工答案修订前后的评测质量变化。
- 不改变精度公式、needReview 语义和当前评测结果；规则版本保持 3.6.0。无新增数据库迁移。

### 严格可比边界
- 识别日期必须相同，不跨日期比较。
- 规则版本必须相同。
- 评测范围快照必须一致（bill_ids、bill_types、selection）。
- 候选账票集合、实际参与账票集合必须一致。
- 实际参与账票的源路径、账票类型、RESULT JSON SHA256 必须一致。
- 答案版本/答案哈希允许变化；这是本阶段对比的目标。
- 不可比时只返回阻断原因；不显示虚假的精度变化。系统介入率与标记覆盖率作为观察指标，不默认评价为越高越好。

### 本轮验证
- 新增 tests/unit/test_evaluation_comparison.py，覆盖同样本答案修订可比、跨日期/规则/范围/样本拒绝、原始 RESULT 哈希变化拒绝、趋势点快照读取。
- API 回归验证：同一账票修订标准答案后再次评测，版本对比成功并识别答案修订；趋势只包含两份兼容报告。
- 完整后端 Pytest：105 passed、1 skipped、1 warning（既有 Starlette/httpx 测试依赖弃用提示）。
- Python compileall：通过。
- 前端 TypeScript 检查及 Vite build：通过；主 JS chunk 约 1.13 MB，仍有体积优化警告。
- Playwright E2E：7 passed，覆盖两次同范围评测、历史版本对比、质量趋势和历史 Excel 下载。
- E2E 数据库保留了既有历史报告，因此趋势测试按“至少有可比版本”断言，不硬编码历史总数。
- 账票类型级精度对比直接从每张账票快照的 C/W/M/E/Z 计数汇总后计算，不平均账票百分比。
- 未新增数据库迁移；未访问客户 X 盘、未调用真实 IDP、未修改 A/B、未改动原始 RESULT JSON、未提交 Git。


## Phase 3.8 自动化质量分析与问题趋势管理（2026-12-05）

### 本阶段实现
- 新增 backend/app/modules/evaluation/quality_analysis.py：仅基于 EvaluationRun 不可变 summary/result 快照进行质量线索检测；不重新读取原始 RESULT JSON、标准答案或当前账票状态。
- 自动寻找同日期、同规则、同范围、同候选/实际账票集合、同原始 RESULT 哈希的最近历史报告作为基线；完全复用 Phase 3.7 comparison_reasons。无可比基线时只检查绝对阈值，不计算版本回归。
- 识别质量维度：普通字段有效精度、漏识别率、多识别率；表格列精度；表格漏行率、多行率；跨版本精度/漏识别/多识别/行级指标退化。
- 系统校验维度：needReview 字段/表格列系统漏检率、误检率、原始标记覆盖率。覆盖率不足归类 DATA_QUALITY，不自动判定系统缺陷。
- 数据质量维度：评测排除账票按排除原因形成待核查线索；不把排除样本直接解释为产品 Bug。
- 默认最小样本量 5；有效精度低于 85%、字段漏/多识别率达到 20%、系统漏检率达到 10%、系统误检率达到 20%、标记覆盖率低于 95%、表格漏/多行率达到 15%；跨版本精度下降 5pp 或错误率上升 5pp 触发回归线索。阈值是人工排查触发策略，不修改精度公式。
- 新增稳定 fingerprint 聚合，同一问题跨评测版本合并，quality_issue_observations 保存每个 run 的独立证据；重复分析同一 run 幂等，不重复累计。问题状态支持 OPEN/CONFIRMED/IN_PROGRESS/RESOLVED/IGNORED，附处理备注；已解决问题再次出现会重新打开。
- 新增 API：POST /api/v1/quality/analyze、GET /quality/overview、GET /quality/issues、GET /quality/issues/{id}、PUT /quality/issues/{id}、GET /quality/trend。
- 新增前端“质量分析”导航及页面：选择历史评测报告执行分析、问题列表筛选、详情证据、状态/备注处理、历史观测与按日期/类别趋势。

### 数据库
- 新增 Alembic 迁移 0012_quality_issues，增加 quality_issues 和 quality_issue_observations 两张表；历史 EvaluationRun 不修改。
- 升级前已通过 SQLite backup API 备份 workspace/database/platform.db 至 workspace/database/platform_pre_phase3_8_backup.db。
- 当前 Alembic revision：0012_quality_issues。

### 验证
- 新增 tests/api/test_quality_analysis.py：覆盖绝对阈值、跨版本基线退化、系统漏检、needReview 覆盖率数据质量线索、重复分析幂等、问题筛选/详情/状态更新/趋势及不存在报告。
- 专项 API 测试：3 passed。
- 完整后端 Pytest：108 passed、1 skipped、1 warning（既有 Starlette/httpx TestClient 弃用提示）。
- Python compileall：通过。
- 前端 vue-tsc + Vite build：通过；主 JS chunk 约 1.14 MB，存在既有大 chunk 优化警告。
- Playwright E2E：全量 8 passed（包含质量分析页面的端到端分析、问题列表、详情及证据展示）。
- 健康检查 phase 标记更新为 phase3_8_local。
- 未访问客户 X 盘、未调用真实 IDP、未修改 A/B、未改变精度公式/needReview 语义、未改写原始 RESULT JSON、未提交 Git。

### 当前限制与待后续确认
- 默认阈值是 Phase 3.8 首版策略，尚未通过多账票类型的大规模真实样本校准；样本量不足时不会自动给出结论。
- 问题状态/备注由人工维护；当前没有用户身份、负责人分派、处理 SLA、通知和状态变更审计事件。
- 系统指标依赖原始 RESULT 的 needReview 标记完整性；缺失覆盖率问题只能提示数据质量，不能凭空推断系统漏检。
- 质量问题是待分诊线索，不自动创建 RecognitionException 或判定研发 Bug。


## Phase 3.9 根因分析、账票证据关联与修复闭环（2026-12-05）

### 已实现
- 扩展质量问题根因分类：UNCLASSIFIED、MODEL_RECOGNITION、PROMPT_RULE、GROUND_TRUTH、SYSTEM_VALIDATION、DATA_QUALITY、SOURCE_DOCUMENT、DATA_PIPELINE、OTHER。根因由人工确认；质量阈值不会自动归因模型、Prompt 或系统缺陷。
- 新增根因说明和更新时间；每次根因分类修改写入追加式审计事件。
- 质量分析将问题 observation 与历史评测报告中的逐账票快照明细关联。支持普通字段 W/M/E、表格列错误计数、表格行结构错误、needReview 字段/单元格 TP/FP/FN 和标记缺失的关联。
- 账票关联保存历史 bill_id、stem、账票类型、源相对路径、识别日期、标准答案版本、RESULT/答案 SHA256、指标键和错误计数；不复制字段 actual/expected 原始值。
- 分析相同历史 run 时，即使 observation 已存在，也会幂等补齐此前缺失的账票链接，便于升级前历史问题迁移。
- 新增修复登记：MODEL_VERSION、PROMPT_VERSION、SYSTEM_RULE、GROUND_TRUTH_REVISION、DATA_PIPELINE、SOURCE_REPROCESS、OTHER。默认将问题最近一次发现的成功评测报告作为修复前基线，可显式选择同日期且包含目标维度的历史报告。
- 新增修复效果验证：修复后必须选择另一份更晚生成的成功评测报告；严格复用 Phase 3.7 comparison_reasons，不可比时保存 INCONCLUSIVE，不输出虚假精度变化。
- 验证比较目标指标是否达到原问题解除阈值；有效样本量不足（低于 5）、指标缺失、排除账票维度无法对齐时返回 INCONCLUSIVE。
- 验证同时运行全维度回归检查。目标问题改善但其他维度出现新回归时，结果为 FAILED，并返回回归问题代码、维度和指标变化。
- 修复验证状态：PENDING、VERIFIED、PARTIAL、FAILED、INCONCLUSIVE。VERIFIED 不自动关闭问题，仍需人工确认后更新为 RESOLVED。
- 新增审计事件：ISSUE_CREATED、STATUS_UPDATED、STATUS_REOPENED、ROOT_CAUSE_UPDATED、FIX_CREATED、FIX_VERIFIED。单机环境 actor 固定 LOCAL_USER，不伪造具体用户身份。
- 前端质量问题详情增加人工根因分类、受影响账票表格、修复登记、修复后报告选择、验证结果、其他维度回归列表及操作审计。
- 新增 API：
  - PUT /api/v1/quality/issues/{id}/root-cause
  - POST /api/v1/quality/issues/{id}/fixes
  - POST /api/v1/quality/issues/{id}/fixes/{fix_id}/verify

### 数据库
- 新增 Alembic 迁移 0013_quality_issue_closure。
- quality_issues 增加 root_cause、root_cause_note、root_cause_updated_at。
- 新增 quality_issue_bill_links、quality_issue_events、quality_issue_fixes 三张表。
- 迁移前备份：workspace/recovery/platform-db-20261205T1408-phase3_9.sqlite（SQLite backup API；约 1.03 MB）。
- 当前迁移版本：0013_quality_issue_closure。
- 迁移后数据库完整性检查：PRAGMA foreign_key_check 返回空；从迁移前备份恢复原有 49 条 EvaluationRun、7 条账票及 3 个数据集，再应用 0013；当前 49 条历史评测、账票和数据集均保留，质量问题/观测/账票关联/修复/审计表均为 0 条。E2E 期间产生的 12 条合成评测记录及其他测试数据已整体隔离到 workspace/recovery/platform-db-pre-restore-phase3_9-e2e.sqlite，不留在正式本地数据库。

### 测试与验收
- 扩展 tests/api/test_quality_analysis.py：覆盖账票关联、原始字段值不进入关联证据、根因人工分类及审计、修复记录、目标指标恢复、其他维度回归阻断、不可比报告无法判定、重复分析幂等补齐链接。
- Phase 3.9 专项 API 测试：7 passed；新增账票快照缺少 bill_id 时不创建伪造关联的边界测试。
- 完整后端 Pytest：112 passed、1 skipped、1 warning（既有 Starlette/httpx TestClient 弃用提示）。
- Python compileall：通过。
- 前端 vue-tsc + Vite build：通过；主 JS chunk 约 1.15 MB，仍存在既有大 chunk 体积警告。
- Playwright E2E：8 passed，包含质量分析页面的根因分类、修复记录展示和原有标注/评测流程；测试完成后恢复迁移前正式数据并重新应用 0013。
- 健康检查 phase：phase3_9_local。
- 未访问客户 X 盘、未调用真实 IDP、未修改 A/B、未改动原始 RESULT JSON/图片、未修改历史 EvaluationRun、未提交 Git。

### 已知边界
- 根因分类目前是人工填写，不包含自动模型归因或自动责任人分派。
- 账票关联依赖 EvaluationRun.result_json 内逐账票详情；若某历史快照缺少有效 bill_id 或对应细节，则不猜测、不补造关联。
- 评测排除问题目前没有完整源路径/哈希及逐字段指标；修复后候选/实际账票集合通常会变化，因此严格比较结果为 INCONCLUSIVE，不能将排除数量变化伪装成精度改善。
- 修复验证按已有精度指标和严格比较条件进行，不会直接修改原评测报告或自动把问题关闭。
