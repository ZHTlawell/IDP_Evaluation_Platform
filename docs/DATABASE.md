# DATABASE — 数据库设计
版本 1.0（逻辑模型建议，迁移前评审）

## 1. 通用约束
SQLite WAL、foreign_keys=ON、busy_timeout；单机单 Worker 起步。主键 UUID 或整数统一选型；时间戳 UTC，识别日期按客户配置时区固定。路径存 workspace 相对路径；禁止将密钥、签名 URL 或客户全文写入日志。以下 id 均 PK，*_id 为 FK（除外部 ID）；状态使用枚举约束。禁止级联删除原始产物和历史报告。

## 2. 表结构
| 表 | 核心字段（类型/约束） | 索引/唯一约束 |
|---|---|---|
| datasets | id, name TEXT, source_root TEXT, created_at TEXT | name |
| source_files | id, dataset_id, relative_path TEXT, form TEXT, size INTEGER, sha256 TEXT, manifest_meta JSON | UNIQUE(dataset_id,relative_path) |
| recognition_tasks | id, dataset_id, recognition_date DATE, scope_json JSON, status TEXT, created_at, updated_at | date,status |
| recognition_items | id, task_id, source_file_id, recognition_date, scene_id TEXT, status, source_hash, error_code, attempt INTEGER | UNIQUE(source_file_id,recognition_date) |
| upload_batches | id, task_id, scene_id, batch_no TEXT nullable, status, request_fingerprint, created_at | batch_no, status |
| batch_items | batch_id, item_id, external_file_id TEXT nullable | UNIQUE(batch_id,item_id) |
| idp_cases | id, item_id, batch_id, case_no TEXT, status, response_meta JSON | UNIQUE(batch_id,case_no) |
| export_tasks | id, case_id, content_type TEXT, external_task_id TEXT, status, zip_path, sha256, attempt | case_id,content_type,status |
| bills | id, item_id, stem TEXT, bill_type TEXT nullable, classification_state, annotation_state, ready BOOLEAN | UNIQUE(item_id,stem) |
| bill_artifacts | id, bill_id, kind TEXT, relative_path, sha256, size | UNIQUE(bill_id,kind)（多页产物需联调后扩展） |
| standard_answers | id, bill_id, relative_path, sha256, version INTEGER, updated_at | UNIQUE(bill_id) |
| annotation_changes | id, answer_id, version, change_json, created_at | answer_id,version |
| table_row_mappings | id, answer_id, table_key, row_id, original_row_index nullable, answer_row_index nullable, state | UNIQUE(answer_id,table_key,row_id) |
| evaluation_configs | id, name, scope_json, rule_version, updated_at | name |
| evaluation_tasks | id, config_id nullable, recognition_date, config_snapshot JSON, rule_version, status, created_at | date,status |
| evaluation_inputs | id, evaluation_task_id, bill_id, answer_version, actual_hash, answer_hash, snapshot_path, mapping_hash | UNIQUE(evaluation_task_id,bill_id) |
| evaluation_details | id, evaluation_task_id, bill_id, field_key, table_key nullable, row_id nullable, actual_json, expected_json, outcome, review_flag nullable | task_id/bill_id/field_key（task_id 指 evaluation_task_id） |
| evaluation_summaries | id, evaluation_task_id, dimension, dimension_key, counts_json, metrics_json | UNIQUE(evaluation_task_id,dimension,dimension_key) |
| reports | id, evaluation_task_id, html_path, manifest_path, status, created_at | UNIQUE(evaluation_task_id) |
| exceptions | id, task_id nullable, item_id nullable, bill_id nullable, code, stage, message, status, created_at | status,code,bill_id |
| operation_logs | id, entity_type, entity_id, action, result, created_at | entity_type,entity_id |
| worker_jobs | id, job_type, entity_id, status, lease_owner, lease_until, attempt, next_run_at | status,next_run_at |
| write_intents | id, bill_id, expected_version, old_hash, new_hash, temp_path, mapping_snapshot JSON, status | bill_id,status |

