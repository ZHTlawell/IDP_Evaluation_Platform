<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { apiGet, apiPost, apiPut } from '../../api/client'
import ListPagination from '../../components/ListPagination.vue'
import PaginatedTable from '../../components/PaginatedTable.vue'

type Report = { run_id: string; recognition_date: string; rule_version: string; created_at: string }
type Issue = {
  id: string; category: string; issue_code: string; title: string
  dimension_type: string; bill_type?: string; field_name?: string; column_name?: string
  severity: string; status: string; description: string
  current_value: number | null; baseline_value: number | null; delta: number | null
  occurrence_count: number; status_note: string; latest_run_id: string
  last_seen_at: string; evidence: Record<string, unknown>
  root_cause: string; root_cause_note: string
}
type BillLink = {
  id: string; run_id: string; snapshot_bill_id: string; bill_type: string | null
  stem: string; source_relative_path: string; recognition_date: string
  answer_version: number | null; result_json_sha256: string
  answer_json_sha256: string | null; metric_key: string | null
  error_count: number; evidence: Record<string, unknown>
}
type Fix = {
  id: string; fix_type: string; description: string; version_reference: string
  baseline_run_id: string; verification_run_id: string | null
  verification_status: string; metric_key: string | null
  before_value: number | null; after_value: number | null; delta: number | null
  comparison: Record<string, any>
}
type IssueEvent = {
  id: string; event_type: string; actor: string; note: string
  payload: Record<string, unknown>; created_at: string
}
type IssueDetail = Issue & {
  observations: Array<{
    run_id: string; recognition_date: string | null; created_at: string
    observed_value: number | null; baseline_value: number | null
    delta: number | null; evidence: Record<string, unknown>
  }>
  bill_links: BillLink[]; fixes: Fix[]; events: IssueEvent[]
}
type Overview = {
  total: number; open: number; confirmed: number; in_progress: number
  resolved: number; ignored: number
  by_category: Record<string, number>; by_severity: Record<string, number>
}
type TrendPoint = {
  recognition_date: string; category: string; observations: number
  unique_issues: number; high: number; medium: number; low: number
}
type AnalysisResult = {
  run_id: string; baseline_run_id: string | null; baseline_available: boolean
  created_issues: number; new_observations: number; detected_findings: number
  skipped_low_sample_metrics: number
}

const router=useRouter()
const activeTab=ref('issues')
const detailTab=ref('overview')
const filterSeverity=ref('')
const issueSearch=ref('')
const fixEditorOpen=ref(false)
const verifyChoices=ref<Record<string,string>>({})
const evidenceOpen=ref(false)
const reportPage=ref(1)
const reportHasMore=ref(true)
const loadedReportCount=ref(0)
const reportLoadingMore=ref(false)
const reports = ref<Report[]>([])
const issues = ref<Issue[]>([])
const issuePage = ref(1)
const issueTotal = ref(0)
const overview = ref<Overview | null>(null)
const trend = ref<TrendPoint[]>([])
const selectedRunId = ref('')
const selectedIssue = ref<IssueDetail | null>(null)
const drawerVisible = ref(false)
const filterStatus = ref('')
const filterCategory = ref('')
const editStatus = ref('OPEN')
const editNote = ref('')
const rootCause = ref('UNCLASSIFIED')
const rootCauseNote = ref('')
const fixType = ref('MODEL_VERSION')
const fixDescription = ref('')
const fixVersion = ref('')

const rootCauseSaving = ref(false)
const fixSaving = ref(false)
const verifyingFixId = ref('')
const loading = ref(false)
const analyzing = ref(false)
const saving = ref(false)
const error = ref('')
const analysisResult = ref<AnalysisResult | null>(null)

