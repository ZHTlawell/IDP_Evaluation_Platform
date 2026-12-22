<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import PdfPreview from './PdfPreview.vue'
import PanZoomViewport from './PanZoomViewport.vue'
import AnnotationExportDialog from './AnnotationExportDialog.vue'
import AppIcon from '../../components/AppIcon.vue'
import ListPagination from '../../components/ListPagination.vue'
import { apiGet, apiPost, apiPut } from '../../api/client'
import { hasModelDisagreement } from '../../utils/modelConsistency'
import { useJapaneseVariants } from '../../utils/japaneseVariants'
const { visible: variantVisible, options: variantOptions, current: variantCurrent,
  picker: variantPicker, activeText: variantActiveText,
  displayedOptions: displayedVariantOptions, duplicates: duplicateVariants,
  showDuplicateCodes, toggleDuplicateCodes,
  open: openVariant, select: selectVariant, openCaptured: openCapturedVariant,
  choose: chooseVariant, clear: clearVariant } = useJapaneseVariants()

type Bill = {
  id: string; stem: string; bill_type: string | null
  classification_state: string; annotation_state: string; ready: boolean
  has_exception: boolean; recognition_date: string; source_relative_path: string
  version: number; is_mock: boolean
}
type ModelCandidate = { model: string; value: unknown }
type Field = { key: string; name: string; value: unknown; needReview: boolean; candidates: ModelCandidate[] }
type ImageArtifact = { id: string; name: string; url: string; size: number; sha256: string }
type TableRow = {
  row_id?: string
  row_kind?: 'ORIGINAL' | 'ADDED'
  client_row_id?: string
  cells: Record<string, any>
  review_columns?: string[]
  candidates?: Record<string, ModelCandidate[]>
}
type TableView = {
  table_key: string
  tableName: string
  columns: string[]
  rows: TableRow[]
  deleted_rows: TableRow[]
  editable: boolean
  blocked_reason: string | null
}
type BillDetail = {
  id: string; stem: string; bill_type: string | null
  classification_state: string; annotation_state: string; ready: boolean
  recognition_date: string; source_relative_path: string; source: string
  version: number; images: ImageArtifact[]; fields: Field[]; tables: TableView[]
  blocked_reason: string | null; is_mock: boolean
}
type Summary = { total: number; annotated: number; unannotated: number; not_required: number; exceptions: number }
type CatalogType = { code: string; name: string; enabled: boolean }
type FolderNode = { label: string; path: string; total: number; children: FolderNode[] }
type DatasetFolders = { dataset_id: string; dataset_name?: string; recognition_date?: string; total: number; folders: FolderNode[] }
type FolderOption = { value: string; label: string; total: number; children?: FolderOption[] }

const route = useRoute()
const router = useRouter()
const navigationDatasetId = typeof route.query.dataset_id === 'string' ? route.query.dataset_id : ''
const navigationDate = typeof route.query.recognition_date === 'string' ? route.query.recognition_date : ''
const selectedFolderKey = ref('')
const pendingFolderKey = ref('')
const folderDialog = ref(false)
const folderDatasets = ref<DatasetFolders[]>([])
const exportDialog = ref<InstanceType<typeof AnnotationExportDialog> | null>(null)
function exportFolder() {
  const folder = activeFolder()
  if (!folder) return
  const label = folder.folder.split('/').pop() || folderDatasets.value.find(d => d.dataset_id === folder.datasetId && d.recognition_date === folder.date)?.dataset_name || '当前文件夹'
  void exportDialog.value?.open({ dataset_id: folder.datasetId, folder_path: folder.folder }, label, dirty.value)
}
function exportBill() {
  if (!detail.value) return
  void exportDialog.value?.open({ bill_id: detail.value.id }, detail.value.stem, dirty.value)
}
const answerSetDialog=ref(false)
const snapshotFolderKey=ref('')
const snapshotName=ref('')
const snapshotDate=ref('')
const snapshotSaving=ref(false)
function openAnswerSetDialog(){
  if(dirty.value){ElMessage.warning('请先处理当前账票未保存修改');return}
  snapshotFolderKey.value=selectedFolderKey.value||(navigationDatasetId?JSON.stringify([navigationDatasetId,'']):'')
  snapshotDate.value=filters.recognition_date||detail.value?.recognition_date||''
  snapshotName.value=''
  answerSetDialog.value=true
}
async function freezeAnswerSet(){
  if(!snapshotFolderKey.value||!snapshotDate.value||!snapshotName.value.trim())return
  const [dataset_id,folder_path,folderDate]=JSON.parse(snapshotFolderKey.value) as [string,string,string?]
  snapshotSaving.value=true
  try{
    const result=await apiPost<{total:number;skipped:unknown[];directory:string}>('/answer-sets',{
      name:snapshotName.value.trim(),dataset_id,folder_path,recognition_date:folderDate||snapshotDate.value
    })
    answerSetDialog.value=false
    ElMessage.success('已创建独立答案集：'+result.total+' 份，跳过 '+result.skipped.length+' 份')
  }catch(err){ElMessage.error(err instanceof Error?err.message:'创建答案集失败')}
  finally{snapshotSaving.value=false}
}
const folderOptions = computed<FolderOption[]>(() => {
  const encode = (datasetId: string, path: string, date?: string) => JSON.stringify([datasetId, path, date || ''])
  const nested = (datasetId: string, nodes: FolderNode[], date?: string): FolderOption[] => nodes.map(node => ({
    value: encode(datasetId, node.path, date), label: node.label + ' (' + node.total + ')',
    total: node.total, children: nested(datasetId, node.children, date),
  }))
  return folderDatasets.value.map(group => ({
    value: encode(group.dataset_id, '', group.recognition_date), label: (group.dataset_name || '测试集 ' + group.dataset_id.slice(0, 8)) + ' (' + group.total + ')',
    total: group.total, children: nested(group.dataset_id, group.folders, group.recognition_date),
  }))
})
function activeFolder(): { datasetId: string; folder: string; date?: string } | null {
  if (!selectedFolderKey.value) return null
  try {
    const [datasetId, folder, date] = JSON.parse(selectedFolderKey.value) as [string, string, string?]
    return { datasetId, folder, date }
  } catch { return null }
}
const filters = reactive({
  recognition_date: navigationDate,
  source_prefix: '',
  source_file: '',
  bill_type: '',
  annotation_state: '',
  q: '',
  exception_only: false,
})
const bills = ref<Bill[]>([])
const summary = ref<Summary>({ total: 0, annotated: 0, unannotated: 0, not_required: 0, exceptions: 0 })
const total = ref(0)
const page = ref(1)
const pageSize = 10
const selectedId = ref('')
const detail = ref<BillDetail | null>(null)
const catalogTypes = ref<CatalogType[]>([])
const manualType = ref('')
const manualSaving = ref(false)
const fieldValues = reactive<Record<string, string>>({})
const originalValues = ref<Record<string, string>>({})
const tableDrafts = ref<TableView[]>([])
const originalTables = ref<TableView[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const activeTab = ref('fields')
const activeImageIndex = ref(0)
const zoom = ref(1)
const rotation = ref(0)
const viewerRef = ref<HTMLElement | null>(null)
const rasterViewport = ref<InstanceType<typeof PanZoomViewport> | null>(null)
const pdfViewport = ref<InstanceType<typeof PdfPreview> | null>(null)
const currentViewport = () => rasterViewport.value ?? pdfViewport.value
const pendingBillId = ref('')
const switchDialog = ref(false)
const advancedFilters = ref(false)
const focusMode = ref(false)
const fieldSearch = ref('')
const fieldView = ref<'all' | 'changed' | 'empty'>('all')
const onlyReview = ref(false)
const onlyModelDisagreement = ref(false)
const activeCandidateKey = ref('')
const showBillStrip = ref(true)
const showFieldCompare = ref(false)
const demoToolsOpen = ref(false)
const changedFieldCount = computed(() => detail.value?.fields.filter(field => fieldValues[field.key] !== originalValues.value[field.key]).length ?? 0)
const visibleFields = computed(() => (detail.value?.fields ?? []).filter(field => {
  const text = fieldSearch.value.trim().toLocaleLowerCase()
  const matches = !text || [field.name, field.key].some(v => v.toLocaleLowerCase().includes(text))
  if (!matches || (onlyReview.value && !field.needReview) ||
      (onlyModelDisagreement.value && !hasModelDisagreement(field.candidates))) return false
  if (fieldView.value === 'changed') return fieldValues[field.key] !== originalValues.value[field.key]
  if (fieldView.value === 'empty') return !(fieldValues[field.key] ?? '').trim()
  return true
}))
const ordinaryReviewCount = computed(() => (detail.value?.fields ?? []).filter(f => f.needReview).length)
const tableReviewCount = computed(() => (detail.value?.tables ?? []).reduce(
  (count, table) => count + table.rows.reduce(
    (subtotal, row) => subtotal + (row.review_columns?.length ?? 0), 0), 0))
const reviewCount = computed(() => ordinaryReviewCount.value + tableReviewCount.value)
const ordinaryDisagreementCount = computed(() => (detail.value?.fields ?? [])
  .filter(field => hasModelDisagreement(field.candidates)).length)
const tableDisagreementCount = computed(() => (originalTables.value ?? []).reduce((count, table) =>
  count + table.rows.reduce((subtotal, row) =>
    subtotal + table.columns.filter(column => row.row_kind !== 'ADDED' && hasModelDisagreement(row.candidates?.[column])).length, 0), 0))
const modelDisagreementCount = computed(() => ordinaryDisagreementCount.value + tableDisagreementCount.value)
function visibleTableColumns(table: TableView): string[] {
  if (!onlyModelDisagreement.value) return table.columns
  return table.columns.filter(column => table.rows.some(row =>
    (!onlyReview.value || row.review_columns?.includes(column)) &&
    hasModelDisagreement(row.candidates?.[column])))
}
function showTableCell(row: TableRow, column: string): boolean {
  // Preserve existing onlyReview behavior: it filters rows, not individual cells.
  if (!onlyModelDisagreement.value) return true
  return (!onlyReview.value || Boolean(row.review_columns?.includes(column))) &&
    hasModelDisagreement(row.candidates?.[column])
}
function visibleTableRows(table: TableView): TableRow[] {
  if (!onlyModelDisagreement.value) {
    return onlyReview.value ? table.rows.filter(row => (row.review_columns?.length ?? 0) > 0) : table.rows
  }
  return table.rows.filter(row => table.columns.some(column => showTableCell(row, column)))
}
function modelCandidates(row: TableRow, column: string): ModelCandidate[] {
  return row.candidates?.[column] ?? []
}
function tableCandidateKey(table: TableView, row: TableRow, column: string): string {
  return table.table_key + ':' + (row.row_id ?? row.client_row_id ?? '') + ':' + column
}
function closeCandidateOnOutside(event: PointerEvent) {
  const target = event.target as HTMLElement | null
  if (!target?.closest('.el-input, .el-textarea, .model-candidate-list')) activeCandidateKey.value = ''
}
function chooseFieldCandidate(field: Field, option: ModelCandidate) {
  if (canEdit.value) fieldValues[field.key] = displayValue(option.value)
  activeCandidateKey.value = ''
}
function chooseTableCandidate(row: TableRow, column: string, option: ModelCandidate) {
  if (canEdit.value) row.cells[column] = option.value
  activeCandidateKey.value = ''
}
const hasPrevious = computed(() => bills.value.some((b,i) => i>0 && b.id === selectedId.value) || page.value > 1)
const hasNext = computed(() => bills.value.some((b,i) => i<bills.value.length-1 && b.id === selectedId.value) || page.value < Math.ceil(total.value/pageSize))

const splitPercent = ref(50)
const sidebarPercent = ref(20)
const splitRef = ref<HTMLElement | null>(null)
const layoutRef = ref<HTMLElement | null>(null)
const sidebarDragActive = ref(false)
function resizeSidebar(event: PointerEvent) {
  if (!layoutRef.value || !sidebarDragActive.value) return
  const rect=layoutRef.value.getBoundingClientRect()
  sidebarPercent.value=Math.max(15,Math.min(32,Math.round((event.clientX-rect.left)/rect.width*100)))
}
function stopSidebarResize() {
  sidebarDragActive.value=false
  document.removeEventListener('pointermove',resizeSidebar)
  document.removeEventListener('pointerup',stopSidebarResize)
}
function startSidebarResize(event: PointerEvent) {
  if (!showBillStrip.value) return
  event.preventDefault()
  sidebarDragActive.value=true
  resizeSidebar(event)
  document.addEventListener('pointermove',resizeSidebar)
  document.addEventListener('pointerup',stopSidebarResize)
}
function adjustSidebar(delta: number) {
 sidebarPercent.value=Math.max(15,Math.min(32,sidebarPercent.value+delta))
}
function resizeAt(event: PointerEvent) {
  if (!splitRef.value) return
  const rect = splitRef.value.getBoundingClientRect()
  splitPercent.value = Math.max(35, Math.min(65, Math.round((event.clientX - rect.left) / rect.width * 100)))
}
function stopResize() {
  document.removeEventListener('pointermove', resizeAt)
  document.removeEventListener('pointerup', stopResize)
}
function startResize(event: PointerEvent) {
  event.preventDefault()
  resizeAt(event)
  document.addEventListener('pointermove', resizeAt)
  document.addEventListener('pointerup', stopResize)
}
function adjustSplit(delta: number) { splitPercent.value = Math.max(35, Math.min(65, splitPercent.value + delta)) }
function shortcut(event: KeyboardEvent) {
  if (event.altKey && !event.ctrlKey && !event.metaKey && ['ArrowRight','ArrowLeft'].includes(event.key)) {
    const target = event.target as HTMLElement | null
    if (target?.closest('input, textarea, [contenteditable="true"]')) return
    event.preventDefault()
    void navigateBill(event.key === 'ArrowRight' ? 1 : -1)
    return
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    if (canEdit.value && !saving.value) void saveCurrent()
  }
}


const dirty = computed(() =>
  JSON.stringify(fieldValues) !== JSON.stringify(originalValues.value)
  || JSON.stringify(tableDrafts.value) !== JSON.stringify(originalTables.value)
)
const selectedImage = computed(() => detail.value?.images[activeImageIndex.value] ?? null)
const canEdit = computed(() => Boolean(detail.value?.ready && detail.value.classification_state === 'CLASSIFIED'))
const canSelectManualType = computed(() => Boolean(detail.value &&
  detail.value.classification_state !== 'CLASSIFIED' &&
  detail.value.annotation_state !== 'ANNOTATED' &&
  detail.value.source !== 'NONE'))
const progress = computed(() => summary.value.annotated + summary.value.unannotated
  ? Math.round(summary.value.annotated / (summary.value.annotated + summary.value.unannotated) * 100)
  : 0)

function displayValue(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return JSON.stringify(value, null, 2)
}

function makeQuery(): string {
  const params = new URLSearchParams()
  Object.entries(filters).forEach(([key, value]) => {
    if (typeof value === 'boolean') {
      if (value) params.set(key, 'true')
    } else if (typeof value === 'string' && value.trim()) {
      params.set(key, value.trim())
    }
  })
  const folder = activeFolder()
  if (folder) {
    params.set('dataset_id', folder.datasetId)
    if (folder.date) params.set('recognition_date', folder.date)
    if (folder.folder) params.set('folder_path', folder.folder)
  } else if (navigationDatasetId) params.set('dataset_id', navigationDatasetId)
  params.set('page', String(page.value))
  params.set('page_size', String(pageSize))
  return params.toString()
}

async function loadSummary() {
  const params = new URLSearchParams()
  for (const key of ['recognition_date', 'source_prefix', 'source_file', 'bill_type'] as const) {
    const value = filters[key]
    if (typeof value === 'string' && value.trim()) params.set(key, value.trim())
  }
  const folder = activeFolder()
  if (folder) {
    params.set('dataset_id', folder.datasetId)
    if (folder.date) params.set('recognition_date', folder.date)
    if (folder.folder) params.set('folder_path', folder.folder)
  } else if (navigationDatasetId) params.set('dataset_id', navigationDatasetId)
  summary.value = await apiGet<Summary>('/bills/summary' + (params.size ? '?' + params : ''))
}

async function refreshBillsAndFolders() {
  await Promise.all([loadBills(), loadFolders()])
}

async function loadFolders() {
  const params = new URLSearchParams()
  if (navigationDatasetId) params.set('dataset_id', navigationDatasetId)
  if (filters.recognition_date) params.set('recognition_date', filters.recognition_date)
  try {
    const result = await apiGet<{ items: DatasetFolders[] }>('/bills/folders' + (params.size ? '?' + params : ''))
    folderDatasets.value = result.items
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '文件夹列表加载失败')
  }
}

