<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { apiDelete, apiGet, apiPost, apiPut } from '../../api/client'
import PaginatedTable from '../../components/PaginatedTable.vue'

type BillOption = { id: string; stem: string; bill_type: string | null; annotation_state: string; has_exception: boolean }
type MarkerDistribution = { candidate_count: number; true_count: number; false_count: number; missing_count: number; null_count: number; invalid_count: number; valid_count: number; coverage: number | null }
type SystemFieldRanking = { rank: number; bill_type: string | null; field_key: string; name: string; review_trigger_count: number; miss_count: number; false_alarm_count: number; system_intervention_rate: number | null; miss_rate: number | null; coverage: number | null; candidate_samples: number; valid_samples: number; counts: Record<'TP' | 'FP' | 'FN' | 'TN', number> }
type CoverageWarning = { warning_type: 'DATA_COMPLETENESS'; is_product_defect: false; bill_id: string; bill_type: string | null; stem: string; dimensions: Array<{ dimension: 'overall' | 'ordinary_fields' | 'table_cells'; coverage: number; candidate_count: number; valid_count: number; true_count: number; false_count: number; missing_count: number; null_count: number; invalid_count: number }> }
type Metric = { counts: Record<string, number>; valid_accuracy: number | null; all_accuracy: number | null; miss_rate: number | null; extra_rate: number | null; valid_total: number; all_total: number }
type Summary = {
  candidate_bills: number; evaluated_bills: number; excluded_bills: number
  fully_correct_bills: number; bill_exact_accuracy: number | null
  metrics: Metric
  row_metrics: {
    matched_rows: number; added_rows: number; deleted_rows: number; cancelled_rows: number
    source_rows: number; answer_rows: number
    row_detection_rate: number | null; missing_row_rate: number | null
    extra_row_rate: number | null; row_exact_accuracy: number | null
  }
  ordinary_field_metrics: Array<{ bill_type: string | null; field_key: string; name: string; counts: Record<string, number>; valid_accuracy: number | null }>
  table_column_metrics: Array<{ bill_type: string | null; table: string; column: string; counts: Record<string, number>; valid_accuracy: number | null }>
  system_review_metrics: {
    counts: Record<'TP' | 'FP' | 'FN' | 'TN', number>
    valid_samples: number; candidate_samples: number; true_flag_count: number; false_flag_count: number
    missing_flag_count: number; null_flag_count: number; invalid_flag_count: number
    coverage: number | null; system_intervention_rate: number | null; miss_rate: number | null
    false_positive_rate: number | null; error_detection_rate: number | null; alert_precision: number | null
    flag_source: string; semantic_status: string
  }
  system_review_marker_distribution: { overall: MarkerDistribution; ordinary_fields: MarkerDistribution; table_cells: MarkerDistribution }
  system_review_coverage_threshold: number
  system_review_coverage_warnings: CoverageWarning[]
  system_review_field_rankings: SystemFieldRanking[]
  system_review_bill_type_metrics: Array<{ rank: number; bill_type: string | null; bill_count: number; overall: Summary['system_review_metrics']; ordinary_fields: Summary['system_review_metrics']; table_cells: Summary['system_review_metrics']; marker_distribution: { overall: MarkerDistribution; ordinary_fields: MarkerDistribution; table_cells: MarkerDistribution } }>
  system_review_field_metrics: Array<{ bill_type: string | null; field_key: string; name: string; counts: Record<'TP' | 'FP' | 'FN' | 'TN', number>; system_intervention_rate: number | null; miss_rate: number | null; coverage: number | null }>
  system_review_column_metrics: Array<{ bill_type: string | null; table: string; table_key: string; column: string; counts: Record<'TP' | 'FP' | 'FN' | 'TN', number>; system_intervention_rate: number | null; miss_rate: number | null; coverage: number | null }>
  exclusion_reasons: Record<string, number>
}
type Run = { run_id: string; status: string; recognition_date: string; summary: Summary; report_relative_path: string }
type CatalogTable = { table_key: string; table_name: string; columns: string[] }
type CatalogForm = { bill_type: string; bill_count: number; fields: Array<{ field_key: string; name: string }>; tables: CatalogTable[] }
type SavedConfig = { id: string; name: string; scope: Record<string, any> }
type FolderNode = { label: string; path: string; total: number; children: FolderNode[] }
type DatasetFolders = { dataset_id: string; dataset_name?: string; total: number; folders: FolderNode[] }
type FolderOption = { label: string; value: string; children?: FolderOption[] }
type AnswerSet = { id:string; name:string; dataset_name:string; recognition_date:string; folder_path:string; total:number; directory:string; skipped:unknown[];manifest_sha256:string;detached?:boolean }
type RowReview = {bill_id:string;stem:string;source_sha256:string;answer_sha256:string;
  tables:Array<{table_key:string;table_name:string;actual_rows:Record<string,unknown>[];answer_rows:Record<string,unknown>[];suggested:number[]}>}
type AnswerPlan = { answer_set:AnswerSet; candidate_bills:number; matched:number; excluded:number; unmatched_answers:number; exclusions:Array<{bill_id:string;stem:string;reason:string}>; unused_answers:Array<{source_relative_path:string;stem:string}>;row_reviews?:RowReview[] }
const route = useRoute()
const router = useRouter()
const activeResultTab=ref('overview')
const advancedConfigOpen=ref(false)
const resultBillType=ref('')
const resultSearch=ref('')
const onlyLowAccuracy=ref(false)