const statusOptions = [
  { label: '待确认', value: 'OPEN' }, { label: '已确认', value: 'CONFIRMED' },
  { label: '处理中', value: 'IN_PROGRESS' }, { label: '已解决', value: 'RESOLVED' },
  { label: '已忽略', value: 'IGNORED' }
]
const categoryOptions = [
  { label: '识别质量', value: 'RECOGNITION_QUALITY' },
  { label: '系统校验', value: 'SYSTEM_REVIEW' }, { label: '数据质量', value: 'DATA_QUALITY' }
]
const rootCauseOptions = [
  { label: '待分析', value: 'UNCLASSIFIED' },
  { label: '模型识别问题', value: 'MODEL_RECOGNITION' },
  { label: 'Prompt / 提示词规则', value: 'PROMPT_RULE' },
  { label: '标准答案 / 人工标注', value: 'GROUND_TRUTH' },
  { label: '系统校验规则', value: 'SYSTEM_VALIDATION' },
  { label: '数据质量 / 标记缺失', value: 'DATA_QUALITY' },
  { label: '源文件质量', value: 'SOURCE_DOCUMENT' },
  { label: '数据处理 / 导入链路', value: 'DATA_PIPELINE' },
  { label: '其他', value: 'OTHER' }
]
const fixTypeOptions = [
  { label: '模型版本调整', value: 'MODEL_VERSION' },
  { label: 'Prompt 版本调整', value: 'PROMPT_VERSION' },
  { label: '系统规则修复', value: 'SYSTEM_RULE' },
  { label: '标准答案修订', value: 'GROUND_TRUTH_REVISION' },
  { label: '数据处理修复', value: 'DATA_PIPELINE' },
  { label: '源文件重新处理', value: 'SOURCE_REPROCESS' },
  { label: '其他', value: 'OTHER' }
]
const metricLabels:Record<string,string>={
 valid_accuracy:'有效字段精度',all_accuracy:'整体字段精度',miss_rate:'漏识别率',
 extra_rate:'多识别率',system_intervention_rate:'系统介入率',
 false_positive_rate:'系统误报率',coverage:'标记覆盖率',
 missing_row_rate:'表格缺失行率',extra_row_rate:'表格多识别行率',
 excluded_bills:'排除账票数'
}
const evidenceMetricLabel=(value:unknown)=>metricLabels[String(value??'')]||String(value??'未标明指标')
const statusLabel = (value: string) => statusOptions.find(x => x.value === value)?.label ?? value
const categoryLabel = (value: string) => categoryOptions.find(x => x.value === value)?.label ?? value
const severityLabel = (value: string) => ({ HIGH: '高', MEDIUM: '中', LOW: '低' }[value] ?? value)
const metricText = (value: number | null | undefined) => value == null ? 'N/A' : (value * 100).toFixed(2) + '%'
const issueMetricText = (issue: Issue, value: number | null | undefined) =>
  value == null ? 'N/A' : issue.evidence.metric === 'excluded_bills' ? String(value) : metricText(value)
const deltaText = (value: number | null | undefined) =>
  value == null ? 'N/A' : (value > 0 ? '+' : '') + (value * 100).toFixed(2) + ' pp'
const observationValueText = (item: IssueDetail['observations'][number]) =>
  item.observed_value == null ? 'N/A' : item.evidence.metric === 'excluded_bills' ? String(item.observed_value) : metricText(item.observed_value)
const observationBaselineText = (item: IssueDetail['observations'][number]) =>
  item.baseline_value == null ? 'N/A' : item.evidence.metric === 'excluded_bills' ? String(item.baseline_value) : metricText(item.baseline_value)
const selectedReport = computed(() => reports.value.find(x => x.run_id === selectedRunId.value))
async function openAnnotation(link:BillLink){
 try{
  if(!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(link.snapshot_bill_id)){
   throw new Error('历史账票标识无法定位，请检查原始评测快照')
  }
  // A snapshot link is only a reference: validate the current bill identity
  // before opening an editor. Do not silently select a different bill.
  const current=await apiGet<{id:string;stem:string;recognition_date:string;source_relative_path:string}>(
   '/bills/'+encodeURIComponent(link.snapshot_bill_id)+'/annotation'
  )
  if(current.id!==link.snapshot_bill_id || current.recognition_date!==link.recognition_date ||
     current.stem!==link.stem || current.source_relative_path!==link.source_relative_path){
    throw new Error('当前账票与历史评测快照不一致，已取消跳转；请先核对文件和版本')
  }
  await router.push({path:'/annotation',query:{recognition_date:link.recognition_date,bill:link.snapshot_bill_id}})
 }catch(err){
  ElMessage.warning(err instanceof Error?err.message:'历史账票不可访问，无法跳转')
 }
}
async function loadMoreReports(){
 if(reportLoadingMore.value||!reportHasMore.value)return
 reportLoadingMore.value=true
 try{
  const next=reportPage.value+1
  const data=await apiGet<{items:Report[];total:number}>('/reports?page='+next+'&page_size=200')
  const known=new Set(reports.value.map(x=>x.run_id))
  reports.value.push(...data.items.filter(x=>!known.has(x.run_id)))
  loadedReportCount.value+=data.items.length
  reportPage.value=next
  reportHasMore.value=loadedReportCount.value<data.total
 }catch(err){ElMessage.error(err instanceof Error?err.message:'加载更多报告失败')}
 finally{reportLoadingMore.value=false}
}

