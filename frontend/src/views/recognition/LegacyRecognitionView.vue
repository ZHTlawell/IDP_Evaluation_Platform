<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { apiGet, apiPost } from '../../api/client'
import PaginatedTable from '../../components/PaginatedTable.vue'
import StatusTag from '../../components/StatusTag.vue'

type Dataset = { id: string; name: string; source_root: string; source_kind: string }
type SourceFile = { id: string; relative_path: string; size: number; sha256: string; form: string | null }
type RecognitionTask = { task_id: string; dataset_id: string; recognition_date: string; status: string; mode: string; item_count?: number; items?: Array<{ id: string; source_file_id: string; status: string }> }
type Integration = { idp_connected: boolean; customer_source_enabled: boolean; result_export_verified: boolean; preprocessed_export_verified: boolean; note: string }
type Recovery={task_id:string;read_only:boolean;automatic_retry_enabled:boolean;external_calls:number;manual_reconciliation_required:boolean;upload_summary:Record<string,number>;export_summary:Record<string,number>;uploads:Array<{id:string;scene_id:string;batch_no:string|null;status:string;next_action:string}>;exports:Array<{id:string;case_no:string;content_type:string;status:string;next_action:string}>}

const datasets = ref<Dataset[]>([])
const navigationParams = new URLSearchParams(window.location.search)
const selectedDataset = ref(navigationParams.get('dataset_id') ?? '')
const newDatasetName = ref('')
const newDatasetFolder = ref('')
const files = ref<SourceFile[]>([])
const selectedFiles = ref<string[]>([])
const tasks = ref<RecognitionTask[]>([])
const details = ref<RecognitionTask | null>(null)
const recovery=ref<Recovery|null>(null)
const recoveryError=ref('')
const taskNavigation = navigationParams.get('task_id') ?? ''
const integration = ref<Integration | null>(null)
const busy = ref(false)
const date = ref(navigationParams.get('recognition_date') || new Date().toLocaleDateString('sv-SE'))
const error = ref('')
let interval: ReturnType<typeof setInterval> | null = null

const currentDataset = computed(() => datasets.value.find(d => d.id === selectedDataset.value))
const selectedTaskCount = computed(() => tasks.value.filter(t => t.mode === 'MOCK' && t.dataset_id === selectedDataset.value).length)
const visibleTasks = computed(() => tasks.value.filter(t => (!selectedDataset.value || t.dataset_id === selectedDataset.value) && (!date.value || t.recognition_date === date.value)))

async function refresh() {
  try {
    const [ds, taskList, state] = await Promise.all([
      apiGet<{ items: Dataset[]; total: number }>('/datasets'),
      apiGet<{ items: RecognitionTask[]; total: number }>('/recognition/tasks'),
      apiGet<Integration>('/recognition/integration-status')
    ])
    datasets.value = ds.items
    tasks.value = taskList.items
    integration.value = state
    error.value = ''
    if (!selectedDataset.value && datasets.value.length) selectedDataset.value = datasets.value[0]!.id
    if (selectedDataset.value && !datasets.value.some(d => d.id === selectedDataset.value)) selectedDataset.value = ''
    if (selectedDataset.value) await loadFiles()
    if (details.value) await openTask(details.value.task_id)
    else if (taskNavigation && tasks.value.some(t => t.task_id === taskNavigation && t.dataset_id === selectedDataset.value)) await openTask(taskNavigation)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '读取本地数据失败'
  }
}

async function loadFiles() {
  if (!selectedDataset.value) { files.value = []; selectedFiles.value = []; return }
  const datasetId = selectedDataset.value
  const all: SourceFile[] = []
  for (let currentPage = 1; ; currentPage++) {
    const result = await apiGet<{ items: SourceFile[]; total: number }>(
      '/datasets/' + datasetId + '/files?page=' + currentPage + '&page_size=200'
    )
    all.push(...result.items)
    if (!result.items.length || all.length >= result.total) break
  }
  if (selectedDataset.value !== datasetId) return
  files.value = all
  const retained = selectedFiles.value.filter(id => files.value.some(f => f.id === id))
  // Background refresh must not remount editable child controls when the
  // selected file IDs have not changed.
  if (retained.length !== selectedFiles.value.length) selectedFiles.value = retained
}

async function action(fn: () => Promise<void>) {
  busy.value = true
  try { await fn(); error.value = '' }
  catch (err) {
    error.value = err instanceof Error ? err.message : '操作失败'
    ElMessage.error(error.value)
  } finally { busy.value = false }
}

