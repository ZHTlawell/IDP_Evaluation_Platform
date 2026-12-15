# Phase 12.11 — HTTPS 证书兼容性与环境连接检测

## 背景与证据

客户 Windows 机器针对自定义 IDP TEST 环境：PowerShell Invoke-WebRequest 返回 HTTP 200、业务 code 401（未认证）；Python Requests 默认 SSL 报 `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`，通过 `truststore.inject_into_ssl()` 可恢复到 HTTP 200。历史某次上传在 DB `operation_logs` 中仅保存 `TRANSPORT_ERROR`，没有原始异常类型，因此不能在无额外证据情况下确定该批次一定由 SSL 导致，也不能推断远端没有收到文件。

## 已实现的安全设计

- `backend/app/integrations/idp/transport.py`：统一支持 `trust_mode=certifi|windows|custom_ca`。默认继续使用 certifi；Windows 模式为 Requests 会话挂载独立 NativeTrustAdapter 和 truststore SSLContext，不使用影响整个进程的 `inject_into_ssl`。自定义 CA 只接受存在的绝对 PEM/CRT 文件路径。
- `config/platform.yaml` 下 `idp.tls_trust_mode` 可选 `certifi`（默认）、`windows`、`custom_ca`。自定义 CA 模式必须同时设置本地 `idp.tls_ca_bundle` 为可信本地绝对路径。样例只写注释，不提交客户证书文件。
- `live_factory.py` 在创建 LIVE 操作适配器时加载全局 TLS 选择，上传、轮询、导出、签名 ZIP 下载共享安全连接层；测试环境 HTTP / TLS 限制保持原有白名单策略，SAAS 和生产仍强制经过证书校验。
- `POST /api/v1/phase10/environments/{code}/test-connection`：仅对已保存并启用的环境进行 unauthenticated GET 基础探测；不读取客户 X 盘、不上传、不轮询、不导出、不提交 API Key。任意 HTTP 状态码（含 401/403）表示网络及 TLS 握手成功，但**不表示 API Key 通过认证**。返回固定字段 connected、http_status、error_code、duration_ms、tls_trust_mode 等，不回传响应体/异常原文/凭证。
- 日志诊断分类增加 `SSL_ERROR`、`PROXY_ERROR`、`CONNECT_TIMEOUT`、`INVALID_JSON_RESPONSE`，不改变 `UPLOAD_UNKNOWN` 状态及其“人工对账后才能决定是否重传”规则。
- `backend/requirements.lock` 新增 `truststore==0.10.5`；已有 setup / repair 脚本按 lock 安装，因此下次获准的安装/修复/更新会安装该依赖。**必须重启 API 与 LIVE Worker 才会应用配置**。

## 客户环境配置步骤（须获得授权）

1. 对账在途及 `UPLOAD_UNKNOWN`，确保没有未核实的上传/导出。停止服务并按手册备份；不要直接覆盖现有客户源码或数据库。
2. 更新正式发布的代码和锁定依赖，保留本机 `config/platform.yaml`、凭证和业务数据。确认客户 IT 系统 CA 链可信（此步骤不是禁用 TLS）。
3. 在客户本地 `config/platform.yaml` 的 `idp:` 下新增 `tls_trust_mode: windows`；如采用企业独立 CA，则改为 `custom_ca` 并填 `tls_ca_bundle: "C:/approved-local-ca/ca-chain.pem"`，文件仅保存在客户本机。
4. 重新运行受控启动脚本，在 API 环境列表点击“测试连接”。HTTP 200 且业务返回未登录是允许的“TLS 连通”，不代表密钥验证通过。
5. 对原 `UPLOAD_UNKNOWN` 批次进行远端人工对账；仅在确知未被接收、符合用户批准的业务策略时才考虑新任务，禁止盲目重试原 POST。

## 测试范围与限制

- 模拟环境覆盖三个信任模式、非法 CA、禁用校验组合拒绝、GET 探测、SSL 失败脱敏代码、下载不携带 Bearer、网络异常分类。
- 实际客户 HTTPS 域名此前由用户在客户机验证成功，但本次开发机不会调用客户真实端点，也不会在客户机自动部署。
- 真实客户配置、真实 IDP 认证、上传/查询/导出/下载的现场联调仍待授权后验收。
