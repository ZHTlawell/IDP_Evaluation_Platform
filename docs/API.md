# API — 接口契约
版本 1.0（内部接口建议；外部参数待联调）

## 1. 通用约定
内部前缀 /api/v1，JSON UTF-8；成功返回 data，列表返回 items,total,page,page_size；错误返回 error.code,message,request_id，禁止泄露密钥和绝对客户路径。HTTP 400 参数错误、404 不存在、409 冲突/版本过期、422 结构校验失败、503 暂不可用；异步创建返回 202 和 task_id。分页默认 50，最大 200（建议）。日期 YYYY-MM-DD；文件访问仅通过受控 ID，不接受任意文件路径下载。

## 2. 内部接口
| 方法与路径（省略 /api/v1） | 请求 | 响应 data |
|---|---|---|
| POST /datasets | name,source_root | dataset_id |
| POST /datasets/{id}/scan | scope | task_id |
| GET /datasets/{id}/files | page,form,path | 文件列表及校验状态 |
| POST /recognition/tasks | dataset_id,recognition_date,source_file_ids 或 scope | task_id,duplicate_count |
| GET /recognition/tasks | date,status,page | 任务列表 |
| GET /recognition/tasks/{id} | — | 状态、阶段计数、失败项 |
| POST /recognition/tasks/{id}/pause | — | status |
| POST /recognition/tasks/{id}/resume | — | status |
| POST /recognition/items/{id}/retry | — | status,stage（禁止未知上传重试） |
| GET /bills | date,dataset_id,source_file_id,bill_type,annotation_state,page | 账票列表 |
| GET /bills/{id}/image | — | 图片流，正确 MIME |
| GET /bills/{id}/annotation | — | bill_id,version,fields,tables,annotation_state,editable |
| PUT /bills/{id}/answer | expected_version,field_edits,table_edits | version,annotation_state,sha256 |
| GET /bills/{id}/answer | — | 当前标准答案 JSON |
| GET /evaluation/fields | date,dataset_id,bill_type | 可选字段及表格列 |
| GET /evaluation/configs | page | 配置列表 |
| POST /evaluation/configs | name,scope | config_id |
| PUT /evaluation/configs/{id} | name,scope | config_id |
| POST /evaluation/tasks | config_id 或 scope | task_id |
| GET /evaluation/tasks/{id} | — | status,summary,report_id |
| GET /reports | date,page | 报告列表 |
| GET /reports/{id}/html | — | 离线 HTML |
| GET /exceptions | date,code,status,page | 异常列表 |
| GET /settings | — | 脱敏配置 |
| PUT /settings | 允许修改的配置 | 校验结果 |

## 3. 标注保存示例（内部 DTO，非 IDP JSON）
```json
{"expected_version":0,"field_edits":[{"field_key":"f1","value":"山田太郎"}],"table_edits":[{"table_key":"t1","op":"update","row_id":"R001","cells":{"c1":"100"}},{"table_key":"t1","op":"delete","row_id":"R002"},{"table_key":"t1","op":"insert","after_row_id":"R001","client_row_id":"N001","cells":{"c1":"200"}}]}
```
首次版本 0，成功后递增；允许空编辑直接确认。后端以当前 JSON 为基础应用操作，禁止未知字段/列、未分类、异常账票保存；原始行 ID 保持不变。客户端临时行 ID 与服务端稳定 ID 的映射在响应返回。保存失败不切换账票。

## 4. 评测范围示例
```json
{"dataset_id":"ds1","recognition_date":"2026-12-03","mode":"custom","bill_ids":["b1"],"bill_types":["HG02-001"],"fields_by_type":{"HG02-001":["f1","t1/c1"]}}
```
各筛选维度取交集；未提供维度表示不限制，显式空选择拒绝执行；全量模式选择全部符合条件的业务字段。配置引用需重新验证。仅同日已标注、无异常账票；零有效样本返回 N/A 并报告原因。

## 5. IDP 外部接口
| 方法 | 路径 | 约束 |
|---|---|---|
| POST | /ai/open/v1/idp/files/upload | multipart；sceneId、files；其他参数沿用已验证 A 配置；返回 batchNo；非幂等 |
| GET | /ai/open/v1/idp/batches/{batchNo}/cases | 按可靠 ID 关联；轮询 COMPLETED；分页/失败状态需验证 |
| POST | /ai/open/v1/idp/exports | RESULT + JSON；另一次 PREPROCESSED；具体 case 参数、图片 format、任务轮询和确认时机需验证 |
| GET | 服务端签名下载 URL | 不携带 Bearer；TLS 校验；校验 ZIP、大小、路径；过期恢复参考 A |

不将未经验证的导出确认路径或参数写成正式契约。真实请求样本脱敏后补入本文件。上传不确定不自动重试；GET/下载仅对可恢复错误有限退避重试，具体次数/超时配置化。21 点门禁在每次客户访问和新上传前执行。

## 6. 错误码
TIME_GUARD_BLOCKED、SOURCE_READ_ONLY、SOURCE_HASH_MISMATCH、DUPLICATE_RECOGNITION、UPLOAD_UNKNOWN、EXPORT_INCOMPLETE、ARTIFACT_MATCH_FAILED、CLASSIFIED_JSON_MISSING、JSON_SCHEMA_INVALID、TABLE_ZERO_ROWS、ROW_MAPPING_INVALID、ANSWER_VERSION_CONFLICT、ANSWER_SAVE_FAILED、EVALUATION_SCOPE_INVALID、REVIEW_DATA_UNAVAILABLE。异常需带阶段、关联 ID、可恢复性；不确定上传必须人工/服务端对账。
## 7. Phase 1 已实现接口（2026-12-03）
目前仅实现 GET /api/v1/health、GET /api/v1/overview、POST /api/v1/demo/jobs、GET /api/v1/demo/jobs/{job_id}。demo 仅写本地 SQLite 的 worker_jobs，Worker 只处理 demo_ping，不访问客户盘或 IDP。上方第 2 节其他业务接口均为**待实现契约**，不可作为已联通接口使用；完成状态参见 IMPLEMENTATION_STATUS.md。

## 8. Phase 2 本地模拟接口（2026-12-03）

已实现的接口（均限本地安全模拟）：