async function loadReports() {
  const data = await apiGet<{ items: Report[];total:number }>('/reports?page=1&page_size=200')
  const selected=reports.value.find(x=>x.run_id===selectedRunId.value)
  reports.value = data.items
  if(selected&&!reports.value.some(x=>x.run_id===selected.run_id))reports.value.push(selected)
  loadedReportCount.value=data.items.length
  reportPage.value=1
  reportHasMore.value=loadedReportCount.value<data.total
  if (!selectedRunId.value && reports.value.length) selectedRunId.value = reports.value[0].run_id
}
async function loadIssues() {
  const params = new URLSearchParams()
  if (filterStatus.value) params.set('status', filterStatus.value)
  if (filterCategory.value) params.set('category', filterCategory.value)
  if (filterSeverity.value) params.set('severity',filterSeverity.value)
  if (issueSearch.value.trim()) params.set('q',issueSearch.value.trim())
  params.set('page', String(issuePage.value)); params.set('page_size', '10')
  const data = await apiGet<{ items: Issue[]; total: number }>('/quality/issues?' + params.toString())
  issues.value = data.items
  issueTotal.value = data.total
  const maxPage = Math.max(1, Math.ceil(data.total / 10))
  if (issuePage.value > maxPage) { issuePage.value = maxPage; await loadIssues() }
}
function issueFilterChanged() { issuePage.value = 1; void loadIssues() }
async function loadOverview() { overview.value = await apiGet<Overview>('/quality/overview') }
async function loadTrend() {
  const data = await apiGet<{ points: TrendPoint[] }>('/quality/trend?limit=60')
  trend.value = data.points
}
async function loadAll() {
  loading.value = true; error.value = ''
  try { await Promise.all([loadReports(), loadIssues(), loadOverview(), loadTrend()]) }
  catch (err) { error.value = err instanceof Error ? err.message : '质量分析数据加载失败' }
  finally { loading.value = false }
}
async function analyzeSelected() {
  if (!selectedRunId.value) return
  try{
   await ElMessageBox.confirm(
    '将基于所选评测快照生成或更新质量问题记录，不会调用 IDP 上传或识别接口。确认执行？',
    '确认质量分析',{type:'info',confirmButtonText:'执行分析',cancelButtonText:'取消'}
   )
  }catch{return}
  analyzing.value = true; error.value = ''
  try {
    analysisResult.value = await apiPost<AnalysisResult>('/quality/analyze', { run_id: selectedRunId.value })
    await Promise.all([loadIssues(), loadOverview(), loadTrend()])
    ElMessage.success('质量分析完成，问题记录已更新')
  } catch (err) { error.value = err instanceof Error ? err.message : '质量分析失败' }
  finally { analyzing.value = false }
}
async function openIssue(row: Issue, preserveTab = false) {
  try {
    selectedIssue.value = await apiGet<IssueDetail>('/quality/issues/' + row.id)
    drawerVisible.value = true
    if(!preserveTab){
      detailTab.value='overview'
      evidenceOpen.value=false
      fixEditorOpen.value=false
      verifyChoices.value={}
    }
    editStatus.value = selectedIssue.value.status
    editNote.value = selectedIssue.value.status_note
    rootCause.value = selectedIssue.value.root_cause || 'UNCLASSIFIED'
    rootCauseNote.value = selectedIssue.value.root_cause_note || ''

  } catch (err) { ElMessage.error(err instanceof Error ? err.message : '问题详情加载失败') }
}
async function saveIssue() {
  if (!selectedIssue.value) return
  saving.value = true
  try {
    await apiPut('/quality/issues/' + selectedIssue.value.id, { status: editStatus.value, note: editNote.value })
    const current = selectedIssue.value
    await openIssue(current,true)
    await Promise.all([loadIssues(), loadOverview()])
    ElMessage.success('问题处理状态已更新')
  } catch (err) { ElMessage.error(err instanceof Error ? err.message : '保存失败') }
  finally { saving.value = false }
}
async function saveRootCause() {
  if (!selectedIssue.value) return
  rootCauseSaving.value = true
  try {
    await apiPut('/quality/issues/' + selectedIssue.value.id + '/root-cause', {
      root_cause: rootCause.value, note: rootCauseNote.value
    })
    await openIssue(selectedIssue.value,true)
    ElMessage.success('根因分类已保存')
  } catch (err) { ElMessage.error(err instanceof Error ? err.message : '根因分类保存失败') }
  finally { rootCauseSaving.value = false }
}
async function createFix() {
  if (!selectedIssue.value || !fixDescription.value.trim()) return
  fixSaving.value = true
  try {
    await apiPost('/quality/issues/' + selectedIssue.value.id + '/fixes', {
      fix_type: fixType.value, description: fixDescription.value,
      version_reference: fixVersion.value
    })
    fixEditorOpen.value=false
    fixDescription.value = ''
    fixVersion.value = ''
    await openIssue(selectedIssue.value,true)
    ElMessage.success('修复记录已创建')
  } catch (err) { ElMessage.error(err instanceof Error ? err.message : '修复记录创建失败') }
  finally { fixSaving.value = false }
}
async function verifyFix(fix: Fix) {
  if (!selectedIssue.value || !verifyChoices.value[fix.id]) {
    ElMessage.warning('请先选择修复后的评测报告')
    return
  }
  try{
   await ElMessageBox.confirm(
    '修复效果验证将写入历史结果，已有验证不能覆盖。确认以当前报告进行验证？',
    '确认修复验证',{type:'warning',confirmButtonText:'确认验证',cancelButtonText:'取消'}
   )
  }catch{return}
  verifyingFixId.value = fix.id
  try {
    const result = await apiPost<Fix>(
      '/quality/issues/' + selectedIssue.value.id + '/fixes/' + fix.id + '/verify',
      { verification_run_id: verifyChoices.value[fix.id] }
    )
    delete verifyChoices.value[fix.id]
    await openIssue(selectedIssue.value,true)
    await loadIssues()
    const status = result.verification_status
    ElMessage[status === 'VERIFIED' ? 'success' : status === 'INCONCLUSIVE' ? 'warning' : 'info'](
      status === 'VERIFIED' ? '修复验证通过' : status === 'PARTIAL' ? '指标有所改善，但仍需继续优化' :
      status === 'INCONCLUSIVE' ? '当前报告不可比或样本不足，无法下结论' : '修复验证未通过，请检查回归证据'
    )
  } catch (err) { ElMessage.error(err instanceof Error ? err.message : '修复验证失败') }
  finally { verifyingFixId.value = '' }
}
const fixStatusLabel = (value: string) => ({
  PENDING: '待验证', VERIFIED: '验证通过', PARTIAL: '部分改善',
  FAILED: '验证未通过', INCONCLUSIVE: '无法判定'
}[value] ?? value)
const eventLabel = (value: string) => ({
  ISSUE_CREATED: '发现问题', STATUS_UPDATED: '更新处理状态', STATUS_REOPENED: '问题重新打开',
  ROOT_CAUSE_UPDATED: '更新根因分类', FIX_CREATED: '登记修复',
  FIX_VERIFIED: '完成修复验证'
}[value] ?? value)
const fixTypeLabel = (value: string) => fixTypeOptions.find(x => x.value === value)?.label ?? value
onMounted(loadAll)
</script>