## 3. 关系及状态
数据包 1:N 源文件；源文件 1:N 按日识别项；任务 1:N 识别项；批次通过 batch_items 关联识别项；识别项 1:N 案件与账票；账票 1:1 当前标准答案，1:N 行映射/产物；评测任务 1:N 输入快照、明细和汇总，1:1 报告。异常独立于标注状态。未标注/已标注/无需标注；分类状态 CLASSIFIED/UNCLASSIFIED/UNKNOWN，UNKNOWN 不能当未分类。
行映射状态 MATCHED（原始及答案位置均有）、DELETED（仅原始位置）、ADDED（仅答案位置）。删除新增行移除映射；再次保存维持原始行 ID。原始行及答案行在同表内分别唯一；保存时验证覆盖及位置连续性。

## 4. 事务及恢复
领取任务用短事务及条件更新；唯一约束阻止同日重复识别。上传前记录意图，响应后保存 batchNo；中断时未知状态待对账。答案保存校验 expected_version，记录意图及行映射，写临时文件并原子替换，再提交答案索引、行映射和标注状态；恢复时按旧/新哈希决定完成或回滚，无法判定登记异常并阻止评测。评测开始锁定一致的答案和行映射快照，报告生成后不可覆盖。备份使用 SQLite backup API 与一致的文件快照，不直接复制正在写入的 DB。
## 5. Phase 1 实施边界（2026-12-03）
初始迁移仅创建 worker_jobs、operation_logs 两张业务表及 Alembic 自身的 alembic_version 表，并启用 SQLite WAL。第 2 节其他业务数据表仍属于逻辑模型建议，尚未迁移、不得假设其已存在。实际版本及测试结果见 IMPLEMENTATION_STATUS.md。

## 6. Phase 2 已迁移表（2026-12-03）

迁移版本 0002_local_recognition 新建 datasets、source_files、recognition_tasks、recognition_items、bills、bill_artifacts、exceptions。原 0001_foundation 的 worker_jobs、operation_logs 继续保留。此子阶段识别任务仅为 MOCK；账票和产物表是为后续真实关联准备的结构，**目前不表示已完成真实 RESULT/PREPROCESSED 产物落库**。UNIQUE(source_file_id,recognition_date) 阻止同一源文件在同一天被重复调度。ZIP 下载、真实批次/case、导出任务和正式标注/评测表仍待后续迁移，完整逻辑模型见第 2 节。

## 7. Phase 2 外部接口状态表（2026-12-03）

迁移 0003_upload_intents 引入 upload_batches（task_id、scene_id、batch_no、status、fingerprint、时间戳）。0004_export_slots 引入 export_tasks（batch_id、case_no、content_type、status、external_task_id、zip_path、sha256、时间戳）。两个导出类型按 batch_id + case_no + content_type 唯一。上述表为离线接口适配/恢复基础设施，尚未自动调用真实 IDP。导出未获确认时不生成任何真实下载地址，不标记 ZIP 已完成。

## 8. Phase 3 账票产物关联（2026-12-03）

迁移 `0006_bill_artifact_files` 新增 `bill_artifact_files`，用于保存不可变的导出产物引用，字段为 id、bill_id、kind、workspace 相对路径、SHA256、size。kind 限定 `PREPROCESSED_IMAGE` / `RESULT_JSON`；支持一个账票关联多个图片文件；同一 kind+路径不能被不同账票重复占用。历史 `bill_artifacts` 表保留兼容，本阶段新的多文件关联写入 `bill_artifact_files`。

账票唯一范围由 `recognition_items` 体现：RecognitionItem 关联 source_file_id 和 recognition_date；Bill 通过 item_id + stem 唯一。因此完整业务标识为识别日期 + 源文件相对路径（由 SourceFile 提供）+ 处理后账票文件名 stem。不同日期、不同源路径不会跨范围匹配。

RESULT JSON 与 PREPROCESSED 图片在同一 RecognitionItem 范围内按文件名 stem 唯一匹配，允许两个 ZIP 内部目录不同；若同一 stem 出现多个图片或多个 JSON，则登记异常，不按目录/顺序猜测。classification_state 仅接受可信识别元数据：明确账票类型为 CLASSIFIED，明确 null 为 UNCLASSIFIED，缺失/非法为 UNKNOWN。UNKNOWN 不得被当作未分类。未分类账票 annotation_state=NOT_REQUIRED；分类账票缺 JSON或文件不完整时 ready=0 并生成异常。

新业务逻辑位于 `backend/app/modules/recognition/artifact_association.py`。该服务只引用 workspace 内文件，计算 SHA256/size，不修改原始 ZIP、图片或 JSON；重复执行幂等，文件内容哈希变化时保留原引用并登记异常。当前 classification 元数据提取路径仍待真实导出 JSON 样本确认；本服务不自行猜测 JSON 分类字段。