| 方法 | 路径 | 当前行为 |
| --- | --- | --- |
| POST | /api/v1/datasets/demo | 创建/返回内置合成 PNG 数据包，产物仅位于 C workspace/staging |
| GET | /api/v1/datasets | 返回本地数据包列表 |
| GET | /api/v1/datasets/{id}/reports?recognition_date=YYYY-MM-DD | 仅返回评测快照显式指定的 bill_ids 全部属于本测试集/对应日期的报告摘要；跨测试集与日期全量报告不归属本测试集。只读，可打开已有离线 HTML 报告。 |
| GET | /api/v1/datasets/{id}/overview | C 平台本地索引统计；按识别日期列出账票/标注/异常/明确 bill_ids 范围的报告数，未把仅按日期的报告归属某测试集；只读，不执行识别。 |
| GET | /api/v1/datasets/browse?path=相对目录 | 只读列出 staging/source_files 根目录或指定子目录的直接子目录和受支持文件名/大小；空 path 列根目录。拒绝绝对路径、路径穿越及 X 盘；不跟随符号链接/Junction；错误 422。不会读取文件内容或自动扫描。 |
| POST | /api/v1/datasets | 只登记 workspace/staging/source_files 已存在的相对子目录；已登记的规范化同路径拒绝重复登记（409） |
| POST | /api/v1/datasets/{id}/scan | 同步计算 SHA256 并入库；返回 total/new/unchanged/skipped/skipped_reasons/errors；不支持的扩展名记 skipped，链接/哈希冲突/越界导致整批回滚，不返回部分成功；无 task_id |
| GET | /api/v1/datasets/{id}/files?page=1&page_size=200 | SQL 层按相对路径和 ID 稳定排序、count + limit/offset 分页返回源文件；页大小 1–200，不全量加载后切片。 |
| GET | /api/v1/bills?dataset_id=UUID&recognition_date=YYYY-MM-DD | 可同时按测试集与识别日期过滤账票；UUID 格式校验失败返回422。 |
| POST | /api/v1/evaluation/tasks（dataset_id 可选） | 指定 dataset_id 时必须提交非空 bill_ids，且所有账票须属于该测试集及识别日期；拒绝跨测试集请求（422）；快照记录 dataset_id。未指定时兼容原有模式。 |
| GET | /api/v1/bills/summary?dataset_id=UUID&recognition_date=YYYY-MM-DD | 使用相同过滤条件统计账票标注状态与未关闭异常。 |
| POST | /api/v1/recognition/tasks | 仅支持 mode=MOCK；同日同源文件重复拒绝（409） |
| GET | /api/v1/recognition/tasks | 模拟任务列表 |
| GET | /api/v1/recognition/tasks/{id} | 模拟任务及各源文件状态 |
| GET | /api/v1/recognition/tasks/{id}/recovery | 只读查看该任务的上传及双导出本地回执状态、安全恢复建议；不调用外部 API、不自动重传，未知发送结果须人工核对。 |
| GET | /api/v1/recognition/integration-status | 返回禁用/待验证状态 |
| POST | /api/v1/recognition/mock-artifact-preview | 仅输入图片/JSON 文件名和显式分类元信息，校验 stem；不读取文件 |

**未实现**：真实上传、轮询、导出、下载、正式产物关联持久化和人工标注。任何 mode=LIVE 请求返回 HTTP 503。MOCK_COMPLETED 仅表示本地任务模拟结束，不代表 OCR 识别成功，也不产生正式 JSON/图片。详见 IMPLEMENTATION_STATUS_PHASE2.md。

## 9. Phase 2 IDP 适配器（2026-12-03，离线测试通过；真实请求禁用）

已实现：Python IDPOperations 可注入假传输模块，上传 POST 之前检查时区截止时间；结果不明进入 UPLOAD_UNKNOWN，不自动重试；GET cases 通过明确 batchNo 请求；RESULT/PREPROCESSED 请求体采用待验证接口适配器，在提供真实请求约定前抛 UnverifiedContract。RequestsTransport 维持 HTTPS/TLS 且签名 URL 下载不带 Bearer。此处是离线模拟，通过测试不等于真实 IDP 联调。

新建 `upload_batches`（上传意图/未知状态）及 `export_tasks`（同一案件 RESULT/PREPROCESSED 独立状态）的数据库表。状态更改属于业务服务骨架，当前未连入 Live API 路由或生产 Worker，不能自行开启。

脱敏真实导出请求/响应需重点核验：case 关联字段、contentType=PREPROCESSED 时 format、同步或异步确认返回值、ZIP 下载方式、签名 URL 有效期及失败状态。详细状态见 IMPLEMENTATION_STATUS_PHASE2_IDP.md。

## 10. 已确认的双导出接口契约（2026-12-03）

POST `/ai/open/v1/idp/exports`。请求 JSON：`{"caseNos":["CLAIM-..."],"contentType":"RESULT|PREPROCESSED","format":"JSON"}`。两类导出使用相同 body schema，仅 contentType 不同，且任务独立。

响应要求外层 `code=0`，data 包含 exportTaskId/status/downloadUrl/expireAt/cases。cases 每项包含 caseNo/exportStatus/failReason。适配器按请求 caseNos 与响应 caseNo 集合做严格一致性校验；expireAt 以 Unix 毫秒存储；downloadUrl 是短期签名凭证，只在内存中传递，禁止落日志和数据库。见 `docs/IMPLEMENTATION_STATUS_PHASE3.md`。

## 11. Phase 3 账票产物关联服务（内部模块，尚未开放 HTTP 路由）

实现模块：`app.modules.recognition.artifact_association`。

- `match_artifacts(recognition_date, source_relative_path, images, json_files, classifications)`：纯函数；输入均为导出解压后的 workspace 相对路径。classification 字典以账票文件名 stem（忽略大小写）为 key；value 为类型字符串表示已分类，显式 null 表示未分类，缺 key 表示 UNKNOWN。
- `persist_associations(db, item_id, workspace, result, is_mock=False)`：从 RecognitionItem/SourceFile 获取识别日期及原始源文件相对路径，将账票、产物相对路径、SHA256/size 和异常记录写入 C 数据库。is_mock 默认 false；仅合成测试调用应显式传 true。

关联主键为日期 + 源文件相对路径 + 处理后账票文件名 stem。PREPROCESSED 与 RESULT 两个 ZIP 内部目录可以不同；按唯一 stem 关联。相同 stem 出现多个图片或 JSON、分类缺失、分类账票缺 JSON、孤立 JSON、文件名不符合 `_Dn` / `_Dn_Pn` / `(n)`、文件不存在/越界/内容哈希变化均产生异常或阻止 ready。未分类只展示图片并标记无需标注。

