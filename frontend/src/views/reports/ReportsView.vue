<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { apiDelete, apiGet, apiPost } from '../../api/client'
import { ElMessage, ElMessageBox } from 'element-plus'
import ListPagination from '../../components/ListPagination.vue'
import PaginatedTable from '../../components/PaginatedTable.vue'

type Report = {
  run_id: string; recognition_date: string; status: string; rule_version: string
  created_at: string
  scope?: { bill_ids?: string[] | null; bill_types?: string[] | null; selection?: unknown }
  summary: {
    evaluated_bills: number; excluded_bills: number; candidate_bills?: number
    bill_exact_accuracy: number | null
    system_review_metrics?: { system_intervention_rate: number | null }
    metrics: { valid_accuracy: number | null; all_accuracy: number | null }
    row_metrics: { row_exact_accuracy: number | null; missing_row_rate: number | null; extra_row_rate: number | null }
  }
}
type MetricDelta = {
  key: string; label: string; baseline: number | null; target: number | null
  delta: number | null; delta_percentage_points: number | null; direction: string
}
type DimensionDelta = {
  identity: string[]; label?: string; present_in_baseline?: boolean; present_in_target?: boolean
  reason?: string; counts?: Array<{key:string; baseline:number; target:number; delta:number|null}>
  metrics?: MetricDelta[]
}
type Comparison = {
  comparable: boolean; reasons: string[]
  baseline: {run_id:string; recognition_date:string; rule_version:string}
  target: {run_id:string; recognition_date:string; rule_version:string}
  sample_summary?: {candidate_bills:number; evaluated_bills:number; excluded_bills:number; answer_changed_bills:number}
  accuracy?: {metrics:MetricDelta[]; counts:Array<{key:string;baseline:number;target:number;delta:number|null}>; bill_exact_accuracy:MetricDelta}
  rows?: {metrics:MetricDelta[]}
  system_review?: {metrics:MetricDelta[];counts:Array<{key:string;baseline:number;target:number;delta:number|null}>}
  bill_type_deltas?: DimensionDelta[]
  ordinary_field_deltas?: DimensionDelta[]
  table_column_deltas?: DimensionDelta[]
  answer_versions?: Array<{bill_id:string;stem:string;bill_type:string;baseline_answer_version:number;target_answer_version:number;answer_changed:boolean}>
  notes?: string[]
}
type TrendPoint = {
  run_id:string; created_at:string; evaluated_bills:number; valid_accuracy:number|null
  all_accuracy:number|null; bill_exact_accuracy:number|null; row_exact_accuracy:number|null
  system_intervention_rate:number|null; system_miss_rate:number|null; need_review_coverage:number|null
  answer_changed_bills_vs_baseline:number
}
type Trend = {baseline_run_id:string;recognition_date:string;rule_version:string;comparable_runs:number;excluded_runs:number;points:TrendPoint[]}

const activeSection = ref<'list' | 'compare' | 'trend'>('list')
const tabItems = [{label:'报告列表',value:'list'},{label:'版本对比',value:'compare'},{label:'质量趋势',value:'trend'}] as const
const reports = ref<Report[]>([])
const selectedRunIds = ref<string[]>([])
const deleting = ref(false)
const reportOptions = ref<Report[]>([])
const total = ref(0)
const loading = ref(false)
const error = ref('')
const page = ref(1)
const pageSize = 10
const baselineRunId = ref('')
const targetRunId = ref('')
const trendRunId = ref('')
const comparing = ref(false)
const loadingTrend = ref(false)
const comparison = ref<Comparison | null>(null)
const trend = ref<Trend | null>(null)
const trendMetric = ref('valid_accuracy')

const trendMetricOptions = [
  { label: '有效字段精度', value: 'valid_accuracy' },
  { label: '全部字段精度', value: 'all_accuracy' },
  { label: '账票完全正确率', value: 'bill_exact_accuracy' },
  { label: '行完全正确率', value: 'row_exact_accuracy' },
  { label: '系统漏检率', value: 'system_miss_rate' },
  { label: '系统介入率', value: 'system_intervention_rate' },
  { label: 'needReview 标记覆盖率', value: 'need_review_coverage' }
]

