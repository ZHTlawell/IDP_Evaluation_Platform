# Phase 4 / Phase 5 原始 PRD 核心功能验收审查

审查日期：2026-12-07
审查范围：原始 PRD V2.0 的 AC-17～AC-24，以及报告章节 8.1～8.4。
审查方式：源码逐项核对 + 本机后端单元/API 回归 + Vue TypeScript/Vite 生产构建；**不执行会污染业务库的浏览器 E2E**，此前 E2E 历史记录仅作辅助证据。
本文件是验收缺口记录，**不是开发完成确认或客户环境验收报告**。

## 一、核心结论

- Phase 4（JSON 精度评测引擎）：**本地核心计算基本已实现**，但仍需针对真实 RESULT JSON、多账票版式、字段/表格边界和系统 needReview 语义进行专项验收。AC-17 存在评测配置复载校验、范围预估等交互缺口。
- Phase 5（HTML 报告与历史管理）：**部分实现，不能判定完整验收**。HTML 生成、独立历史快照与 Excel 系统校验明细导出已实现；原始 PRD 明确要求的**报告明细筛选、搜索、排序、回跳账票、表格原值/答案逐单元对照**尚未闭环。
- Phase 2 真实 IDP 上传/轮询/RESULT + PREPROCESSED 双导出尚未实联，不应把本地 mock 验收等同客户环境完成。
- Phase 3.7～3.9 的质量趋势、问题根因、修复闭环属于已实现的扩展能力，不应替代 AC-17～AC-24 的核心验收。

## 二、AC-17～AC-24 验收矩阵

| ID | PRD 核心要求 | 当前判定 | 直接代码/测试证据 | 未完成 / 进一步核查 |
|---|---|---|---|---|
| AC-17 | 全量/指定账票/指定字段/联合评测及配置保存 | **部分通过** | `frontend/src/views/evaluation/EvaluationView.vue` 支持日期、账票 ID、类型、字段/表格列复选，保存/加载配置；`backend/app/modules/evaluation/service.py` 的 `create_evaluation`、`get_field_catalog`、`save_evaluation_config`；API/E2E 用例覆盖基本流程 | 保存配置复载时未主动指出失效的账票/字段选项；范围预估仅显示账票数量且最多查询 200 条，未充分展示预计参与账票、字段及覆盖面。需补 AC-17 失效配置与范围预检测试 |
| AC-18 | 空白差异、英数字全半角、日期格式/前导零判错 | **本地通过** | `engine.py::normalize_value` / `classify_values`；`tests/unit/test_evaluation_engine.py::test_prd_normalization_is_narrow_and_preserves_meaningful_differences` | 后续使用脱敏真实账票覆盖重复字段、日文特殊格式 |
| AC-19 | 双空计全部不计有效；分母 0 为 N/A | **本地通过** | `engine.py::_metrics`：有效 C/(C+W+M+E)，全部 (C+Z)/(C+W+M+E+Z)，分母空时 None；UI/HTML 渲染 N/A；unit fixture | 加强 0 有效样本、全空表格、数值类型的隔离回归 |
| AC-20 | 表格新增/删除行由行映射判断，不错位 | **本地通过，真实版式待核验** | `engine.py::evaluate_json` 使用 `row_relations`，严格检查 row_key、源/答案索引，统计漏/多行；`tests/unit/test_evaluation_engine.py` 含错位、删除、新增、撤销、行数组结构样例 | 不同真实账票表格 JSON Schema、全空行、重复列、复杂多次编辑需要脱敏样本验收 |
| AC-21 | C/W/M/E/Z 与 needReview 四格计算；缺标记不能当 FN | **本地通过，真实语义待核验** | `system_review.py::_flag` 仅接受 bool/int 0/1；缺失/null/非法分开；TP/FP/FN/TN 公式；`tests/unit/test_system_review.py`；界面明确说明 | 客户真实 RESULT 的 needReview/triggerRules 语义、表格单元格覆盖及多类型数据仍待对照 |
| AC-22 | 异常账票排除精度分母，展示异常数和覆盖率 | **部分通过** | `service.py::create_evaluation` 对未标注、未就绪、异常、JSON 缺失、行关联无效等排除；`summary` 保存候选/参与/排除及原因；HTML 显示参与数、排除账票表 | 原始 PRD 要求的评测覆盖率/标注覆盖率**百分比和口径**在 HTML 中尚未完整展示；需定义分母、总览模块及测试 |
| AC-23 | 历史 HTML 离线可打开；修改答案不改变旧报告 | **本地功能已实现，离线打开需专项验收** | `service.py::_render_html` 生成单文件内嵌 CSS；`_atomic_write` 按 UUID 命名；`EvaluationRun` 保存 scope/summary/result、答案内容快照、哈希、行关系；E2E 验证从页面打开报告及历史版本不变 | 既有 E2E 是通过本地 HTTP 打开，不代表已在断网/`file://` 模式下验证；建议补真正离线打开和历史哈希恒定测试 |
| AC-24 | 账票/字段/错误类型明细筛选、搜索、排序、关联定位 | **未通过完整验收** | `service.py::_render_html` 目前生成静态表格，普通字段有识别值/答案值；表格只渲染行状态和单元格结果分类；`ReportsView.vue` 只打开 HTML/Excel | **缺少 HTML 内搜索、筛选、排序、账票回跳；表格识别值与标准答案原值逐格对照缺失。** 应作为 Phase 5 核心补齐 P0/P1，而非推至扩展阶段 |

