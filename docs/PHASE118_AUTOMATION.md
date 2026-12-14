# Phase 11.8 一键自动识别（开发与离线验收）

## 用户流程
打开「识别任务」→ 选择本机测试集目录 → 选择 TEST 环境及已配置 Scene →
「创建并启动自动识别」。系统自动扫描目录、创建日期隔离的 API 任务、
按 Scene 分批、上传、查询案件、按批次独立进行 PREPROCESSED 与
VERIFICATION_RESULTS 双类型导出、CRC/SHA256 验证、识别结果匹配与入库。

只有业务场景在当前环境下唯一时，页面或命令行才默认选择；有多个时必须显式选择。
页面每 5 秒刷新进度，旧的逐节点操作默认隐藏在高级调试区域。

## 命令行（在项目根目录）

```powershell
.\scripts\idp-auto.ps1 -Source 'D:\IDP测试集\样本' -Environment TEST -Scene '远程SceneID'
```

若 TEST 环境只有一个已启用的业务场景，可不传 -Scene。
命令行也使用相同的快照、SQLite 检查点与状态保护；只使用本地固定/可移动磁盘路径。
不支持使用映射网络盘、UNC、X 盘绕过客户访问限制。

## 调度规则
- 每次仅处理一个受租约保护的动作；批次独立推进，优先已完成案件的导出/入库；
  一个批次异常不阻止其余可以安全继续的批次。
- 非幂等上传/导出只调用一次；SENDING/UPLOAD_UNKNOWN、REQUESTING/
  REQUEST_UNKNOWN 与未完整下载的 ACKNOWLEDGED 必须人工核对，不能盲重试。
- 若上游返回可确认的 PENDING/PROCESSING 和 exportTaskId，会持久保存其非敏感
  任务 ID，不伪造签名下载地址；上游异步查询合同仍待确认，不重复 POST。
- 新任务案件轮询默认每 10 秒，最多 360 次（约 60 分钟）。
- 21:00 后不得新上传；已完成上传的批次可继续轮询与导出。
- 所有源文件只读，ZIP/原始 JSON 仅写入项目 workspace，保留哈希与识别日期隔离。

## 服务启动
```powershell
.\scripts\start-production.ps1
```
若 config/platform.yaml 中 `security.idp_api_enabled: true`，统一启动脚本
会额外启动独立真实 Worker；关闭开关则只启动模拟 Worker。
仍需用户明确创建/启动任务；启动服务本身不会新建任务或上传任何文件。
停止由 `scripts/stop.ps1 -Production` 操作其追踪的进程。

## 安全与待验收
未对截图中 REQUEST_UNKNOWN 的历史导出任务进行重新 POST。历史
TIMED_OUT 的案件也未自行修改。批次轮询和导出状态仍以服务端真实结果为准，
不将 PROCESSING 当成功，也不将未确认下载的 ZIP 当作 VERIFIED。

正式全流程交付仍须用户使用脱敏的单文件 TEST 样本验证真实 JSON 合同、
图片结构、异步导出状态查询与人工标注效果。上游若未提供导出任务的
状态查询 API，已确认的 PROCESSING 导出任务将保持待核对，而非自动重建。