function pct(value: number | null | undefined) {
  return value == null ? 'N/A' : (value * 100).toFixed(2) + '%'
}
function signedPp(value: number | null) {
  if (value == null) return 'N/A'
  return (value > 0 ? '+' : '') + value.toFixed(2) + ' pp'
}
function deltaClass(item: MetricDelta) {
  if (item.delta == null || item.direction === 'neutral' || item.delta === 0) return 'delta-neutral'
  return (item.direction === 'higher' ? item.delta > 0 : item.delta < 0) ? 'delta-good' : 'delta-bad'
}
function reportLabel(row: Report) {
  const time = row.created_at?.replace('T', ' ').slice(0, 19) || ''
  const scope = row.scope?.selection ? '自定义字段' : '全部字段'
  const types = row.scope?.bill_types?.length ? ' · ' + row.scope.bill_types.join('/') : ''
  return row.recognition_date + ' · ' + time + ' · ' + scope + types + ' · ' + row.run_id.slice(0, 8)
}
function formatMetric(item: MetricDelta, side: 'baseline' | 'target') {
  return pct(item[side])
}
function accuracyDelta(row: DimensionDelta): MetricDelta | undefined {
  return row.metrics?.find((item) => item.key === 'valid_accuracy')
}
const comparisonMetricRows = computed(() => {
  if (!comparison.value?.comparable) return []
  return [
    ...(comparison.value.accuracy?.metrics ?? []),
    ...(comparison.value.accuracy?.bill_exact_accuracy ? [comparison.value.accuracy.bill_exact_accuracy] : []),
    ...(comparison.value.rows?.metrics ?? []),
    ...(comparison.value.system_review?.metrics ?? [])
  ]
})
const trendCoordinates = computed(() => {
  const points = trend.value?.points ?? []
  const values = points.map((point) => {
    const value = point[trendMetric.value as keyof TrendPoint]
    return typeof value === 'number' ? value : null
  })
  const valid = values.filter((value): value is number => value !== null)
  if (!valid.length) return []
  const min = Math.min(0, ...valid)
  const max = Math.max(1, ...valid)
  return values.map((value, index) => value === null ? null : ({
    x: points.length <= 1 ? 50 : 12 + index * (276 / (points.length - 1)),
    y: 88 - ((value - min) / ((max - min) || 1)) * 72,
    value,
    point: points[index]
  })).filter((item): item is {x:number;y:number;value:number;point:TrendPoint} => item !== null)
})
const trendPolyline = computed(() => trendCoordinates.value.map((item) => String(item.x) + ',' + String(item.y)).join(' '))
const trendMetricLabel = computed(() => trendMetricOptions.find((item) => item.value === trendMetric.value)?.label ?? '')

