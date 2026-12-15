# 客户 Windows 环境部署操作手册（Phase 12.9）
状态：开发机部署脚本已通过隔离验收；真实客户环境发布、升级及 X 盘授权检查仍需批准后验收。

## 1. 安装前检查
使用获准的普通 Windows 用户和本地可写目录（例如 C:\IDP\IDP_Evaluation_Platform）。不得安装到 X 盘或同步至未经授权的云盘。确认磁盘空间足以容纳依赖、原始产物及备份。
在 PowerShell 分别执行：
```powershell
git --version
py -3.13 --version
node --version
npm.cmd --version
```
要求 Python 3.13.x、Node.js 24.x、Git HTTPS 可用。缺少运行时或企业策略阻止安装时联系管理员；不得绕过执行策略或关闭 TLS 校验。Node 仅用于安装和构建。

## 2. 获取代码
旧 IDP_Evaluation 仓库不是本平台。待独立私有仓库完成审核并发布后，从获准的 HTTPS URL 克隆，检出经批准的版本。不要使用未经确认的 main 最新提交。不得将客户票据、答案、凭证、日志或数据库上传 GitHub。独立私有仓库已创建（ZHTlawell/IDP_Evaluation_Platform）；修复代码目前尚未提交/推送，且尚未确定可供客户更新的正式发布版本。

## 3. 首次安装
在项目根目录执行：
```powershell
powershell -NoProfile -File .\scripts\check-environment.ps1
powershell -NoProfile -File .\scripts\check-environment.ps1 -CheckNetwork
.\install.bat
```
网络检查仅验证 TCP 443，不证明 TLS 或依赖下载可用。安装使用锁文件，创建 .venv、构建 frontend/dist、初始化 SQLite。成功标志 SETUP_OK。已有数据库时停止，不得删除数据库以绕过保护。
受限网络可使用预先审核的本地 wheelhouse 和 npm 缓存：
```powershell
powershell -NoProfile -File .\scripts\setup.ps1 -Offline -Wheelhouse C:\IDP\wheelhouse -NpmCache C:\IDP\npm-cache
```
干净在线安装已在开发机的独立临时工程中验证。完整离线缓存的安装仍需另行验证。运行环境未安装时，须先获得 IT 批准；可通过 `install.bat -InstallTools` 显式选择当前用户级 winget 安装（不会自动修改执行策略）。

## 4. 本地配置与启动
首次安装从 config/platform.example.yaml 生成 config/platform.yaml。默认 customer_source_enabled=false、idp_api_enabled=false、verify_tls=true，示例 URL 不可用于真实请求。先保持关闭。
双击 start.bat，再运行 health_check.bat。浏览 http://127.0.0.1:8000 。API 健康地址 /api/v1/health。仅监听本机，不对外开放端口。
正式联调前由授权人员确认环境 URL、TLS、客户时区、21:00 门禁、业务场景与账票映射。在设置页面录入本机 API Key；不得复制其他 Windows 用户的 DPAPI 凭证。真实 API 开关变更需要受控重启。具体安全启用流程待 Phase 12.7 验收。

## 5. 日常业务操作
先使用获准的本地脱敏样本。设置业务场景 ID 与账票映射；在识别任务页选择目录、环境、场景及日期，确认后创建任务。默认案件集约开启，最大在途 5，默认 WAITING 超时 30 秒。查看任务进度、异常及导出状态；完成后进入账票标注保存标准答案，再选择评测范围生成报告。不得将未知上传或未知导出直接重试。中断 GET 仅在页面提供安全恢复且后端校验通过时恢复到暂停，核对后继续。
X 盘只读，任何时间禁止写入、删除、修改；客户时区 21:00 起禁止访问 X 盘和新上传。已上传任务仅按批准规则继续轮询及导出。所有产物保存在本地 workspace。

## 6. 停止与备份
先暂停任务并确认无在途外部请求，再运行 stop.bat。核对 API、普通 Worker、LIVE Worker 均已退出。restart.bat 不是强制恢复工具。
停机后在根目录执行：
```powershell
powershell -NoProfile -File .\scripts\backup.ps1
powershell -NoProfile -File .\scripts\backup.ps1 -Verify '实际快照目录'
powershell -NoProfile -File .\scripts\backup.ps1 -Verify '实际快照目录' -RestoreTo '全新且不存在的本地目录'
```
快照位于 workspace/recovery/snapshots。恢复验证不覆盖现有工作区；配置和凭证须按授权另行保管，不假定快照包含它们。禁止在运行中备份或把快照上传外部。