const navigationDatasetId = typeof route.query.dataset_id === 'string' ? route.query.dataset_id : ''
const navigationDate = typeof route.query.recognition_date === 'string' ? route.query.recognition_date : ''
const recognitionDate = ref(navigationDate || new Date().toISOString().slice(0, 10))
const independentMode = ref(false)
const targetFolderKey = ref(navigationDatasetId ? JSON.stringify([navigationDatasetId,'']) : '')
const targetFolder = computed(() => {
  if (!targetFolderKey.value) return null
  try {
    const [datasetId,folder] = JSON.parse(targetFolderKey.value) as [string,string]
    return {datasetId,folder}
  } catch { return null }
})
const datasets = ref<DatasetFolders[]>([])
const availableRecognitionDates=ref<Array<{recognition_date:string;total:number}>>([])
async function loadRecognitionDates(){
  const f=targetFolder.value
  availableRecognitionDates.value=[]
  if(!f)return
  const params=new URLSearchParams({dataset_id:f.datasetId})
  if(f.folder)params.set('folder_path',f.folder)
  try{
    const data=await apiGet<{items:Array<{recognition_date:string;total:number}>}>('/answer-sets/recognition-dates?'+params)
    if(targetFolder.value?.datasetId!==f.datasetId||targetFolder.value?.folder!==f.folder)return
    availableRecognitionDates.value=data.items
    if(!data.items.some(item=>item.recognition_date===recognitionDate.value))
      recognitionDate.value=data.items[0]?.recognition_date||''
  }catch(err){ElMessage.error(err instanceof Error?err.message:'识别日期列表加载失败')}
}
const directoryOptions = computed<FolderOption[]>(() => {
  const nested=(id:string,nodes:FolderNode[]):FolderOption[] => nodes.map(node=>({
    value:JSON.stringify([id,node.path]),label:node.label,children:nested(id,node.children)
  }))
  return datasets.value.map(ds=>({value:JSON.stringify([ds.dataset_id,'']),
    label:ds.dataset_name||ds.dataset_id,children:nested(ds.dataset_id,ds.folders)}))
})
const answerSets=ref<AnswerSet[]>([])
const answerSetId=ref('')
const detachingAnswerSet=ref(false)
const restoreAnswerSetDialog=ref(false)
const detachedAnswerSets=ref<AnswerSet[]>([])
const restoringAnswerSet=ref(false)
const plan=ref<AnswerPlan|null>(null)
const checking=ref(false)
const allowPartial=ref(false)
const manualMappings=ref<Record<string,{source_sha256:string;answer_sha256:string;tables:Record<string,(number|null)[]>}>>({})
const reviewDialog=ref(false)
const activeReview=ref<RowReview|null>(null)
const reviewDraft=ref<Record<string,number[]>>({})
const reviewReady=computed(()=>activeReview.value?.tables.every(table=>{
  const values=reviewDraft.value[table.table_key]||[]
  const selected=values.filter(v=>v>=0)
  return values.length===table.actual_rows.length&&values.every(v=>Number.isInteger(v)&&v>=-2&&v!==-1)&&new Set(selected).size===selected.length
})||false)
function rowText(row:Record<string,unknown>){
  return Object.entries(row).filter(([key])=>key!=='rowId').map(([key,value])=>key+': '+String(value??'')).join(' · ')
}
function openRowReview(review:RowReview){
  activeReview.value=review
  reviewDraft.value=Object.fromEntries(review.tables.map(t=>[t.table_key,[...t.suggested]]))
  reviewDialog.value=true
}
async function confirmRowMapping(){
  const review=activeReview.value
  if(!review||!reviewReady.value)return
  manualMappings.value={...manualMappings.value,[review.bill_id]:{
    source_sha256:review.source_sha256,answer_sha256:review.answer_sha256,
    tables:Object.fromEntries(Object.entries(reviewDraft.value).map(([key,values])=>[key,values.map(v=>v===-2?null:v)]))
  }}
  reviewDialog.value=false
  await checkMatching()
}
const selectedAnswerSet=computed(()=>answerSets.value.find(item=>item.id===answerSetId.value))
function independentScope(){
  const f=targetFolder.value
  return { recognition_date:recognitionDate.value, dataset_id:f?.datasetId,
    folder_path:f?.folder||'',answer_set_id:answerSetId.value,
    ...(selectedBillIds.value.length?{bill_ids:selectedBillIds.value}:{}),
    ...(selectedBillTypes.value.length?{bill_types:selectedBillTypes.value}:{}),
    ...(Object.keys(manualMappings.value).length?{manual_mappings:manualMappings.value}:{})}
}
function invalidatePlan(){plan.value=null;allowPartial.value=false}
function clearPlan(){invalidatePlan();manualMappings.value={}}
async function loadDirectoriesAndAnswers(){
  try{
    const [dirs,sets]=await Promise.all([
      apiGet<{items:DatasetFolders[]}>('/bills/folders'),
      apiGet<{items:AnswerSet[]}>('/answer-sets')
    ])
    datasets.value=dirs.items
    answerSets.value=sets.items
  }catch(err){ElMessage.error(err instanceof Error?err.message:'目录或标准答案集加载失败')}
}
async function openDetachedAnswerSets() {
  try {
    const result=await apiGet<{items:AnswerSet[]}>('/answer-sets?include_detached=true')
    detachedAnswerSets.value=result.items.filter(item=>item.detached)
    restoreAnswerSetDialog.value=true
  }catch(err){ElMessage.error(err instanceof Error?err.message:'已解除目录加载失败')}
}
async function restoreAnswerSetAssociation(id:string) {
  if(restoringAnswerSet.value)return
  restoringAnswerSet.value=true
  try {
    await apiPost('/answer-sets/'+encodeURIComponent(id)+'/restore')
    await loadDirectoriesAndAnswers()
    detachedAnswerSets.value=detachedAnswerSets.value.filter(item=>item.id!==id)
    answerSetId.value=id
    ElMessage.success('已恢复目录关联，复用原有标准答案文件')
    if(!detachedAnswerSets.value.length)restoreAnswerSetDialog.value=false
  }catch(err){ElMessage.error(err instanceof Error?err.message:'恢复目录关联失败')}
  finally{restoringAnswerSet.value=false}
}
async function removeAnswerSetAssociation() {
  const answer=selectedAnswerSet.value
  if(!answer||detachingAnswerSet.value||running.value||checking.value)return
  try {
    await ElMessageBox.confirm(
      `确认从平台移除标准答案目录「${answer.name}」的登记吗？目录内 ${answer.total} 份标准答案 JSON、清单及历史评测报告均不会删除。可通过「恢复已解除目录」重新关联原答案集。`,
      '解除标准答案目录关联',{type:'warning',confirmButtonText:'确认解除',cancelButtonText:'取消'}
    )
  }catch{return}
  detachingAnswerSet.value=true
  try{
    await apiDelete('/answer-sets/'+encodeURIComponent(answer.id))
    clearPlan()
    answerSetId.value=''
    await loadDirectoriesAndAnswers()
    ElMessage.success('目录关联已解除，标准答案文件保持不变')
  }catch(err){ElMessage.error(err instanceof Error?err.message:'解除目录关联失败')}
  finally{detachingAnswerSet.value=false}
}
async function checkMatching(){
  if(!independentMode.value||!targetFolder.value||!answerSetId.value||!isDataReady.value)return
  checking.value=true
  invalidatePlan()
  const scope=independentScope()
  const key=JSON.stringify(scope)
  try{
    const result=await apiPost<AnswerPlan>('/answer-sets/preview',scope)
    if(independentMode.value&&key===JSON.stringify(independentScope()))plan.value=result
  }catch(err){ElMessage.error(err instanceof Error?err.message:'匹配检查失败')}
  finally{checking.value=false}
}
async function changeMode(){
  clearPlan()
  selectedBillIds.value=[]
  run.value=null
  if(independentMode.value){
    await loadDirectoriesAndAnswers()
    await loadRecognitionDates()
  }
  await loadBills()
}
async function changeTargetFolder(){
  clearPlan()
  selectedBillIds.value=[]
  run.value=null
  await loadRecognitionDates()
  await loadBills()
}
const bills = ref<BillOption[]>([])
const selectedBillIds = ref<string[]>([])
const selectedBillTypes = ref<string[]>([])
const catalog = ref<CatalogForm[]>([])
const customSelection = ref(false)
const selectedTokensByType = ref<Record<string, string[]>>({})
const savedConfigs = ref<SavedConfig[]>([])
const configName = ref('')
const selectedConfigId = ref('')
const loadingBills = ref(false)
const running = ref(false)
const exportingExcel = ref(false)
const run = ref<Run | null>(null)
const showConfig = ref(true)
const error = ref('')
const loadedDate = ref('')
const expectedBillCount = ref(0)
const PAGE_SIZE = 200
const allBillsLoaded = computed(() => loadedDate.value===recognitionDate.value && bills.value.length === expectedBillCount.value && new Set(bills.value.map(x=>x.id)).size===expectedBillCount.value)
const estimatedExcluded=computed(()=>bills.value.filter(b=>b.annotation_state!=='ANNOTATED'||b.has_exception).length)
const isDataReady=computed(()=>!loadingBills.value && allBillsLoaded.value && !error.value && bills.value.length>0)
const selectedSet=computed(()=>new Set(selectedBillIds.value))
const scopedBills=computed(()=>selectedBillIds.value.length
  ? bills.value.filter(b=>selectedSet.value.has(b.id))
  : bills.value)
const scopeReady=computed(()=>scopedBills.value.filter(b=>b.annotation_state==='ANNOTATED'&&!b.has_exception).length)
const scopeExcluded=computed(()=>scopedBills.value.length-scopeReady.value)
const resultBillTypes=computed(()=>Array.from(new Set([
  ...(run.value?.summary.ordinary_field_metrics??[]),
  ...(run.value?.summary.table_column_metrics??[]),
].map(x=>x.bill_type).filter((x):x is string=>Boolean(x)))).sort())
const filteredOrdinary=computed(()=>filterResultRows(run.value?.summary.ordinary_field_metrics??[]))
const filteredColumns=computed(()=>filterResultRows(run.value?.summary.table_column_metrics??[]))
function filterResultRows<T extends {bill_type:string|null;valid_accuracy:number|null}>(rows:T[]):T[]{
  const keyword=resultSearch.value.trim().toLowerCase()
  return rows.filter(row=>(!resultBillType.value || row.bill_type===resultBillType.value)
    &&(!onlyLowAccuracy.value || (row.valid_accuracy!==null&&row.valid_accuracy<0.85))
    &&(!keyword || Object.values(row).some(v=>typeof v==='string'&&v.toLowerCase().includes(keyword))))
    .sort((a,b)=>(a.valid_accuracy??2)-(b.valid_accuracy??2))
}
const scopeLabel = computed(() => independentMode.value ? (targetFolder.value ? '指定目录 · '+scopedBills.value.length+' 张' : '请选择测试目录') : selectedBillIds.value.length ? '指定账票 ' + selectedBillIds.value.length + ' 张' : navigationDatasetId ? '未选择账票（不可执行）' : '该日期全部账票')