function applyFolderSelection(value: string) {
  selectedFolderKey.value = value
  pendingFolderKey.value = ''
  folderDialog.value = false
  page.value = 1
  selectedId.value = ''
  detail.value = null
  clearEditor()
  void loadBills(false)
}

function selectFolder(value: string) {
  if (value === selectedFolderKey.value) return
  if (dirty.value) {
    pendingFolderKey.value = value
    folderDialog.value = true
    return
  }
  applyFolderSelection(value)
}

async function saveAndChangeFolder() {
  const key = pendingFolderKey.value
  if (!await saveCurrent()) return
  applyFolderSelection(key)
}

function discardAndChangeFolder() {
  applyFolderSelection(pendingFolderKey.value)
}

function cancelFolderChange() {
  folderDialog.value = false
  pendingFolderKey.value = ''
}

async function loadBills(keepSelection = true) {
  loading.value = true
  error.value = ''
  try {
    const result = await apiGet<{ items: Bill[]; total: number }>(
      '/bills?' + makeQuery()
    )
    bills.value = result.items
    total.value = result.total
    await loadSummary()
    if (keepSelection && selectedId.value && !bills.value.some(item => item.id === selectedId.value)
        && !filters.exception_only) {
      // A selected bill may be on another page; keep its detail open.
    } else if (!keepSelection) {
      selectedId.value = ''
      detail.value = null
      clearEditor()
    }
    if (!selectedId.value && bills.value.length) {
      await loadDetail(bills.value[0]!.id)
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '账票列表加载失败'
  } finally {
    loading.value = false
  }
}

function clearEditor() {
  Object.keys(fieldValues).forEach(key => delete fieldValues[key])
  originalValues.value = {}
  tableDrafts.value = []
  originalTables.value = []
  activeImageIndex.value = 0
  zoom.value = 1
  rotation.value = 0
  currentViewport()?.resetView()
  activeCandidateKey.value = ''
}

async function loadBillTypes() {
  try {
    const result = await apiGet<{ items: CatalogType[] }>('/phase10/bill-types')
    catalogTypes.value = result.items.filter(type => type.enabled)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '账票类型列表加载失败')
  }
}

async function applyManualType() {
  if (!detail.value || !manualType.value || !canSelectManualType.value) return
  if (dirty.value) {
    ElMessage.warning('请先处理当前未保存修改')
    return
  }
  manualSaving.value = true
  const id = detail.value.id
  try {
    await apiPut('/bills/' + id + '/classification', { bill_type: manualType.value })
    await loadDetail(id)
    await loadBills(true)
    ElMessage.success('已设置账票类型，可以保存标准答案')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '账票类型设置失败')
  } finally {
    manualSaving.value = false
  }
}

