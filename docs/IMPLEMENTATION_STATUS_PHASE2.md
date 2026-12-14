# Phase 2 开发实施记录（本地模拟子阶段）

日期：2026-12-03

## 当前阶段完成范围
- SQLite Alembic 迁移 `0002_local_recognition`：datasets、source_files、recognition_tasks、recognition_items、bills、bill_artifacts、exceptions（业务表结构骨架）。
- 严格限制的数据源扫描：仅允许 `workspace/staging/source_files/<相对文件夹>`；拒绝绝对路径、盘符、路径穿越、符号链接/联接点。对图片、PDF 计算 SHA256；同名已收录文件内容改变则拦截。
- 数据包接口：`POST /api/v1/datasets/demo` 创建两张合成 PNG；`POST /api/v1/datasets` 仅注册已经存在的本地暂存子目录；`GET /api/v1/datasets`；`POST /api/v1/datasets/{id}/scan`（此子阶段为**同步接口**）；`GET /api/v1/datasets/{id}/files`。
- 识别任务：`POST /api/v1/recognition/tasks` 只支持 `mode=MOCK`；由 SQLite 唯一约束禁止同一源文件同一天重复建任务；创建前重复校验源文件哈希；`GET /api/v1/recognition/tasks` 和 `GET /api/v1/recognition/tasks/{id}` 展示状态。
- 独立 Worker：仅推进模拟任务至 `MOCK_COMPLETED`，实际 `external_calls=0`，不会伪造 OCR 内容、RESULT JSON、PREPROCESSED 图片，不会把账票标记为可标注。
- `POST /api/v1/recognition/mock-artifact-preview`：以用户显式分类信息对图片 stem 和 JSON stem 做**纯文件名模拟关联**，校验未分类、JSON 缺失和重复 stem；既不读取文件，也不保存识别结果。
- ZIP 安全函数：防路径穿越、链接、重复成员、数量与解压后尺寸超限；验证通过后解压到 C 本地工作区新目录，不覆盖旧目录。仍未接入真实导出接口。
- 前端识别任务页面：登记/扫描本地数据包、合成演示、筛选文件、创建本地模拟任务、列表/详情及当前接入状态。
- IDP 集成边界：`app/integrations/idp/client.py` 始终拒绝真实调用；即便将 YAML 标志改成 true，当前实现仍拒绝未经验证的外部 API。TLS 禁止关闭。
- 客户 X 盘：本阶段**没有读取、写入、扫描**，且不存在任何真实文件上传。

## 限制与尚未实现
1. 只允许 C 工作区的本地测试样本，不能把本阶段当作已支持客户共享盘。
2. 真实 IDP 上传、case 轮询、RESULT/PREPROCESSED 两次导出、导出确认机制、ZIP 下载及断点恢复尚未联调。
3. 数据库 bills/bill_artifacts/异常表已创建骨架，但正式账票持久化、产物索引、复核页面及报告尚未接入。
4. 文件名匹配需要明确可靠的分类信息，不能根据“有无 JSON”推断账票是否未分类。
5. 当前 Worker 不支持完整生产级租约超时恢复，只处理非外部调用的模拟任务。
6. 项目已初始化本地 Git 仓库，但按 AGENTS.md 不自动提交、推送或部署。

## 阶段后续必须先核验
- PREPROCESSED 导出的准确请求体、结果文件结构、下载形式及确认时机。
- RESULT JSON 的真实字段路径、分类标志和与图片的唯一可靠映射。
- 客户时区及恢复访问窗口、Scene 映射、鉴权/TLS 配置。
- 真实上传 POST 的失败对账和未知结果状态，绝不能盲目重传。
- 经过授权之后再使用单份非敏感账票进行真实接口联调。

## 验收命令
项目根目录：
```powershell
cd backend
..\.venv\Scripts\python.exe -m alembic current
..\.venv\Scripts\python.exe -m pytest -c pytest.ini -q
cd ..\frontend
npm run build
npm run test:e2e
```
本地 HTTP 模拟（API、Vue、Worker 已启动）：
```powershell
cd ..
.\.venv\Scripts\python.exe scripts\phase2_smoke.py
```

## 当前本机验收结果（2026-12-03）

- SQLite Alembic current：0002_local_recognition (head)。升级前已在 workspace/recovery 内创建本地数据库备份。
- Pytest 最新：19 passed、1 skipped。跳过项为 Windows 普通权限下创建目录符号链接的测试；API、源文件安全、文件关联与 ZIP 校验均通过。
- Vue vue-tsc + Vite build：通过。现阶段仍有 Element Plus 主包体积较大的非阻断 warning。
- Playwright + 本机 Edge：2 passed，包含合成数据生成、界面扫描与状态提示。
- 本机 HTTP 任务冒烟：扫描 2 张合成 PNG → 创建 MOCK 任务 → Worker 更新 MOCK_COMPLETED → LIVE 模式拒绝 503。
- Git 没有自动 commit/push。workspace/database、.venv、node_modules 已验证被忽略。
- 没有执行任何 IDP 真实上传、客户 X 盘访问、真实 PDF 处理或客户数据复制。

- 新增模拟导出 stem 匹配接口的实际 HTTP 验收通过：`PHASE2_MATCH_HTTP_OK`，分类账票为 READY，明确未分类账票为 NO_ANNOTATION；此 READY 仅表示纯文件名匹配成功，不表示真实账票可以标注。
- 临时 API、Vue 和 Worker 验证会话已停止；可使用 scripts/start.ps1 在本机重新启动。