function pct(value: number | null): string {
  return value === null ? 'N/A' : (value * 100).toFixed(2) + '%'
}
function coverageDimensionLabel(value: string): string {
  return ({ overall: '总体', ordinary_fields: '普通字段', table_cells: '表格单元格' } as Record<string, string>)[value] || value
}
async function loadBills() {
  if (!recognitionDate.value || (independentMode.value&&!targetFolder.value)) {
    bills.value=[];expectedBillCount.value=0;loadedDate.value='';return
  }
  clearPlan()
  loadingBills.value = true
  loadedDate.value = ''
  expectedBillCount.value = 0
  try {
    const params = new URLSearchParams({ recognition_date: recognitionDate.value, page_size: String(PAGE_SIZE) })
    if (independentMode.value&&targetFolder.value){
      params.set('dataset_id',targetFolder.value.datasetId)
      if(targetFolder.value.folder)params.set('folder_path',targetFolder.value.folder)
    }else if (navigationDatasetId) params.set('dataset_id', navigationDatasetId)
    const items: BillOption[] = []
    let expectedTotal = -1
    for (let page = 1; ; page++) {
      params.set('page', String(page))
      const data = await apiGet<{ items: BillOption[]; total: number }>('/bills?' + params)
      if (expectedTotal < 0) expectedTotal = data.total
      if (data.total !== expectedTotal) throw new Error('账票列表扫描期间发生变化，请刷新后重试')
      items.push(...data.items)
      if (items.length >= expectedTotal) break
      if (!data.items.length || data.items.length > PAGE_SIZE) throw new Error('账票分页不完整，请刷新后重试')
    }
    if (new Set(items.map(x => x.id)).size !== items.length || items.length !== expectedTotal)
      throw new Error('账票分页出现重复或缺失，已阻止执行')
    bills.value = items
    expectedBillCount.value = expectedTotal
    error.value = ''
    if (navigationDatasetId&&!independentMode.value) selectedBillIds.value = items.map(x => x.id)
    else selectedBillIds.value = selectedBillIds.value.filter(id => items.some(x => x.id === id))
    await loadCatalog()
    await loadSavedConfigs()
    loadedDate.value = recognitionDate.value
  } catch (err) {
    if (navigationDatasetId) selectedBillIds.value = []
    expectedBillCount.value = 0
    error.value = err instanceof Error ? err.message : '账票清单加载失败'
  } finally {
    loadingBills.value = false
  }
}
async function loadCatalog() {
  const params = new URLSearchParams({ recognition_date: recognitionDate.value })
  selectedBillTypes.value.forEach(value => params.append('bill_types', value))
  if(independentMode.value) (selectedBillIds.value.length?selectedBillIds.value:bills.value.map(x=>x.id)).forEach(id=>params.append('bill_ids',id))
  const data = await apiGet<{ bill_types: CatalogForm[] }>('/evaluation/fields?' + params)
  catalog.value = data.bill_types
  for (const form of catalog.value) {
    if (!selectedTokensByType.value[form.bill_type]) selectedTokensByType.value[form.bill_type] = []
  }
}
async function loadSavedConfigs() {
  const data = await apiGet<{ items: SavedConfig[] }>('/evaluation/configs')
  savedConfigs.value = data.items
}
function buildSelection() {
  if (!customSelection.value) return null
  const fields_by_type: Record<string, string[]> = {}
  const table_columns_by_type: Record<string, Record<string, string[]>> = {}
  for (const form of catalog.value) {
    const fields: string[] = []
    const tables: Record<string, string[]> = {}
    for (const token of selectedTokensByType.value[form.bill_type] || []) {
      if (token.startsWith('F:')) fields.push(token.slice(2))
      if (token.startsWith('T:')) {
        const raw = token.slice(2)
        const split = raw.indexOf('::')
        if (split > 0) {
          const tableKey = raw.slice(0, split)
          ;(tables[tableKey] ||= []).push(raw.slice(split + 2))
        }
      }
    }
    fields_by_type[form.bill_type] = fields
    table_columns_by_type[form.bill_type] = tables
  }
  return { fields_by_type, table_columns_by_type }
}
function currentScope() {
  return {
    recognition_date: recognitionDate.value,
    ...(selectedBillIds.value.length ? { bill_ids: selectedBillIds.value } : {}),
    ...(selectedBillTypes.value.length ? { bill_types: selectedBillTypes.value } : {}),
    ...(customSelection.value ? { selection: buildSelection() } : {}),
  }
}
async function saveConfig() {
  if(independentMode.value){ElMessage.warning('独立答案集模式暂不支持保存旧式评测配置');return}
  const name = configName.value.trim()
  if (!name) { ElMessage.warning('请填写配置名称'); return }
  try {
    const payload = { name, scope: currentScope() }
    const saved = selectedConfigId.value
      ? await apiPut<SavedConfig>('/evaluation/configs/' + selectedConfigId.value, payload)
      : await apiPost<SavedConfig>('/evaluation/configs', payload)
    selectedConfigId.value = saved.id
    configName.value = saved.name
    await loadSavedConfigs()
    ElMessage.success('评测配置已保存')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存配置失败')
  }
}
async function applySavedConfig(id: string) {
  if(independentMode.value){ElMessage.warning('独立答案集模式暂不支持加载旧式评测配置');return}
  const config = savedConfigs.value.find(item => item.id === id)
  if (!config) return
  const scope = config.scope
  if (navigationDatasetId && scope.recognition_date && scope.recognition_date !== recognitionDate.value) {
    ElMessage.warning('测试集范围模式不允许加载其他日期的评测配置')
    return
  }
  recognitionDate.value = scope.recognition_date || recognitionDate.value
  if (!navigationDatasetId) selectedBillIds.value = scope.bill_ids || []
  selectedBillTypes.value = scope.bill_types || []
  customSelection.value = Boolean(scope.selection)
  selectedTokensByType.value = {}
  for (const [type, fields] of Object.entries(scope.selection?.fields_by_type || {})) {
    selectedTokensByType.value[type] = (fields as string[]).map(key => 'F:' + key)
  }
  for (const [type, tables] of Object.entries(scope.selection?.table_columns_by_type || {})) {
    const tokens = selectedTokensByType.value[type] || []
    for (const [tableKey, columns] of Object.entries(tables as Record<string, string[]>)) {
      for (const column of columns) tokens.push('T:' + tableKey + '::' + column)
    }
    selectedTokensByType.value[type] = tokens
  }
  await loadBills()
  configName.value = config.name
}
async function startEvaluation() {
  if(independentMode.value){
    if(!targetFolder.value||!answerSetId.value||!plan.value||!plan.value.matched||!isDataReady.value){
      ElMessage.warning('请先选择测试目录、标准答案集并完成匹配检查');return
    }
    if((plan.value.excluded||plan.value.unmatched_answers)&&!allowPartial.value){
      ElMessage.warning('匹配不完整，请确认排除项后选择部分评测');return
    }
    try{await ElMessageBox.confirm('使用选定答案集评测 '+plan.value.matched+' 张匹配账票，排除 '+plan.value.excluded+' 张，未匹配答案 '+plan.value.unmatched_answers+' 份。','确认独立答案评测',{type:'info',confirmButtonText:'开始评测',cancelButtonText:'取消'})}catch{return}
    running.value=true;error.value='';run.value=null
    try{
      run.value=await apiPost<Run>('/evaluation/tasks',{...independentScope(),allow_partial:allowPartial.value,
        answer_set_manifest_sha256:plan.value.answer_set.manifest_sha256,
        ...(customSelection.value?{selection:buildSelection()}:{})})
      activeResultTab.value='overview'
      ElMessage.success('评测完成，已生成独立历史报告')
    }catch(err){error.value=err instanceof Error?err.message:'评测执行失败'}
    finally{running.value=false}
    return
  }
  if (!recognitionDate.value || !isDataReady.value || (navigationDatasetId && (!selectedBillIds.value.length || !!error.value || !allBillsLoaded.value || selectedBillIds.value.some(id=>!bills.value.some(b=>b.id===id))))) {
    ElMessage.warning('请先完整加载并确认当前评测范围')
    return
  }
  try{
    await ElMessageBox.confirm(
      '本次将对 '+scopedBills.value.length+' 张候选账票执行本地评测，其中至少 '+scopeExcluded.value+' 张尚未标注或存在异常，实际排除以引擎规则为准。确认生成新的历史报告吗？',
      '确认评测范围',{type:'info',confirmButtonText:'开始评测',cancelButtonText:'取消'}
    )
  }catch{return}
  running.value = true
  error.value = ''
  run.value = null
  try {
    run.value = await apiPost<Run>('/evaluation/tasks', {
      recognition_date: recognitionDate.value,
      ...(navigationDatasetId ? { dataset_id: navigationDatasetId } : {}),
      ...(selectedBillIds.value.length ? { bill_ids: selectedBillIds.value } : {}),
      ...(selectedBillTypes.value.length ? { bill_types: selectedBillTypes.value } : {}),
      ...(customSelection.value ? { selection: buildSelection() } : {}),
    })
    activeResultTab.value='overview'
    ElMessage.success('评测完成，已生成独立历史报告')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '评测执行失败'
  } finally {
    running.value = false
  }
}
function openQuality(){
 if(!run.value)return
 void router.push({path:'/quality',query:{run_id:run.value.run_id}})
}
function navigateAnnotation(){
 void router.push({path:'/annotation',query:{
  ...(navigationDatasetId?{dataset_id:navigationDatasetId}:{}),
  recognition_date:recognitionDate.value,
 }})
}
function openReport() {
  if (run.value) window.open('/api/v1/reports/' + run.value.run_id + '/html?view=overview', '_blank', 'noopener')
}
function exportExcel() {
  if (!run.value || exportingExcel.value) return
  exportingExcel.value = true
  try {
    window.location.href = '/api/v1/reports/' + run.value.run_id + '/excel'
  } finally {
    window.setTimeout(() => { exportingExcel.value = false }, 1200)
  }
}
function chartWidth(value: number | null): string {
  if (value === null || !Number.isFinite(value) || value <= 0) return '0%'
  return Math.min(100, Math.max(0, value * 100)) + '%'
}
watch(recognitionDate, () => { run.value = null; invalidatePlan(); void loadBills() })
watch([answerSetId,selectedBillIds,selectedBillTypes],clearPlan,{deep:true})
onMounted(loadBills)
</script>

