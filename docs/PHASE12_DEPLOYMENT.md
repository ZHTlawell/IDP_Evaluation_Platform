# Phase 12 — 客户环境迁移

## 版本基线
现有 IDP_Evaluation 远端 main 1679cb3 的目录为 A/B 工具及其他数据包，不是本 C 平台的发布基线。不得直接合并或覆盖。建议经授权建立独立私有代码仓库；发布前审核全部待提交文件及远端历史。

## 配置与数据
- config/platform.example.yaml 为可提交的安全模板；setup.ps1 仅在本地配置不存在时复制模板。
- config/platform.yaml 为机器本地配置，不提交、不覆盖。首次安装默认关闭客户源及真实 API，生产模式强制 TLS 验证。
- 客户时区及 21:00 门禁需现场确认；X 盘严格只读，禁止门禁后访问或新上传。
- API Key 在页面重新录入，DPAPI 加密凭证不能跨用户迁移。
- workspace 为本地运行目录，数据库、答案、报告、日志及备份不得进入 Git。不要复制开发数据库到客户机。

## 现有脚本
setup.ps1 初始化；start.ps1 开发启动；start-production.ps1 生产启动；stop.ps1 停止；preflight.ps1 预检；backup.ps1 停机备份；test-isolated.ps1 隔离验收。暂不移动脚本，避免破坏现有引用。

## 未完成
依赖离线安装、健康检查、升级回滚、完整敏感信息扫描及新环境验收仍需后续阶段完成。未经授权不得推送或执行真实请求。

## Phase 12.3 运行环境
Python 3.13.x、Node.js 24.x（开发验证版本 3.13.13 / 24.18.0），npm 随 Node 安装。安装前运行 py -3.13 --version、node --version、npm.cmd --version。必须保留 requirements.lock 和 package-lock.json。
在线：powershell -File scripts/setup.ps1。
离线：powershell -File scripts/setup.ps1 -Offline -Wheelhouse <本地wheel目录> -NpmCache <本地npm缓存目录>。缓存须提前在同 Windows 架构和 Python 版本环境准备并验证完整；不使用客户 X 盘。离线参数已实现，实际离线安装尚待验收。
生产构建：进入 frontend 后执行 npm.cmd run build。日常生产运行无需 Node 服务。

环境预检：powershell -File scripts/check-environment.ps1；可追加 -CheckNetwork 检测 PyPI/npm 公共源 TCP 443（不代表 TLS 或下载成功）。开发机环境预检、TypeScript 检查及独立目录生产构建已通过；客户机网络、完整离线缓存及干净安装仍待验证。

## Phase 12.4 一键初始化
新安装双击根目录 install.bat，或执行 scripts/setup.ps1（支持前述离线参数）。自动预检、生成缺失配置、安装锁定依赖、构建前端、检查依赖及安全配置、迁移新数据库。已有数据库时拒绝执行，升级须走后续独立备份升级流程。脚本不改变 Windows 执行策略、不启动服务、不调用真实 API。若企业策略禁止 PowerShell 脚本，请联系管理员。完整干净安装仍待验收。

## Phase 12.5 服务管理
start.bat / stop.bat / restart.bat / health_check.bat 为生产入口。启动等待 API HTTP readiness，检查子进程短期存活，按启动时间分目录保留日志；健康检查核对 PID 和启动时间及 API HTTP，不等价于 Worker 心跳。停止/重启前先暂停任务并确认无在途请求；旧进程记录异常时人工核对实际进程，不盲目清理或重复启动。日志自动清理、持续心跳、并发启动互斥及隔离启动验收仍待完成。

生产启动/停止使用本地排他文件锁；启动额外扫描项目 Python 服务，停止前核对全部记录，异常保留记录并人工核对。当前开发机发现历史 PID 失效但实际 API/Worker/LIVE Worker 进程存在，未停止或接管。调度心跳阈值普通 60 秒、LIVE 300 秒，仅告警，不自动重试。日志自动清理及隔离运行验收仍待完成。

## Phase 12.6 业务任务稳定性
已完成代码与独立测试环境验收，详见 docs/PHASE126_TASK_STABILITY.md。最大在途限制为 5；集约默认开启；新增中断案件 GET 的只读远端/仅本地状态恢复入口（不会自动重发 POST）。历史真实任务、旧 DB 和运行进程未进行修复或重启；实际 IDP TEST/SAAS 联调仍需授权。

## Phase 12.9 部署及使用文档
新增 [客户 Windows 部署操作手册](CUSTOMER_DEPLOYMENT_GUIDE.md)，覆盖环境检查、首次安装、配置、业务操作、停机备份、更新回滚限制、故障排查和上线清单。README 已增加当前阶段及优先入口。正式发布版本、升级脚本及现场验收仍待后续阶段确认。