本服务当前为后端模块级能力，尚未接入真实 IDP Worker、JSON 分类字段解析、标注列表 HTTP API 或前端；不得将此状态描述为真实端到端完成。

补充约束：关联键使用 `recognition_date + SourceFile.relative_path + processed filename stem`。ZIP 内部目录不参与业务键；两个 ZIP 可有不同内部目录，但同一 RecognitionItem 内相同 stem 出现多份图片或 JSON 时必须报歧义异常。持久化会检查日期/源路径与 RecognitionItem 一致，校验 workspace 路径及文件哈希，JSON 只做语法解析；真实业务 JSON Schema 与分类元数据字段待样本验证。

## 12. Phase 3.2 账票与标注 API（本地 C workspace）

所有路由均为 `/api/v1` 下的本地 API；不访问客户盘、不调用真实 IDP。

- `GET /bills`：支持 recognition_date、source_prefix、source_file、bill_type、annotation_state、classification_state、exception_only、q、page、page_size 筛选；分类账票排在未分类前。
- `GET /bills/summary`：按日期/源目录/源文件/账票类型返回总数、已标注、未标注、无需标注及存在 OPEN 异常的账票数。无需标注不进入完成率分母。
- `GET /bills/{bill_id}/annotation`：返回账票详情、图片访问地址、普通字段、原始表格结构和当前答案版本。已有标准答案优先；未分类仅返回图片与名称；未知分类/缺 JSON阻止编辑。
- `GET /bills/{bill_id}/artifacts/{artifact_id}/content`：只允许访问该账票已登记的 PREPROCESSED_IMAGE；路径必须位于 C workspace，无 symlink/junction，且 SHA256 与登记值一致。
- `PUT /bills/{bill_id}/annotation`：请求体为 `expected_version` 和 `values`；仅允许更新已存在普通字段的 value，不允许新增字段。使用乐观锁，返回答案版本、相对路径与 SHA256。
- `GET /exceptions`：按 OPEN/RESOLVED/ALL、识别日期、异常代码、关键词分页；可定位到账票。
- `POST /annotation/demo`：显式创建幂等合成演示账票（1 张已分类、1 张未分类），不访问客户数据，不调用外部接口。

普通字段 key 优先为 `id:{field.id}`，否则为 `name:{field.name}`；重复 key 拒绝编辑。表格字段本阶段只读展示，行编辑与映射留待后续。


## 12. Phase 3.3 表格行标注 API（本地 C 平台）

### 账票详情

GET /api/v1/bills/{bill_id}/annotation 的 tables 返回内部 DTO：

- table_key、tableName、columns
- rows[]：row_id、row_kind、cells
- deleted_rows[]：已删除原始行及其原始单元格
- editable、blocked_reason

原始 rowId 沿用 R001/R002；无 rowId 时使用内部 O000001/O000002。未保存的新行只在前端使用 client_row_id。

### 保存请求

PUT /api/v1/bills/{bill_id}/annotation 请求体示例：

    {
      "expected_version": 1,
      "values": {"id:f-001": "山田太郎"},
      "table_edits": [{
        "table_key": "table:0:明細",
        "rows": [
          {"row_id": "R001", "cells": {"金額": "150"}},
          {"client_row_id": "draft-uuid", "cells": {"診療日": "2026-12-03", "金額": "300"}}
        ]
      }]
    }

table_edits[].rows 是本次希望保留的完整活动行顺序：已有 row_id 表示保留/修改；client_row_id 表示新增；未出现在提交列表中的活动行视为删除。后端禁止未知 row_id、重复行、未知列和新增列。每张表每次保存只能提交一个快照。expected_version 同时保护普通字段和表格行变更。

响应包含 version、答案路径/哈希及 row_id_map（client_row_id → N001）。新行 ID 不写入标准答案 JSON；原始 rowId 保留。删除原始行记 DELETED，删除新增行记 CANCELLED；重复保存不复用 N 编号。

### 行操作历史

GET /api/v1/bills/{bill_id}/table-row-events 返回追加式行事件，按 annotation_version + event_order 排序。action 包含 UPDATED、INSERTED、DELETED、CANCELLED，并返回 before/after 快照。该接口用于审计和后续 AC-20 行级评测，不等同于已经实现评测引擎。

零行表格返回 editable=false、blocked_reason=TABLE_ZERO_ROWS，并登记 TABLE_ZERO_ROWS 异常；不会虚构列定义。


## 13. Phase 3.4 精度评测与历史报告 API（本地 C 平台）

### 创建评测

POST /api/v1/evaluation/tasks

请求：

    {
      "recognition_date": "2026-12-03",
      "bill_ids": ["<bill-uuid>"]
    }

bill_ids 可省略；省略时评测该日期全部账票。传入时仅评测所选账票，且所有 ID 必须属于该识别日期。当前实现默认纳入全部普通业务字段及全部表格列，不依赖 Punch/field_mapping。

仅纳入已分类、已就绪、已保存标准答案且无 OPEN 异常的账票。未分类、未标注、异常、产物缺失、JSON 哈希变化、行关系无效、零行表格分别计入排除原因；行关系/Schema 异常会写入 EVALUATION 阶段异常记录。零有效样本评测仍生成报告，精度显示 N/A。

响应 data 包含 run_id、status、recognition_date、summary、report_relative_path。summary 包含 C/W/M/E/Z 计数、有效/全部字段精度、普通字段分类型汇总、表格列分类型汇总、行检出率/漏行率/多行率/行完全正确率、账票完全正确率和排除原因。

### 查询评测与报告

- GET /api/v1/evaluation/tasks/{run_id}：返回范围、汇总、逐账票明细及快照。
- GET /api/v1/reports?recognition_date=YYYY-MM-DD&page=1&page_size=30：查询历史报告索引。
- GET /api/v1/reports/{run_id}/html：读取已生成的离线 HTML，不重新计算。

规则版本为 3.4.0。报告创建后保留当次答案内容、答案版本/哈希、原始 RESULT 哈希和行关系快照；后续答案修改不会影响旧报告。

当前 API 已支持按日期全量或指定账票评测；字段/表格列自定义选择与可保存评测配置尚未实现。

### 导入已导出的本地 ZIP（Phase 3.4.1）

POST `/api/v1/recognition/import-local-exports`

该接口仅接收已经位于 C 平台 `workspace` 内的文件相对路径，不访问客户源盘、不调用 IDP、不接受任意绝对路径。

请求示例：