async function loadReportOptions() {
  const options: Report[] = []
  for (let nextPage = 1; ; nextPage++) {
    const result = await apiGet<{ items: Report[]; total: number }>(
      '/reports?page=' + nextPage + '&page_size=200'
    )
    options.push(...result.items)
    if (!result.items.length || options.length >= result.total) break
  }
  reportOptions.value = options
}
async function refreshReports() {
  await Promise.all([load(), loadReportOptions()])
}
async function load() {
  loading.value = true
  error.value = ''
  try {
    const data = await apiGet<{items: Report[]; total: number}>('/reports?page=' + page.value + '&page_size=' + pageSize)
    reports.value = data.items
    total.value = data.total
    selectedRunIds.value = []
    if (page.value > 1 && !data.items.length && data.total > 0) { page.value--; await load(); return }
    if (!data.total) { baselineRunId.value=''; targetRunId.value=''; trendRunId.value=''; comparison.value=null; trend.value=null }
    if (!baselineRunId.value && reports.value.length) baselineRunId.value = reports.value[Math.min(1, reports.value.length - 1)].run_id
    if (!targetRunId.value && reports.value.length) targetRunId.value = reports.value[0].run_id
    if (!trendRunId.value && reports.value.length) trendRunId.value = reports.value[0].run_id
  } catch (err) {
    error.value = err instanceof Error ? err.message : '历史报告加载失败'
  } finally {
    loading.value = false
  }
}
async function compareSelected() {
  if (!baselineRunId.value || !targetRunId.value || baselineRunId.value === targetRunId.value) {
    error.value = '请选择两个不同的评测版本'
    return
  }
  comparing.value = true
  comparison.value = null
  error.value = ''
  try {
    comparison.value = await apiGet<Comparison>(
      '/reports/compare?baseline_run_id=' + encodeURIComponent(baselineRunId.value) +
      '&target_run_id=' + encodeURIComponent(targetRunId.value)
    )
  } catch (err) {
    error.value = err instanceof Error ? err.message : '评测版本对比失败'
  } finally {
    comparing.value = false
  }
}
async function loadTrend() {
  if (!trendRunId.value) return
  loadingTrend.value = true
  trend.value = null
  error.value = ''
  try {
    trend.value = await apiGet<Trend>('/reports/' + encodeURIComponent(trendRunId.value) + '/trend')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '质量趋势加载失败'
  } finally {
    loadingTrend.value = false
  }
}
async function deleteSelectedReports(ids: string[]) {
  if (!ids.length || deleting.value) return
  try {
    await ElMessageBox.confirm(
      `确认从历史报告列表移除 ${ids.length} 份报告吗？移除后不参与版本对比和质量趋势；已生成快照和文件保留。`,
      '移除历史报告', {type:'warning',confirmButtonText:'确认移除',cancelButtonText:'取消'}
    )
  } catch { return }
  deleting.value=true
  error.value=''
  try {
    if(ids.length===1) await apiDelete('/reports/'+encodeURIComponent(ids[0]))
    else await apiPost('/reports/delete-batch',{run_ids:ids})
    comparison.value=null;trend.value=null
    await refreshReports()
    const currentIds = new Set(reportOptions.value.map(item=>item.run_id))
    if (!currentIds.has(baselineRunId.value)) baselineRunId.value=reportOptions.value[Math.min(1,reportOptions.value.length-1)]?.run_id??''
    if (!currentIds.has(targetRunId.value)) targetRunId.value=reportOptions.value[0]?.run_id??''
    if (!currentIds.has(trendRunId.value)) trendRunId.value=reportOptions.value[0]?.run_id??''
    ElMessage.success(`已移除 ${ids.length} 份报告，报告文件已保留`)
  } catch(err) {error.value=err instanceof Error?err.message:'报告移除失败'}
  finally {deleting.value=false}
}
function onReportSelectionChange(rows:Report[]) {selectedRunIds.value=rows.map(row=>row.run_id)}
function openReport(id: string, view: 'overview' | 'fields' | 'tables' = 'overview') {
  window.open('/api/v1/reports/' + encodeURIComponent(id) + '/html?view=' + view, '_blank', 'noopener')
}
function exportExcel(id: string) {
  window.location.href = '/api/v1/reports/' + id + '/excel'
}
onMounted(refreshReports)
</script>