function prepareDemo() {
  void action(async () => {
    const ds = await apiPost<Dataset>('/datasets/demo')
    selectedDataset.value = ds.id
    await apiPost('/datasets/' + ds.id + '/scan')
    await refresh()
    ElMessage.success('演示数据包已创建并扫描，仅包含 2 张合成 PNG')
  })
}

function addDataset() {
  void action(async () => {
    const ds = await apiPost<Dataset>('/datasets', {
      name: newDatasetName.value,
      source_root: newDatasetFolder.value
    })
    selectedDataset.value = ds.id
    newDatasetName.value = ''
    newDatasetFolder.value = ''
    await refresh()
    ElMessage.success('本地数据包已登记')
  })
}

function scan() {
  if (!selectedDataset.value) return
  void action(async () => {
    const result = await apiPost<{ total: number; new: number }>('/datasets/' + selectedDataset.value + '/scan')
    await loadFiles()
    ElMessage.success('本地扫描完成：' + result.total + ' 个文件，新入库 ' + result.new + ' 个')
  })
}

function createMockTask() {
  if (!selectedDataset.value || !date.value) return
  void action(async () => {
    const payload = {
      dataset_id: selectedDataset.value,
      recognition_date: date.value,
      mode: 'MOCK',
      ...(selectedFiles.value.length ? { source_file_ids: selectedFiles.value } : {})
    }
    const task = await apiPost<RecognitionTask>('/recognition/tasks', payload)
    await refresh()
    await openTask(task.task_id)
    ElMessage.success('已提交本地模拟任务，不会调用 IDP')
  })
}

async function openTask(taskId: string) {
  details.value = await apiGet<RecognitionTask>('/recognition/tasks/' + taskId)
  recovery.value=null;recoveryError.value=''
  try{recovery.value=await apiGet<Recovery>('/recognition/tasks/'+taskId+'/recovery')}
  catch(e){recoveryError.value=e instanceof Error?e.message:String(e)}
}

function formatBytes(num: number): string {
  return num < 1024 ? num + ' B' : (num / 1024).toFixed(1) + ' KB'
}

onMounted(() => {
  void refresh()
  interval = setInterval(() => { void refresh() }, 4000)
})
onUnmounted(() => { if (interval) clearInterval(interval) })
</script>