```json
{
  "dataset_name": "CLAIM-20000101000001_REAL_IMPORT",
  "recognition_date": "2026-12-02",
  "source_file_path": "test-data/claim-20000101000001/original_source.png",
  "source_relative_path": "2026-11/企业微信截图_17960077373437.png",
  "preprocessed_zip_path": "test-data/claim-20000101000001/preprocessed_CLAIM-20000101000001_1000000000000000003.zip",
  "result_zip_path": "test-data/claim-20000101000001/processing_result_CLAIM-20000101000001_JSON_1000000000000000004.zip",
  "classifications": {}
}
```

`classifications` 参数为兼容旧请求保留，但必须为空；非空时返回校验错误。分类由 C 平台当前版本化分类配置自动解析 RESULT JSON 中的指定依据字段，并通过显式映射确定账票类型。

导入时校验源文件/ZIP 路径必须位于 workspace 且无 symlink/junction；ZIP 通过路径穿越、符号链接、重复成员、文件数量及解压总量检查。原 ZIP 不修改；解压到 `workspace/imports/{YYYY-MM-DD}/{task_id}/`。同一源文件同一日期重复导入返回 409。PREPROCESSED 与 RESULT 按同一识别项内文件名 stem 唯一关联，`standard_fields.json` 作为包级辅助文件跳过。导入后生成任务、账票、文件哈希引用及异常记录；分类未知的账票可查看图片，但不可标注/评测。

### RESULT JSON 表格行结构兼容（Phase 3.4.2）

标注详情接口 `GET /api/v1/bills/{bill_id}/annotation` 支持两种既有 RESULT JSON 表格行结构：

1. 旧式对象行：`table_fields: [{rowId, 列名: 值}]`。
2. IDP 单元格数组行：`table_fields: [[{name, value, confidence, needReview, ...}]]`。

对单元格数组行，列名来自每个 cell 的 `name`，可编辑业务值来自 `value`；同一表格各行必须具有一致且同序的列结构，cell name 必须唯一。详情 API 将两种输入统一映射为 `columns + rows[].cells`，前端不需要区分原始 JSON 行格式。

保存时只更新对应 cell 的 `value`，原有 confidence、llmConfidence、needReview、valueList、dictMatchInfo 等元数据保留。新增行沿用该表首行的 cell 结构，但 value 初始化为人工填写值，confidence/llmConfidence 置空、needReview 置 0、valueList/dictMatchInfo 置空；不会把旧行的识别结论复制到新行。原始 RESULT JSON 保持不变，标准答案 JSON 保持原始 cell-array 结构。

### 当前账票分类策略（2026-12-04）

本地导入的账票分类已切换为可扩展策略机制。当前启用 `RESULT_JSON_FIELD_MAPPING`：

1. 从每份 RESULT JSON 的 `fields[]` 中精确查找 `name == classification.field_name`，当前字段名为 `帳票ID`。
2. 读取该字段的 `value`，去除首尾空白后，按不区分大小写的键查询数据库当前版本化分类配置中的 mapping（首次初始化时从 `config/platform.yaml` 读取默认值）。
3. 映射值为非空字符串时，该字符串才是 C 平台 `bill_type`；映射值显式为 null 时表示经配置确认的无需标注；没有映射时保持 UNKNOWN。
4. 字段缺失、空值、重复、JSON 无效、字段值未映射分别记录异常。异常账票不进入标注/评测。
5. 原始 `帳票ID` 仍作为普通业务字段保留在 JSON 中；字段值不会直接作为 `bill_type`。

当前本地数据库配置映射表为空（`mapping: {}`），这是刻意保留的安全默认值。尚未拿到业务确认的“帳票ID 值 → C 平台账票类型”对照表，因此真实样本的 `HG02-001J` 会记录 `CLASSIFICATION_VALUE_UNMAPPED` 并保持 UNKNOWN，不会猜测映射。

后续第二种分类依据只在配置中预留 `SECOND_CLASSIFICATION_BASIS`，尚未实现。新增策略需实现同一解析结果契约，再由配置切换；不能绕过明确映射直接写入 bill_type。导入 API 不再接受请求体传入的 classifications 作为分类覆盖。

## 15. Phase 3.4.4 分类映射配置与已有账票重新分类

### 分类配置接口
- GET `/api/v1/classification/config`：读取当前分类策略、字段名、映射表及版本。
- PUT `/api/v1/classification/config`：创建新配置版本；请求必须包含 `expected_version`，并提交 `field_name`、`mapping`、`change_note`。版本冲突返回 409。
- mapping 的 key 是 RESULT JSON 分类依据字段值；value 为非空 C 平台 `bill_type` 时表示 CLASSIFIED；显式 null 表示 UNCLASSIFIED。缺失映射表示 UNKNOWN。字段值不得直接作为 bill_type。
- 配置以数据库不可变版本快照保存，不覆盖旧版本；首个版本从 platform.yaml 初始化。

### 重新分类接口
POST `/api/v1/classification/reclassify`：

    {
      "config_version": 2,
      "recognition_date": "2026-12-04",
      "dry_run": true
    }

- 必须通过 bill_ids 或 recognition_date 限定范围；不允许无范围全库执行。
- dry_run 默认 true，只返回预览，不写入账票和审计。
- 确认执行时 dry_run=false；校验配置版本、RESULT JSON/PREPROCESSED 文件存在且 SHA256 与登记一致，再从不可变 RESULT JSON 读取分类字段。
- 已标注账票（包括存在 BillAnnotation 记录的账票）自动跳过；不提供强制覆盖标注数据的参数。
- 不重新识别、不重新导入、不修改源 JSON、图片、ZIP、标准答案文件或历史 EvaluationRun/HTML 报告。
- 成功执行后更新账票分类状态、bill_type、配置版本、分类依据快照及时间；重新分类事件追加到 bill_classification_events。
- 原分类异常被解决后关闭；当前字段缺失/空值/未映射等情况记录新的分类异常。
- GET `/api/v1/bills/{bill_id}/classification-events` 查询单账票分类变更审计。

### 持久化
- `classification_config_versions`：版本化分类配置快照。
- `bills.classification_version/classification_basis_json/classified_at`：账票当前分类依据。
- `bill_classification_events`：旧/新分类、配置版本、依据字段和值、执行时间的追加式审计。

补充：`GET /api/v1/classification/config/versions?limit=30` 查询最近配置版本（最多 100 条），用于审计和核对历史映射。