<template>
  <section class="page-heading">
    <div><span class="eyebrow">REPORT ARCHIVE / PHASE 3.7</span><h1>历史报告与质量趋势</h1>
      <p>基于不可变评测快照，对比标准答案修订前后的质量变化</p></div>
    <el-button :loading="loading" @click="refreshReports">刷新</el-button>
  </section>
  <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/>
  <div class="report-tabs" role="tablist" aria-label="历史报告功能">
    <button v-for="item in tabItems" :key="item.value" type="button" role="tab"
      :aria-selected="activeSection===item.value" :class="{active:activeSection===item.value}"
      @click="activeSection=item.value">{{item.label}}</button>
  </div>

  <section v-show="activeSection==='compare'" class="analysis-panel">
    <div class="section-heading"><div><h2>历史评测版本对比</h2><p>仅允许相同日期、规则、评测范围、样本集合及原始 RESULT 哈希进行严格对比</p></div></div>
    <div class="selector-grid">
      <label>基线版本
        <el-select v-model="baselineRunId" filterable placeholder="选择较早的评测版本">
          <el-option v-for="row in reportOptions" :key="row.run_id" :label="reportLabel(row)" :value="row.run_id"/>
        </el-select>
      </label>
      <label>目标版本
        <el-select v-model="targetRunId" filterable placeholder="选择要对比的评测版本">
          <el-option v-for="row in reportOptions" :key="row.run_id" :label="reportLabel(row)" :value="row.run_id"/>
        </el-select>
      </label>
      <el-button type="primary" :loading="comparing" :disabled="!baselineRunId || !targetRunId || baselineRunId === targetRunId" @click="compareSelected">对比两个版本</el-button>
    </div>

    <div v-if="comparison && !comparison.comparable" class="incompatible">
      <strong>这两份报告暂不可直接比较</strong>
      <p v-for="reason in comparison.reasons" :key="reason">• {{ reason }}</p>
      <small>请重新选择同一识别日期、同一评测范围及同一批原始账票的历史报告。</small>
    </div>
    <template v-if="comparison?.comparable">
      <div class="comparison-summary">
        <div><small>候选账票</small><strong>{{ comparison.sample_summary?.candidate_bills }}</strong></div>
        <div><small>实际参与</small><strong>{{ comparison.sample_summary?.evaluated_bills }}</strong></div>
        <div><small>排除账票</small><strong>{{ comparison.sample_summary?.excluded_bills }}</strong></div>
        <div><small>答案已修订</small><strong>{{ comparison.sample_summary?.answer_changed_bills }}</strong></div>
      </div>
      <el-alert type="success" :closable="false" title="样本与计算口径一致，可以进行有效对比。标准答案版本差异作为本次质量变化对象。"/>
      <h3>核心指标变化</h3>
      <PaginatedTable :data="comparisonMetricRows" stripe size="small">
        <el-table-column prop="label" label="指标" min-width="150"/>
        <el-table-column label="基线版本" width="120"><template #default="{row}">{{ formatMetric(row, 'baseline') }}</template></el-table-column>
        <el-table-column label="目标版本" width="120"><template #default="{row}">{{ formatMetric(row, 'target') }}</template></el-table-column>
        <el-table-column label="变化" width="130"><template #default="{row}"><span :class="deltaClass(row)">{{ signedPp(row.delta_percentage_points) }}</span></template></el-table-column>
      </PaginatedTable>
      <h3>账票类型精度变化</h3>
      <PaginatedTable :data="comparison.bill_type_deltas ?? []" stripe size="small" empty-text="暂无账票类型明细">
        <el-table-column label="账票类型" min-width="180"><template #default="{row}">{{ row.identity.join(' / ') }}</template></el-table-column>
        <el-table-column label="基线精度" width="110"><template #default="{row}">{{ accuracyDelta(row) ? pct(accuracyDelta(row)?.baseline) : '—' }}</template></el-table-column>
        <el-table-column label="目标精度" width="110"><template #default="{row}">{{ accuracyDelta(row) ? pct(accuracyDelta(row)?.target) : '—' }}</template></el-table-column>
        <el-table-column label="精度变化" width="110"><template #default="{row}"><span v-if="accuracyDelta(row)" :class="deltaClass(accuracyDelta(row)!)">{{ signedPp(accuracyDelta(row)!.delta_percentage_points) }}</span><span v-else>—</span></template></el-table-column>
      </PaginatedTable>
      <h3>字段级质量变化</h3>
      <PaginatedTable :data="comparison.ordinary_field_deltas ?? []" stripe size="small" empty-text="暂无普通字段明细">
        <el-table-column label="账票类型 / 字段" min-width="230"><template #default="{row}">{{ row.identity.join(' / ') }}</template></el-table-column>
        <el-table-column label="基线精度" width="110"><template #default="{row}">{{ accuracyDelta(row) ? pct(accuracyDelta(row)?.baseline) : '—' }}</template></el-table-column>
        <el-table-column label="目标精度" width="110"><template #default="{row}">{{ accuracyDelta(row) ? pct(accuracyDelta(row)?.target) : '—' }}</template></el-table-column>
        <el-table-column label="精度变化" width="110"><template #default="{row}"><span v-if="accuracyDelta(row)" :class="deltaClass(accuracyDelta(row)!)">{{ signedPp(accuracyDelta(row)!.delta_percentage_points) }}</span><span v-else>—</span></template></el-table-column>
      </PaginatedTable>
      <h3>表格列级质量变化</h3>
      <PaginatedTable :data="comparison.table_column_deltas ?? []" stripe size="small" empty-text="暂无表格列明细">
        <el-table-column label="账票类型 / 表格 / 列" min-width="250"><template #default="{row}">{{ row.identity.join(' / ') }}</template></el-table-column>
        <el-table-column label="基线精度" width="110"><template #default="{row}">{{ accuracyDelta(row) ? pct(accuracyDelta(row)?.baseline) : '—' }}</template></el-table-column>
        <el-table-column label="目标精度" width="110"><template #default="{row}">{{ accuracyDelta(row) ? pct(accuracyDelta(row)?.target) : '—' }}</template></el-table-column>
        <el-table-column label="精度变化" width="110"><template #default="{row}"><span v-if="accuracyDelta(row)" :class="deltaClass(accuracyDelta(row)!)">{{ signedPp(accuracyDelta(row)!.delta_percentage_points) }}</span><span v-else>—</span></template></el-table-column>
      </PaginatedTable>
      <h3>标准答案版本变化</h3>
      <PaginatedTable :data="comparison.answer_versions ?? []" stripe size="small" empty-text="暂无账票版本明细">
        <el-table-column prop="bill_type" label="账票类型" width="140"/>
        <el-table-column prop="stem" label="账票文件" min-width="180"/>
        <el-table-column label="基线答案版本" width="120"><template #default="{row}">{{ row.baseline_answer_version }}</template></el-table-column>
        <el-table-column label="目标答案版本" width="120"><template #default="{row}">{{ row.target_answer_version }}</template></el-table-column>
        <el-table-column label="是否修订" width="100"><template #default="{row}"><el-tag :type="row.answer_changed ? 'success' : 'info'">{{ row.answer_changed ? '已修订' : '未变化' }}</el-tag></template></el-table-column>
      </PaginatedTable>
      <ul class="notes"><li v-for="note in comparison.notes" :key="note">{{ note }}</li></ul>
    </template>
  </section>

  <section v-show="activeSection==='trend'" class="analysis-panel">
    <div class="section-heading"><div><h2>质量趋势分析</h2><p>趋势只纳入与基准报告完全可比的历史评测版本，跨范围或跨日期报告自动排除</p></div></div>
    <div class="selector-grid trend-selectors">
      <label>趋势基准版本
        <el-select v-model="trendRunId" filterable placeholder="选择基准报告">
          <el-option v-for="row in reportOptions" :key="row.run_id" :label="reportLabel(row)" :value="row.run_id"/>
        </el-select>
      </label>
      <label>趋势指标
        <el-select v-model="trendMetric">
          <el-option v-for="item in trendMetricOptions" :key="item.value" :label="item.label" :value="item.value"/>
        </el-select>
      </label>
      <el-button :loading="loadingTrend" :disabled="!trendRunId" @click="loadTrend">生成趋势</el-button>
    </div>
    <div v-if="trend" class="trend-result">
      <div class="trend-meta">基准日期：{{ trend.recognition_date }} · 规则：{{ trend.rule_version }} · 可比版本：{{ trend.comparable_runs }} · 已排除不兼容报告：{{ trend.excluded_runs }}</div>
      <div v-if="trend.points.length" class="trend-chart">
        <div class="trend-title">{{ trendMetricLabel }}</div>
        <svg viewBox="0 0 300 100" role="img" :aria-label="trendMetricLabel + '趋势图'">
          <line x1="12" y1="16" x2="288" y2="16" class="grid-line"/>
          <line x1="12" y1="52" x2="288" y2="52" class="grid-line"/>
          <line x1="12" y1="88" x2="288" y2="88" class="grid-line"/>
          <polyline v-if="trendCoordinates.length > 1" :points="trendPolyline" class="trend-line" fill="none"/>
          <circle v-for="point in trendCoordinates" :key="point.point.run_id" :cx="point.x" :cy="point.y" r="3.5" class="trend-dot">
            <title>{{ point.point.created_at }} · {{ pct(point.value) }}</title>
          </circle>
        </svg>
        <div class="trend-endpoints"><span>{{ trend.points[0].created_at.slice(0, 16).replace('T', ' ') }}</span><strong>{{ pct(trendCoordinates[trendCoordinates.length - 1]?.value ?? null) }}</strong><span>{{ trend.points[trend.points.length - 1].created_at.slice(0, 16).replace('T', ' ') }}</span></div>
      </div>
      <el-empty v-else description="没有满足严格可比条件的历史版本" :image-size="56"/>
      <PaginatedTable :data="trend.points" stripe size="small">
        <el-table-column label="评测时间" min-width="170"><template #default="{row}">{{ row.created_at.replace('T', ' ').slice(0, 19) }}</template></el-table-column>
        <el-table-column prop="run_id" label="评测编号" min-width="190"/>
        <el-table-column label="有效字段精度" width="120"><template #default="{row}">{{ pct(row.valid_accuracy) }}</template></el-table-column>
        <el-table-column label="账票完全正确率" width="130"><template #default="{row}">{{ pct(row.bill_exact_accuracy) }}</template></el-table-column>
        <el-table-column label="系统漏检率" width="110"><template #default="{row}">{{ pct(row.system_miss_rate) }}</template></el-table-column>
        <el-table-column label="答案修订账票数" width="130"><template #default="{row}">{{ row.answer_changed_bills_vs_baseline }}</template></el-table-column>
      </PaginatedTable>
    </div>
  </section>

  <section v-show="activeSection==='list'" class="analysis-panel report-panel">
    <div class="section-heading"><div><h2>历史报告列表</h2><p>可移除报告关联，保留评测快照和文件；后续修改标准答案不会改变历史报告。</p></div>
      <el-button type="danger" plain :disabled="!selectedRunIds.length||deleting" :loading="deleting" @click="deleteSelectedReports([...selectedRunIds])">批量移除（{{selectedRunIds.length}}）</el-button></div>
    <el-table v-loading="loading" :data="reports" row-key="run_id" stripe empty-text="暂无历史评测报告" @selection-change="onReportSelectionChange">
      <el-table-column type="selection" width="45" />
      <el-table-column prop="recognition_date" label="识别日期" width="120"/>
      <el-table-column label="评测编号" min-width="160"><template #default="{row}"><span class="report-run-id" :title="row.run_id">{{row.run_id.slice(0,8)}}…</span></template></el-table-column>
      <el-table-column prop="rule_version" label="规则版本" width="100"/>
      <el-table-column label="有效字段精度" width="130"><template #default="{row}">{{ pct(row.summary.metrics.valid_accuracy) }}</template></el-table-column>
      <el-table-column label="系统介入率" width="120"><template #default="{row}">{{ pct(row.summary.system_review_metrics?.system_intervention_rate) }}</template></el-table-column>
      <el-table-column label="行完全正确率" width="130"><template #default="{row}">{{ pct(row.summary.row_metrics.row_exact_accuracy) }}</template></el-table-column>
      <el-table-column label="参与/排除" width="110"><template #default="{row}">{{ row.summary.evaluated_bills }} / {{ row.summary.excluded_bills }}</template></el-table-column>
      <el-table-column label="生成时间" min-width="150"><template #default="{row}">{{row.created_at.replace('T',' ').slice(0,19)}}</template></el-table-column>
      <el-table-column label="操作" min-width="340" fixed="right">
        <template #default="{row}">
          <el-button type="primary" link @click="openReport(row.run_id, 'overview')">精度总览</el-button>
          <el-button type="primary" link @click="openReport(row.run_id, 'fields')">文本字段</el-button>
          <el-button type="primary" link @click="openReport(row.run_id, 'tables')">表格字段</el-button>
          <el-button type="success" link @click="exportExcel(row.run_id)">导出 Excel</el-button>
          <el-button type="danger" link :disabled="deleting" @click="deleteSelectedReports([row.run_id])">移除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <ListPagination :page="page" :total="total" @change="next=>{page=next;void load()}"/>
  </section>
