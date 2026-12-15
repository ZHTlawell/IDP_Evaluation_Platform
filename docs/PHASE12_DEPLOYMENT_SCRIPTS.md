# Phase 12：Windows 一键安装、启动、依赖修复和更新

## 使用入口

| 入口 | 用途 | 业务数据库 |
| --- | --- | --- |
| `install.bat` | **全新环境**：安全默认配置、Python 3.13 虚拟环境、锁定 pip 依赖、npm ci、前端 build、Alembic 初始化 | 必须不存在；已存在时拒绝 |
| `install.bat -InstallTools` | 经使用者明确授权，通过 winget **用户级**安装缺失的 Python 3.13 / Node.js 24 再首次安装 | 同上 |
| `repair.bat` | **已有环境**：停机后锁定依赖重装、前端重新构建 | 不变 |
| `update.bat` | **已有部署**：停机校验→工作区备份→Git 快进更新→锁定依赖安装→前端构建→Alembic 迁移 | 备份后有条件迁移，失败不盲目回滚 |
| `update.bat -DryRun` | 检查停机、当前仓库及工作区状态；不拉取、不备份、不迁移 | 不变 |
| `start.bat` / `stop.bat` / `restart.bat` | 生产模式，单个本地 HTTP 服务 8000，静态前端内置 | 不变 |
| `health_check.bat` | 检查 API HTTP、进程身份及 Worker 近期心跳 | 不变 |

开发调试使用 `powershell -File scripts/start.ps1`，默认 Vite 5173、API 8000。可使用 `-ApiPort`、`-VitePort` 为隔离测试指定端口。生产脚本 `scripts/start-production.ps1 -Port 18177` 仅用于明确的隔离验收；正式生产仍为 8000。

## 运行环境

- 首次安装要求 `py -3.13`、Node.js 24、npm；检测脚本自动组合当前、Machine、User PATH，不会永久修改系统或用户环境变量。
- 如需安装运行环境，`scripts/install-prerequisites.ps1` **默认仅检查**。只有添加 `-Install`，或首次安装加 `-InstallTools`，才使用 winget 当前用户安装。请先确认客户 IT 策略；winget 不可用则拒绝，不静默安装系统范围包。
- `scripts/dependency-repair.ps1` 维护被锁定的 Python/npm 依赖与构建；`repair.bat` 在服务停机情况下封装调用。已有 `.venv` 非 Python 3.13 会报错，不会覆盖。
- 在线安装依赖需要仓库可达；离线模式须**提前准备完整本地** Wheelhouse 和 npm 缓存：`install.bat -Offline -Wheelhouse D:\wheels -NpmCache D:\npm-cache` 或 `repair.bat` 同参数。离线下载包不得来自客户 X 盘；此前完整离线缓存尚未验证。
- 生产环境运行不需要启动 npm/Vite。Node/npm 仅供安装、修复和构建使用。

## 更新安全边界

1. 更新前必须暂停或完成识别任务，核对未知上传、在途批次及远端状态，然后停止服务。
2. `update.bat` 严格检查记录文件与实际项目 Python 服务；拒绝在已有服务运行时更新。Git 必须处于干净的 `main`，远端仓库路径必须匹配独立 C 平台仓库，只允许快进到 `origin/main`。
3. 首先调用 `backup.ps1` 在本地工作区创建可验证快照。无备份或备份失败，不升级代码、依赖、数据库。
4. 更新不会触碰 `config/platform.yaml`、本地凭证、客户 X 盘及工作区数据。数据库迁移失败后不会自动覆盖还原，因为这可能破坏任务状态；需按备份手册人工恢复到**新空目录**并核查。
5. `update.bat` 不是首次安装入口；本地手动修改的 `scripts/preflight.ps1` 等受 Git 管理文件，会导致更新被拒绝。应审查差异、备份非敏感补丁，并在确认后由维护人员整合，不要在客户机直接 `git reset --hard`。
6. `-Offline -NoFetch` 仅在已有可信本地 `origin/main` 时使用，不会自动从网络获取更新；使用前确认提交版本。

## 服务启动与故障排查

- 开发环境直接用 Node.js 调起 Vite，避免 `npm.cmd` 的 PATH 漂移；端口被占、版本不符、Vite/uvicorn 启动后退出或 HTTP 就绪超时均明确失败并给出本地日志目录。
- 开发和生产启动都验证 Worker 心跳，真实调度 Worker 仅在有效配置 `idp_api_enabled=true` 时启动；**启动不会自行创建识别任务**。
- 启动期间不会仅因打印 URL 就视为成功。仅见到 `START_OK` 或生产启动成功日志才表示本机就绪；应再执行健康检查。
- 已存在进程记录、未知进程、PID 不符时**禁止盲目杀进程、覆盖记录、继续启动**。生产进程记录异常时先人工核对，避免损坏在途任务。
- 原有 API Key 使用当前用户 DPAPI；客户新机器需重新在页面配置，不要通过 Git 传输凭证。

## 测试限制

`scripts/verify-deployment-isolated.ps1` 可在开发机的 `workspace/test_runs` 下复制一套安全配置的临时工程，验证首次安装、重复安装保护、开发/生产启动、服务停止、Worker 心跳和更新拒绝不安全状态。该脚本不访问客户 X 盘、不调用真实 IDP API、不操作原有数据库，并保留测试日志。

当前脚本验证结果以实际执行日志为准。未单独取得客户环境的发布授权前，不自动提交、推送、远程安装或修改客户配置。