## 16. Phase 3.5 评测字段目录与配置管理

### 字段目录
- `GET /api/v1/evaluation/fields?recognition_date=YYYY-MM-DD`
- 可重复传入 `bill_types`、`bill_ids` 限定目录范围。
- 仅从 C 本地已导入、CLASSIFIED、ready 的账票 RESULT JSON 构建目录；不会访问客户源盘或调用 IDP。
- 返回按账票类型分组的普通字段（稳定 field_key/name）及表格（table_key/table_name/columns）。
- 字段 key 优先使用 JSON 稳定 id；无 id 时使用 name 标识。表格 key 使用原 JSON table_list 的结构路径和名称。

### 评测配置
- `GET /api/v1/evaluation/configs`：查询已保存配置。
- `POST /api/v1/evaluation/configs`：创建配置，body 为 `{name, scope}`。
- `PUT /api/v1/evaluation/configs/{config_id}`：更新配置。
- `DELETE /api/v1/evaluation/configs/{config_id}`：删除配置。
- 配置范围允许 `recognition_date`、`bill_ids`、`bill_types`、`selection`；唯一名称，保存在 C 数据库。每次评测仍创建独立快照，不随配置后续修改而改变。

### 自定义字段评测
`POST /api/v1/evaluation/tasks` 在原参数基础上增加可选 `bill_types`、`selection`：
```json
{
  "recognition_date": "2026-12-04",
  "bill_types": ["HG02-001"],
  "selection": {
    "fields_by_type": {"HG02-001": ["id:field-001"]},
    "table_columns_by_type": {"HG02-001": {"table:0:明細": ["金額"]}}
  }
}
```
- 不传 selection 表示全部业务字段；传 selection 时只统计列出的普通字段和表格列。
- bill_ids 与 bill_types 可同时传入，按交集处理；日期仍是强制隔离条件。
- 字段选择 key 必须来自字段目录；未知字段、表格或列拒绝执行。
- 评测结果 scope 快照记录日期、账票、账票类型及字段选择；历史结果不依赖当前配置。
- 自定义字段范围下的账票完全正确率表示所选字段范围内的完全正确率，不应解释为全账票全字段精度。


## 17. Phase 3.6 系统介入指标（随评测任务返回并快照）

每次 `POST /api/v1/evaluation/tasks` 的 `data.summary` 新增 `system_review_metrics`：

```json
{
  "counts": {"TP": 0, "FP": 0, "FN": 0, "TN": 0},
  "valid_samples": 0,
  "candidate_samples": 0,
  "true_flag_count": 0,
  "false_flag_count": 0,
  "missing_flag_count": 0,
  "null_flag_count": 0,
  "invalid_flag_count": 0,
  "coverage": null,
  "system_intervention_rate": null,
  "miss_rate": null,
  "false_positive_rate": null,
  "error_detection_rate": null,
  "alert_precision": null,
  "flag_source": "needReview",
  "semantic_status": "CONFIRMED"
}
```

- 从 Actual 原始 RESULT JSON 读取字段/单元格 `needReview`，只接受 boolean 或整数 0/1；`true/1` 表示需要人工复核，`false/0` 表示不需要人工复核。
- 缺失/null 与非法类型分开计数，并排除四格分母；不将缺失值默认视为未触发。
- 仅对可按持久化行关系配对的 ACTIVE ORIGINAL 单元格计算；新增/删除行不伪造系统 FN。
- 指标与明细一并写入 EvaluationRun 的不可变 JSON 快照；离线 HTML 报告同步展示。
- summary 另返回 `system_review_field_metrics`（按普通字段）、`system_review_column_metrics`（按账票类型/表格/列）、`system_review_bill_type_metrics`（按账票类型汇总）和 `system_review_marker_distribution`（原始 RESULT 标记分布）。
- 原始标记分布分别统计 true、false、缺失、null、非法，并按普通字段/表格单元格拆分；覆盖率以原始 RESULT 中实际纳入范围的字段/单元格为分母。
- `semantic_status=CONFIRMED` 表示 `needReview=true/1` 为需要人工复核、`false/0` 为不需要人工复核；该定义已由用户确认。缺失/null/非法标记单独统计，不默认按 false 处理。详见 `docs/EVALUATION_RULES.md` 第 11 节。

### Phase 3.6 原始标记分布与账票类型汇总

评测 summary 新增 system_review_marker_distribution 和 system_review_bill_type_metrics。

- system_review_marker_distribution 对原始 RESULT JSON 中实际纳入范围的节点计数，不依赖标准答案是否已匹配；普通字段和表格单元格分别统计。
- candidate_count 是原始节点数；true_count/false_count 是明确的 1/0 或 true/false；missing_count 是不存在 needReview key；null_count 是 key 存在但值为 null；invalid_count 是其他类型。
- 原始标记覆盖率=(true_count + false_count) / candidate_count。自定义评测范围仅扫描所选字段/表格列。
- system_review_bill_type_metrics 按账票类型汇总可比较样本的 TP/FP/FN/TN 指标，并附带原始标记分布。两种统计口径不可混用。
- 所有原始分布和按账票类型汇总均随 EvaluationRun 的 JSON 快照保存。

### Phase 3.6 分析增强：账票类型对比、字段 TOP 与覆盖率预警

summary 新增：
- system_review_bill_type_metrics：按系统介入率降序的账票类型横向对比，包含 TP/FP/FN/TN、介入率、漏检率、普通字段/表格单元格标记覆盖率。
- system_review_field_rankings：系统介入高发字段 TOP 10，按介入次数、漏检次数、介入率排序；只纳入有有效标记且发生过介入或漏检的字段，避免将全缺失字段误排为高发字段。
- system_review_coverage_threshold：标记覆盖率预警阈值，当前默认 0.95（95%）。
- system_review_coverage_warnings：逐账票输出低覆盖率维度及 true/false/missing/null/invalid 数量。warning_type=DATA_COMPLETENESS，is_product_defect=false；它是数据完整性提示，不是产品缺陷，也不自动创建异常单。
- 覆盖率预警分别检查总体、普通字段、表格单元格；分母为 0 时 coverage=null，不触发低覆盖率预警。
- 上述结果随 EvaluationRun summary/result 快照固化，历史报告不会因后续配置变化而改变。

## 18. Phase 3.6 Excel 统计导出