补充：`bill_artifact_files` 保存每个文件级引用，允许同一账票多个 PREPROCESSED_IMAGE 页面；关联服务在登记 RESULT_JSON 前执行 UTF-8 JSON 语法解析，业务 Schema 仍待真实样本核验。association result 在落库前必须与目标 RecognitionItem 的日期和 SourceFile.relative_path 完全一致。

## 9. Phase 3.2 标准答案索引（2026-12-03）

迁移 `0007_bill_annotations` 新增 `bill_annotations`，每张账票最多一条当前答案索引：bill_id、answer_relative_path、source_sha256、answer_sha256、version、saved_at。答案 JSON 本体独立写入 `workspace/standard_answers/{识别日期}/{源文件父目录}/{源文件名}/{账票文件名}.json`，不写入原始 RESULT JSON，也不在 JSON 中注入 C 内部元数据。

首次保存从 RESULT JSON 深拷贝；后续保存从当前答案 JSON 加载并覆盖指定字段 value。字段 key 优先使用稳定 id，否则使用字段 name；出现重复身份或请求不存在字段时拒绝保存。expected_version 做乐观锁；保存使用同目录临时文件、fsync、原子替换，数据库提交失败时尝试恢复原文件。读取/保存前校验 RESULT JSON 哈希；读取答案时校验答案哈希。原始 JSON 与 PREPROCESSED 文件均只读。

当前版本实现普通字段 value 编辑和当前答案版本索引；表格结构仅展示，表格行新增/删除、稳定 rowId 映射和变更历史未在 Phase 3.2 完成，需后续实现。该阶段未创建 annotation_changes / table_row_mappings 表。


## 10. Phase 3.3 表格行关系与操作历史（迁移 0008）

迁移 0008_table_row_relations 新增两张表：

- bill_table_row_relations：以 bill_id + table_key + row_key 唯一标识一行；保存 row_kind（ORIGINAL/ADDED）、原始 source_row_index/source_row_id/source_row_sha256、当前答案 answer_row_index/answer_row_sha256 和 status（ACTIVE/DELETED/CANCELLED）。
- bill_table_row_events：追加式操作记录，保存 table_key、row_key、action、annotation_version、event_order、before_json、after_json、created_at。一个答案版本内按 event_order 保留操作顺序。

行标识规则：

1. 原始 JSON 行存在 rowId 时，内部 row_key 沿用其值，例如 R001/R002；原始 rowId 不改写。
2. 原始行没有 rowId 时，按原始顺序分配内部 O000001/O000002；初始化映射时用行内容 SHA256 匹配，重复内容按出现次数稳定配对，不仅依赖答案当前下标。
3. 人工新增行分配 N001/N002；N 标识仅存在 C 内部关系表，不写入标准答案 JSON。
4. 删除原始行标记 DELETED，删除人工新增行标记 CANCELLED；两者均从标准答案 table_fields 移除。N 标识不会因删除而复用。
5. answer_row_index 只是当前 JSON 数组定位符；每次读取/保存均验证 answer_row_sha256，并验证原始行哈希和稳定 row_key。映射缺失、重复、覆盖不全或哈希不匹配时登记 ROW_MAPPING_INVALID 并阻止保存/评测。

表格键为 C 内部的 table:{table_list索引}:{tableName}。列定义来自原始 table_fields 行对象（排除内部 rowId）；不支持新增列。新增行按原始行列结构创建，未提供的单元格为空字符串。原始表格零行时登记 TABLE_ZERO_ROWS，不推断/虚构列。

标准答案文件仍仅保存原有 JSON Schema：table_list/table_fields 的行内容；关系和操作历史不注入 JSON。当前答案文件同名覆盖，版本递增；原始 RESULT JSON 与 PREPROCESSED 图片只读。

当前未实现 write-intent 崩溃恢复及完整历史答案文件快照；若文件原子替换后进程异常且数据库事务未提交，哈希校验会阻止继续编辑，需人工恢复。AC-20 的行级评测可消费上述关系，但评测计算/报告尚未实现。


## 11. Phase 3.4 评测快照（迁移 0009）