<template>
  <section class="page-heading">
    <div><h1>精度评测</h1>
      <p>以原始 RESULT JSON 为识别值，以人工确认的标准答案 JSON 为期望值；表格行按持久化关联关系评测</p></div>

  </section>
  <el-alert title="未标注、存在未关闭异常或行映射异常的账票将被排除。" type="info" :closable="false" show-icon class="notice"/>
  <el-alert v-if="navigationDatasetId" title="已从测试集管理进入：自动分页加载该日期全部账票并以账票 ID 限定评测；分页缺失、数据变化或未选择账票时阻止执行。" type="warning" :closable="false" class="notice"/>
  <div v-if="run" class="eval-config-toggle"><span>本次评测范围：{{scopeLabel}}</span><el-button text @click="showConfig=!showConfig">{{showConfig?'收起评测配置':'展开评测配置'}}</el-button></div>
  <section v-show="showConfig || !run" class="eval-config">
    <div class="config-title"><div><h2>评测范围</h2></div><el-tag effect="plain">{{ scopeLabel }}</el-tag></div>
    <div class="answer-mode-bar">
      <el-radio-group v-model="independentMode" @change="changeMode">
        <el-radio-button :value="false">当前识别记录的答案</el-radio-button>
        <el-radio-button :value="true">独立标准答案目录</el-radio-button>
      </el-radio-group>
    </div>
    <div v-if="independentMode" class="independent-config">
      <div><label>测试目录（已入库源文件）</label>
        <el-tree-select v-model="targetFolderKey" :data="directoryOptions" filterable check-strictly clearable
          placeholder="请选择测试目录" style="width:100%" @change="changeTargetFolder"/>
      </div>
      <div><label>标准答案目录</label>
        <el-select v-model="answerSetId" filterable clearable placeholder="选择已冻结的独立答案集" style="width:100%">
          <el-option v-for="answer in answerSets" :key="answer.id" :value="answer.id"
            :label="answer.name+' · '+answer.recognition_date+' · '+answer.total+' 份'"/>
        </el-select>
        <small v-if="selectedAnswerSet">{{selectedAnswerSet.directory}}</small>
      </div>
      <div class="answer-set-actions">
        <el-button type="danger" plain :disabled="!selectedAnswerSet||running||checking" :loading="detachingAnswerSet" @click="removeAnswerSetAssociation">解除关联</el-button>
        <el-button @click="loadDirectoriesAndAnswers">刷新目录</el-button>
        <el-button link @click="openDetachedAnswerSets">恢复已解除目录</el-button>
      </div>
    </div>
    <div class="config-row">
      <div class="date-field"><label>识别日期</label>
        <el-select v-if="independentMode" v-model="recognitionDate" placeholder="请选择目录下的识别版本" style="width:100%" :disabled="!targetFolder">
          <el-option v-for="item in availableRecognitionDates" :key="item.recognition_date" :value="item.recognition_date" :label="item.recognition_date+' · '+item.total+' 张'"/>
        </el-select>
        <el-date-picker v-else v-model="recognitionDate" type="date" value-format="YYYY-MM-DD" style="width:100%"/>
      </div>
      <div class="bill-field"><label>指定账票（不选择表示该日期全部账票）</label>
        <el-select v-model="selectedBillIds" multiple filterable collapse-tags collapse-tags-tooltip clearable
          placeholder="可选：指定账票" style="width:100%" :loading="loadingBills">
          <el-option v-for="bill in bills" :key="bill.id" :value="bill.id"
            :label="(bill.bill_type || '未分类') + ' · ' + bill.stem + (bill.annotation_state === 'ANNOTATED' ? '' : '（未标注）')"/>
        </el-select>
      </div>
      <el-button v-if="independentMode" :loading="checking" :disabled="!isDataReady||!targetFolder||!answerSetId" @click="checkMatching">匹配检查</el-button>
      <el-button type="primary" :loading="running" :disabled="!isDataReady || (independentMode ? (!plan||!plan.matched||((plan.excluded>0||plan.unmatched_answers>0)&&!allowPartial)) : (Boolean(navigationDatasetId) && !selectedBillIds.length))" @click="startEvaluation">开始评测</el-button>
      <el-button :loading="loadingBills" @click="loadBills">刷新账票</el-button>
    </div>
    <div v-if="independentMode&&plan" class="answer-match-result">
      <div class="preflight-summary">
        <div><small>识别账票</small><strong>{{plan.candidate_bills}}</strong></div>
        <div><small>成功匹配</small><strong>{{plan.matched}}</strong></div>
        <div><small>需排除</small><strong>{{plan.excluded}}</strong></div>
        <div><small>未匹配答案</small><strong>{{plan.unmatched_answers}}</strong></div>
      </div>
      <el-alert v-if="plan.excluded||plan.unmatched_answers" type="warning" :closable="false" title="存在未匹配或待确认数据，不会静默纳入精度。"/>
      <el-table v-if="plan.exclusions.length" :data="plan.exclusions" max-height="200" size="small">
        <el-table-column prop="stem" label="账票"/>
        <el-table-column prop="reason" label="排除原因"/>
      </el-table>
      <div v-if="plan.row_reviews?.length" class="row-review-list">
        <strong>需确认表格行对应关系</strong>
        <div v-for="review in plan.row_reviews" :key="review.bill_id" class="row-review-item">
          <span>{{review.stem}} · {{review.tables.length}} 个表格</span>
          <el-button size="small" @click="openRowReview(review)">确认表格行</el-button>
        </div>
      </div>
      <el-table v-if="plan.unused_answers.length" :data="plan.unused_answers" max-height="180" size="small">
        <el-table-column prop="source_relative_path" label="未匹配答案来源"/>
        <el-table-column prop="stem" label="账票"/>
      </el-table>
      <el-checkbox v-if="plan.excluded||plan.unmatched_answers" v-model="allowPartial">确认仅评测成功匹配项（保留排除明细）</el-checkbox>
    </div>
    <div v-if="!independentMode" class="preflight-summary">
      <div><small>已加载账票</small><strong>{{bills.length}} / {{expectedBillCount}}</strong></div>
      <div><small>候选范围</small><strong>{{scopedBills.length}} 张</strong></div>
      <div><small>可参与（预估）</small><strong>{{scopeReady}} 张</strong></div>
      <div><small>待检查（预估）</small><strong>{{scopeExcluded}} 张</strong></div>
      <span v-if="!isDataReady" class="preflight-warning">请先完整加载账票清单；未就绪时不可执行评测。</span>
      <span v-else-if="estimatedExcluded" class="preflight-note">排除原因以实际评测结果为准；未标注与未关闭异常将影响可评测范围。</span>
    </div>
    <el-button text class="advanced-config-toggle" @click="advancedConfigOpen=!advancedConfigOpen">{{advancedConfigOpen?'收起高级字段配置':'展开高级字段配置'}}</el-button>
    <div v-show="advancedConfigOpen" class="custom-scope">
      <div class="scope-subtitle"><strong>账票类型</strong><span>不选择表示全部已分类账票</span></div>
      <el-select v-model="selectedBillTypes" multiple filterable clearable collapse-tags
        placeholder="全部账票类型" style="width:100%" @change="loadCatalog">
        <el-option v-for="form in catalog" :key="form.bill_type" :label="form.bill_type + '（' + form.bill_count + ' 张）'" :value="form.bill_type"/>
      </el-select>
      <div class="scope-subtitle selection-title">
        <strong>字段纳入范围</strong>
        <el-switch v-model="customSelection" active-text="自定义字段" inactive-text="全部业务字段"/>
      </div>
      <template v-if="customSelection">
        <div v-for="form in catalog.filter(item => !selectedBillTypes.length || selectedBillTypes.includes(item.bill_type))" :key="form.bill_type" class="field-scope-card">
          <div class="scope-subtitle"><strong>{{ form.bill_type }}</strong><span>{{ form.bill_count }} 张账票</span></div>
          <div class="scope-subtitle"><strong>普通字段</strong><span>{{ form.fields.length }} 项</span></div>
          <el-checkbox-group v-model="selectedTokensByType[form.bill_type]" class="scope-checkboxes">
            <el-checkbox v-for="field in form.fields" :key="field.field_key" :label="'F:' + field.field_key">{{ field.name }}</el-checkbox>
          </el-checkbox-group>
          <template v-for="table in form.tables" :key="table.table_key">
            <div class="scope-subtitle"><strong>{{ table.table_name }}</strong><span>{{ table.columns.length }} 列</span></div>
            <el-checkbox-group v-model="selectedTokensByType[form.bill_type]" class="scope-checkboxes">
              <el-checkbox v-for="column in table.columns" :key="column" :label="'T:' + table.table_key + '::' + column">{{ column }}</el-checkbox>
            </el-checkbox-group>
          </template>
        </div>
        <el-alert v-if="!catalog.length" title="当前日期没有可用于配置字段的已分类账票" type="info" :closable="false"/>
      </template>
      <div class="save-config-row">
        <el-select v-model="selectedConfigId" clearable placeholder="加载已保存配置" style="width:240px" @change="applySavedConfig">
          <el-option v-for="item in savedConfigs" :key="item.id" :label="item.name" :value="item.id"/>
        </el-select>
        <el-input v-model="configName" placeholder="输入配置名称" style="max-width:220px"/>
        <el-button @click="saveConfig">保存评测配置</el-button>
      </div>
    </div>
    <div class="scope-note">当前日期已加载 {{ bills.length }} / {{ expectedBillCount }} 张；只有已标注、可匹配且无未关闭异常的账票参与计算。自定义范围只统计选中的普通字段和表格列。</div>
  </section>
  <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="notice"/>
  <template v-if="run">
    <div class="result-header"><div><h2>本次评测结果</h2><p>任务 {{ run.run_id }} · 规则版本 3.6.0 · {{ run.recognition_date }}</p></div>
      <div class="result-actions">
        <el-button type="primary" plain @click="openReport">打开离线 HTML 报告</el-button>
        <el-button type="success" :loading="exportingExcel" @click="exportExcel">导出 Excel</el-button>
        <el-button @click="openQuality">质量分析</el-button>
      </div></div>
    <el-tabs v-model="activeResultTab" class="eval-result-tabs">
      <el-tab-pane name="overview" label="评测概览"/>
      <el-tab-pane name="ordinary" label="普通字段"/>
      <el-tab-pane name="columns" label="表格字段"/>
      <el-tab-pane name="review" label="系统介入与漏检"/>
      <el-tab-pane name="rows" label="行级与排除"/>
    </el-tabs>
    <div v-if="activeResultTab==='ordinary'||activeResultTab==='columns'" class="eval-result-filters">
      <el-select v-model="resultBillType" clearable placeholder="全部账票类型" style="width:170px">
        <el-option v-for="type in resultBillTypes" :key="type" :label="type" :value="type"/>
      </el-select>
      <el-input v-model="resultSearch" clearable placeholder="搜索字段、表格或列名" style="max-width:260px"/>
      <el-checkbox v-model="onlyLowAccuracy">仅看低于85%的字段</el-checkbox>
      <span>按有效精度从低到高排序，N/A 排最后</span>
    </div>
    <section v-if="activeResultTab==='overview'" class="metric-cards">
      <div class="metric-card"><span>有效字段精度</span><strong>{{ pct(run.summary.metrics.valid_accuracy) }}</strong><small>主要指标</small></div>
      <div class="metric-card"><span>全部字段精度</span><strong>{{ pct(run.summary.metrics.all_accuracy) }}</strong><small>含双方空值</small></div>
      <div class="metric-card"><span>账票完全正确率</span><strong>{{ pct(run.summary.bill_exact_accuracy) }}</strong><small>{{ run.summary.fully_correct_bills }} / {{ run.summary.evaluated_bills }}</small></div>
      <div class="metric-card"><span>行完全正确率</span><strong>{{ pct(run.summary.row_metrics.row_exact_accuracy) }}</strong><small>{{ run.summary.row_metrics.matched_rows + run.summary.row_metrics.added_rows + run.summary.row_metrics.deleted_rows }} 行</small></div>
      <div class="metric-card"><span>漏行率</span><strong>{{ pct(run.summary.row_metrics.missing_row_rate) }}</strong><small>新增答案行 / 答案行总数</small></div>
      <div class="metric-card"><span>多行率</span><strong>{{ pct(run.summary.row_metrics.extra_row_rate) }}</strong><small>删除原始行 / 原始行总数</small></div>
    </section>
    <section v-if="activeResultTab==='overview'" id="eval-field" class="result-panel">
      <h3>字段总体计数</h3>
      <div class="count-strip">
        <div v-for="key in ['C','W','M','E','Z']" :key="key"><span>{{ ({C:'正确',W:'内容错误',M:'漏识别',E:'多识别',Z:'双方空'})[key] }}</span><strong>{{ run.summary.metrics.counts[key] }}</strong></div>
      </div>
      <p class="scope-note">候选账票 {{ run.summary.candidate_bills }} 张；实际评测 {{ run.summary.evaluated_bills }} 张；排除 {{ run.summary.excluded_bills }} 张。零有效样本时指标显示 N/A。</p>
    </section>
    <section v-if="activeResultTab==='rows'" id="eval-rows" class="result-panel">
      <h3>行级统计</h3>
      <el-descriptions :column="4" border>
        <el-descriptions-item label="匹配行">{{ run.summary.row_metrics.matched_rows }}</el-descriptions-item>
        <el-descriptions-item label="漏行（新增答案行）">{{ run.summary.row_metrics.added_rows }}</el-descriptions-item>
        <el-descriptions-item label="多行（删除原始行）">{{ run.summary.row_metrics.deleted_rows }}</el-descriptions-item>
        <el-descriptions-item label="已撤销新增">{{ run.summary.row_metrics.cancelled_rows }}</el-descriptions-item>
        <el-descriptions-item label="行检出率">{{ pct(run.summary.row_metrics.row_detection_rate) }}</el-descriptions-item>
        <el-descriptions-item label="漏行率">{{ pct(run.summary.row_metrics.missing_row_rate) }}</el-descriptions-item>
        <el-descriptions-item label="多行率">{{ pct(run.summary.row_metrics.extra_row_rate) }}</el-descriptions-item>
        <el-descriptions-item label="行完全正确率">{{ pct(run.summary.row_metrics.row_exact_accuracy) }}</el-descriptions-item>
      </el-descriptions>
    </section>
    <section v-if="activeResultTab==='review'" id="eval-review" class="result-panel">
      <h3>系统介入与漏检统计</h3>
      <el-alert title="needReview=true/1 表示该字段需要人工复核；false/0 表示不需要人工复核。缺失、null、非法值单独统计，不默认视为未触发；结构性漏行、多行不虚构字段级系统漏检。" type="info" :closable="false" show-icon />
      <div class="count-strip system-counts">
        <div><span>TP 正确检出</span><strong>{{ run.summary.system_review_metrics.counts.TP }}</strong></div>
        <div><span>FP 误触发</span><strong>{{ run.summary.system_review_metrics.counts.FP }}</strong></div>
        <div><span>FN 系统漏检</span><strong>{{ run.summary.system_review_metrics.counts.FN }}</strong></div>
        <div><span>TN 正常通过</span><strong>{{ run.summary.system_review_metrics.counts.TN }}</strong></div>
      </div>
      <el-descriptions :column="3" border class="system-descriptions">
        <el-descriptions-item label="系统介入率">{{ pct(run.summary.system_review_metrics.system_intervention_rate) }}</el-descriptions-item>
        <el-descriptions-item label="系统漏检率">{{ pct(run.summary.system_review_metrics.miss_rate) }}</el-descriptions-item>
        <el-descriptions-item label="系统误检率">{{ pct(run.summary.system_review_metrics.false_positive_rate) }}</el-descriptions-item>
        <el-descriptions-item label="错误检出率">{{ pct(run.summary.system_review_metrics.error_detection_rate) }}</el-descriptions-item>
        <el-descriptions-item label="告警准确率">{{ pct(run.summary.system_review_metrics.alert_precision) }}</el-descriptions-item>
        <el-descriptions-item label="标记覆盖率">{{ pct(run.summary.system_review_metrics.coverage) }}</el-descriptions-item>
      </el-descriptions>
      <p class="scope-note">可比样本有效标记 {{ run.summary.system_review_metrics.valid_samples }} / 候选 {{ run.summary.system_review_metrics.candidate_samples }}；needReview 语义：已确认。</p>
      <p class="scope-note">原始 RESULT 标记分布：true {{ run.summary.system_review_marker_distribution.overall.true_count }}；false {{ run.summary.system_review_marker_distribution.overall.false_count }}；缺失 {{ run.summary.system_review_marker_distribution.overall.missing_count }}；null {{ run.summary.system_review_marker_distribution.overall.null_count }}；非法 {{ run.summary.system_review_marker_distribution.overall.invalid_count }}。</p>
      <h4>账票类型介入率 / 漏检率对比</h4>
      <div v-if="run.summary.system_review_bill_type_metrics.length" class="chart-list">
        <div v-for="item in run.summary.system_review_bill_type_metrics" :key="item.bill_type || 'UNKNOWN'" class="chart-row">
          <div class="chart-label">{{ item.bill_type || 'UNKNOWN' }} <small>{{ item.bill_count }} 张</small></div>
          <div class="chart-metrics">
            <div class="chart-metric"><span>介入率 {{ pct(item.overall.system_intervention_rate) }}</span><div class="chart-track"><i class="chart-intervention" :style="{ width: chartWidth(item.overall.system_intervention_rate) }"></i></div></div>
            <div class="chart-metric"><span>漏检率 {{ pct(item.overall.miss_rate) }}</span><div class="chart-track"><i class="chart-miss" :style="{ width: chartWidth(item.overall.miss_rate) }"></i></div></div>
          </div>
        </div>
      </div>
      <el-empty v-else description="暂无可对比的账票类型" :image-size="48"/>
      <h4>按账票类型统计</h4>
      <PaginatedTable :data="run.summary.system_review_bill_type_metrics" stripe size="small" empty-text="没有可统计的账票类型">
        <el-table-column prop="rank" label="排名" width="70"/>
        <el-table-column prop="bill_type" label="账票类型" min-width="140"/>
        <el-table-column prop="bill_count" label="账票数" width="80"/>
        <el-table-column label="TP/FP/FN/TN" width="150"><template #default="{row}">{{ row.overall.counts.TP }} / {{ row.overall.counts.FP }} / {{ row.overall.counts.FN }} / {{ row.overall.counts.TN }}</template></el-table-column>
        <el-table-column label="系统介入率" width="120"><template #default="{row}">{{ pct(row.overall.system_intervention_rate) }}</template></el-table-column>
        <el-table-column label="系统漏检率" width="120"><template #default="{row}">{{ pct(row.overall.miss_rate) }}</template></el-table-column>
        <el-table-column label="总体覆盖率" width="120"><template #default="{row}">{{ pct(row.marker_distribution.overall.coverage) }}</template></el-table-column>
        <el-table-column label="普通字段覆盖率" width="130"><template #default="{row}">{{ pct(row.marker_distribution.ordinary_fields.coverage) }}</template></el-table-column>
        <el-table-column label="表格单元格覆盖率" width="140"><template #default="{row}">{{ pct(row.marker_distribution.table_cells.coverage) }}</template></el-table-column>
        <el-table-column label="true/false" width="100"><template #default="{row}">{{ row.marker_distribution.overall.true_count }} / {{ row.marker_distribution.overall.false_count }}</template></el-table-column>
        <el-table-column label="缺失/null/非法" width="130"><template #default="{row}">{{ row.marker_distribution.overall.missing_count }} / {{ row.marker_distribution.overall.null_count }} / {{ row.marker_distribution.overall.invalid_count }}</template></el-table-column>
      </PaginatedTable>
      <p class="scope-note">账票类型排名按系统介入率降序；有效样本不足时漏检率显示 N/A。</p>
      <h4>系统介入高发字段 TOP 10 对比</h4>
      <div v-if="run.summary.system_review_field_rankings.length" class="chart-list field-chart-list">
        <div v-for="item in run.summary.system_review_field_rankings" :key="(item.bill_type || 'UNKNOWN') + '::' + item.field_key" class="chart-row">
          <div class="chart-label">{{ item.name }} <small>{{ item.bill_type || 'UNKNOWN' }} · {{ item.review_trigger_count }} 次介入</small></div>
          <div class="chart-metrics">
            <div class="chart-metric"><span>介入率 {{ pct(item.system_intervention_rate) }}</span><div class="chart-track"><i class="chart-intervention" :style="{ width: chartWidth(item.system_intervention_rate) }"></i></div></div>
            <div class="chart-metric"><span>漏检率 {{ pct(item.miss_rate) }}</span><div class="chart-track"><i class="chart-miss" :style="{ width: chartWidth(item.miss_rate) }"></i></div></div>
          </div>
        </div>
      </div>
      <el-empty v-else description="暂无可排名字段" :image-size="48"/>
      <PaginatedTable :data="run.summary.system_review_field_rankings" stripe size="small" empty-text="暂无可排名字段">
        <el-table-column prop="rank" label="排名" width="70"/>
        <el-table-column prop="bill_type" label="账票类型" width="130"/>
        <el-table-column prop="name" label="字段" min-width="150"/>
        <el-table-column prop="review_trigger_count" label="介入次数" width="95"/>
        <el-table-column prop="miss_count" label="漏检次数" width="95"/>
        <el-table-column label="介入率" width="105"><template #default="{row}">{{ pct(row.system_intervention_rate) }}</template></el-table-column>
        <el-table-column label="漏检率" width="105"><template #default="{row}">{{ pct(row.miss_rate) }}</template></el-table-column>
        <el-table-column label="覆盖率" width="105"><template #default="{row}">{{ pct(row.coverage) }}</template></el-table-column>
      </PaginatedTable>
      <h4>标记覆盖率预警（数据完整性）</h4>
      <p class="scope-note">预警阈值 {{ pct(run.summary.system_review_coverage_threshold) }}。该预警用于提示 RESULT 标记数据完整性，不代表产品缺陷；已知缺失按数据现状展示，不重复创建 Bug。</p>
      <el-alert v-if="run.summary.system_review_coverage_warnings.length" type="warning" :closable="false" show-icon
        :title="'有 ' + run.summary.system_review_coverage_warnings.length + ' 张账票存在标记覆盖率不足'">
        <div v-for="warning in run.summary.system_review_coverage_warnings" :key="warning.bill_id" class="coverage-warning-row">
          <strong>{{ warning.bill_type || 'UNKNOWN' }} · {{ warning.stem }}</strong>
          <span v-for="dimension in warning.dimensions" :key="dimension.dimension">
            {{ coverageDimensionLabel(dimension.dimension) }}：{{ pct(dimension.coverage) }}
            （有效 {{ dimension.valid_count }}/{{ dimension.candidate_count }}；缺失 {{ dimension.missing_count }}，null {{ dimension.null_count }}，非法 {{ dimension.invalid_count }}）
          </span>
        </div>
      </el-alert>
      <el-empty v-else description="没有低于阈值的账票" :image-size="48"/>
      <h4>普通字段系统介入明细</h4>
      <PaginatedTable :data="run.summary.system_review_field_metrics" stripe size="small" empty-text="没有普通字段系统标记数据">
        <el-table-column prop="bill_type" label="账票类型" width="130"/>
        <el-table-column prop="name" label="字段" min-width="150"/>
        <el-table-column label="TP/FP/FN/TN" width="150"><template #default="{row}">{{ row.counts.TP }} / {{ row.counts.FP }} / {{ row.counts.FN }} / {{ row.counts.TN }}</template></el-table-column>
        <el-table-column label="系统介入率" width="120"><template #default="{row}">{{ pct(row.system_intervention_rate) }}</template></el-table-column>
        <el-table-column label="系统漏检率" width="120"><template #default="{row}">{{ pct(row.miss_rate) }}</template></el-table-column>
        <el-table-column label="标记覆盖率" width="120"><template #default="{row}">{{ pct(row.coverage) }}</template></el-table-column>
      </PaginatedTable>
      <h4>表格列系统介入明细</h4>
      <PaginatedTable :data="run.summary.system_review_column_metrics" stripe size="small" empty-text="没有表格列系统标记数据">
        <el-table-column prop="bill_type" label="账票类型" width="130"/>
        <el-table-column prop="table" label="表格" min-width="140"/>
        <el-table-column prop="column" label="字段列" min-width="140"/>
        <el-table-column label="TP/FP/FN/TN" width="150"><template #default="{row}">{{ row.counts.TP }} / {{ row.counts.FP }} / {{ row.counts.FN }} / {{ row.counts.TN }}</template></el-table-column>
        <el-table-column label="系统介入率" width="120"><template #default="{row}">{{ pct(row.system_intervention_rate) }}</template></el-table-column>
        <el-table-column label="系统漏检率" width="120"><template #default="{row}">{{ pct(row.miss_rate) }}</template></el-table-column>
        <el-table-column label="标记覆盖率" width="120"><template #default="{row}">{{ pct(row.coverage) }}</template></el-table-column>
      </PaginatedTable>
    </section>
    <section v-if="activeResultTab==='columns'" id="eval-columns" class="result-panel">
      <h3>表格列级精度</h3><el-button text size="small" @click="navigateAnnotation">前往标准答案标注</el-button>
      <PaginatedTable :data="filteredColumns" stripe size="small" empty-text="本次范围没有可评测的表格列">
        <el-table-column prop="bill_type" label="账票类型" width="130"/>
        <el-table-column prop="table" label="表格" min-width="150"/>
        <el-table-column prop="column" label="字段列" min-width="150"/>
        <el-table-column label="有效精度" width="120"><template #default="{row}">{{ pct(row.valid_accuracy) }}</template></el-table-column>
        <el-table-column v-for="key in ['C','W','M','E','Z']" :key="key" :label="key" width="70"><template #default="{row}">{{ row.counts[key] }}</template></el-table-column>
      </PaginatedTable>
    </section>
    <section v-if="activeResultTab==='ordinary'" id="eval-ordinary" class="result-panel">
      <h3>普通字段精度</h3><el-button text size="small" @click="navigateAnnotation">前往标准答案标注</el-button>
      <PaginatedTable :data="filteredOrdinary" stripe size="small" empty-text="本次范围没有普通字段">
        <el-table-column prop="bill_type" label="账票类型" width="130"/>
        <el-table-column prop="name" label="字段" min-width="160"/>
        <el-table-column label="有效精度" width="120"><template #default="{row}">{{ pct(row.valid_accuracy) }}</template></el-table-column>
        <el-table-column v-for="key in ['C','W','M','E','Z']" :key="key" :label="key" width="70"><template #default="{row}">{{ row.counts[key] }}</template></el-table-column>
      </PaginatedTable>
    </section>
    <section id="eval-exclusions" v-if="activeResultTab === 'rows' && run.summary.excluded_bills" class="result-panel">
      <h3>排除原因</h3>
      <PaginatedTable :data="Object.entries(run.summary.exclusion_reasons).map(([reason,count])=>({reason,count}))" size="small">
        <el-table-column prop="reason" label="原因"/><el-table-column prop="count" label="账票数" width="100"/>
      </PaginatedTable>
    </section>
  </template>
  <section v-else class="empty-eval">
    <div class="empty-icon">▥</div><h2>等待执行评测</h2>
    <p>选择识别日期后开始评测。系统将读取该日期下的原始识别 JSON、最新标准答案和行关系快照。</p>
  </section>
  <el-dialog v-model="reviewDialog" title="确认跨版本表格行对应关系" width="900px" :close-on-click-modal="false">
    <p>逐行选择识别结果对应的标准答案行。无法对应的识别行请选择“多识别行”，未被选择的答案行将计为漏识别行。仅保存本次评测关系，不修改标准答案。</p>
    <div v-if="activeReview">
      <section v-for="table in activeReview.tables" :key="table.table_key" class="row-review-table">
        <strong>{{table.table_name}}</strong>
        <div class="row-answer-reference">
          <small>标准答案行参考：</small>
          <div v-for="(row,j) in table.answer_rows" :key="j">第 {{j+1}} 行：{{rowText(row)}}</div>
        </div>
        <div v-for="(row,i) in table.actual_rows" :key="i" class="row-review-item">
          <span>识别第 {{i+1}} 行：{{rowText(row)}}</span>
          <el-select v-model="reviewDraft[table.table_key]![i]" style="width:210px" size="small">
            <el-option label="请选择对应关系" :value="-1"/>
            <el-option label="多识别行（无对应答案）" :value="-2"/>
            <el-option v-for="(_,j) in table.answer_rows" :key="j" :label="'标准答案第 '+(j+1)+' 行'" :value="j"
              :disabled="reviewDraft[table.table_key]?.some((v,k)=>k!==i&&v===j)"/>
          </el-select>
        </div>
      </section>
    </div>
    <template #footer>
      <el-button @click="reviewDialog=false">取消</el-button>
      <el-button type="primary" :disabled="!reviewReady" @click="confirmRowMapping">确认并重新检查</el-button>
    </template>
  </el-dialog>
  <el-dialog v-model="restoreAnswerSetDialog" title="恢复已解除的标准答案目录" width="640px">
    <p class="scope-note">仅恢复平台关联，复用原有 JSON 和清单，不复制或修改文件。</p>
    <el-table :data="detachedAnswerSets" empty-text="暂无已解除的目录" size="small">
      <el-table-column prop="name" label="目录名称" min-width="150"/>
      <el-table-column prop="recognition_date" label="识别日期" width="125"/>
      <el-table-column prop="total" label="答案数" width="85"/>
      <el-table-column label="操作" width="95"><template #default="{row}">
        <el-button type="primary" link :loading="restoringAnswerSet" @click="restoreAnswerSetAssociation(row.id)">恢复</el-button>
      </template></el-table-column>
    </el-table>
    <template #footer><el-button @click="restoreAnswerSetDialog=false">关闭</el-button></template>
  </el-dialog>