<template>
  <section class="page-heading">
    <div>
      <span class="eyebrow">RECOGNITION / PHASE 02</span>
      <h1>识别任务</h1>
      <p>本地源文件索引、任务持久化与模拟 Worker 验证</p>
    </div>
    <el-tag type="warning" effect="plain">仅本地模拟</el-tag>
  </section>
  <div class="notice">
    <strong>真实 IDP 未启用</strong>
    <span>不访问 X 盘、不上传文件。RESULT / PREPROCESSED 仍需接口验证；模拟完成不代表识别成功。</span>
  </div>
  <p v-if="error" class="error-banner">{{ error }}</p>

  <div class="phase2-metrics">
    <div><span>数据包</span><strong>{{ datasets.length }}</strong></div>
    <div><span>当前源文件</span><strong>{{ files.length }}</strong></div>
    <div><span>模拟任务</span><strong>{{ selectedTaskCount }}</strong></div>
    <div><span>真实 API</span><strong class="disabled">禁用</strong></div>
  </div>

  <section class="phase2-panel">
    <div class="phase2-heading">
      <div><span class="phase2-step">01</span><strong>数据源管理</strong><small>只允许 C 工作区 workspace/staging/source_files 下的文件夹</small></div>
      <el-button type="primary" plain :loading="busy" @click="prepareDemo">生成合成演示数据包</el-button>
    </div>
    <div class="phase2-fields">
      <div class="phase2-field wide">
        <label>已登记数据包</label>
        <el-select v-model="selectedDataset" placeholder="选择数据包" style="width:100%" @change="() => { selectedFiles = []; void loadFiles() }">
          <el-option v-for="ds in datasets" :key="ds.id" :label="ds.name + '  /  ' + ds.source_root" :value="ds.id"/>
        </el-select>
      </div>
      <div class="phase2-field"><label>新增本地数据包名称</label><el-input v-model="newDatasetName" placeholder="例如：本地测试票据"/></div>
      <div class="phase2-field"><label>本地暂存子文件夹</label><el-input v-model="newDatasetFolder" placeholder="如 test_batch（相对路径）"/></div>
      <div class="phase2-controls"><el-button :loading="busy" :disabled="!newDatasetName || !newDatasetFolder" @click="addDataset">登记</el-button>
        <el-button :disabled="!selectedDataset" :loading="busy" @click="scan">扫描文件</el-button></div>
    </div>
    <div v-if="currentDataset" class="phase2-selection">
      当前：{{ currentDataset.name }} · staging/source_files/{{ currentDataset.source_root }}
    </div>
    <PaginatedTable :data="files" :reset-key="selectedDataset" max-height="240" size="small" empty-text="尚无文件，请先扫描或生成演示数据">
      <el-table-column width="55">
        <template #default="{ row }"><el-checkbox :model-value="selectedFiles.includes(row.id)" @change="(checked: boolean) => { if (checked) selectedFiles.push(row.id); else selectedFiles = selectedFiles.filter(id => id !== row.id) }"/></template>
      </el-table-column>
      <el-table-column prop="relative_path" label="源文件（相对路径）" min-width="230"/>
      <el-table-column label="大小" width="100"><template #default="{ row }">{{ formatBytes(row.size) }}</template></el-table-column>
      <el-table-column label="SHA256" min-width="190"><template #default="{ row }"><code>{{ row.sha256.slice(0, 18) }}…</code></template></el-table-column>
    </PaginatedTable>
    <p class="phase2-hint">不勾选时默认处理该数据包已扫描的全部文件。同一天同源文件只允许创建一次识别任务。</p>
  </section>

  <section class="phase2-panel">
    <div class="phase2-heading">
      <div><span class="phase2-step">02</span><strong>创建模拟识别任务</strong><small>任务进入 SQLite，由独立 Worker 推进状态</small></div>
    </div>
    <div class="phase2-form">
      <div class="phase2-field"><label>识别日期</label><el-date-picker v-model="date" type="date" value-format="YYYY-MM-DD" style="width:100%"/></div>
      <div class="phase2-field"><label>运行模式</label><el-input model-value="MOCK / 本地模拟（真实上传不可用）" disabled/></div>
      <div class="phase2-field"><label>执行范围</label><el-input :model-value="selectedFiles.length ? '已选 ' + selectedFiles.length + ' 个文件' : '全部已扫描文件'" disabled/></div>
      <el-button type="primary" :loading="busy" :disabled="!selectedDataset || !files.length || !date" @click="createMockTask">提交模拟任务</el-button>
    </div>
  </section>


  <section class="phase2-panel">
    <div class="phase2-heading">
      <div><span class="phase2-step">03</span><strong>任务记录</strong><small>从本地数据库读取，刷新不会丢失</small></div>
      <el-button link @click="() => { void refresh() }">刷新</el-button>
    </div>
    <PaginatedTable :data="visibleTasks" :reset-key="selectedDataset + date" size="small" max-height="290" empty-text="暂无任务">
      <el-table-column label="日期" prop="recognition_date" width="125"/>
      <el-table-column label="任务 ID" min-width="230"><template #default="{ row }"><code>{{ row.task_id }}</code></template></el-table-column>
      <el-table-column label="模式" width="95"><template #default="{ row }"><el-tag size="small" type="info">{{ row.mode }}</el-tag></template></el-table-column>
      <el-table-column label="状态" width="150"><template #default="{ row }"><StatusTag :status="row.status"/></template></el-table-column>
      <el-table-column label="操作" width="90"><template #default="{ row }"><el-button link type="primary" @click="() => { void openTask(row.task_id) }">详情</el-button></template></el-table-column>
    </PaginatedTable>
    <div v-if="details" class="phase2-detail">
      <strong>任务详情 · {{ details.task_id }}</strong>
      <p>日期：{{ details.recognition_date }} · 状态：{{ details.status }} · 来源文件：{{ details.item_count ?? 0 }} 个</p>
      <p>此模式仅推进模拟状态：没有向 IDP 上传，也没有导出 JSON 或前处理图片。</p>
      <ul><li v-for="item in details.items" :key="item.id"><code>{{ item.source_file_id.slice(0,8) }}</code> · {{ item.status }}</li></ul>
      <el-alert v-if="recoveryError" type="error" :title="recoveryError" :closable="false"/>
      <template v-if="recovery"><h4>恢复诊断（只读，无外部请求）</h4><p>上传批次：{{recovery.uploads.length}} · 导出任务：{{recovery.exports.length}} · 自动重试：禁用</p><el-alert v-if="recovery.manual_reconciliation_required" type="warning" :closable="false" title="存在未知发送/导出结果，必须人工核对，禁止盲目再次发送"/><PaginatedTable :data="recovery.uploads" size="small" empty-text="无上传记录"><el-table-column prop="scene_id" label="场景"/><el-table-column prop="status" label="上传状态"/><el-table-column prop="batch_no" label="批次"/><el-table-column prop="next_action" label="下一步"/></PaginatedTable><PaginatedTable :data="recovery.exports" size="small" empty-text="无导出记录"><el-table-column prop="content_type" label="导出类型"/><el-table-column prop="status" label="状态"/><el-table-column prop="next_action" label="下一步"/></PaginatedTable></template>
    </div>
  </section>

  <div class="phase2-footer" v-if="integration">
    <span>安全边界：客户盘访问 {{ integration.customer_source_enabled ? '需核查' : '禁用' }}</span>
    <span>RESULT 已验证：{{ integration.result_export_verified ? '是' : '否' }}</span>
    <span>PREPROCESSED 已验证：{{ integration.preprocessed_export_verified ? '是' : '否' }}</span>
  </div>