async function loadDetail(id: string) {
  const result = await apiGet<BillDetail>('/bills/' + id + '/annotation')
  selectedId.value = id
  detail.value = result
  manualType.value = ''
  clearEditor()
  for (const field of result.fields) {
    field.candidates ??= []
    field.needReview ??= false
    fieldValues[field.key] = displayValue(field.value)
  }
  originalValues.value = { ...fieldValues }
  tableDrafts.value = JSON.parse(JSON.stringify(result.tables)) as TableView[]
  originalTables.value = JSON.parse(JSON.stringify(result.tables)) as TableView[]
  activeTab.value = 'fields'
  fieldSearch.value = ''
  fieldView.value = 'all'
  showFieldCompare.value = false
  if (route.query.bill !== id && route.path === '/annotation') {
    void router.replace({ path: '/annotation', query: { ...route.query, bill: id } })
  }
}

async function requestSelect(id: string) {
  if (id === selectedId.value) return
  if (dirty.value) {
    pendingBillId.value = id
    switchDialog.value = true
    return
  }
  try { await loadDetail(id) }
  catch (err) { ElMessage.error(err instanceof Error ? err.message : '账票详情加载失败') }
}

async function saveCurrent(showMessage = true) {
  if (!detail.value || !canEdit.value || saving.value) return false
  const billId = detail.value.id
  saving.value = true
  try {
    const values: Record<string, unknown> = {}
    for (const field of detail.value.fields) {
      const text = fieldValues[field.key] ?? ''
      if (field.value === null && text === '') {
        values[field.key] = null
      } else if (typeof field.value === 'number' && text.trim() !== '' && Number.isFinite(Number(text))) {
        values[field.key] = Number(text)
      } else if (typeof field.value === 'boolean' && ['true', 'false'].includes(text.toLowerCase())) {
        values[field.key] = text.toLowerCase() === 'true'
      } else if (field.value !== null && typeof field.value === 'object' && text.trim()) {
        try { values[field.key] = JSON.parse(text) }
        catch { values[field.key] = text }
      } else {
        values[field.key] = text
      }
    }
    const table_edits = buildTableEdits()
    const result = await apiPut<{ version: number; annotation_state: string; row_id_map: Record<string, string> }>(
      '/bills/' + detail.value.id + '/annotation',
      { expected_version: detail.value.version, values, table_edits }
    )
    if (detail.value?.id === billId) {
      detail.value.version = result.version
    }
    if (showMessage) ElMessage.success('标准答案已保存，版本 V' + result.version)
    try {
      await loadDetail(billId)
      await loadBills(true)
    } catch {
      ElMessage.warning('标准答案已保存，但页面刷新失败，请重新加载页面后继续标注')
      // Do not allow stale row drafts to be submitted again.
      detail.value = null
      return false
    }
    return true
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
    return false
  } finally {
    saving.value = false
  }
}

async function navigateBill(direction: -1 | 1) {
  const index = bills.value.findIndex(item => item.id === selectedId.value)
  if (index < 0) return
  const target = bills.value[index+direction]
  if (target) { await requestSelect(target.id); return }
  const newPage = page.value + direction
  if (newPage < 1 || newPage > Math.ceil(total.value/pageSize)) return
  if (dirty.value) {
    ElMessage.warning('当前账票有未保存修改，请保存或放弃后切换分页')
    return
  }
  pageChanged(newPage)
}
function valueChanged(field: Field): boolean {
  return fieldValues[field.key] !== originalValues.value[field.key]
}

async function saveAndNext() {
  const position = bills.value.findIndex(item => item.id === selectedId.value)
  const nextId = position >= 0 ? bills.value[position + 1]?.id : undefined
  const saved = await saveCurrent()
  if (!saved) return
  if (nextId) await requestSelect(nextId)
  else if (page.value < Math.ceil(total.value / pageSize)) pageChanged(page.value + 1)
  else ElMessage.info('已到当前筛选范围最后一张账票')
}

async function confirmSaveAndSwitch() {
  const target = pendingBillId.value
  const saved = await saveCurrent()
  if (saved) {
    switchDialog.value = false
    pendingBillId.value = ''
    try { await loadDetail(target) }
    catch (err) { ElMessage.error(err instanceof Error ? err.message : '切换账票失败') }
  }
}

async function discardAndSwitch() {
  const target = pendingBillId.value
  switchDialog.value = false
  pendingBillId.value = ''
  try { await loadDetail(target) }
  catch (err) { ElMessage.error(err instanceof Error ? err.message : '切换账票失败') }
}

function addTableRow(table: TableView, afterIndex?: number) {
  if (!canEdit.value || !table.editable) return
  const cells: Record<string, string> = {}
  for (const column of table.columns) cells[column] = ''
  const row: TableRow = {
    client_row_id: 'draft-' + crypto.randomUUID(),
    row_kind: 'ADDED',
    cells,
  }
  if (afterIndex === undefined) table.rows.push(row)
  else table.rows.splice(afterIndex + 1, 0, row)
}

function deleteTableRow(table: TableView, rowIndex: number) {
  if (!canEdit.value || !table.editable) return
  table.rows.splice(rowIndex, 1)
}

function buildTableEdits() {
  const originals = new Map(originalTables.value.map(table => [table.table_key, table]))
  return tableDrafts.value
    .filter(table => JSON.stringify(table.rows) !== JSON.stringify(originals.get(table.table_key)?.rows ?? []))
    .map(table => ({
      table_key: table.table_key,
      rows: table.rows.map(row => row.row_id
        ? { row_id: row.row_id, cells: row.cells }
        : { client_row_id: row.client_row_id, cells: row.cells }),
    }))
}

function applyFilters() {
  if (dirty.value) {
    ElMessage.warning('当前账票存在未保存修改，请先保存或放弃后再筛选')
    return
  }
  page.value = 1
  selectedId.value = ''
  detail.value = null
  clearEditor()
  void Promise.all([loadBills(false), loadFolders()])
}

async function createDemo() {
  if (dirty.value) {
    ElMessage.warning('请先保存或放弃当前修改，再生成演示数据')
    return
  }
  try {
    const result = await apiPost<{ recognition_date: string }>('/annotation/demo')
    Object.assign(filters, {
      recognition_date: result.recognition_date, source_prefix: '', source_file: '',
      bill_type: '', annotation_state: '', q: '', exception_only: false,
    })
    selectedFolderKey.value = ''
    page.value = 1
    selectedId.value = ''
    detail.value = null
    clearEditor()
    await Promise.all([loadBills(false), loadFolders()])
    ElMessage.success('已准备两张合成演示账票，不访问客户环境')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '生成演示数据失败')
  }
}

function resetFilters() {
  if (dirty.value) {
    ElMessage.warning('当前账票存在未保存修改，请先保存或放弃后再重置筛选')
    return
  }
  Object.assign(filters, {
    recognition_date: navigationDate, source_prefix: '', source_file: '', bill_type: '',
    annotation_state: '', q: '', exception_only: false,
  })
  selectedFolderKey.value = ''
  applyFilters()
}

function pageChanged(next: number) {
  if (dirty.value) {
    ElMessage.warning('请先保存或放弃当前修改')
    return
  }
  page.value = next
  void loadBills(false)
}

function formatSize(size: number): string {
  return size < 1024 ? size + ' B' : (size / 1024).toFixed(1) + ' KB'
}

function rotateImage() { rotation.value = (rotation.value + 90) % 360 }
function resetImage() { zoom.value = 1; rotation.value = 0; currentViewport()?.resetView() }
function zoomIn() { currentViewport()?.zoomBy(0.15) }
function zoomOut() { currentViewport()?.zoomBy(-0.15) }
function loadedImage(event: Event) {
  const img = event.target as HTMLImageElement
  rasterViewport.value?.registerSize(img.naturalWidth, img.naturalHeight)
}
function wheelZoom(value: number) { zoom.value = value }
async function fullscreen() {
  try {
    if (viewerRef.value && !document.fullscreenElement) await viewerRef.value.requestFullscreen()
    else if (document.fullscreenElement) await document.exitFullscreen()
  } catch { ElMessage.warning('当前浏览器不支持全屏预览') }
}

watch(() => route.query.bill, async (id) => {
  if (typeof id === 'string' && id && id !== selectedId.value && !dirty.value) {
    try { await loadDetail(id) } catch { /* bill may not exist in current workspace */ }
  }
})

onMounted(async () => {
  window.addEventListener('keydown', shortcut)
  document.addEventListener('pointerdown', closeCandidateOnOutside)
  await Promise.all([loadBills(), loadBillTypes(), loadFolders()])
  const requested = typeof route.query.bill === 'string' ? route.query.bill : ''
  if (requested && requested !== selectedId.value) {
    try { await loadDetail(requested) } catch { /* ignore invalid deep link */ }
  }
})
onUnmounted(() => {
  window.removeEventListener('keydown', shortcut)
  document.removeEventListener('pointerdown', closeCandidateOnOutside)
  stopResize()
  stopSidebarResize()
})
</script>

