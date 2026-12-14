# Phase 10.10 整体集成测试与最终验收记录

日期：2026-12-08
范围：日本 IDP C 平台 Phase 10.1–10.9 **离线集成验收**，不代表真实 IDP 生产或客户 X 盘联调完成。

## 测试结果

- 后端命令：`$env:PYTHONPATH='backend'; .\\.venv\\Scripts\\python.exe -m pytest -q tests`
- 结果：**172 passed，4 skipped，1 warning**。警告为 Starlette/TestClient 的依赖弃用提示。
- 前端命令：`cd frontend; npm.cmd run build`，Vue TypeScript 检查与 Vite 构建通过；主 bundle >500kB 性能提示仍存在。
- 独立打包版浏览器测试：`scripts/test-isolated.ps1 -Packaged`，**32 passed**，运行独立本地 workspace、端口和 SQLite。
- 其中新增 `frontend/tests/e2e/phase10-offline.spec.ts`：通过页面保存配置、准备正式 API 任务、规划两批上传意图；两批均为 INTENT，无真实 IDP 请求。
- 本阶段没有改变数据库结构，Alembic 版本保持 **0019_phase10_imported_status**。

## 修复问题

1. **多批次提前完成**：此前一个批次入库后便会将整个任务状态改成 `EXPORTS_IMPORTED`。现按同一任务全部 `upload_batches` 和 `recognition_items` 聚合；仍有待上传/待导入/异常的批次时不标记整项任务完成。遇到 `UPLOAD_UNKNOWN` 优先保留未知状态，遇到待人工确认则保留 BLOCKED。
2. **跨案件导出混关联**：同一批次不同 `caseNo` 下具有相同处理文件 stem 的图片/JSON 可能被误配。现保留每份文件的案件归属；相同 stem 出现在多个案件时记录 `CROSS_CASE_ARTIFACT_MISMATCH` 并拒绝为它们生成账票关联，等待人工核对。
3. **导入测试依赖源文件列表顺序**：改为依据上传批次自身源文件清单定位合成文件，测试不依赖查询列表排序。
4. **完整模拟闭环**：新增 `tests/api/test_phase10_acceptance.py`，验证双批次通过注入式上传、案件轮询、每批双类型 ZIP 导出、归档验证、账票关联入库；两批全部完成才能变为 `EXPORTS_IMPORTED`，重复导入不新增任务、账票或标准答案。

## 业务边界核查

- 客户 X 盘未访问，未修改客户文件或历史标准答案；模拟数据只在本机临时/隔离工作区写入。
- 真实 IDP 开关始终关闭；未发送新上传 POST、案件查询 GET、导出 POST 或签名下载请求。
- 上传和导出结果未知时不得盲重试；签名下载 URL 不应落数据库或日志。
- 仅带回本地已验证的 PREPROCESSED 与 VERIFICATION_RESULTS ZIP；源文件同日唯一性、原图片/JSON 字节不可变、账票分类沿用配置的 帳票ID 映射。
- 不根据 ZIP 顺序或案件顺序推测源文件归属；模糊匹配必须转异常待人工核对。

## 尚未完成（不能视为通过）

- **真实 IDP 联调**：凭证、Scene ID、上传/案件轮询/导出契约及签名下载 URL 的真实响应尚未验证。
- **真实 Worker 自动编排与并发**：Phase 10 公共 Web API 仍以任务规划及本地已验证产物导入为主；模拟执行只通过显式注入适配器触发，未部署真实生产 Worker。
- **真实客户样本覆盖**：多案件多源文件、不同命名、分割及未分类账票的实际归属及配置仍需受控客户样本验证。
- **客户盘权限和时间门禁**：X 盘操作系统层只读权限、21:00 跨时段场景须在获授权环境进行现场验收；不能用本机合成测试代替。
- **交互与产品人工验收**：本次浏览器脚本已验证关键路径，仍需用户检查真实业务数据下的可用性和导入异常处理体验。

结论：Phase 10.10 **本地离线模拟集成验收通过**；真实 IDP / 客户生产链路 **未验收，禁止宣称上线就绪**。无自动 Git 提交、推送或部署。