</template>

<style scoped>
.phase2-metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:20px}
.phase2-metrics>div{border:1px solid #e9eef5;border-radius:10px;background:#fff;padding:17px 21px}
.phase2-metrics span{display:block;font-size:11px;color:#75839a}.phase2-metrics strong{font-size:24px;color:#243451;display:block;margin-top:11px}
.phase2-metrics strong.disabled{font-size:17px;color:#d08b32}
.phase2-panel{background:white;border:1px solid #e9eef5;border-radius:12px;padding:22px 25px;margin-bottom:18px}
.phase2-heading{display:flex;justify-content:space-between;align-items:center;gap:14px;margin-bottom:20px}
.phase2-heading>div{display:flex;align-items:center;gap:11px;flex-wrap:wrap}
.phase2-heading strong{font-size:15px}.phase2-heading small{font-size:11px;color:#8392a9}
.phase2-step{color:#6b91c8;background:#eff5fd;border-radius:6px;padding:7px;font-weight:700;font-size:11px}
.phase2-fields{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:15px}
.phase2-field label{display:block;margin-bottom:8px;font-size:11px;color:#73839a}
.phase2-field.wide{grid-column:span 2}.phase2-controls{display:flex;gap:7px;align-items:end}
.phase2-selection{background:#f3f7fe;padding:12px 15px;border-radius:7px;color:#4f729f;font-size:11px;margin-bottom:14px}
.phase2-hint{color:#8c99aa;font-size:11px;margin-top:14px}
.phase2-form{display:grid;grid-template-columns:1fr 1.4fr 1fr auto;gap:14px;align-items:end}
.phase2-detail{background:#f5f8fd;padding:16px;border-radius:9px;margin-top:15px;font-size:11px;color:#516682}
.phase2-detail strong{font-size:12px}.phase2-detail p{line-height:1.7}.phase2-detail ul{padding-left:18px}
.phase2-footer{display:flex;gap:20px;flex-wrap:wrap;color:#96a6b7;font-size:11px;padding:5px 0 30px}
@media(max-width:1000px){.phase2-form{grid-template-columns:1fr 1fr}.phase2-metrics{grid-template-columns:1fr 1fr}}
@media(max-width:630px){.phase2-fields,.phase2-form{grid-template-columns:1fr}.phase2-field.wide{grid-column:auto}.phase2-panel{padding:18px}.phase2-heading{align-items:flex-start;flex-direction:column}}

/* Phase 9: unified form hierarchy and compact task management */
.phase2-panel{padding:18px;margin-bottom:14px}.phase2-heading{margin-bottom:13px}
.phase2-step{background:#eff6ff;color:#2563eb;padding:6px 8px}
.phase2-heading strong{color:#0f172a}.phase2-heading small{color:#64748b}
.phase2-metrics{gap:12px;margin-bottom:14px}.phase2-metrics>div{border-radius:8px;padding:14px 16px}
.phase2-metrics strong{margin-top:7px}.phase2-fields{gap:12px}.phase2-field label{margin-bottom:5px}
.phase2-selection{padding:9px 12px;background:#f8fafc;color:#475569}
.phase2-detail{background:#f8fafc;border:1px solid #e2e8f0}
@media(max-width:760px){.phase2-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.phase2-form{grid-template-columns:1fr}.phase2-fields{grid-template-columns:1fr}.phase2-field.wide{grid-column:span 1}}
</style>