- `GET /api/v1/reports/{run_id}/excel`：下载指定历史评测任务的系统介入分析 Excel 文件。
- 导出只读取 `EvaluationRun.summary_json` 与 `result_json` 快照，不重新读取 RESULT JSON、标准答案或当前标注数据。
- 工作表包括：汇总、账票类型对比、字段TOP10、覆盖率预警、普通字段明细、表格列明细。
- 百分比保留数值格式（Excel 百分比单元格），空分母/未定义指标留空，不写成 0%；计数保持整数，缺失/null/非法分布分别保留。
- 文件名：`IDP_system_review_{recognition_date}_{run_id前8位}.xlsx`。
- 不需要新增数据库表或迁移；历史任务只要快照存在即可导出。


## 19. Phase 3.7 历史评测对比与质量趋势

### 严格可比条件
历史版本对比仅使用 EvaluationRun 不可变快照，不重新读取 RESULT JSON、标准答案或当前数据库账票状态。两份报告必须同时满足：
- recognition_date 相同；不跨识别日期比较，遵守日期隔离规则。
- rule_version 相同；规则计算口径不一致时拒绝比较。
- 评测 scope 完全一致，包括 bill_ids、bill_types、selection（字段与表格列范围）。
- 候选账票集合与实际参与评测账票集合完全一致；有缺失账票身份、空有效样本时不建立可比关系。
- 每张实际参与账票的 source_relative_path、bill_type、RESULT JSON SHA256 完全一致。
- 标准答案版本允许不同，这是质量修订比较的目标；每张账票的答案版本、答案哈希及是否修订会单独返回。

任何一项不满足时，API 返回 `comparable=false` 和明确原因，不返回精度升降结论。系统介入率和标记覆盖率属于观察指标，不自动判定越高/越低越好。百分比变化以百分点（pp）表示。

### API
- `GET /api/v1/reports/compare?baseline_run_id={uuid}&target_run_id={uuid}`：比较两份历史评测快照。返回可比性、阻断原因、总体有效/全部精度、账票完全正确率、行级指标、系统介入指标、C/W/M/E/Z 与 TP/FP/FN/TN 计数变化，以及账票类型、普通字段/表格列变化和答案版本变化。
- `GET /api/v1/reports/{run_id}/trend`：以指定报告为基准，扫描历史报告并仅返回满足上述全部条件的版本，按生成时间升序输出趋势点；同时返回被排除的历史报告数量。
- `GET /api/v1/reports`：列表条目新增 scope 快照，供前端识别报告范围。

### 存储及规则版本
- 无新增数据库表或 Alembic 迁移；继续复用 EvaluationRun 的 scope_json、summary_json、result_json。
- Phase 3.7 只增加历史快照分析，不改变精度公式、needReview 语义或评测结果，因此评测规则版本继续保持 3.6.0。
- 趋势只对同一比较组生成；不将不同日期、不同样本、不同字段范围或不同规则版本的结果拼成一条趋势线。

## 20. Phase 3.8 自动化质量分析与问题追踪

### 分析原则
- 分析输入仅为 EvaluationRun 不可变快照；不重新读取 RESULT JSON、标准答案或当前账票状态，不改变原精度公式及 needReview 语义。
- 自动分析目标报告，并在同识别日期内寻找最近一份满足 Phase 3.7 全部严格可比条件的历史报告作为基线。无可比基线时仅检查绝对阈值，不计算跨版本回归。
- 低样本量指标不生成质量问题；默认最小样本量为 5。
- 质量线索不是产品 Bug 判定。识别质量、系统校验、数据质量分开分类；needReview 覆盖率不足只标记数据完整性问题，不自动归类为系统缺陷。
- 同类别、问题代码、维度类型及维度身份生成稳定 fingerprint；同一问题在多个评测版本出现时聚合为一条问题，并追加独立观测记录。相同 run 重复分析幂等，不重复累计出现次数。

### 默认发现阈值
- 普通字段/表格列有效精度低于 85%：有效样本至少 5。
- 普通字段/表格列漏识别率或多识别率达到 20%：有效样本至少 5。
- 相对基线有效精度下降至少 5 个百分点：目标和基线均至少 5 个有效样本。
- 相对基线漏识别率/多识别率/系统误检率上升至少 5 个百分点。
- 表格漏行率/多行率达到 15%，或相对基线上升至少 5 个百分点。
- needReview 系统漏检率达到 10%、系统误检率达到 20%：有效标记样本至少 5。
- needReview 原始标记覆盖率低于 95%：候选标记节点至少 5，归类为 DATA_QUALITY。
- 评测排除账票按排除原因形成数据质量线索；不将排除本身判定为产品缺陷。
- 阈值属于 Phase 3.8 默认排查策略，后续调整需更新策略文档和固定测试，不改变 Phase 3.6 精度公式。

### API
- POST /api/v1/quality/analyze：请求 run_id，对选定成功报告执行分析。返回基线是否可用、新增问题数、新增观测数、发现线索数及低样本跳过数。
- GET /api/v1/quality/overview：返回问题总数、各处理状态、类别和严重程度汇总。
- GET /api/v1/quality/issues?status=&category=&severity=&page=1&page_size=30：查询质量问题列表。
- GET /api/v1/quality/issues/{issue_id}：查询问题证据及跨评测版本的历史观测记录。
- PUT /api/v1/quality/issues/{issue_id}：更新处理状态和备注。状态为 OPEN、CONFIRMED、IN_PROGRESS、RESOLVED、IGNORED。
- GET /api/v1/quality/trend?limit=60：按识别日期和问题类别聚合观测次数、唯一问题数及严重程度分布。

### 数据表（迁移 0012）
- quality_issues：稳定 fingerprint、问题类别/代码、账票/字段/表格列维度、严重程度、处理状态、基线与当前指标、最新证据、出现次数、处理备注和时间。
- quality_issue_observations：每个问题每个评测 run 的不可变证据，唯一约束 (issue_id, run_id)；保存基线 run、指标值、变化量及证据快照。
- 历史 EvaluationRun 不被更新；问题状态与备注独立保存。问题重新出现时追加 observation；已解决问题再次出现会重新打开，已忽略问题保持忽略状态。


## 21. Phase 3.9 根因分析、账票证据关联与修复验证

### 根因分类（人工确认）
- PUT /api/v1/quality/issues/{issue_id}/root-cause
- 请求：root_cause、note。
- 可选根因：UNCLASSIFIED、MODEL_RECOGNITION、PROMPT_RULE、GROUND_TRUTH、SYSTEM_VALIDATION、DATA_QUALITY、SOURCE_DOCUMENT、DATA_PIPELINE、OTHER。
- 根因分类由测试/产品/研发结合原图、RESULT、标准答案、规则和系统配置人工确认；系统指标只提供线索，不自动认定模型、Prompt 或系统缺陷。
- 每次根因变更记录在 quality_issue_events，保留变更前后分类和说明。