迁移 0009_evaluation_runs 新增 evaluation_runs，记录 run id、识别日期、状态、规则版本、评测范围快照、汇总 JSON、逐账票结果 JSON、离线 HTML 相对路径及生成时间。result_json 包含当次答案 JSON 内容快照、原始 RESULT JSON 路径/哈希、答案路径/哈希/版本、行关系快照和逐字段/逐行结果。历史报告只读取该快照，不在打开报告时重新评测。

报告文件保存于 workspace/reports/{YYYY-MM-DD}/evaluation_{run_id}.html；同一评测日期每次生成独立文件，不覆盖历史报告。

## 12. Phase 3.8 质量问题及观测（迁移 0012）

### quality_issues
持久化跨评测版本聚合的问题记录。fingerprint 唯一，由问题类别、问题代码、维度类型和维度身份稳定计算。维度字段可定位账票类型、普通字段、表格及列；记录 severity、status、description、baseline/latest run、指标值、证据快照、occurrence_count、处理备注及首次/最近发现时间。

状态：OPEN、CONFIRMED、IN_PROGRESS、RESOLVED、IGNORED。问题确认/解决状态与评测快照分离；评测结果本身保持不可变。

### quality_issue_observations
每次问题在一个评测 run 中出现时新增一条证据记录。唯一约束 (issue_id, run_id) 保证重复分析同一报告幂等。记录 baseline_run_id、observed_value、baseline_value、delta、evidence_json、created_at。外键仅引用质量问题和 EvaluationRun，不复制或修改源 RESULT/答案文件。

### 分析与安全边界
- 迁移 0012_quality_issues，基于现有 0011_evaluation_configs。
- 分析只消费 EvaluationRun.summary_json/result_json 快照；不对历史快照回写。
- Phase 3.7 的严格可比性函数用于选取基线；不同日期、规则、评测范围、样本或原始 RESULT 哈希不比较。
- 质量问题是人工分诊线索，不自动创建 RecognitionException，不自动判定产品 Bug。


## 13. Phase 3.9 质量问题根因与修复闭环（迁移 0013）

### quality_issues 扩展
新增：
- root_cause：人工确认的根因分类，默认 UNCLASSIFIED。
- root_cause_note：根因判断说明。
- root_cause_updated_at：最近一次根因分类更新时间。

允许根因：UNCLASSIFIED、MODEL_RECOGNITION、PROMPT_RULE、GROUND_TRUTH、SYSTEM_VALIDATION、DATA_QUALITY、SOURCE_DOCUMENT、DATA_PIPELINE、OTHER。禁止将自动指标推断直接写为已确认根因。

### quality_issue_bill_links
每个 issue/run/账票快照组合一条关联。保存 snapshot_bill_id（历史快照 ID，不依赖当前 Bill 外键）、bill_type、stem、source_relative_path、recognition_date、answer_version、RESULT/答案 SHA256、metric_key、error_count 和不含字段原始值的 outcome evidence。唯一约束 issue_id + run_id + snapshot_bill_id。

### quality_issue_events
追加式审计事件：ISSUE_CREATED、STATUS_UPDATED、ROOT_CAUSE_UPDATED、FIX_CREATED、FIX_VERIFIED。保存事件类型、操作来源标记、备注、前后状态/分类/验证摘要 JSON 和时间。当前单机无用户认证，actor 固定 LOCAL_USER，不伪造具体人员身份。

### quality_issue_fixes
每条修复尝试独立记录 fix_type、description、version_reference、baseline_run_id、verification_run_id、verification_status、metric_key、before_value、after_value、delta、comparison_json、created_at、verified_at。状态：PENDING、VERIFIED、PARTIAL、FAILED、INCONCLUSIVE。

### 不可变与比较约束
- 受影响账票链接仅从 EvaluationRun.result_json 的逐账票快照派生，不回查实时账票表；不保存 actual/expected 原始值。
- 修复前后验证严格调用 Phase 3.7 comparison_reasons；不可比时记录 INCONCLUSIVE，不能强行计算 delta。
- 目标指标样本量不足、指标缺失或排除账票等无法对齐的维度，均为 INCONCLUSIVE。
- 验证时还会检查目标指标之外的全维度回归；发现其他维度回归时不得标记 VERIFIED。
- VERIFIED 不自动关闭质量问题；由人工决定是否转 RESOLVED。
- 历史 EvaluationRun 和原始文件不更新、不覆盖。
