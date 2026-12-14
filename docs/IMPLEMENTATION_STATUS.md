# Phase 1 基础工程实施记录

日期：2026-12-03
状态：基础工程已验收；业务模块尚未实现

## 已完成（仅 C 平台目录）

- Vue 3 + TypeScript + Vite、Element Plus、Pinia、Vue Router
- FastAPI：GET /api/v1/health、GET /api/v1/overview、POST /api/v1/demo/jobs、GET /api/v1/demo/jobs/{id}
- SQLite + SQLAlchemy：本地 WAL、外键和超时初始化；Alembic 初始迁移 0001_foundation
- Python 独立 Worker：仅执行 demo_ping 本地模拟任务，无客户网络访问
- PowerShell setup/start/stop/backup 脚本及项目 README
- .venv、Python requirements.lock、npm package-lock.json、本地 Git init；未提交/推送
- 六份原有约束文档保持不变，补充当前实施状态文档
- 安全基础函数：21:00 时间门禁、工作区写入路径约束、禁用真实 IDP/源盘

## 已实测结果

- py -3.13 / Node v24 / npm v11 可用
- Python Pytest：6 passed（API、Worker、截止时间、路径边界、生产版 SPA 路由刷新）
- Alembic current：0001_foundation (head)，重复 upgrade head 成功
- SQLite：WAL 模式，worker_jobs、operation_logs 及 alembic_version 表
- npm run build：通过；Element Plus 全量引入导致 chunk 大小警告（后续按需优化）
- 本地 HTTP 冒烟：前端 HTTP 200、健康检查 HTTP 200
- API → SQLite → Worker 模拟：提交任务后 COMPLETED，external_calls=0
- npm run test:e2e：1 passed（系统 Edge 浏览器，工作台与导航）
- SQLite backup：在 workspace/recovery/ 内生成数据库备份
- Git ignore：确认忽略 .venv、workspace/db、frontend/node_modules

## 发现与修复

1. Windows Python 默认缺 tzdata，新增依赖并通过时间门禁测试。
2. Alembic env.py 中 PRAGMA 后的隐式事务导致初次迁移版本未持久化；经核对表/index 和空数据后修复事务提交，补记版本，不删除数据库。
3. Playwright 用例原位于项目根 tests/e2e，模块解析不到 frontend/node_modules；移动至 frontend/tests/e2e。
4. UI 自动化最初选择器匹配两处链接，限定 navigation 后通过。
5. 远程终端结束时会回收其创建的子进程；真实 HTTP 冒烟测试改用持续存在的独立远程进程会话。普通用户从本机执行启停脚本仍应单独核验。

## 本阶段不包含

- X 盘读取、客户数据、文件识别、真实 IDP 上传/轮询/导出
- RESULT/PREPROCESSED 双类型导出联调
- 账票图片和 JSON 关联、标准答案标注、表格行关联
- JSON 对 JSON 精度引擎、系统介入率/漏检率、HTML 历史报告
- 除 demo 任务以外的 Worker 稳健队列、任务重试和租约恢复（仅骨架）

## Phase 2 推荐优先事项

1. 核对真实 RESULT 与 PREPROCESSED 接口数据，验证字段、表格及多账票图片命名。
2. 按 AGENTS.md 开发源文件只读扫描和 21 点时间门禁端到端验证。
3. 搭建完整识别任务数据库实体和只读数据清单，Mock 验证无重复上传。
4. 授权后才执行单份真实账票的上传/轮询/双导出联调。

本记录用于把已实测事实与后续计划明确分开。

## 最终补充
- 修复 PowerShell stop.ps1 对 ConvertFrom-Json 数组的展开问题，已执行停止脚本成功。
- 生产版 FastAPI 静态资源服务为已知 Vue Router 页面提供 index.html 回退；新增 Pytest 验证。
- Playwright 使用系统已安装的 Edge，通过 1 项浏览器导航测试，不再额外下载 Chromium。