## 7. 依赖修复、更新及回滚
`repair.bat`：停止并核实服务已退出后重新安装锁定的 Python/npm 依赖和构建前端，不修改业务数据库。
`update.bat -DryRun`：只进行更新前置检查，不拉取、不安装、不迁移。通过预检后，`update.bat` 执行快进更新、提前备份、依赖构建和 Alembic 迁移。要求独立私有 C 平台 Git 仓库、干净 main、停机及可用备份；有未知在途外部请求时必须人工对账。
`install.bat` 仅用于首次安装，不得重复执行以覆盖已有数据库。客户电脑先前本地修改的 `scripts/preflight.ps1` 可能导致 Git 拒绝更新，必须审查并保留该修改，不得直接 `git reset --hard`。
开发机上已验证隔离备份、服务生命周期及更新的安全拒绝；**尚未在有可发布提交的客户仓库上执行真实 Git 快进更新及迁移**。正式更新需要版本批准和现场备份恢复演练。失败时保留现场，按快照/历史版本人工恢复，禁止盲目覆盖业务数据库。详细见 `docs/PHASE12_DEPLOYMENT_SCRIPTS.md`。

## 8. HTTPS 信任模式与连接检测（Phase 12.11）

客户 Windows 电脑如出现 Python `CERTIFICATE_VERIFY_FAILED` 而 PowerShell HTTPS 请求正常，先确认企业 CA 链已由 IT 信任。正式版本支持在本机 `config/platform.yaml` 设置 `idp.tls_trust_mode: windows`，保留证书验证并通过 Windows 系统证书库进行 TLS 校验。也支持经客户授权的本地 `custom_ca` PEM/CRT 文件；不要使用 `verify=False`。在网页 API 环境列表点击“测试连接”，只执行未认证 GET，不会上传或使用 API Key。客户真实环境此功能尚待发布后验证；具体操作见 `docs/PHASE1211_TLS.md`。

## 9. 统一运行日志（Phase 13）

升级并启动正式版本后，可以从平台左侧“运行日志”或识别任务详情的关联链接进行排查，按任务 ID、批次 ID、异常代码和时间筛选。新的脱敏事件位于本地 `workspace/logs/events/events-*.jsonl`；此前历史 `backend.log` 仅用于旧版本排查，不自动迁移到新查询接口。默认滚动 20 MB、保留 30 天，可配置。只允许本机回环访问日志接口，不开放远程浏览器访问；所有部署、升级须按既有停机、备份和人工远端对账流程，详见 `docs/PHASE13_LOGGING.md`。

## 10. 故障排查
| 现象 | 处理 |
|---|---|
| Git HTTPS / TLS 失败 | 检查企业代理、证书链及吊销检查；联系管理员 |
| Python/Node 不匹配 | 安装批准版本，重新打开终端 |
| pip/npm 下载失败 | 检查批准的源或完整离线缓存 |
| 已有数据库拒绝安装 | 停止，走升级流程 |
| 8000 端口占用或旧 PID 记录 | 核对项目进程，不删除记录或强杀未知进程 |
| API 正常但 Worker 心跳异常 | 查看日志与任务状态，不自动重发 POST |
| 批次长时间等待 | 查看并发名额、集约状态、异常诊断；未知请求人工对账 |
| 报告或 ZIP 异常 | 保留原始文件与日志，不重复提交未知导出 |
日志位于 workspace/logs；inspect-logs.ps1 默认只读检查 30 天归档候选，不删除日志。提交故障信息前脱敏，不发送 Key、签名 URL 或客户原始数据。

## 9. 上线验收清单
- [ ] 公司及客户批准代码传输、安装和数据处理
- [ ] 独立私有仓库敏感信息审核及稳定版本确认
- [ ] Phase 12.7 安全验收、12.8 升级回滚验收
- [ ] 客户机运行时、依赖下载及干净安装成功
- [ ] 启停、重启、心跳、备份恢复完整验收
- [ ] 默认外部访问关闭，X 盘及时间门禁验证
- [ ] 授权小规模真实上传、集约、识别、导出、标注、评测通过
- [ ] 记录版本、验收人、日期及未通过项
现有 Phase 12.6 离线结果：247 passed / 4 skipped，3 项专项 Playwright 通过。不能替代客户现场验收。
