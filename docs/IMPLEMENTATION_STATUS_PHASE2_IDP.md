# Phase 2 下一步：IDP 外部接口适配与双导出状态骨架

日期：2026-12-03
状态：离线模拟/接口契约待验证（**不是正式 IDP 联调完成**）

## 本次实际实现

- `backend/app/integrations/idp/transport.py`：可注入 Requests 传输，连接/读取超时配置，verify=True 或 CA bundle；签名 HTTPS ZIP 下载不带 Bearer、禁止重定向、流式哈希、大小限制。
- `backend/app/integrations/idp/contracts.py`：校验上传 batchNo、案件列表基础结构；RESULT 与 PREPROCESSED 作为不同类型；导出请求体和确认响应保留待验证，不随意填猜测字段。
- `backend/app/integrations/idp/operations.py`：注入 transport，上传前校验 21 点时间门禁；POST 上传非幂等，超时/不确定响应一律抛 UPLOAD_UNKNOWN；GET cases 只按可靠 batchNo 查询，不从顺序推断文件所属；两种导出使用可替换请求契约适配器，未验证时拒绝网络请求。
- `backend/app/integrations/idp/client.py`：C 平台真实网络入口仍强制禁止；单改平台开关无法直接执行真实请求。
- `backend/app/modules/recognition/upload_state.py`：上传意图/发送中/未知/成功状态，未知或已上传禁止自动重发。
- `backend/app/modules/recognition/export_state.py`：RESULT 与 PREPROCESSED 独立任务槽，未确认的导出请求记录 UNKNOWN，不伪造 exportTaskId 或完成状态。
- `backend/app/modules/recognition/archive_extractor.py`：进一步限定安全解压，ZIP 源和目标位于 C 本地工作区、阻断路径穿越和 Windows ADS、限定解压大小、防同名覆盖。
- 迁移 `0003_upload_intents` 和 `0004_export_slots`：新建 upload_batches/export_tasks 两张表。
- `tests/unit/test_idp_adapter.py`、`test_export_state.py`、`test_archive_security.py`：纯内存模拟测试，不使用客户数据/真实 IDP。

## 未完成且不可以假设完成

- 未接入真实 IDP API，也未进行真实上传/轮询/导出。
- 需要对照**脱敏真实请求/响应**明确 PREPROCESSED `/exports` 请求参数、format、ZIP 路径、下载形式和异步确认时间点。
- RESULT JSON 字段结构、文件与案件的可靠标识关联及签名 URL 续期方式仍待核实。
- 当前只建立导出任务状态表，未有真实出参就不将 zip_path/sha256 标为已完成。
- upload_batches 尚未与生产 Worker 形成自动调度链路；上传意图到网络调用的异常恢复需要后续用本地 stub server + 故障注入强化。
- 客户 X 盘读/写、21 点之后访问和真实 API 上传未被触发；A/B 模块未更改。
- 按仓库约束不提交、不推送 Git。

## 验收与后续

在 backend 目录执行 `..\.venv\Scripts\python.exe -m pytest -c pytest.ini -q`；执行 `..\.venv\Scripts\python.exe -m alembic current` 验证迁移。
下一步先获得脱敏真实 IDP 外部接口请求/响应样例并完成 TV-01 等核验，再实现合规的单文件联调。签名下载必须保持 TLS 校验，不能把 API Key 写入代码或日志。
