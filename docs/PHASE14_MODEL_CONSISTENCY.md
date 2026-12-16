# Phase 14：多模型识别结果一致性校验

## 范围与数据来源

- 标准答案标注页面新增「仅展示模型不一致字段」，默认关闭，与原「仅展示待确认字段」互不影响；两个开关同时开启时展示交集。
- 普通字段从标注 API 的 `fields[].candidates` 读取，表格单元格从 `tables[].rows[].candidates[column]` 读取。
- 后端 `annotation/service.py` 始终以原始 RESULT JSON 的 `valueList` 生成候选；已标注后也不从可编辑标准答案生成候选。
- 表格仅对已建立原始行关联且具有不同模型候选值的单元格比较。新增行无原始候选，不参与本阶段差异校验；缺失行、多识别行不是本阶段的模型差异指标。

## 比较规则

- `frontend/src/utils/modelConsistency.ts` 负责字段值归一化、模型身份去重及跨模型差异判定。
- 字符串统一 Unicode NFKC、首尾空白和连续空白；支持归一化有效月日范围内的 `YYYY-MM-DD`、`YYYY/MM/DD`、`YYYY年M月D日`。
- `null`、`undefined` 和空字符串统一为空值。数值和布尔值按原类型含义转为字符串；结构化值进行确定性比较。
- 只有至少两个**有明确且不同身份**的模型时才作跨模型比较；同一模型重复候选、缺少模型身份、模型未参与均不作为两模型不一致的充分条件。
- 一个模型存在多个候选值时，比较其归一化候选值集合；不同模型的候选集合不同则标记不一致。原始候选仍全部显示，不合并或覆盖。
- 模型差异是辅助复核筛选，不修改 `needReview`，也不自动认定识别准确或错误。

## 页面与保存

- 顶部统计模型不一致普通字段数与已关联表格单元格数之和。
- 普通字段筛选按字段计算；表格按行/列过滤，两个开关同时开启时仅显示满足交集的单元格。
- 旧「仅展示待确认字段」单独开启时仍按行筛选，并保留该行全部列。
- 选择模型候选值只修改标准答案编辑草稿。保存请求不包含候选元数据，重载时仍从原始 RESULT 获取候选，不影响精度、系统介入率或漏检率统计口径。

## 验证

- `frontend/tests/e2e/phase14-model-consistency.spec.ts`：归一化等价/空值差异/模型身份、普通字段筛选、双开关交集、表格行列筛选、普通字段及表格候选保存后保留。
- `frontend/tests/e2e/phase1115-review-candidates.spec.ts`：原多模型候选和 `needReview` 筛选回归。
- 前端构建：`npm run build`；专项端到端测试：`npx playwright test tests/e2e/phase14-model-consistency.spec.ts tests/e2e/phase1115-review-candidates.spec.ts`。
- 本次均使用本地模拟 API 测试；未调用客户真实 IDP、未访问 X 盘。最终客户数据验收仍需在客户允许的环境中进行。