</template>

<style scoped>
.analysis-panel{background:#fff;border:1px solid #e8edf3;border-radius:10px;padding:18px;margin-bottom:16px}
.section-heading{display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:14px}
.section-heading h2{font-size:16px;margin:0 0 5px;color:#26364d}
.section-heading p{font-size:12px;color:#8492a6;margin:0;line-height:1.6}
.selector-grid{display:grid;grid-template-columns:minmax(220px,1fr) minmax(220px,1fr) auto;gap:12px;align-items:end;margin:14px 0}
.selector-grid label{display:flex;flex-direction:column;gap:6px;color:#52627a;font-size:12px}
.selector-grid .el-select{width:100%}
.incompatible{margin-top:14px;padding:14px;border:1px solid #f0d6a7;border-radius:8px;background:#fffaf0;color:#835d20;font-size:13px}
.incompatible p{margin:7px 0}.incompatible small{color:#9a7a45}
.comparison-summary{display:grid;grid-template-columns:repeat(4,minmax(100px,1fr));gap:10px;margin:14px 0}
.comparison-summary>div{padding:12px;background:#f6f8fb;border-radius:8px}
.comparison-summary small{display:block;color:#8290a3;font-size:11px;margin-bottom:5px}
.comparison-summary strong{font-size:21px;color:#2e405a}
.analysis-panel h3{font-size:13px;color:#42536c;margin:18px 0 8px}
.delta-good{color:#16845c;font-weight:600}.delta-bad{color:#c45a48;font-weight:600}.delta-neutral{color:#8492a6}
.notes{padding-left:18px;color:#7e8da1;font-size:11px;line-height:1.8}
.trend-meta{font-size:12px;color:#8290a3;margin:12px 0}
.trend-chart{border:1px solid #edf0f4;border-radius:8px;padding:14px;margin:12px 0}
.trend-title{font-size:13px;font-weight:600;color:#3f526d}
.trend-chart svg{width:100%;height:150px;overflow:visible;margin-top:8px}
.grid-line{stroke:#e8edf3;stroke-width:1;stroke-dasharray:3 3}
.trend-line{stroke:#4786c8;stroke-width:2.5;stroke-linecap:round;stroke-linejoin:round}
.trend-dot{fill:#4786c8;stroke:white;stroke-width:1.5}
.trend-endpoints{display:flex;justify-content:space-between;align-items:center;color:#8996a8;font-size:10px}
.trend-endpoints strong{font-size:15px;color:#345c87}
.pagination{display:flex;justify-content:flex-end;padding-top:14px}
@media(max-width:700px){.selector-grid{grid-template-columns:1fr}.comparison-summary{grid-template-columns:repeat(2,1fr)}.analysis-panel{padding:12px}}

/* Phase 9: reports-first information hierarchy */
.report-tabs{display:flex;gap:6px;border-bottom:1px solid #e2e8f0;margin:0 0 16px;overflow-x:auto}
.report-tabs button{background:transparent;border:0;border-bottom:2px solid transparent;color:#64748b;font-size:13px;padding:12px 16px;white-space:nowrap}
.report-tabs button.active{border-color:#2563eb;color:#1d4ed8;font-weight:600}
.report-tabs button:hover{color:#1d4ed8}
.report-run-id{color:#2563eb;font-variant-numeric:tabular-nums;cursor:help}
.analysis-panel{padding:18px}.selector-grid{gap:10px}.trend-chart{background:#fff}
@media(max-width:800px){.selector-grid{grid-template-columns:1fr}.analysis-panel{padding:12px}}
</style>
