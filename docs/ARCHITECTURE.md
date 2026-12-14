# ARCHITECTURE — 技术架构
版本 1.0（建议设计，待联调）

## 1. 技术栈与部署
Vue 3 + TypeScript + Vite + Element Plus + Pinia；FastAPI + SQLAlchemy + Alembic + Requests；SQLite WAL；独立 Python Worker；Jinja2 离线 HTML；Pytest、Playwright。单机 Windows 优先，前端构建后由后端同源提供，默认仅监听 127.0.0.1；多人远程访问、权限分配不在本期。无需 Redis/Celery。客户机器安装权限、Python/Node 版本及离线依赖需验证。

## 2. 目录结构
```text
IDP_Evaluation_Platform/
  AGENTS.md
  docs/{PRD,ARCHITECTURE,DATABASE,API,EVALUATION_RULES}.md
  frontend/src/
    api/ components/ views/ stores/ router/ types/ utils/
  backend/
    app/
      main.py
      api/ core/ models/ schemas/ repositories/
      integrations/idp/
      modules/
        data_source/ recognition/ bill/ annotation/
        evaluation/ report/ exception/
      workers/ templates/reports/
    migrations/ requirements.txt
  config/{platform.yaml,scene_mapping.json,evaluation_defaults.json}
  workspace/{database,staging,datasets,reports,logs,recovery}/
  tests/{unit,integration,api,e2e,fixtures}/
  scripts/{setup,start,stop,backup}.ps1
  .env.example
  .gitignore
  README.md
```
## 3. 模块职责
| 模块 | 职责及建议文件 |
|---|---|
| data_source | source_scanner、document_loader、manifest_loader、file_validator、staging_manager、time_guard；CSV 关联、SHA256、只读及时间门禁 |
| integrations/idp | client、auth、upload_api、cases_api、export_api、download_client、response_parser；统一认证/TLS/超时 |
| recognition | task_builder、scene_router、upload_manager、cases_manager、polling_manager、export_manager、archive_extractor、result_matcher、recovery_manager |
| bill | bill_identity、bill_matcher、image_service、json_reader、bill_schema_parser；唯一关联与展示 |
| annotation | answer_loader、answer_writer、field_editor、table_editor、row_identity、schema_validator、change_tracker |
| evaluation | scope_selector、sample_matcher、field_matcher、table_matcher、normalizer、blank_policy、accuracy_calculator、intervention_calculator、result_aggregator |
| report | report_snapshot、report_builder、html_renderer；仅消费已计算结果 |
| exception | 异常分类、定位、处置及审计 |
| workers | 持久队列、租约、心跳、恢复、并发控制 |

## 4. 数据流与任务恢复
扫描→本地暂存→按 Scene 分批上传→持久化 batchNo→轮询案件→分别导出 RESULT JSON 与 PREPROCESSED→下载安全解压→唯一关联→可标注。每张账票就绪即开放标注。未分类仅图片；已分类缺 JSON 为异常。两个导出任务独立保存状态，完成确认时机待接口验证。
任务状态 PENDING/VALIDATING/UPLOADING/UPLOAD_UNKNOWN/UPLOADED/PROCESSING/POLL_TIMEOUT/EXPORTING/MATCHING/READY/FAILED/PAUSED/EXCEPTION。任务总状态从子项汇总。Worker 原子领取任务、租约到期后按持久化阶段恢复；上传阶段失联不得重传。暂停只停止新调度，不撤销远端任务。网络请求不占用数据库长事务。

## 5. 存储与一致性
workspace/datasets/<dataset_id>/<YYYY-MM-DD>/<source_relative_path>/ 下分别存 exports、raw_json、preprocessed、standard_answers；路径冲突拒绝覆盖。业务键含数据包命名空间、日期、原文件相对路径、导出账票 stem。原始产物不可变；答案同名更新。文件与 DB 非同一事务：采用写入意图日志、临时文件、原子替换、哈希核对、DB 提交及启动恢复；失败不得报成功。答案保存使用版本号防止陈旧覆盖。报告保存 config_snapshot、input_manifest、answer_snapshots、row_mapping_snapshot、result.json、index.html；生成完毕才发布。

## 6. 前端页面
工作台、识别任务、标注中心、精度评测、历史报告、异常中心、设置。标注中心顶部账票标签（未分类置后），左侧缩放/旋转/全屏图片，右侧普通字段及表格页签；dirty 状态切换三选项。表格行 ID 不随位置变化。任务轮询可采用定时 GET；不依赖 WebSocket。

## 7. 开发顺序与验收
1. 基础工程、配置、DB、日志及安全路径测试。
2. 单份真实账票识别及双导出联调（需授权），再扩展批量及恢复。
3. 标注闭环、行关联、保存故障注入测试。
4. 评测引擎固定 fixture，验证全部公式及边界。
5. HTML 报告、快照、历史与异常定位。
6. 端到端、客户环境门禁、部署及备份恢复验收。

## 8. 待验证
PREPROCESSED 请求/响应、双导出确认时机、真实 JSON 路径及稳定字段 ID、分类判定来源、零行结构、needReview/triggerRules 语义、实际命名冲突、客户时区及恢复窗口。跨日期只隔离，不实现跨日期匹配。A/B 借鉴矩阵见 PRD 附录 A。