### 受影响账票快照关联
- 质量分析在写入 observation 时，从对应 EvaluationRun.result_json 的逐账票评测详情派生质量问题与账票关联。
- 普通字段按 field_key + W/M/E 错误结果关联；表格列按 table_key/column + C/W/M/E 计数关联；表格行按 added/deleted 结构错误关联；系统复核字段/单元格按 needReview 的 TP/FP/FN 或标记缺失状态关联。
- 链接记录保存账票快照 ID、stem、账票类型、源相对路径、识别日期、答案版本、RESULT/答案哈希、指标键及错误计数。
- 不复制字段 actual/expected 原始值，不读取客户源盘，不回查当前账票数据；关联始终指向产生该问题的历史评测版本。
- 评测排除原因当前仅有排除清单，没有完整源路径/哈希及逐字段结果，因此不会伪造单张账票的字段错误关联；详情页会明确显示没有可定位明细。

### 修复记录
- POST /api/v1/quality/issues/{issue_id}/fixes
- 请求：fix_type、description、version_reference（可选）、baseline_run_id（可选）。
- 修复类型：MODEL_VERSION、PROMPT_VERSION、SYSTEM_RULE、GROUND_TRUTH_REVISION、DATA_PIPELINE、SOURCE_REPROCESS、OTHER。
- 默认修复前基线为问题最近一次出现的评测版本；可显式指定同一识别日期且成功的报告，但该报告必须包含目标指标维度。
- 新建修复记录只表示记录了变更，不代表已生效；初始状态 PENDING。

### 修复效果验证
- POST /api/v1/quality/issues/{issue_id}/fixes/{fix_id}/verify
- 请求：verification_run_id。
- 修复前/后报告必须 SUCCEEDED，且满足 Phase 3.7 的全部严格可比条件：同识别日期、同规则版本、同评测范围、同候选/实际账票集合、同源路径/类型/RESULT SHA256。
- 任何不可比原因会持久化为 INCONCLUSIVE，不输出精度改善结论。
- 有效样本至少 5 且目标指标存在时，比较修复前后指标方向、原问题阈值是否解除，并运行全维度回归检查。
- 结果状态：VERIFIED（目标问题达到解除阈值且未发现其他回归）、PARTIAL（有改善但未解除）、FAILED（未改善/恶化或引入其他维度回归）、INCONCLUSIVE（不可比、维度缺失或样本不足）。
- 修复验证不自动把质量问题标记为 RESOLVED；需人工确认后更新问题状态。
- 排除账票问题因修复后候选/实际账票集合通常变化，当前严格可比策略无法给出修复前后精度验证，会记录 INCONCLUSIVE；需重新纳入评测并按独立数据质量流程核查。

### 数据表（迁移 0013）
- quality_issues 增加 root_cause、root_cause_note、root_cause_updated_at。
- quality_issue_bill_links：保存每个问题在每个评测 run 中的受影响账票快照链接；唯一约束 issue_id + run_id + snapshot_bill_id。
- quality_issue_events：追加式根因分类、状态、问题重新打开、修复创建和修复验证审计记录；actor 固定 LOCAL_USER，不虚构操作者身份。
- quality_issue_fixes：每次独立修复尝试、修复前报告、版本引用、修复后报告、验证状态和前后指标快照。
- 历史 EvaluationRun、RESULT JSON、标准答案及 Phase 3.6 精度公式均不修改。

## Phase 9.1.1 — 本机 Windows 目录选择及扫描

| 方法与路径 | 请求/返回 | 安全限制 |
|---|---|---|
| POST /api/v1/datasets/pick-local-folder | 无请求体；data.path 为所选本机绝对路径，取消时为 null、cancelled=true | 仅本机环回访问及本机 Origin，Windows 交互式会话，禁止映射/UNC/X 盘作为数据源 |
| POST /api/v1/datasets | name、source_root、可选 source_kind：LOCAL_DIRECTORY 或 LOCAL_STAGING（默认） | LOCAL_DIRECTORY 为固定/可移动本机盘绝对目录；LOCAL_STAGING 为原暂存相对目录 |
| POST /api/v1/datasets/{id}/scan | 不变 | LOCAL_DIRECTORY 与 LOCAL_STAGING 均执行只读递归扫描；仅散列支持扩展名的文件；报错时事务回滚 |

不使用浏览器 webkitdirectory 的相对文件路径替代 Windows 本机绝对路径；跨机器远程访问本机选择功能不受支持。真实 IDP LIVE 调用仍然禁用。

## Phase 9.1.2 CUSTOMER_X 数据源与门禁

- POST /api/v1/datasets/pick-local-folder?allow_customer=true：在启动原生目录对话框前检查授权与客户时区截止时间，窗口生命周期不得越过 21:00；选择返回路径再检查。默认 false 为本地目录模式。
- POST /api/v1/datasets：source_kind=CUSTOMER_X，source_root 只能为 X: 绝对路径，无授权或截止时间已到返回 403。
- POST /api/v1/datasets/{id}/scan：CUSTOMER_X 只读递归扫描；逐文件、逐块与提交前重复校验；权限过期返回 403 并回滚。
- MOCK 创建任务会重新核验已登记文件 SHA256 和访问时间；LIVE 上传保持 503 未启用。
- config/platform.yaml 中 security.customer_source_enabled 默认为 false，用户验收 X 盘前须确保 OS 层面只读权限，时区或截止配置错误会拒绝访问。

## Phase 10 手动业务场景、账票类型与任务配置 API（2026-12-08）

前缀：`/api/v1/phase10`。配置来源仅为本地数据库，**不调用 IDP Scene 列表**。

| API | 说明 |
|---|---|
| GET /bill-types | 获取账票类型列表 |
| POST /bill-types | 新增账票类型，code 唯一 |
| PUT /bill-types/{code} | 修改名称/备注/状态，code 不变 |
| GET /environments | 列出 TEST/SAAS 环境（不返回密钥） |
| POST /environments | 新增环境地址及凭证环境变量名 |
| PUT /environments/{code} | 修改环境，code 不变 |
| GET /scenes | 列出业务场景、绑定账票类型和各环境 Scene ID |
| POST /scenes | 手动新增场景和绑定 |
| PUT /scenes/{scene_id} | 修改场景，新版本生效；历史任务草稿不变 |
| GET /drafts | 查询已保存、未执行的任务配置快照 |
| POST /drafts | 参数 dataset_id、recognition_date、scene_id、environment_code、可选 source_file_ids、batch_size(1–10)、concurrency(1–5)、case_aggregation、export_types；仅校验并保存，不发起任何上传 |