<template>
  <div class="annotation-page" :class="{ 'is-focused': focusMode }">
  <el-alert v-if="navigationDatasetId && !focusMode" type="info" :closable="false" title="当前页面已按测试集 ID 筛选账票；切换日期时仍只显示该测试集记录。"/>
  <section v-show="!focusMode" class="page-heading">
    <div>
      <h1>标准答案标注</h1>
      <p>按识别日期、源文件和账票定位，复核识别 JSON 并维护独立标准答案</p>
    </div>
    <div class="heading-actions">

      <el-button size="small" @click="focusMode=true">专注标注</el-button>
      <el-popover placement="bottom-end" trigger="click" width="245">
        <template #reference><el-button size="small" @click="demoToolsOpen=true">高级工具</el-button></template>
        <div class="tool-hint">仅用于本地演示测试，不访问 IDP。将新增合成账票记录。</div>
        <el-button size="small" :disabled="dirty" @click="createDemo">生成合成演示数据</el-button>
      </el-popover>
      <el-button type="primary" plain @click="openAnswerSetDialog">创建标准答案集</el-button>
      <el-button :loading="loading" @click="refreshBillsAndFolders">刷新</el-button>
    </div>
  </section>

  <div v-if="!focusMode" class="annotation-notice">
    <strong>数据隔离</strong>
    <span>原始 RESULT JSON 与 PREPROCESSED 图片只读；标准答案独立保存，表格行关系留在 C 内部，不调用 IDP。</span>
  </div>
  <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="mb-16"/>

  <section v-if="!focusMode" class="annotation-summary">
    <div><span>账票总数</span><strong>{{ summary.total }}</strong></div>
    <div><span>已标注</span><strong class="green">{{ summary.annotated }}</strong></div>
    <div><span>未标注</span><strong class="orange">{{ summary.unannotated }}</strong></div>
    <div><span>无需标注</span><strong>{{ summary.not_required }}</strong></div>
    <div><span>存在异常</span><strong class="red">{{ summary.exceptions }}</strong></div>
    <div class="progress-card">
      <span>标注完成率</span><strong>{{ progress }}%</strong>
      <el-progress :percentage="progress" :stroke-width="7" :show-text="false"/>
    </div>
  </section>

  <section v-show="!focusMode" class="annotation-filters">
    <div class="filter-grid">
      <div><label>识别日期</label><el-date-picker v-model="filters.recognition_date" value-format="YYYY-MM-DD" type="date" clearable placeholder="全部日期" style="width:100%"/></div>
      <div v-show="advancedFilters"><label>源文件夹</label><el-input v-model="filters.source_prefix" clearable placeholder="例如：folder/subfolder"/></div>
      <div v-show="advancedFilters"><label>原始上传文件</label><el-input v-model="filters.source_file" clearable placeholder="相对路径，如 folder/claim.pdf"/></div>
      <div><label>账票类型</label><el-input v-model="filters.bill_type" clearable placeholder="例如：HG02-001"/></div>
      <div><label>标注状态</label>
        <el-select v-model="filters.annotation_state" clearable placeholder="全部状态" style="width:100%">
          <el-option label="未标注" value="UNANNOTATED"/><el-option label="已标注" value="ANNOTATED"/><el-option label="无需标注" value="NOT_REQUIRED"/>
        </el-select>
      </div>
      <div><label>关键词</label><el-input v-model="filters.q" clearable placeholder="账票文件名 / 类型 / 路径" @keyup.enter="applyFilters"/></div>
    </div>
    <div class="filter-actions">
      <el-checkbox v-model="filters.exception_only">仅看存在未解决异常的账票</el-checkbox>
      <span class="filter-spacer"/><el-button text size="small" @click="advancedFilters=!advancedFilters">{{ advancedFilters ? "收起更多筛选" : "更多筛选" }}</el-button>
      <el-button @click="resetFilters">重置</el-button>
      <el-button type="primary" @click="applyFilters">查询</el-button>
    </div>
  </section>

  <div class="annotation-navigator">
    <div><strong>{{ focusMode ? '专注标注' : '连续标注' }}</strong><span>当前范围 {{ total }} 份 · 已修改字段 {{ changedFieldCount }}</span></div>
    <div class="annotation-navigator-actions">
      <el-button size="small" :disabled="!hasPrevious || loading || saving" @click="navigateBill(-1)">上一份</el-button>
      <el-button size="small" :disabled="!hasNext || loading || saving" @click="navigateBill(1)">下一份</el-button>
      <el-button size="small" text @click="showBillStrip=!showBillStrip">{{ showBillStrip ? '隐藏账票条' : '显示账票条' }}</el-button>
      <span v-if="!focusMode">Alt + ← / →</span>
      <el-button v-if="focusMode" size="small" @click="focusMode=false">退出专注标注</el-button>
    </div>
  </div>
  <div ref="layoutRef" class="annotation-layout" :class="{ 'focus-mode':focusMode,'list-collapsed':!showBillStrip }"
    :style="{ '--sidebar-width': sidebarPercent + '%' }">
    <section v-if="showBillStrip" class="bill-list-panel" aria-label="纵向账票列表">
      <div class="panel-title">
        <div><strong>账票列表</strong><small>{{ total }} 条记录</small></div>
        <el-tag size="small" effect="plain">{{ page }}/{{ Math.max(1, Math.ceil(total / pageSize)) }} 页</el-tag>
      </div>
      <div class="folder-select-area">
        <label for="annotation-folder-select">源文件夹</label>
        <div class="folder-export-row">
          <el-tree-select id="annotation-folder-select" :model-value="selectedFolderKey" :data="folderOptions"
            filterable clearable check-strictly :render-after-expand="false"
            placeholder="全部文件夹" size="small" style="width:100%"
            @update:model-value="selectFolder"/>
          <el-button size="small" :disabled="!selectedFolderKey || saving" aria-label="导出当前文件夹" title="导出当前文件夹" @click="exportFolder">
            <AppIcon name="download" :size="16"/>
          </el-button>
        </div>
        <small>选择父目录包含所有子目录；仅使用已入库路径。</small>
      </div>
      <div v-loading="loading" class="bill-list">
        <button v-for="bill in bills" :key="bill.id" class="bill-item"
          :class="{ active: selectedId === bill.id }" @click="requestSelect(bill.id)">
          <div class="bill-item-top">
            <strong>{{ bill.stem }}</strong>
            <span v-if="bill.has_exception" class="exception-dot" title="存在未解决异常">!</span>
          </div>
          <div class="bill-type">{{ bill.classification_state === 'UNKNOWN' ? '分类未知' : bill.bill_type || '未分类' }}</div>
          <div class="bill-meta">{{ bill.recognition_date }} · {{ bill.source_relative_path }}</div>
          <div class="bill-badges">
            <el-tag size="small" :type="bill.classification_state === 'UNCLASSIFIED' ? 'info' : bill.classification_state === 'UNKNOWN' ? 'danger' : 'success'">
              {{ bill.classification_state === 'UNCLASSIFIED' ? '未分类' : bill.classification_state === 'UNKNOWN' ? '分类未知' : '已分类' }}
            </el-tag>
            <el-tag size="small" :type="bill.annotation_state === 'ANNOTATED' ? 'success' : bill.annotation_state === 'NOT_REQUIRED' ? 'info' : 'warning'">
              {{ bill.annotation_state === 'ANNOTATED' ? '已标注' : bill.annotation_state === 'NOT_REQUIRED' ? '无需标注' : '未标注' }}
            </el-tag>
          </div>
        </button>
        <el-empty v-if="!loading && !bills.length" description="没有符合条件的账票"/>
      </div>
      <div class="bill-pagination">
        <ListPagination :page="page" :total="total" @change="pageChanged"/>
      </div>
    </section>

    <div v-if="showBillStrip" class="sidebar-split-handle" role="separator" tabindex="0"
      aria-label="调整账票列表宽度" aria-orientation="vertical"
      :aria-valuenow="sidebarPercent" aria-valuemin="15" aria-valuemax="32"
      @pointerdown="startSidebarResize"
      @keydown.left.prevent="adjustSidebar(-2)" @keydown.right.prevent="adjustSidebar(2)">
      <span>⋮</span>
    </div>
    <section class="annotation-workspace">
      <template v-if="detail">
        <div class="detail-heading">
          <div>
            <div class="detail-title"><h2>{{ detail.stem }}</h2><el-tag size="small" :type="detail.classification_state === 'UNKNOWN' ? 'danger' : 'info'">{{ detail.classification_state === 'UNKNOWN' ? '分类未知' : detail.bill_type || '未分类' }}</el-tag></div>
            <p>{{ detail.recognition_date }} · {{ detail.source_relative_path }}</p>
          </div>
          <div class="detail-status">
            <el-tag v-if="detail.annotation_state === 'ANNOTATED'" type="success">已标注 · V{{ detail.version }}</el-tag>
            <el-tag v-else-if="detail.annotation_state === 'NOT_REQUIRED'" type="info">无需标注</el-tag>
            <el-tag v-else type="warning">未标注</el-tag>
            <el-tag v-if="detail.is_mock" effect="plain">合成数据</el-tag>
            <el-button size="small" :disabled="saving" aria-label="导出当前账票" @click="exportBill"><AppIcon name="download" :size="15"/>导出</el-button>
          </div>
        </div>

        <div v-if="canSelectManualType" class="manual-type-select">
          <span>账票类型未确认：识别 JSON 字段可查看，选择类型后可编辑并保存标准答案。</span>
          <el-select v-model="manualType" filterable clearable size="small" placeholder="手动选择账票类型" style="width:210px">
            <el-option v-for="item in catalogTypes" :key="item.code" :label="item.code + ' · ' + item.name" :value="item.code"/>
          </el-select>
          <el-button type="primary" size="small" :loading="manualSaving" :disabled="!manualType || dirty" @click="applyManualType">确认类型</el-button>
        </div>
        <el-alert v-if="detail.blocked_reason && !canSelectManualType" :title="detail.blocked_reason === 'RESULT_JSON_MISSING' ? '缺少识别 JSON，当前账票不可标注' : detail.blocked_reason === 'CLASSIFICATION_UNKNOWN' ? '分类结果未知，不能按未分类处理' : '账票尚未满足标注条件'"
          type="warning" :closable="false" show-icon class="mb-12"/>

        <!-- A verified RESULT JSON is viewable before classification; editing requires a selected type. -->

        <div ref="splitRef" class="editor-split" :style="{ '--preview-width': splitPercent + '%' }">
        <div class="preview-panel">
          <div class="preview-toolbar">
            <strong>PREPROCESSED 图片 <small>{{ detail.images.length }} 张</small></strong>
            <div v-if="detail.images.length" class="preview-actions">
              <el-button text size="small" @click="zoomOut">－</el-button>
              <span>{{ Math.round(zoom * 100) }}%</span>
              <el-button text size="small" @click="zoomIn">＋</el-button>
              <el-button text size="small" @click="rotateImage">旋转</el-button>
              <el-button text size="small" @click="resetImage">适应</el-button>
              <el-button text size="small" @click="fullscreen">全屏</el-button>
            </div>
          </div>
          <div ref="viewerRef" class="image-stage">
            <template v-if="selectedImage">
              <PdfPreview v-if="selectedImage.name.toLowerCase().endsWith('.pdf')" ref="pdfViewport" :url="selectedImage.url" :rotation="rotation" @zoom="wheelZoom" @reset="resetImage"/>
              <PanZoomViewport v-else :key="selectedImage.id" ref="rasterViewport"
                :rotation="rotation" :reset-key="selectedImage.id"
                viewport-label="图片预览区域" @zoom="wheelZoom">
                <img :src="selectedImage.url" :alt="selectedImage.name" @load="loadedImage"/>
              </PanZoomViewport>
            </template>
            <el-empty v-else description="没有可预览的处理后图片"/>
          </div>
          <div v-if="detail.images.length > 1" class="image-thumbnails">
            <button v-for="(image, index) in detail.images" :key="image.id"
              :class="{ selected: activeImageIndex === index }" @click="activeImageIndex = index; resetImage()">
              {{ index + 1 }} · {{ image.name }} <small>{{ formatSize(image.size) }}</small>
            </button>
          </div>
          <div v-else-if="selectedImage" class="single-image-name">{{ selectedImage.name }} · {{ formatSize(selectedImage.size) }}</div>
        </div>

        <div class="split-handle" role="separator" tabindex="0" aria-label="调整图片与字段区域宽度"
          :aria-valuenow="splitPercent" aria-valuemin="35" aria-valuemax="65"
          @pointerdown="startResize" @keydown.left.prevent="adjustSplit(-5)" @keydown.right.prevent="adjustSplit(5)">
          <span>⋮</span>
        </div>
        <template v-if="detail.source !== 'NONE'">
          <div class="field-panel">
            <div class="review-toolbar">
              <el-tag effect="plain" size="small">全部字段 {{detail.fields.length}}</el-tag>
              <el-tag effect="plain" size="small" type="danger">待确认 {{reviewCount}}</el-tag>
              <el-tag effect="plain" size="small" type="warning">模型不一致 {{modelDisagreementCount}}</el-tag>
              <el-switch v-model="onlyReview" size="small" active-text="仅展示待确认字段" aria-label="仅展示待确认字段"/>
              <el-switch v-model="onlyModelDisagreement" size="small" active-text="仅展示模型不一致字段" aria-label="仅展示模型不一致字段"/>
            </div>
            <div class="field-tabs">
              <button :class="{ active: activeTab === 'fields' }" @click="activeTab = 'fields'">普通字段 <span>{{ detail.fields.length }}</span></button>
              <button :class="{ active: activeTab === 'tables' }" @click="activeTab = 'tables'">表格字段 <span>{{ detail.tables.length }}</span></button>
              <div class="field-source">{{ detail.source === 'STANDARD_ANSWER' ? '当前来源：标准答案' : '当前来源：识别结果' }}</div>
            </div>
            <template v-if="activeTab === 'fields'">
              <div class="field-toolbar">
                <el-input v-model="fieldSearch" clearable size="small" placeholder="搜索字段名称或字段键" @keyup.esc="fieldSearch=''"/>
                <el-radio-group v-model="fieldView" size="small">
                  <el-radio-button value="all">全部</el-radio-button>
                  <el-radio-button value="changed">已修改 {{changedFieldCount}}</el-radio-button>
                  <el-radio-button value="empty">空值</el-radio-button>
                </el-radio-group>
                <el-checkbox v-model="showFieldCompare" size="small">显示原值对照</el-checkbox>
                <small class="muted" title="选中文字后可右键、按 Alt+V 或使用快捷按钮">异体字：选字后可选择</small>
              </div>
              <div class="field-list">
                <div v-for="field in visibleFields" :key="field.key" class="field-row" :class="{'field-modified':valueChanged(field)}">
                  <label>{{ field.name }}
                    <small v-if="field.needReview" class="review-field-badge">待确认</small>
                    <small v-if="hasModelDisagreement(field.candidates)" class="review-field-badge">模型不一致</small>
                    <small v-if="valueChanged(field)" class="field-change-badge">已修改</small>
                  </label>
                  <div>
                    <template v-if="field.candidates.length > 1">
                      <el-input @contextmenu="openVariant($event,fieldValues[field.key],v=>fieldValues[field.key]=v)"
                        @keydown.alt.v="openVariant($event,fieldValues[field.key],v=>fieldValues[field.key]=v)"
                        @mouseup="selectVariant($event,fieldValues[field.key],v=>fieldValues[field.key]=v)"
                        @keyup="selectVariant($event,fieldValues[field.key],v=>fieldValues[field.key]=v)" v-model="fieldValues[field.key]" lang="ja" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }"
                        :readonly="!canEdit" resize="vertical" @focus="activeCandidateKey=field.key" @click="activeCandidateKey=field.key"/>
                      <div v-if="activeCandidateKey === field.key" class="model-candidate-list">
                        <button v-for="(option, index) in field.candidates" :key="index" type="button"
                          class="model-candidate" :disabled="!canEdit" @click="chooseFieldCandidate(field, option)">
                          <span lang="ja" class="candidate-value" :class="{'candidate-empty':option.value===null||option.value===undefined||option.value===''}">{{ displayValue(option.value) || '____' }}</span>
                          <span class="candidate-model">({{ option.model }})</span>
                        </button>
                      </div>
                    </template>
                    <el-input v-else @contextmenu="openVariant($event,fieldValues[field.key],v=>fieldValues[field.key]=v)"
                        @keydown.alt.v="openVariant($event,fieldValues[field.key],v=>fieldValues[field.key]=v)"
                        @mouseup="selectVariant($event,fieldValues[field.key],v=>fieldValues[field.key]=v)"
                        @keyup="selectVariant($event,fieldValues[field.key],v=>fieldValues[field.key]=v)" v-model="fieldValues[field.key]" lang="ja" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }"
                      :readonly="!canEdit" resize="vertical"/>
                    <p v-if="showFieldCompare" lang="ja" class="field-compare" :title="originalValues[field.key]">载入时原值：{{originalValues[field.key] || '（空）'}}</p>
                  </div>
                </div>
                <el-empty v-if="!detail.fields.length" description="JSON 中没有普通字段"/>
                <el-empty v-else-if="!visibleFields.length" :description="onlyModelDisagreement ? '没有符合条件的模型不一致普通字段' : onlyReview ? '没有待确认的普通字段' : '没有符合筛选条件的字段'"/>
              </div>
            </template>
            <div v-else class="table-list">
              <div v-for="table in tableDrafts.filter(t => !onlyModelDisagreement || visibleTableColumns(t).length > 0)" :key="table.table_key" class="table-editor">
                <div class="table-editor-heading">
                  <div>
                    <strong>{{ table.tableName }}</strong>
                    <el-tag size="small" effect="plain">{{ table.rows.length }} 行</el-tag>
                    <el-tag size="small" type="info">{{ visibleTableColumns(table).length }} 列</el-tag>
                  </div>
                  <el-button v-if="table.editable" size="small" type="primary" plain
                    :disabled="!canEdit" @click="addTableRow(table)">新增行</el-button>
                </div>
                <el-alert v-if="table.blocked_reason === 'TABLE_ZERO_ROWS'"
                  title="原始表格没有可用行结构，已记录 EX-001；不能凭空创建列或行。"
                  type="warning" :closable="false" show-icon class="table-zero-alert"/>
                <el-alert v-else-if="table.blocked_reason === 'TABLE_SCHEMA_INVALID'"
                  title="表格存在行，但没有可编辑业务列；已记录 JSON_SCHEMA_INVALID，暂不允许修改。"
                  type="warning" :closable="false" show-icon class="table-zero-alert"/>
                <el-table v-if="visibleTableColumns(table).length" :data="visibleTableRows(table)" border size="small" :row-class-name="({row}: {row:TableRow})=>row.row_kind === 'ADDED' ? 'added-answer-row' : ''"
                  :empty-text="onlyModelDisagreement ? '没有符合条件的模型不一致单元格' : onlyReview ? '没有待确认的表格单元格' : '当前答案没有有效行，可按原始列结构新增行'">
                  <el-table-column label="行关联" width="112" fixed="left">
                    <template #default="{ row }">
                      <el-tag size="small" :type="row.row_kind === 'ADDED' ? 'warning' : 'info'">
                        {{ row.row_kind === 'ADDED' ? '新增行' : '原始行' }}
                      </el-tag>
                      <small class="row-id-hint" :title="row.row_id || row.client_row_id">{{ (row.row_id || row.client_row_id || '').slice(0,8) }}</small>
                    </template>
                  </el-table-column>
                  <el-table-column v-for="column in visibleTableColumns(table)" :key="column"
                    :label="column" min-width="145">
                    <template #default="{ row }">
                      <div v-if="showTableCell(row, column)" :class="{'review-table-cell':row.review_columns?.includes(column),'model-disagreement-cell':hasModelDisagreement(row.candidates?.[column])}">
                        <template v-if="modelCandidates(row, column).length > 1">
                          <el-input @contextmenu="openVariant($event,row.cells[column],v=>row.cells[column]=v)"
                            @keydown.alt.v="openVariant($event,row.cells[column],v=>row.cells[column]=v)"
                            @mouseup="selectVariant($event,row.cells[column],v=>row.cells[column]=v)"
                            @keyup="selectVariant($event,row.cells[column],v=>row.cells[column]=v)" v-model="row.cells[column]" lang="ja" size="small" :readonly="!canEdit || !table.editable"
                            @focus="activeCandidateKey=tableCandidateKey(table,row,column)"
                            @click="activeCandidateKey=tableCandidateKey(table,row,column)"/>
                          <div v-if="activeCandidateKey === tableCandidateKey(table,row,column)" class="model-candidate-list">
                            <button v-for="(option,index) in modelCandidates(row,column)" :key="index" type="button"
                              class="model-candidate" :disabled="!canEdit || !table.editable"
                              @click="chooseTableCandidate(row,column,option)">
                              <span lang="ja" class="candidate-value" :class="{'candidate-empty':option.value===null||option.value===undefined||option.value===''}">{{ displayValue(option.value) || '____' }}</span>
                              <span class="candidate-model">({{option.model}})</span>
                            </button>
                          </div>
                        </template>
                        <el-input v-else @contextmenu="openVariant($event,row.cells[column],v=>row.cells[column]=v)"
                            @keydown.alt.v="openVariant($event,row.cells[column],v=>row.cells[column]=v)"
                            @mouseup="selectVariant($event,row.cells[column],v=>row.cells[column]=v)"
                            @keyup="selectVariant($event,row.cells[column],v=>row.cells[column]=v)" v-model="row.cells[column]" lang="ja" size="small" :readonly="!canEdit || !table.editable"/>
                      </div>
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="150" fixed="right">
                    <template #default="{ row }">
                      <el-button link type="primary" size="small"
                        :disabled="!canEdit || !table.editable"
                        @click="addTableRow(table, table.rows.indexOf(row))">下方插入</el-button>
                      <el-button link type="danger" size="small"
                        :disabled="!canEdit || !table.editable"
                        @click="deleteTableRow(table, table.rows.indexOf(row))">删除</el-button>
                    </template>
                  </el-table-column>
                </el-table>
                <div v-if="table.deleted_rows.length" class="deleted-row-panel">
                  <strong>已删除原始行（保留多识别关系）</strong>
                  <div v-for="row in table.deleted_rows" :key="row.row_id" class="deleted-row">
                    <el-tag size="small" type="danger">{{ row.row_id }}</el-tag>
                    <span v-for="column in table.columns" :key="column">
                      {{ column }}：{{ row.cells[column] ?? '空' }}
                    </span>
                  </div>
                </div>
                <div v-if="!table.editable" class="table-hint">
                  当前表格没有可用的原始行 Schema，系统不会虚构列定义。
                </div>
              </div>
              <el-empty v-if="!tableDrafts.length" description="JSON 中没有表格字段"/>
              <el-empty v-else-if="onlyModelDisagreement && !tableDrafts.some(table => visibleTableColumns(table).length)" description="没有符合条件的模型不一致表格字段"/>
              <p class="table-hint">行关联仅保存在 C 平台内部；标准答案 JSON 只写入原有表格结构，不新增列或内部关联字段。</p>
            </div>
            <div class="annotation-actions">
              <span v-if="dirty" class="dirty-hint">有未保存修改</span>
              <span v-else class="saved-hint">{{ detail.annotation_state === 'ANNOTATED' ? '当前标准答案已保存' : '确认并保存可生成标准答案' }}</span>
              <el-button type="primary" :loading="saving" :disabled="!canEdit" @click="saveCurrent()">
                {{ detail.annotation_state === 'ANNOTATED' ? '保存修改' : '确认并保存' }}
              </el-button>
              <el-button type="primary" plain :loading="saving" :disabled="!canEdit" @click="saveAndNext">保存并下一份</el-button>
            </div>
          </div>
        </template>
        <div v-else class="field-panel" aria-label="字段区域"></div>
        </div>
      </template>
      <el-empty v-else description="请从左侧选择一张账票"/>
    </section>
  </div>

  <AnnotationExportDialog ref="exportDialog"/>

  <el-dialog v-model="switchDialog" title="当前账票有未保存修改" width="430px" :close-on-click-modal="false" :show-close="false">
    <p>切换账票前，需要处理当前未保存的内容。</p>
    <template #footer>
      <el-button @click="switchDialog = false; pendingBillId = ''">取消切换</el-button>
      <el-button type="danger" plain @click="discardAndSwitch">放弃修改并切换</el-button>
      <el-button type="primary" :loading="saving" @click="confirmSaveAndSwitch">保存后切换</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="answerSetDialog" title="创建独立标准答案集" width="500px" :close-on-click-modal="false">
    <p>将指定目录及日期已经人工确认的答案复制为独立快照。不会覆盖原有标准答案；未标注、未分类或存在未关闭异常的账票将跳过。</p>
    <el-form label-position="top">
      <el-form-item label="答案集名称"><el-input v-model="snapshotName" maxlength="160" placeholder="例如：诊疗明细书标准答案 V1"/></el-form-item>
      <el-form-item label="源文件夹"><el-tree-select v-model="snapshotFolderKey" :data="folderOptions" check-strictly filterable clearable style="width:100%" placeholder="选择测试集或子目录"/></el-form-item>
      <el-form-item label="答案来源识别日期"><el-date-picker v-model="snapshotDate" type="date" value-format="YYYY-MM-DD" style="width:100%"/></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="answerSetDialog=false">取消</el-button>
      <el-button type="primary" :loading="snapshotSaving" :disabled="!snapshotFolderKey||!snapshotDate||!snapshotName.trim()" @click="freezeAnswerSet">创建答案集</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="folderDialog" title="当前账票有未保存修改" width="430px"
    :close-on-click-modal="false" :show-close="false" @closed="pendingFolderKey=''">
    <p>切换文件夹前，请先处理当前账票未保存的字段和表格修改。</p>
    <template #footer>
      <el-button @click="cancelFolderChange">取消切换</el-button>
      <el-button type="danger" plain @click="discardAndChangeFolder">放弃修改并切换</el-button>
      <el-button type="primary" :disabled="!canEdit" :loading="saving" @click="saveAndChangeFolder">保存后切换</el-button>
    </template>
  </el-dialog>
  </div>

    <div v-if="variantPicker && !variantVisible" class="japanese-variant-shortcut" role="status">
      <span class="japanese-variant-glyph" lang="ja">{{variantActiveText}}</span>
      <el-button type="primary" plain size="small" @mousedown.prevent @click="openCapturedVariant">选择异体字</el-button>
      <el-button link size="small" @click="clearVariant">关闭</el-button>
    </div>
    <el-dialog v-model="variantVisible" title="选择异体字" width="520px" append-to-body destroy-on-close @closed="clearVariant">
      <p class="muted">请选择与原图一致的字形，仅替换选中的汉字及其异体字选择符。</p>
      <div class="japanese-variant-grid">
        <button v-for="variant in (showDuplicateCodes ? variantOptions : displayedVariantOptions)" :key="variant.value" type="button"
          class="japanese-variant-choice" :aria-pressed="variant.value===variantCurrent"
          @click="chooseVariant(variant.value)">
          <span class="japanese-variant-glyph" lang="ja">{{variant.value}}</span>
          <span>{{variant.label}}</span>
          <span class="japanese-variant-code">{{variant.code}}</span>
        </button>
      </div>
      <el-button v-if="duplicateVariants.length" size="small" link
        @click="toggleDuplicateCodes">{{showDuplicateCodes ? '收起相同字形的编码' : '显示同字形的其他编码 ('+duplicateVariants.length+')'}}</el-button>
      <template #footer><el-button @click="variantVisible=false">取消</el-button></template>
    </el-dialog>