<template>
  <section class="page-heading">
    <div><h1>质量分析</h1>
      <p>从历史评测快照发现异常，沉淀证据并追踪重复问题</p></div>
    <el-button :loading="loading" @click="loadAll">刷新数据</el-button>
  </section>
  <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/>
  <p class="quality-note">仅基于历史评测快照发现排查线索；低样本量不自动生成问题，质量阈值不等于 Bug 判定。</p>

  <section class="summary-grid" v-loading="loading">
    <article class="summary-card"><span>问题总数</span><strong>{{ overview?.total ?? '—' }}</strong></article>
    <article class="summary-card"><span>待确认</span><strong>{{ overview?.open ?? '—' }}</strong></article>
    <article class="summary-card"><span>处理中</span><strong>{{ overview?.in_progress ?? '—' }}</strong></article>
    <article class="summary-card"><span>已解决</span><strong>{{ overview?.resolved ?? '—' }}</strong></article>
  </section>


  <section id="quality-analyze" class="panel">
    <div class="panel-heading"><div><h2>执行质量分析</h2><p>选择评测报告，检查质量阈值及可比的历史版本</p></div></div>
    <div class="analyze-controls">
      <el-select v-model="selectedRunId" filterable placeholder="选择历史评测报告">
        <el-option v-for="item in reports" :key="item.run_id"
          :label="item.recognition_date + ' · ' + item.created_at.replace('T',' ').slice(0,19) + ' · ' + item.run_id.slice(0,8)"
          :value="item.run_id"/>
      </el-select>
      <el-button v-if="reportHasMore" plain :loading="reportLoadingMore" @click="loadMoreReports">加载更多报告</el-button>
      <el-button type="primary" :loading="analyzing" :disabled="!selectedRunId" @click="analyzeSelected">分析选中报告</el-button>
    </div>
    <div v-if="analysisResult" class="analysis-result">
      <span>发现 {{ analysisResult.detected_findings }} 项线索</span>
      <span>新增问题 {{ analysisResult.created_issues }} 项</span>
      <span>新增观测 {{ analysisResult.new_observations }} 条</span>
      <span>低样本跳过 {{ analysisResult.skipped_low_sample_metrics }} 项</span>
      <el-tag :type="analysisResult.baseline_available ? 'success' : 'info'">
        {{ analysisResult.baseline_available ? '已使用可比基线' : '无可比基线，仅检查绝对阈值' }}
      </el-tag>
    </div>
    <div v-if="selectedReport" class="muted">当前报告：{{ selectedReport.recognition_date }} · 规则 {{ selectedReport.rule_version }}</div>
  </section>

  <el-tabs v-model="activeTab" class="quality-tabs"><el-tab-pane label="问题清单" name="issues"/><el-tab-pane label="问题趋势" name="trend"/></el-tabs>
  <section v-if="activeTab === 'issues'" id="quality-issues" class="panel">
    <div class="panel-heading"><div><h2>质量问题清单</h2><p>相同类别、问题类型和字段维度聚合为同一问题，累计跨评测版本的出现次数</p></div>
      </div>
    <div class="filters">
      <el-input v-model="issueSearch" clearable placeholder="搜索全部问题、账票或字段" @keyup.enter="issueFilterChanged" @clear="issueFilterChanged" style="max-width:260px"/>
      <el-select v-model="filterStatus" clearable placeholder="全部状态" @change="issueFilterChanged">
        <el-option v-for="item in statusOptions" :key="item.value" :label="item.label" :value="item.value"/>
      </el-select>
      <el-select v-model="filterCategory" clearable placeholder="全部类别" @change="issueFilterChanged">
        <el-option v-for="item in categoryOptions" :key="item.value" :label="item.label" :value="item.value"/>
      </el-select>
      <el-select v-model="filterSeverity" clearable placeholder="全部严重程度" @change="issueFilterChanged">
        <el-option label="高" value="HIGH"/><el-option label="中" value="MEDIUM"/><el-option label="低" value="LOW"/>
      </el-select>
      <el-button type="primary" plain @click="issueFilterChanged">查询</el-button>
    </div>
    <el-table :data="issues" stripe v-loading="loading" empty-text="暂无质量问题。选择历史报告并执行质量分析。" @row-click="(row:Issue)=>openIssue(row)">
      <el-table-column label="严重程度" width="100"><template #default="{row}">
        <el-tag :type="row.severity === 'HIGH' ? 'danger' : row.severity === 'MEDIUM' ? 'warning' : 'info'">{{ severityLabel(row.severity) }}</el-tag>
      </template></el-table-column>
      <el-table-column label="问题" min-width="220"><template #default="{row}">
        <strong>{{ row.title }}</strong><small class="subline">{{ row.issue_code }}</small>
      </template></el-table-column>
      <el-table-column label="类别" width="110"><template #default="{row}">{{ categoryLabel(row.category) }}</template></el-table-column>
      <el-table-column label="账票 / 字段" min-width="170"><template #default="{row}">
        {{ row.bill_type || '—' }} / {{ row.field_name || row.column_name || row.dimension_type }}
      </template></el-table-column>
      <el-table-column label="当前值" width="105"><template #default="{row}">{{ issueMetricText(row, row.current_value) }}</template></el-table-column>
      <el-table-column label="出现次数" width="95"><template #default="{row}">{{ row.occurrence_count }}</template></el-table-column>
      <el-table-column label="状态" width="105"><template #default="{row}">
        <el-tag effect="plain" :type="row.status === 'RESOLVED' ? 'success' : row.status === 'IN_PROGRESS' ? 'warning' : 'info'">{{ statusLabel(row.status) }}</el-tag>
      </template></el-table-column>
      <el-table-column label="最近发现" min-width="165"><template #default="{row}">{{ row.last_seen_at.replace('T',' ').slice(0,19) }}</template></el-table-column>
    </el-table>
    <ListPagination :page="issuePage" :total="issueTotal" @change="next=>{issuePage=next;void loadIssues()}"/>
  </section>

  <section v-if="activeTab === 'trend'" id="quality-trend" class="panel">
    <div class="panel-heading"><div><h2>问题发生趋势</h2><p>按识别日期和类别统计历史观测次数，同时保留唯一问题数</p></div></div>
    <PaginatedTable :data="trend" stripe empty-text="执行质量分析后生成趋势">
      <el-table-column prop="recognition_date" label="识别日期" width="130"/>
      <el-table-column label="类别" width="120"><template #default="{row}">{{ categoryLabel(row.category) }}</template></el-table-column>
      <el-table-column prop="unique_issues" label="唯一问题数" width="120"/>
      <el-table-column prop="observations" label="问题观测次数" width="130"/>
      <el-table-column label="高 / 中 / 低" min-width="130"><template #default="{row}">{{ row.high }} / {{ row.medium }} / {{ row.low }}</template></el-table-column>
    </PaginatedTable>
  </section>

  <el-drawer v-model="drawerVisible" title="质量问题详情" size="min(840px, 95vw)" destroy-on-close>
    <template v-if="selectedIssue">
      <div class="detail-title">
        <el-tag :type="selectedIssue.severity === 'HIGH' ? 'danger' : selectedIssue.severity === 'MEDIUM' ? 'warning' : 'info'">{{ severityLabel(selectedIssue.severity) }}</el-tag>
        <el-tag effect="plain">{{ categoryLabel(selectedIssue.category) }}</el-tag>
        <h3>{{ selectedIssue.title }}</h3><p>{{ selectedIssue.description }}</p>
      </div>
      <div class="detail-metrics">
        <div><small>当前指标</small><strong>{{ issueMetricText(selectedIssue, selectedIssue.current_value) }}</strong></div>
        <div><small>基线指标</small><strong>{{ issueMetricText(selectedIssue, selectedIssue.baseline_value) }}</strong></div>
        <div><small>变化</small><strong>{{ deltaText(selectedIssue.delta) }}</strong></div>
        <div><small>重复次数</small><strong>{{ selectedIssue.occurrence_count }}</strong></div>
      </div>
      <el-tabs v-model="detailTab" class="issue-detail-tabs">
        <el-tab-pane label="问题概况" name="overview">
      <h4>根因分类（人工确认）</h4>
      <p class="section-hint">系统不自动推断根因。请结合原图、RESULT、标准答案及业务规则确认。</p>
      <label class="edit-label">根因类型</label>
      <el-select v-model="rootCause" class="full-width">
        <el-option v-for="item in rootCauseOptions" :key="item.value" :label="item.label" :value="item.value"/>
      </el-select>
      <label class="edit-label">根因说明</label>
      <el-input v-model="rootCauseNote" type="textarea" :rows="3" maxlength="2000" show-word-limit
        placeholder="记录支持该根因判断的证据；未确认时保持待分析"/>
      <el-button :loading="rootCauseSaving" @click="saveRootCause" class="save-button">保存根因分类</el-button>

      <h4>问题处理</h4>
      <label class="edit-label">处理状态</label>
      <el-select v-model="editStatus" class="full-width">
        <el-option v-for="item in statusOptions" :key="item.value" :label="item.label" :value="item.value"/>
      </el-select>
      <label class="edit-label">处理备注 / 归因说明</label>
      <el-input v-model="editNote" type="textarea" :rows="4" maxlength="2000" show-word-limit
        placeholder="记录是否为识别问题、标准答案问题、系统校验问题，或后续修复情况"/>
      <el-button type="primary" :loading="saving" @click="saveIssue" class="save-button">保存处理结果</el-button>
        </el-tab-pane>
        <el-tab-pane label="受影响账票" name="bills">
      <h4>受影响账票</h4>
      <PaginatedTable :data="selectedIssue.bill_links" size="small" stripe
        empty-text="当前评测快照未提供可定位到单张账票的明细">
        <el-table-column label="账票" min-width="145"><template #default="{row}">
          <span>{{row.stem}}</span>
        </template></el-table-column>
        <el-table-column prop="run_id" label="评测版本" min-width="135"/>
        <el-table-column prop="bill_type" label="账票类型" width="115"/>
        <el-table-column prop="source_relative_path" label="源文件路径" min-width="160"/>
        <el-table-column prop="answer_version" label="答案版本" width="85"/>
        <el-table-column prop="error_count" label="异常数" width="75"/>
        <el-table-column label="操作" width="90"><template #default="{row}">
          <el-button link type="primary" @click="openAnnotation(row)">查看账票</el-button>
        </template></el-table-column>
      </PaginatedTable>
      <p class="section-hint">关联依据来自评测快照的逐账票明细；只保存错误分类和哈希，不复制字段原始值。</p>

        </el-tab-pane>
        <el-tab-pane label="修复验证" name="fixes">
      <h4>修复记录与效果验证</h4>
      <el-button style="margin:10px 0" @click="fixEditorOpen=!fixEditorOpen">{{fixEditorOpen?"收起登记":"登记修复记录"}}</el-button>
      <div v-if="fixEditorOpen" class="fix-create">
        <label class="edit-label">修复类型</label>
        <el-select v-model="fixType" class="full-width">
          <el-option v-for="item in fixTypeOptions" :key="item.value" :label="item.label" :value="item.value"/>
        </el-select>
        <label class="edit-label">修复说明</label>
        <el-input v-model="fixDescription" type="textarea" :rows="3" maxlength="3000"
          placeholder="描述修改了什么，以及预期改善哪个指标"/>
        <label class="edit-label">版本 / 变更引用</label>
        <el-input v-model="fixVersion" maxlength="160" placeholder="例如 model-v2.1 / prompt-v5 / rule-2026.12"/>
        <el-button type="primary" :loading="fixSaving" :disabled="!fixDescription.trim()"
          @click="createFix" class="save-button">登记修复记录</el-button>
        <p class="section-hint">默认以问题最近一次发现的评测版本作为修复前基线；登记修复不代表修复已生效。</p>
      </div>
      <div v-for="fix in selectedIssue.fixes" :key="fix.id" class="fix-card">
        <div class="fix-head">
          <strong>{{ fixTypeLabel(fix.fix_type) }}</strong>
          <el-tag :type="fix.verification_status === 'VERIFIED' ? 'success' : fix.verification_status === 'FAILED' ? 'danger' : fix.verification_status === 'PENDING' ? 'info' : 'warning'">
            {{ fixStatusLabel(fix.verification_status) }}
          </el-tag>
        </div>
        <p>{{ fix.description }}</p>
        <small>版本引用：{{ fix.version_reference || '未填写' }} · 修复前报告：{{ fix.baseline_run_id }} · 修复后报告：{{ fix.verification_run_id || '待验证' }}</small>
        <div v-if="fix.verification_status !== 'PENDING'" class="fix-result">
          <span>修复前：{{ issueMetricText(selectedIssue, fix.before_value) }}</span>
          <span>修复后：{{ issueMetricText(selectedIssue, fix.after_value) }}</span>
          <span>变化：{{ deltaText(fix.delta) }}</span>
          <p v-if="fix.comparison.decision_note">{{ fix.comparison.decision_note }}</p>
          <p v-for="reason in (fix.comparison.comparison_reasons || [])" :key="reason">{{ reason }}</p>
          <p v-for="regression in (fix.comparison.regression_findings || [])" :key="regression.issue_code">
            新回归：{{ regression.title }}（{{ regression.issue_code }}）
          </p>
        </div>
        <div v-if="fix.verification_status === 'PENDING'" class="verify-controls">
          <el-select v-model="verifyChoices[fix.id]" filterable placeholder="选择修复后的评测报告">
            <el-option v-for="item in reports.filter(x => x.run_id !== fix.baseline_run_id)"
              :key="item.run_id" :label="item.recognition_date + ' · ' + item.created_at.replace('T',' ').slice(0,19) + ' · ' + item.run_id.slice(0,8)"
              :value="item.run_id"/>
          </el-select>
          <el-button size="small" type="primary" :loading="verifyingFixId === fix.id"
            :disabled="!verifyChoices[fix.id]" @click="verifyFix(fix)">验证修复效果</el-button>
        </div>
      </div>
        </el-tab-pane>
        <el-tab-pane label="历史记录" name="history">
      <h4>操作审计</h4>
      <el-timeline>
        <el-timeline-item v-for="event in selectedIssue.events" :key="event.id" :timestamp="event.created_at">
          <strong>{{ eventLabel(event.event_type) }}</strong>
          <p v-if="event.note">{{ event.note }}</p>
        </el-timeline-item>
      </el-timeline>
      <h4>证据与指标明细</h4>
      <div class="evidence-summary">
        <div><small>质量指标</small><strong>{{evidenceMetricLabel(selectedIssue.evidence.metric)}}</strong></div>
        <div><small>当前值</small><strong>{{issueMetricText(selectedIssue,selectedIssue.current_value)}}</strong></div>
        <div><small>有效样本</small><strong>{{selectedIssue.evidence.sample_count ?? selectedIssue.evidence.valid_samples ?? '—'}}</strong></div>
      </div>
      <p class="section-hint">指标来自历史评测快照；是否属于模型问题须结合原图与标准答案人工确认。</p>
      <el-button size="small" @click="evidenceOpen=!evidenceOpen">{{evidenceOpen?'收起原始证据':'查看原始证据 JSON'}}</el-button>
      <pre v-if="evidenceOpen" class="evidence">{{ JSON.stringify(selectedIssue.evidence, null, 2) }}</pre>
      <h4>历史出现记录</h4>
      <el-timeline>
        <el-timeline-item v-for="item in selectedIssue.observations" :key="item.run_id" :timestamp="item.recognition_date || item.created_at">
          <strong>{{ observationValueText(item) }}</strong><p>评测版本：{{ item.run_id }}</p>
          <p v-if="item.baseline_value != null">基线：{{ observationBaselineText(item) }}；变化：{{ deltaText(item.delta) }}</p>
        </el-timeline-item>
      </el-timeline>
            </el-tab-pane>
      </el-tabs>
    </template>
  </el-drawer>