</template>

<style scoped>
.notice{margin-bottom:16px}.eval-config,.result-panel,.empty-eval{background:#fff;border:1px solid #e8edf3;border-radius:10px;padding:18px;margin-bottom:16px}
.config-title,.result-header{display:flex;align-items:center;justify-content:space-between;gap:12px}.config-title h2,.result-header h2{font-size:16px;margin:0}.config-title p,.result-header p{font-size:11px;color:#8b98aa;margin:6px 0 0}
.config-row{display:grid;grid-template-columns:190px minmax(220px,1fr) auto auto;gap:12px;align-items:end;margin-top:18px}
.config-row label{display:block;font-size:11px;color:#77869a;margin-bottom:6px}.scope-note{font-size:11px;color:#8a98aa;margin:12px 0 0}
.custom-scope{margin-top:20px;padding-top:17px;border-top:1px solid #edf0f4}.scope-subtitle{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:12px 0 8px}.scope-subtitle strong{font-size:12px;color:#45556d}.scope-subtitle span{font-size:10px;color:#8a98aa}.selection-title{margin-top:18px}.field-scope-card{margin-top:12px;padding:12px 14px;border:1px solid #e8edf3;border-radius:8px}.scope-checkboxes{display:flex;flex-wrap:wrap;gap:4px 16px}.save-config-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:16px}
.result-header{margin:22px 0 13px}.result-actions{display:flex;gap:8px;flex-wrap:wrap}.chart-list{display:flex;flex-direction:column;gap:12px;margin:10px 0 18px}.chart-row{display:grid;grid-template-columns:minmax(150px,220px) minmax(220px,1fr);gap:16px;align-items:center}.chart-label{font-size:12px;color:#45556d;overflow-wrap:anywhere}.chart-label small{display:block;color:#8a98aa;font-size:10px;margin-top:3px}.chart-metrics{display:grid;grid-template-columns:1fr 1fr;gap:14px}.chart-metric span{display:block;font-size:10px;color:#7b8aa0;margin-bottom:5px}.chart-track{height:9px;background:#edf1f6;border-radius:8px;overflow:hidden}.chart-track i{display:block;height:100%;border-radius:8px}.chart-intervention{background:#4387d8}.chart-miss{background:#dc8a47}.metric-cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-bottom:16px}
.metric-card{background:white;border:1px solid #e8edf3;border-radius:9px;padding:16px}.metric-card span,.metric-card small{display:block;color:#8290a3;font-size:11px}.metric-card strong{display:block;font-size:25px;color:#253750;margin:8px 0}.result-panel h3{font-size:13px;margin:0 0 13px;color:#34445c}.result-panel h4{font-size:12px;margin:18px 0 10px;color:#45556d}.system-counts{margin:14px 0}.system-descriptions{margin-top:12px}.coverage-warning-row{display:flex;flex-direction:column;gap:4px;margin:8px 0}.coverage-warning-row strong{font-size:13px}.coverage-warning-row span{font-size:12px;line-height:1.6}
.count-strip{display:grid;grid-template-columns:repeat(5,1fr);gap:9px}.count-strip>div{background:#f7f9fc;border-radius:7px;padding:12px}.count-strip span{font-size:11px;color:#7b8aa0;display:block}.count-strip strong{font-size:21px;display:block;margin-top:7px}
.empty-eval{text-align:center;padding:70px 20px}.empty-icon{font-size:38px;color:#9aabc1}.empty-eval h2{font-size:17px}.empty-eval p{font-size:12px;color:#8a98aa}
@media(max-width:900px){.config-row{grid-template-columns:1fr 1fr}.metric-cards{grid-template-columns:repeat(2,1fr)}}
@media(max-width:560px){.config-row{grid-template-columns:1fr}.metric-cards{grid-template-columns:1fr}.count-strip{grid-template-columns:repeat(2,1fr)}.chart-row{grid-template-columns:1fr;gap:7px}.chart-metrics{grid-template-columns:1fr}.result-header{align-items:flex-start;flex-direction:column}}

/* Phase 9: readable evaluation hierarchy */
.eval-config-toggle{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 12px;background:#eff6ff;border:1px solid #bfdbfe;border-radius:6px;margin-bottom:10px;color:#475569;font-size:12px}
.eval-result-nav{display:flex;gap:4px;flex-wrap:wrap;padding:8px 0;margin:0 0 12px;border-bottom:1px solid #e2e8f0}
.eval-result-nav a{display:inline-block;padding:8px 12px;border-radius:5px;color:#475569;font-size:12px}.eval-result-nav a:hover,.eval-result-nav a:focus{background:#eff6ff;color:#2563eb}
.result-panel{scroll-margin-top:70px}.metric-cards{gap:10px}.metric-card{border-color:#e2e8f0;border-radius:8px}
.result-panel{padding:16px}.result-panel h3{font-size:15px}.eval-config{padding:17px}
@media(max-width:760px){.eval-config-toggle{flex-wrap:wrap}.eval-result-nav{overflow-x:auto;flex-wrap:nowrap}.eval-result-nav a{white-space:nowrap}}

.preflight-summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px;margin-top:14px}
.preflight-summary>div{background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px}
.preflight-summary small{display:block;color:#64748b;font-size:11px}.preflight-summary strong{display:block;margin-top:6px;font-size:17px;color:#334155}
.preflight-summary>span{grid-column:1/-1;font-size:11px;color:#64748b}
.preflight-summary .preflight-warning{color:#bb6b19}
.advanced-config-toggle{margin-top:8px}
.eval-result-tabs{margin:12px 0 9px}.eval-result-filters{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin:12px 0}
.eval-result-filters>span{font-size:11px;color:#94a3b8}
@media(max-width:700px){.preflight-summary{grid-template-columns:repeat(2,minmax(0,1fr))}}
.answer-mode-bar{margin:12px 0}
.independent-config{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;gap:12px;align-items:end;margin-bottom:12px}
.independent-config label{display:block;font-size:12px;margin-bottom:5px;color:var(--el-text-color-regular)}
.independent-config small{font-size:10px;word-break:break-all;color:var(--el-text-color-secondary)}
.answer-set-actions{display:flex;gap:6px;flex-wrap:wrap;align-items:end;justify-content:flex-start}
.answer-set-actions .el-button{margin-left:0}
.answer-match-result{margin:12px 0;display:grid;gap:8px}
@media(max-width:760px){.independent-config{grid-template-columns:1fr}}
.row-review-list,.row-review-table{border:1px solid var(--el-border-color-light);padding:12px;border-radius:6px;margin:8px 0}
.row-review-item{display:flex;align-items:center;gap:10px;justify-content:space-between;margin:6px 0;font-size:12px}
.row-review-item span{flex:1;overflow-wrap:anywhere}
.row-answer-reference{padding:8px 10px;margin:8px 0;background:var(--el-fill-color-light);font-size:12px;line-height:1.8;max-height:160px;overflow:auto}
</style>