</template>

<style scoped>
.folder-export-row{display:flex;gap:5px;align-items:center}
.folder-export-row>:first-child{flex:1;min-width:0}
.folder-export-row>.el-button{padding:0 7px;flex-shrink:0}
.detail-status .el-button :deep(svg){margin-right:4px}
.heading-actions{display:flex;align-items:center;gap:10px}.mb-16{margin-bottom:16px}.mb-12{margin-bottom:12px}
.annotation-notice{display:flex;gap:14px;align-items:center;background:#eff5ff;border:1px solid #dce8fa;border-radius:9px;padding:13px 17px;color:#526f96;font-size:12px;margin-bottom:17px}
.annotation-notice strong{color:#2e67b8;white-space:nowrap}
.annotation-summary{display:grid;grid-template-columns:repeat(5,minmax(0,1fr)) 1.3fr;gap:10px;margin-bottom:16px}
.annotation-summary>div{background:#fff;border:1px solid #e9eef5;border-radius:9px;padding:13px 15px;min-width:0}
.annotation-summary span{display:block;color:#7f8da1;font-size:11px}.annotation-summary strong{display:block;font-size:23px;margin-top:8px;color:#273851}
.annotation-summary strong.green{color:#21966b}.annotation-summary strong.orange{color:#c4872d}.annotation-summary strong.red{color:#cf5555}
.annotation-summary .progress-card strong{font-size:20px;margin:3px 0 8px}
.annotation-filters{background:#fff;border:1px solid #e9eef5;border-radius:10px;padding:16px 18px;margin-bottom:16px}
.filter-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.filter-grid label{display:block;font-size:11px;color:#77869a;margin-bottom:6px}
.filter-actions{display:flex;align-items:center;gap:10px;margin-top:14px}.filter-spacer{flex:1}
.annotation-layout{display:grid;grid-template-columns:330px minmax(0,1fr);gap:16px;align-items:start}
.bill-list-panel,.annotation-workspace{background:#fff;border:1px solid #e9eef5;border-radius:10px;min-width:0}
.panel-title{height:55px;border-bottom:1px solid #edf0f4;display:flex;align-items:center;justify-content:space-between;padding:0 16px}
.panel-title>div{display:flex;align-items:baseline;gap:9px}.panel-title strong{font-size:14px}.panel-title small{font-size:11px;color:#93a0b1}
.bill-list{max-height:850px;overflow:auto;padding:7px}
.bill-item{display:block;width:100%;border:1px solid transparent;border-radius:8px;background:white;text-align:left;padding:12px 11px;margin-bottom:5px;cursor:pointer;color:#25344c}
.bill-item:hover{background:#f7f9fc}.bill-item.active{background:#eff5ff;border-color:#c9dcfa}
.bill-item-top{display:flex;justify-content:space-between;align-items:center;gap:8px}.bill-item-top strong{font-size:12px;overflow-wrap:anywhere}
.exception-dot{display:inline-flex;align-items:center;justify-content:center;width:17px;height:17px;border-radius:50%;background:#fff0ef;color:#c34a4a;font-size:11px;font-weight:700}
.bill-type{font-size:11px;color:#4d79b7;margin-top:6px}.bill-meta{font-size:10px;color:#9aa6b6;margin-top:5px;overflow-wrap:anywhere}
.bill-badges{display:flex;gap:5px;margin-top:9px}.bill-pagination{border-top:1px solid #edf0f4;padding:10px;display:flex;justify-content:center}
.annotation-workspace{padding:17px;min-height:540px}
.detail-heading{display:flex;justify-content:space-between;gap:10px;margin-bottom:15px}
.detail-title{display:flex;align-items:center;gap:9px}.detail-title h2{font-size:17px;margin:0}.detail-heading p{font-size:11px;color:#8a98ab;margin:7px 0 0;overflow-wrap:anywhere}
.detail-status{display:flex;gap:6px;align-items:flex-start;flex-wrap:wrap;justify-content:flex-end}
.preview-panel{border:1px solid #e8edf3;border-radius:8px;overflow:hidden;margin-bottom:15px}
.preview-toolbar{height:43px;background:#fafbfd;border-bottom:1px solid #e8edf3;display:flex;align-items:center;justify-content:space-between;padding:0 11px}
.preview-toolbar strong{font-size:11px}.preview-toolbar strong small{font-weight:400;color:#8a98aa;margin-left:5px}
.preview-actions{display:flex;align-items:center;gap:2px}.preview-actions span{font-size:10px;color:#718097;min-width:35px;text-align:center}
.image-stage{height:330px;background:#252a33;display:flex;align-items:center;justify-content:center;overflow:auto}
.image-stage img{object-fit:contain}
.image-thumbnails{display:flex;gap:6px;overflow:auto;padding:8px;border-top:1px solid #e8edf3}
.image-thumbnails button{background:#f5f7fa;border:1px solid #e4eaf2;border-radius:5px;padding:6px 9px;font-size:10px;white-space:nowrap;cursor:pointer}
.image-thumbnails button.selected{border-color:#4c83d5;background:#eff5ff;color:#3269b8}
.image-thumbnails small{color:#8c99aa;margin-left:6px}.single-image-name{font-size:10px;color:#8997aa;padding:7px 10px}
.unclassified-view{background:#f7f9fc;border:1px dashed #dce4ef;border-radius:8px;text-align:center;padding:18px;margin-bottom:14px}
.unclassified-icon{font-size:27px;color:#8ca6c8}.unclassified-view h3{font-size:14px;margin:6px}.unclassified-view p{font-size:11px;color:#8997a9;margin:5px}
.field-panel{border:1px solid #e8edf3;border-radius:8px;overflow:hidden}
.field-tabs{height:46px;display:flex;align-items:stretch;border-bottom:1px solid #e8edf3;background:#fbfcfe}
.field-tabs button{border:0;background:transparent;padding:0 16px;color:#74839a;font-size:12px;cursor:pointer;border-bottom:2px solid transparent}
.field-tabs button.active{color:#326dc4;border-bottom-color:#3978d4;font-weight:600}
.field-tabs button span{margin-left:5px;color:#9ba8b8;font-size:10px}.field-source{margin-left:auto;align-self:center;padding-right:13px;font-size:10px;color:#8a98aa}
.field-list{padding:7px 15px;max-height:420px;overflow:auto}
.field-row{display:grid;grid-template-columns:minmax(120px, .7fr) minmax(0,2fr);gap:15px;align-items:start;padding:10px 0;border-bottom:1px solid #f0f2f6}
.field-row label{font-size:12px;color:#58677e;padding-top:8px;overflow-wrap:anywhere}
.table-list{padding:13px;max-height:520px;overflow:auto}.table-editor{border:1px solid #e8edf3;border-radius:8px;margin-bottom:14px;padding:11px;background:#fff}.table-editor-heading{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}.table-editor-heading>div{display:flex;align-items:center;gap:7px}.table-editor-heading strong{font-size:12px}.table-zero-alert{margin-bottom:10px}.deleted-row-panel{margin-top:10px;padding:9px;background:#fff7f6;border:1px solid #f2d9d6;border-radius:6px}.deleted-row-panel>strong{display:block;font-size:11px;color:#b75a53;margin-bottom:7px}.deleted-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:5px 0;font-size:10px;color:#7f6d6b}.table-hint{font-size:10px;color:#a17b3e;background:#fff9ec;padding:9px;border-radius:5px;margin-top:9px}
.annotation-actions{display:flex;justify-content:space-between;align-items:center;padding:12px 14px;border-top:1px solid #e8edf3}
.dirty-hint{font-size:11px;color:#c37c24}.saved-hint{font-size:11px;color:#8190a5}
@media(max-width:1120px){.annotation-summary{grid-template-columns:repeat(3,minmax(0,1fr))}.annotation-layout{grid-template-columns:285px minmax(0,1fr)}}
@media(max-width:800px){.filter-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.annotation-layout{grid-template-columns:1fr}.bill-list{max-height:300px}.annotation-summary{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:520px){.filter-grid{grid-template-columns:1fr}.annotation-summary{grid-template-columns:repeat(2,minmax(0,1fr))}.annotation-notice{align-items:flex-start}.field-row{grid-template-columns:1fr;gap:6px}.detail-heading{display:block}.detail-status{justify-content:flex-start;margin-top:9px}}
/* Horizontal bill strip and side-by-side annotation workspace */
.annotation-layout{grid-template-columns:minmax(0,1fr);gap:10px}
.annotation-notice{padding:8px 12px;margin-bottom:10px;background:#fff;color:#667085;border-color:#e5e7eb}
.annotation-summary{gap:8px;margin-bottom:10px}.annotation-summary>div{padding:8px 12px}.annotation-summary strong{font-size:19px;margin-top:3px}
.annotation-filters{padding:10px 12px;margin-bottom:10px}.filter-grid{grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}.filter-actions{margin-top:8px}
.panel-title{height:36px;padding:0 12px}.bill-list{display:flex;align-items:stretch;gap:8px;overflow-x:auto;overflow-y:hidden;max-height:none;padding:8px}
.bill-item{flex:0 0 220px;width:220px;margin:0;padding:8px 10px;border-color:#e5e7eb;min-width:0}.bill-item-top strong,.bill-meta{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}.bill-badges{margin-top:6px}.bill-pagination{padding:4px 10px;justify-content:flex-end}
.annotation-workspace{padding:12px;min-height:0}.detail-heading{margin-bottom:10px}.detail-title{flex-wrap:wrap}.detail-title h2{overflow-wrap:anywhere}
.editor-split{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;align-items:stretch}.editor-split.image-only{grid-template-columns:minmax(0,1fr)}
.preview-panel,.field-panel{min-width:0;margin:0;display:flex;flex-direction:column}.preview-toolbar{height:auto;min-height:38px;flex-wrap:wrap;gap:4px}.image-stage{height:clamp(420px,65vh,850px);background:#f1f3f5}.image-stage img{max-width:none;max-height:none}.image-stage:fullscreen{height:100vh}.image-stage iframe{height:100%!important}
.field-tabs{height:auto;min-height:38px;flex-wrap:wrap}.field-tabs button{padding:8px 10px}.field-source{padding:5px 8px}.field-list,.table-list{height:clamp(420px,65vh,850px);max-height:none;overflow:auto;padding:8px 10px}.field-row{gap:8px;padding:6px 0;grid-template-columns:minmax(90px,1fr) minmax(0,1.5fr)}.annotation-actions{margin-top:auto;padding:8px 10px;gap:8px}.single-image-name{overflow-wrap:anywhere}
@media(max-width:1250px){.filter-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:900px){.editor-split{grid-template-columns:minmax(0,1fr)}.filter-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:520px){.filter-grid,.field-row{grid-template-columns:minmax(0,1fr)}.heading-actions{flex-wrap:wrap}.page-heading{flex-wrap:wrap}}

/* Phase 9: compact, task-first annotation workspace */
.annotation-summary{display:flex;align-items:stretch;gap:0;border:1px solid #e2e8f0;border-radius:8px;background:#fff;margin-bottom:10px;overflow:hidden}
.annotation-summary>div{flex:1;min-width:0;border:0!important;border-right:1px solid #e2e8f0!important;border-radius:0!important;padding:8px 12px}
.annotation-summary>div:last-child{border-right:0!important;flex:1.25}
.annotation-summary strong{font-size:18px;margin-top:2px}.annotation-summary span{font-size:11px}
.annotation-filters{padding:11px 12px;margin-bottom:10px}.filter-grid{grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.filter-grid label{margin-bottom:4px;font-size:11px}.filter-actions{margin-top:9px;flex-wrap:wrap}
.annotation-notice{padding:7px 12px;font-size:11px}.annotation-workspace{padding:12px}
.bill-list{padding:7px;gap:7px}.bill-item{flex-basis:188px;width:188px;padding:8px;border-radius:6px}
.bill-meta{margin-top:3px}.bill-badges{margin-top:4px}.bill-pagination{padding:2px 9px}
.editor-split{display:grid;grid-template-columns:minmax(0,var(--preview-width,49%)) 7px minmax(0,1fr);gap:0;align-items:stretch}
.split-handle{display:flex;align-items:center;justify-content:center;cursor:col-resize;touch-action:none;color:#64748b;background:#f1f5f9;border-radius:4px;margin:0 1px;font-size:14px;user-select:none}
.split-handle:hover,.split-handle:focus-visible{background:#dbeafe;color:#2563eb}
.image-stage,.field-list,.table-list{height:clamp(450px,68vh,920px)}.field-list,.table-list{overflow:auto}
.annotation-actions{position:sticky;bottom:0;background:#fff;z-index:4;flex-wrap:wrap;justify-content:flex-end;box-shadow:0 -2px 10px #0f172a0d}
.annotation-actions .dirty-hint,.annotation-actions .saved-hint{margin-right:auto}
@media(max-width:1100px){.annotation-summary{flex-wrap:wrap}.annotation-summary>div{flex:1 0 30%;border-bottom:1px solid #e2e8f0!important}.filter-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:900px){.editor-split{grid-template-columns:minmax(0,1fr)}.split-handle{display:none}.image-stage{height:55vh}.field-list,.table-list{height:55vh}}
@media(max-width:600px){.annotation-summary>div{flex:1 0 50%}.filter-grid{grid-template-columns:1fr}.bill-item{flex-basis:160px;width:160px}.annotation-actions{justify-content:flex-end}}

/* Focus mode keeps the active document and fields above the fold. */
.annotation-layout.focus-mode .bill-list{height:76px;max-height:76px;padding:5px}
.annotation-layout.focus-mode .bill-item{flex-basis:176px;width:176px;padding:6px 8px}
.annotation-layout.focus-mode .bill-meta{display:none}
.annotation-layout.focus-mode .bill-badges{margin-top:3px}
.annotation-layout.focus-mode .panel-title{height:32px}
.annotation-layout.focus-mode .bill-pagination{padding:0 8px;min-height:30px}
.annotation-layout.focus-mode .annotation-workspace{padding:12px}

.annotation-navigator{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;background:#fff;border:1px solid #e2e8f0;border-radius:8px;padding:8px 12px;margin:9px 0}
.annotation-navigator>div:first-child{display:flex;align-items:center;gap:12px}
.annotation-navigator strong{font-size:12px;color:#334155}
.annotation-navigator span{color:#94a3b8;font-size:11px}
.annotation-navigator-actions{display:flex;align-items:center;gap:7px}
.field-toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;border-bottom:1px solid #e2e8f0;background:#f8fafc;padding:9px}
.field-toolbar .el-input{flex:1;min-width:145px;max-width:270px}
.field-row.field-modified{background:#fffaf0;border-left:3px solid #edaa46;padding-left:8px}
.field-change-badge{display:block;color:#ad6f16;font-size:10px;margin-top:3px}
.field-compare{font-size:11px;line-height:1.6;color:#64748b;background:#f1f5f9;border-radius:5px;padding:5px 7px;margin:5px 0 0;overflow-wrap:anywhere;white-space:pre-wrap}
.row-id-hint{display:block;font-size:9px;color:#94a3b8}
.table-editor :deep(.added-answer-row) td{background:#fff8ea!important}
.tool-hint{font-size:11px;color:#64748b;line-height:1.5;margin-bottom:10px}
@media(max-width:650px){.field-toolbar .el-input{max-width:none}.annotation-navigator-actions{flex-wrap:wrap}}

/* Phase 11.13.1 redo: genuine three-column, viewport-oriented annotation workspace. */
.annotation-layout{
 display:grid!important;
 grid-template-columns:minmax(190px,var(--sidebar-width,20%)) 7px minmax(0,1fr)!important;
 gap:0!important;
 align-items:stretch!important;
 height:clamp(510px,calc(100vh - 215px),1100px);
 min-height:0;
}
.annotation-layout.list-collapsed{
 grid-template-columns:minmax(0,1fr)!important;
}
.bill-list-panel{
 display:flex;flex-direction:column;min-height:0;max-height:100%;overflow:hidden;
 border-radius:9px 0 0 9px;
}
.bill-list{
 display:flex!important;flex-direction:column!important;align-items:stretch!important;
 flex:1 1 auto;min-height:0;max-height:none!important;
 overflow-y:auto!important;overflow-x:hidden!important;
 scrollbar-gutter:stable;
}
.bill-item{
 flex:0 0 auto!important;width:100%!important;min-width:0!important;
 margin:0 0 7px!important;padding:10px!important;
 white-space:normal;
}
.bill-item-top strong,.bill-meta{
 white-space:normal!important;overflow-wrap:anywhere!important;
 display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;
}
.bill-pagination{flex:0 0 auto;justify-content:center!important;min-height:44px}
.sidebar-split-handle{
 display:flex;align-items:center;justify-content:center;
 color:#64748b;background:#f1f5f9;cursor:col-resize;touch-action:none;
 font-size:15px;user-select:none
}
.sidebar-split-handle:hover,.sidebar-split-handle:focus-visible{background:#dbeafe;color:#2563eb}
.annotation-workspace{
 min-width:0;min-height:0!important;max-height:100%;
 display:flex;flex-direction:column;
 overflow:hidden;border-radius:0 9px 9px 0;
}
.annotation-layout.list-collapsed .annotation-workspace{border-radius:9px}
.detail-heading{flex:0 0 auto}
.editor-split{
 flex:1 1 auto;min-height:0;
 grid-template-columns:minmax(0,var(--preview-width,50%)) 7px minmax(0,1fr)!important;
}
.preview-panel,.field-panel{min-width:0;min-height:0;height:100%;overflow:hidden}
.preview-panel{display:flex;flex-direction:column}
.image-stage{flex:1 1 auto;min-height:0;height:auto!important;overflow:hidden;display:block}
.field-panel{display:flex;flex-direction:column}
.field-list,.table-list{flex:1 1 auto;min-height:0;height:auto!important;max-height:none!important;overflow:auto;scrollbar-gutter:stable}
.field-toolbar,.field-tabs,.preview-toolbar{flex:0 0 auto}
.annotation-actions{position:sticky;bottom:0;flex:0 0 auto;z-index:4}
.annotation-layout.focus-mode .bill-list{height:auto!important;max-height:none!important}
.annotation-layout.focus-mode .bill-item{flex-basis:auto!important;width:100%!important}
.annotation-layout.focus-mode .bill-meta{display:-webkit-box!important}
.annotation-layout.focus-mode .bill-pagination{min-height:44px!important}
@media(max-width:1040px){
 .annotation-layout{grid-template-columns:minmax(175px,var(--sidebar-width,20%)) 7px minmax(0,1fr)!important}
 .annotation-workspace{padding:9px}
}
@media(max-width:720px){
 .annotation-layout{height:auto;display:flex!important;flex-direction:column;gap:8px!important}
 .bill-list-panel{height:220px;min-height:0;max-height:220px;border-radius:8px}
 .sidebar-split-handle{display:none}
 .annotation-workspace{min-height:620px!important;max-height:none;overflow:visible}
 .editor-split{grid-template-columns:minmax(0,1fr)!important;gap:10px!important}
 .preview-panel{height:370px}
 .image-stage{height:315px!important}
 .split-handle{display:none}
 .field-panel{min-height:390px}
 .field-list,.table-list{height:350px!important;flex:0 0 auto}
}

.manual-type-select { display:flex; flex-wrap:wrap; align-items:center; gap:10px; padding:9px 12px; border:1px solid var(--el-border-color-light); border-radius:6px; margin-bottom:11px; font-size:12px; }
.manual-type-select span { flex:1; min-width:240px; }
.review-toolbar {display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 12px;border-bottom:1px solid var(--el-border-color-lighter);}
.review-toolbar .el-switch {margin-left:0;}
.review-toolbar .el-switch:nth-last-child(2) {margin-left:auto;}
.review-field-badge {font-size:10px;color:#e6a23c;margin-left:6px;}
.review-table-cell {border-radius:4px;box-shadow:inset 0 0 0 1px #e6a23c;padding:2px;}
.model-candidate-list {max-height:190px;overflow-y:auto;border:1px solid var(--el-border-color-light);border-radius:4px;margin-top:3px;background:var(--el-bg-color);}
.model-candidate {width:100%;display:flex;flex-wrap:wrap;align-items:center;gap:5px;text-align:left;background:none;border:0;border-bottom:1px solid var(--el-border-color-lighter);padding:8px 6px;cursor:pointer;font-size:12px;color:var(--el-text-color-primary);}
.model-candidate:last-child {border-bottom:0;}
.model-candidate:hover:not(:disabled) {background:var(--el-fill-color-light);}
.model-candidate:disabled {cursor:default;opacity:.7;}
.candidate-value {overflow-wrap:anywhere;white-space:pre-wrap;}
.candidate-empty {color:var(--el-text-color-secondary);}
.candidate-model {font-size:11px;color:var(--el-text-color-secondary);}
.folder-select-area {padding:8px 10px;border-bottom:1px solid var(--el-border-color-light);display:grid;gap:5px}
.folder-select-area label {font-size:11px;font-weight:600;color:var(--el-text-color-regular)}
.folder-select-area small {font-size:10px;color:var(--el-text-color-secondary)}
/* Focus annotation occupies the application viewport, not just the editor card. */
:global(.app-layout:has(.annotation-page.is-focused) .app-sidebar),
:global(.app-layout:has(.annotation-page.is-focused) .app-topbar),
:global(.app-layout:has(.annotation-page.is-focused) .app-footer),
:global(.app-layout:has(.annotation-page.is-focused) .mobile-backdrop){display:none!important}
:global(.app-layout:has(.annotation-page.is-focused) .app-content){padding:0!important}
:global(body:has(.annotation-page.is-focused)){overflow:hidden}
.annotation-page.is-focused{height:100dvh;min-height:0;display:flex;flex-direction:column;overflow:hidden;padding:6px;box-sizing:border-box;background:#f1f5f9}
.is-focused .annotation-navigator{flex:0 0 auto;margin:0 0 6px;padding:4px 8px;min-height:36px}
.is-focused .annotation-layout.focus-mode{flex:1 1 0;height:auto;min-height:0;max-height:none;width:100%}
.is-focused .annotation-layout.focus-mode .annotation-workspace{padding:6px}
.is-focused .detail-heading{margin-bottom:6px;align-items:center;min-width:0}
.is-focused .detail-heading>div:first-child{min-width:0}
.is-focused .detail-title{flex-wrap:nowrap;min-width:0}
.is-focused .detail-title h2{font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.is-focused .detail-title .el-tag,.is-focused .detail-status{flex-shrink:0}
.is-focused .detail-heading p{display:none}
.is-focused .annotation-actions{margin-top:0}
@media(max-width:720px){
  .annotation-page.is-focused{overflow-y:auto}
  .is-focused .annotation-layout.focus-mode{flex:0 0 auto;min-height:0}
  .is-focused .annotation-navigator{position:sticky;top:0;z-index:5}
}
</style>