</template>

<style scoped>
.safety-note{display:flex;gap:12px;align-items:flex-start;padding:14px 17px;border:1px solid #dce8f8;background:#f3f7fd;border-radius:9px;color:#637795;font-size:12px;line-height:1.7;margin-bottom:20px}
.safety-note strong{white-space:nowrap;color:#315f9b}
.summary-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:18px}
.summary-card,.panel{background:white;border:1px solid #e9eef4;border-radius:11px}
.summary-card{padding:19px 21px}
.summary-card span,.summary-card small{display:block;color:#8492a5;font-size:11px}
.summary-card strong{display:block;font-size:27px;color:#243751;margin:10px 0 6px}
.panel{padding:22px;margin-bottom:17px}
.panel-heading{display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:15px}
.panel-heading h2{font-size:16px;color:#2a3b54;margin:0 0 6px}
.panel-heading p,.muted{font-size:11px;color:#8a98aa;margin:0;line-height:1.6}
.analyze-controls{display:flex;gap:12px;max-width:780px;margin:15px 0}
.analyze-controls .el-select{flex:1}
.analysis-result{display:flex;gap:15px;align-items:center;flex-wrap:wrap;margin:13px 0;padding:12px;background:#f5f8fc;border-radius:8px;color:#50617a;font-size:12px}
.filters{display:flex;gap:10px;margin:12px 0}.filters .el-select{width:180px}
.subline{display:block;color:#9aa6b5;font-size:10px;margin-top:4px}
.detail-title h3{font-size:17px;color:#2a3a51;margin:14px 0 8px}.detail-title p{font-size:12px;line-height:1.7;color:#728198}
.detail-metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:9px;margin:18px 0}
.detail-metrics>div{background:#f5f7fa;padding:12px;border-radius:8px}
.detail-metrics small,.detail-metrics strong{display:block}.detail-metrics small{font-size:10px;color:#8794a5}
.detail-metrics strong{font-size:17px;margin-top:6px;color:#31435c}
.edit-label{display:block;font-size:11px;color:#6e7d91;margin:13px 0 6px}.full-width{width:100%}.save-button{margin-top:14px}
.evidence{white-space:pre-wrap;overflow-wrap:anywhere;background:#f6f8fb;border-radius:8px;padding:13px;font-size:10px;color:#52637a;max-height:260px;overflow:auto}
.panel h4{font-size:13px;color:#3a4d68;margin:20px 0 10px}
.section-hint{font-size:11px;color:#8492a5;line-height:1.6;margin:6px 0 10px}
.fix-create{padding:13px;background:#f7f9fc;border:1px solid #e8edf4;border-radius:9px}
.fix-card{border:1px solid #e8edf4;border-radius:9px;padding:13px;margin:10px 0}
.fix-head{display:flex;align-items:center;justify-content:space-between;gap:10px}
.fix-card p{font-size:12px;color:#52637a;line-height:1.6}
.fix-card small{font-size:10px;color:#8b98a8;overflow-wrap:anywhere}
.verify-controls{display:flex;gap:9px;margin-top:12px}
.verify-controls .el-select{flex:1;min-width:0}
.fix-result{margin-top:10px;padding:10px;background:#f7f9fc;border-radius:7px;display:flex;gap:12px;flex-wrap:wrap;font-size:11px;color:#5d6e84}
.fix-result p{width:100%;margin:3px 0 0}
@media(max-width:600px){.verify-controls{flex-direction:column}}
@media(max-width:800px){.summary-grid{grid-template-columns:repeat(2,1fr)}.analyze-controls{flex-direction:column}.filters{flex-direction:column}.filters .el-select{width:100%}.detail-metrics{grid-template-columns:repeat(2,1fr)}.panel{padding:14px}}

.quality-shortcuts{display:flex;gap:6px;border-bottom:1px solid #e2e8f0;margin:0 0 14px;padding:0 3px 7px}
.quality-shortcuts a{padding:9px 14px;border-radius:5px;font-size:12px;color:#475569}.quality-shortcuts a:hover,.quality-shortcuts a:focus{background:#eff6ff;color:#2563eb}
#quality-issues,#quality-analyze,#quality-trend{scroll-margin-top:68px}
.summary-grid{gap:12px}.summary-card{border-color:#e2e8f0!important;box-shadow:none!important;border-radius:8px!important}.panel{margin-bottom:14px}
@media(max-width:700px){.quality-shortcuts{overflow-x:auto}.quality-shortcuts a{white-space:nowrap}}
</style>

<style scoped>
.quality-note{font-size:12px;color:#64748b;margin:8px 0 15px;line-height:1.6}
.evidence-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:10px 0}
.evidence-summary>div{border:1px solid #e2e8f0;border-radius:8px;padding:10px}
.evidence-summary small{display:block;color:#94a3b8;margin-bottom:6px}
.evidence-summary strong{font-size:13px;overflow-wrap:anywhere}
@media(max-width:580px){.evidence-summary{grid-template-columns:1fr}}
.summary-grid{gap:10px;margin-bottom:14px}
.summary-card{padding:10px 15px}
.summary-card strong{font-size:23px;margin:4px 0}
.panel{padding:16px;margin-bottom:12px}
.quality-tabs{margin:10px 0}
.filters{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.filters .el-select{width:155px}
.issue-detail-tabs{margin-top:14px}
@media(max-width:700px){.filters .el-select{width:100%}}
</style>