接口代码实现/限制见 `docs/IMPLEMENTATION_STATUS_PHASE10.md`。真实 LIVE API 尚未接入，原 Phase2 mode=LIVE 继续返回 503。


## Phase 12.11：HTTPS 系统 CA 兼容与连接测试

- `POST /api/v1/phase10/environments/{code}/test-connection`：从本机向已保存、已启用的 IDP 环境 URL 发起**不带 API Key 的 GET**，无请求体；不上传，不提交业务任务，不访问客户 X 盘。需启用真实 IDP API 运行开关且凭证存在才能创建和复用配置一致的传输层。
- 返回 `data`：`connected`（是否收到 HTTP 响应）、`http_status`（整数或 null）、`error_code`（安全分类代码或 null）、`duration_ms`、`tls_trust_mode`、`request_method="GET"`、`external_calls=1`。401/403 也表示 TLS 握手成功，但不表示业务凭证有效。失效环境返回 404，未授权真实 API 配置返回 409。
- TLS 信任策略通过本机 `config/platform.yaml` 的 `idp.tls_trust_mode` 控制（`certifi` / `windows` / `custom_ca`），独立 CA 通过 `idp.tls_ca_bundle` 选取绝对本地 PEM/CRT 文件。SAAS/生产不能关闭 HTTPS 证书校验，禁止 `verify=False`。
- 详见 `docs/PHASE1211_TLS.md`。

## Phase 12：一键识别客户 X 盘目录选择

- `POST /api/v1/datasets/pick-local-folder?allow_customer=true`：仅在用户明确选择客户 X 盘、获得授权且当前未到 21:00 截止时间时使用。默认调用不允许选择 X 盘；X 盘访问仍严格只读。
- `POST /api/v1/phase118/quick-start`：请求体增加可选 `source_kind`，取值 `LOCAL_DIRECTORY`（默认，兼容旧客户端）或 `CUSTOMER_X`。X 盘绝对路径必须显式指定 `CUSTOMER_X`；本地路径不能伪装为 X 盘。来源不匹配返回 409，未授权返回 403。
- X 盘创建识别任务仍执行授权校验、时区 21:00 截止限制、文件哈希校验、同日去重和未知上传禁止重试。该接口只创建本地任务，不在 HTTP 请求中上传。
- 详细排查、模拟验证与客户更新注意事项见 `docs/PHASE12_CUSTOMER_X_FIX.md`。


## Phase 13：本地结构化日志 API

- `GET /api/v1/system/logs`：只读、仅回环地址访问。查询参数：`module`、`level`、`task_id`、`batch_id`、`trace_id`、`bill_id`、`run_id`、`dataset_id`、`event`、`error_code`、`since`、`until`、`page`（默认 1）、`page_size`（默认 10、最多 50）。时间过滤必须含时区。返回 `data.items`、`data.total`、`data.page`、`data.page_size`、`data.truncated`，本机现有日志为空时返回空页。**total 为安全读取窗口内的结果数，不代表所有历史文件的完整数量**。
- `GET /api/v1/system/logs/export`：同样过滤条件，仅输出固定脱敏列 CSV，最多 1000 条；响应头 `X-Log-Export-Truncated` 提示截断，不输出异常原文/票据内容/密钥/路径/下载 URL。无数据库写入、无外部 API 调用。
- 前端入口 `/logs`；识别任务详情支持按 task_id 进入。每条异常最多显示六帧平台源码调用位置（文件相对路径、函数名、行号）。
- 与历史 `operation_logs`/任务状态并存，任何 `UPLOAD_UNKNOWN`、`REQUEST_UNKNOWN` 不允许因新日志查询而自动重试。
- 详细设计、配置、轮换与安全限制见 `docs/PHASE13_LOGGING.md`。

Phase 13 补充：`GET /api/v1/system/logs` 与 `/export` 均支持 `operation` 参数（平台路由固定函数名），并返回可选 `operation` 和 `process_id` 等脱敏定位字段；原始 URL/query 参数不会进入日志。

## Phase 12.13 导出下载地址兼容

`downloadUrl` 支持原有绝对 HTTP(S) 地址及以单个 `/` 开头的根相对路径。后者仅使用当前任务 API 环境的 scheme 和 authority 补全，不拼接 admin-api 前缀，不重新编码签名参数。拒绝协议相对地址、反斜杠、控制字符、片段和非法协议；下载继续执行原有 TLS/HTTP 白名单、无 Bearer、禁止重定向、ZIP 校验。历史 REQUEST_UNKNOWN 不自动重试。仅离线验证，不代表客户真实下载已验收。


## Phase 16 — 标准答案导出接口（本地已保存答案）

- POST /api/v1/annotation/exports/preview：互斥请求范围 `{"bill_id":"UUID"}` 或 `{"dataset_id":"UUID","folder_path":"相对目录"}`（空目录表示整个测试集）；返回 `data.name/eligible/total/skipped`，计数依据最新识别记录及已存答案索引，确认时再次读取实际文件并校验哈希。
- POST /api/v1/annotation/exports：相同范围，加 `json_format/excel/images/original` 四个布尔值（默认 true，前两者至少一项）。成功返回 application/zip，Content-Disposition 提供文件名；响应头 X-Exported-Count / X-Skipped-Count / X-Export-Has-Issues 表示实际结果，部分成功 ZIP 内包含导出明细.xlsx。
- 404：测试集/账票不存在；409：账票非最新、无有效可导出答案或识别记录冲突；422：范围或格式选择无效；503：本地导出 I/O 失败。ZIP 临时文件位于本地 workspace，正常响应结束删除。无需数据库迁移、外部网络调用或写回原始文件。

## Phase 18.1 置信度阈值模拟

新评测 summary.confidence_thresholds 为三档数组，每档含 threshold、samples、accepted、errors、missed、accepted_accuracy、intervention_rate、miss_rate。比率为 0 至 1，分母为零返回 null。快照 bills[].evaluation.system_review.details[].confidence 为原始识别分数或 null。旧快照允许缺少新增字段。
