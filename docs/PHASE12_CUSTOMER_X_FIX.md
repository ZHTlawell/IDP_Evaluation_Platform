# Phase 12：客户 X 盘一键识别目录选择一致性修复

## 问题根因

- `frontend/src/views/recognition/OneClickTask.vue` 原先调用 `POST /api/v1/datasets/pick-local-folder`，没有明确传 `allow_customer=true`。因此选择 X 盘后被目录选择器拒绝，报 `Customer X drive selection is not enabled`。
- `backend/app/api/v1/phase118_routes.py` 原先只接受 `LOCAL_DIRECTORY`，即使通过选择器也会被 `local_directory` 拒绝 X 盘。
- `scripts/preflight.ps1` 原先强制断言 `customer_source_enabled is False`，与经客户授权打开 X 盘的部署需求冲突。

## 修复方案

- 识别任务明确选择“本机目录”或“客户 X 盘”。只有用户选择 X 盘，目录选择器才附加 `?allow_customer=true`。更改类型时清空旧路径。
- 一键识别请求携带 `source_kind`；默认 `LOCAL_DIRECTORY` 保持现有客户端兼容。显式 `CUSTOMER_X` 必须使用 X 盘绝对路径，类型不匹配拒绝。
- X 盘通过 `customer_directory` 完整检查授权、时间、非链接/非重解析点和路径范围；`scan_dataset`、`validate_file_unchanged`、上传读取继续调用每次读前门禁。所有状态与导出产物只写本地 workspace。
- 启动预检接受布尔类型的授权开关；开关为 true 时必须设置有效客户时区和固定 `21:00:00` 截止时间。未授权、配置无效或到达门禁时仍拒绝 X 盘 I/O。
- 该修复不改变现有 API 连接认证、上传非幂等保护、同日去重、批次调度和人工复核规则。

## 验收范围

- 新增后端测试：X 路径与源类型不匹配、客户无授权拒绝且不执行扫描、授权路径类型保留并写本地隔离数据库。
- 原有客户 X 盘保护测试：禁用拒绝、21:00 及之后拒绝、非法时区拒绝、扫描过程过截止即回滚。
- 新增浏览器 Mock 测试：选择客户 X 盘发出明确授权参数、正确回显、切换本地模式清空目录。
- 未访问客户 X 盘；未向真实 IDP API 上传；未修改现存业务数据库或运行服务。真实客户环境验收仍需获得授权并在 21:00 前执行。

## 客户部署注意

- 只允许在完成客户授权、版本更新、API/Worker 安全预检后使用 X 盘。
- 已创建的旧任务不能因为修复代码被自动重新上传，状态不明的批次必须先对账。
- 客户当前手动编辑过 `scripts/preflight.ps1`：更新前先检查本地修改与备份，不能盲目 `git pull` 覆盖；`config/platform.yaml`、业务库、客户源文件保持原状。