判定说明：“本地通过”只表示在合成/本地数据和已实现契约下的验证，不等于真实 IDP、客户数据或客户环境验收。

## 三、按优先级排列的核心缺口

### P0 — 不应延期为扩展功能

1. **AC-24 报告检索与定位闭环**：静态 HTML 中增加离线可用的按账票类型、账票、字段、错误分类搜索/筛选/排序；在线平台允许从报告错误记录跳转至相应账票标注页（包含账票 ID、日期及必要的定位参数）。纯离线打开时不能依赖后端；应清楚区分离线查看与在线回跳。
2. **AC-24 表格实际值 / 答案值对照**：逐表格、逐行、逐单元格显示 RESULT、标准答案、C/W/M/E/Z、行关联状态；HTML 转义防止注入。历史报告必须取生成时快照而非最新账票数据。表格缺行/多行应明确对应单元格内容。
3. **AC-22 覆盖率口径与可视化**：区分候选账票、标注完成、实际参评、排除数量及各自分母；覆盖率显示 N/A（分母为零时），排除原因可查看具体账票，避免只报精度、不报样本覆盖。

### P1 — 同属原始 PRD / 验收稳健性

4. **AC-17 配置再次加载时校验失效选项**：当原字段、表格列或账票集合变化时提示具体失效内容，不静默删除、不在提交评测时才发现。增加预估参与账票数、字段数和覆盖范围；超过账票列表分页上限的选择不能被默默限制为前 200 条。
5. **AC-23 断网离线验收及结果不变性**：按实际导出的 HTML 文件执行断网打开、搜索/排序、编码、转义测试；保存新答案后检查旧 HTML 字节哈希不变。
6. **AC-18～AC-21 真值边界回归**：补充重复字段、数组表格、多次编辑后行映射、缺失 needReview、空值极端样本；真实接口样本准备后再检验 TV-02/TV-03。

### 非本次范围

- 根因统计图、质量问题负责人/处理 SLA、质量问题 Excel 导出等 Phase 3.10 扩展能力。
- Phase 2 客户 X 盘和真实 IDP 接口联调（须另行授权并遵守时间门禁、安全策略）。

## 四、当前回归执行与环境限制

- 执行命令：`cd backend; ..\\.venv\\Scripts\\python.exe -m pytest ..\\tests -q`
- 结果：**112 passed, 1 skipped, 1 warning**；告警来自既有 Starlette/httpx 测试依赖。
- 执行命令：`cd frontend; npm run build`
- 结果：**TypeScript + Vite build 通过**，主 JS chunk 约 1.15 MB，存在非阻断体积警告。
- 数据库只读检查：Alembic `0013_quality_issue_closure`，49 条原有历史 EvaluationRun，FK 检查通过。
- 本轮**没有执行 Playwright E2E**，因现有 E2E 使用实际本地 API 创建演示账票和历史报告，可能污染现有数据库；后续要在隔离临时数据库/工作区执行或落实恢复校验。
- 未访问 X 盘、未请求真实 IDP；未修改原始 RESULT JSON、答案、历史 EvaluationRun 或数据库；未提交 Git。
- Git 当前 `main` 无提交，多个项目文件仍为未跟踪（`??`），因此 `git diff --check` 本身不能证明全部未跟踪源码无改动。

## 五、建议的下一执行批次

本次先完成“核验矩阵 + 缺口排序”。下一批应以测试先行方式实现 **AC-24 的离线 HTML 搜索/筛选/排序与字段/表格详情、在线定位**，随后完成 **AC-22 覆盖率总览**，最后补 **AC-17 配置有效性预检**。功能完成后重新逐条核验 AC-17～AC-24，再考虑回到 Phase 2 真实识别链路。
