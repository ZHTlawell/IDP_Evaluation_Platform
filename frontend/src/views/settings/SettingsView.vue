<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { apiGet, apiPost, apiPut } from '../../api/client'
import PaginatedTable from '../../components/PaginatedTable.vue'
import Phase10Configuration from './Phase10Configuration.vue'
import { RouterLink } from 'vue-router'

type Config = {
  version: number
  strategy: string
  field_name: string
  mapping: Record<string, string | null>
  mapping_count: number
  change_note: string
  created_at: string
}
type MappingRow = { source_value: string; bill_type: string; decision: 'CLASSIFIED' | 'UNCLASSIFIED' }
type ConfigVersion = Config
type Preview = {
  dry_run: boolean
  config_version: number
  counts: Record<string, number>
  items: Array<Record<string, any>>
}

const config = ref<Config | null>(null)
const configHistory = ref<ConfigVersion[]>([])
const fieldName = ref('帳票ID')
const rows = ref<MappingRow[]>([])
const changeNote = ref('')
const recognitionDate = ref('')
const preview = ref<Preview | null>(null)
const loading = ref(false)
const saving = ref(false)
const previewing = ref(false)
const applying = ref(false)
const activeSection=ref('env')
const historyOpen=ref(false)
const reclassifyOpen=ref(false)
const showSafety=ref(false)


const mappingObject = computed(() => {
  const result: Record<string, string | null> = {}
  for (const row of rows.value) {
    if (row.source_value.trim()) {
      result[row.source_value.trim()] = row.decision === 'UNCLASSIFIED' ? null : row.bill_type.trim()
    }
  }
  return result
})

async function loadConfig() {
  loading.value = true
  try {
    const [result, history] = await Promise.all([
      apiGet<Config>('/classification/config'),
      apiGet<{ items: ConfigVersion[] }>('/classification/config/versions'),
    ])
    config.value = result
    configHistory.value = history.items
    fieldName.value = result.field_name
    rows.value = Object.entries(result.mapping).map(([source_value, bill_type]) => ({
      source_value,
      bill_type: bill_type ?? '',
      decision: bill_type === null ? 'UNCLASSIFIED' : 'CLASSIFIED',
    }))
    if (!rows.value.length) rows.value = [{ source_value: '', bill_type: '', decision: 'CLASSIFIED' }]
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '分类配置加载失败')
  } finally { loading.value = false }
}

function addRow() {
  rows.value.push({ source_value: '', bill_type: '', decision: 'CLASSIFIED' })
}
function removeRow(index: number) {
  rows.value.splice(index, 1)
  if (!rows.value.length) addRow()
}

async function saveConfig() {
  if (!config.value) return
  const sourceValues = rows.value.map(row => row.source_value.trim()).filter(Boolean)
  if (new Set(sourceValues.map(value => value.toLocaleLowerCase())).size !== sourceValues.length) {
    ElMessage.warning('分类依据值不能重复（不区分大小写）')
    return
  }
  if (rows.value.some(row => row.source_value.trim() && row.decision === 'CLASSIFIED' && !row.bill_type.trim())) {
    ElMessage.warning('已分类映射必须填写 C 平台账票类型')
    return
  }
  saving.value = true
  try {
    config.value = await apiPut<Config>('/classification/config', {
      expected_version: config.value.version,
      field_name: fieldName.value,
      mapping: mappingObject.value,
      change_note: changeNote.value,
    })
    configHistory.value = await apiGet<{ items: ConfigVersion[] }>('/classification/config/versions').then(data => data.items)
    changeNote.value = ''
    preview.value = null
    rows.value = Object.entries(config.value.mapping).map(([source_value, bill_type]) => ({
      source_value, bill_type: bill_type ?? '',
      decision: bill_type === null ? 'UNCLASSIFIED' : 'CLASSIFIED',
    }))
    if (!rows.value.length) addRow()
    ElMessage.success('分类映射已保存，当前版本 V' + config.value.version)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '分类映射保存失败')
  } finally { saving.value = false }
}

async function runPreview() {
  if (!config.value || !recognitionDate.value) {
    ElMessage.warning('请先选择识别日期')
    return
  }
  previewing.value = true
  try {
    preview.value = await apiPost<Preview>('/classification/reclassify', {
      config_version: config.value.version,
      recognition_date: recognitionDate.value,
      dry_run: true,
    })
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '重新分类预览失败')
  } finally { previewing.value = false }
}

async function applyReclassification() {
  if (!config.value || !recognitionDate.value || !preview.value) return
  if (preview.value.config_version !== config.value.version) {
    ElMessage.warning('配置版本已变化，请重新预览')
    preview.value = null
    return
  }
  try {
    await ElMessageBox.confirm(
      '将按当前映射重新计算所选日期的未标注账票。已标注账票会跳过，历史评测报告和原始文件不会修改。确定执行吗？',
      '确认重新分类', { type: 'warning', confirmButtonText: '执行重新分类', cancelButtonText: '取消' }
    )
  } catch { return }
  applying.value = true
  try {
    preview.value = await apiPost<Preview>('/classification/reclassify', {
      config_version: config.value.version,
      recognition_date: recognitionDate.value,
      dry_run: false,
    })
    ElMessage.success('重新分类完成')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '重新分类失败')
  } finally { applying.value = false }
}

onMounted(() => { void loadConfig() })
</script>

<template>
 <section class="page-heading">
  <div><h1>系统配置</h1><p>统一管理 API 环境、账票类型、业务场景和分类规则。</p></div>
 </section>
 <section class="settings-shell">
  <el-tabs v-model="activeSection" class="unified-tabs">
   <el-tab-pane label="API 环境" name="env"/>
   <el-tab-pane label="账票类型" name="bill"/>
   <el-tab-pane label="业务场景" name="scene"/>
   <el-tab-pane label="分类规则" name="rules"/>
   <el-tab-pane label="高级工具" name="tools"/>
  </el-tabs>
  <Phase10Configuration v-if="['env','bill','scene'].includes(activeSection)" :active-section="activeSection" @section-change="activeSection=$event"/>
  <template v-if="activeSection==='rules'">
  <section id="settings-mapping" class="settings-card">
    <div class="card-heading">
      <div><strong>分类规则</strong><small>当前配置版本：{{ config ? 'V' + config.version : '读取中' }}</small></div>
      <div class="inline-actions"><el-button size="small" @click="historyOpen=true">版本历史</el-button><el-button size="small" :loading="loading" @click="loadConfig">刷新</el-button></div>
    </div>
    <div class="config-fields">
      <div>
        <label>分类依据字段名称</label>
        <el-input v-model="fieldName" placeholder="例如：帳票ID"/>
      </div>
    </div>
    <div class="mapping-heading">
      <strong>分类映射</strong>
      <el-button size="small" plain type="primary" @click="addRow">新增映射</el-button>
    </div>
    <PaginatedTable :data="rows" border size="small">
      <el-table-column label="原始字段值" min-width="190">
        <template #default="{ row }"><el-input v-model="row.source_value" placeholder="例如：HG02-001J"/></template>
      </el-table-column>
      <el-table-column label="映射结果" min-width="150">
        <template #default="{ row }">
          <el-select v-model="row.decision" style="width:100%">
            <el-option label="归类到账票类型" value="CLASSIFIED"/>
            <el-option label="确认无需标注" value="UNCLASSIFIED"/>
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="C 平台账票类型" min-width="180">
        <template #default="{ row }">
          <el-input v-model="row.bill_type" :disabled="row.decision === 'UNCLASSIFIED'"
            placeholder="填写已确认的账票类型"/>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="85" align="center">
        <template #default="{ row }">
          <el-button link type="danger" @click="removeRow(rows.indexOf(row))">删除</el-button>
        </template>
      </el-table-column>
    </PaginatedTable>
    <p class="compact-note">未匹配的字段值保持未分类；选择「无需标注」时不生成分类结果。</p>
    <div class="save-row">
      <el-input v-model="changeNote" maxlength="400" placeholder="配置变更说明（选填）" style="max-width:420px"/>
      <el-button type="primary" :loading="saving" :disabled="!config" @click="saveConfig">保存新版本</el-button>
    </div>

  </section>

  </template>
  <template v-if="activeSection==='tools'">
   <div class="tools-intro"><strong>高级工具</strong><p>低频维护和开发诊断功能集中管理，日常识别不需要使用。</p></div>
   <div class="tool-item">
    <div><strong>已有账票重新分类</strong><p>先预览影响范围，再确认执行。不会重新调用 IDP 识别。</p></div>
    <el-button @click="reclassifyOpen=!reclassifyOpen">{{reclassifyOpen?'收起':'进入'}}</el-button>
   </div>
   <div v-if="reclassifyOpen">
  <section id="settings-reclassify" class="settings-card compact-tool">
    <div class="card-heading">
      <div><strong>已有账票重新分类</strong><small>只重新读取 C 工作区内已登记的 RESULT JSON，不重新识别、不重新导入</small></div>
    </div>
    <div class="reclassify-controls">
      <div class="date-field">
        <label>识别日期</label>
        <el-date-picker v-model="recognitionDate" value-format="YYYY-MM-DD"
          type="date" placeholder="选择需要重新分类的日期"/>
      </div>
      <el-button type="primary" plain :loading="previewing" :disabled="!config" @click="runPreview">预览影响范围</el-button>
      <el-button type="success" :loading="applying" :disabled="!preview || preview.counts.changed === 0"
        @click="applyReclassification">确认执行</el-button>
    </div>
    <template v-if="preview">
      <el-alert :title="preview.dry_run ? '以下为预览结果，尚未修改账票' : '重新分类已执行'"
        :type="preview.dry_run ? 'info' : 'success'" :closable="false" show-icon class="preview-alert"/>
      <div class="result-counts">
        <div><span>范围内账票</span><strong>{{ preview.counts.total }}</strong></div>
        <div><span>{{ preview.dry_run ? '预计更新' : '已更新' }}</span><strong class="success">{{ preview.counts.changed }}</strong></div>
        <div><span>无需变更</span><strong>{{ preview.counts.unchanged }}</strong></div>
        <div><span>已标注跳过</span><strong>{{ preview.counts.skipped_annotated }}</strong></div>
        <div><span>缺少产物跳过</span><strong>{{ preview.counts.skipped_missing_artifact }}</strong></div>
        <div><span>处理异常</span><strong class="danger">{{ preview.counts.errors }}</strong></div>
      </div>
      <PaginatedTable :data="preview.items" border size="small" max-height="360">
        <el-table-column prop="stem" label="账票文件名" min-width="180"/>
        <el-table-column prop="status" label="处理结果" width="170"/>
        <el-table-column prop="previous_bill_type" label="原账票类型" min-width="130"/>
        <el-table-column prop="bill_type" label="新账票类型" min-width="130"/>
        <el-table-column prop="message" label="说明" min-width="220"/>
      </PaginatedTable>
    </template>
    <el-empty v-else description="选择识别日期后，先预览再执行重新分类"/>
  </section>

   </div>
   <div class="tool-item">
    <div><strong>开发调试</strong><p>模拟任务、手动上传与导出仅供调试使用。</p></div>
    <RouterLink class="tool-link" to="/recognition/debug">进入</RouterLink>
   </div>
   <div class="tool-item">
    <div><strong>数据保护规则</strong><p>查看原始文件和历史报告的保护策略。</p></div>
    <el-button @click="showSafety=!showSafety">{{showSafety?'收起':'查看'}}</el-button>
   </div>
  <section v-if="showSafety" class="safety-note">
    <strong>数据保护规则</strong>
    <ul>
      <li>已标注账票自动跳过，不覆盖人工标准答案。</li>
      <li>每次重新分类记录旧值、新值、分类字段值及配置版本。</li>
      <li>历史评测报告使用创建时快照，不会因重新分类而变化。</li>
      <li>原始 RESULT JSON、PREPROCESSED 图片及 ZIP 均保持不变。</li>
    </ul>
  </section>
  </template>
 </section>
 <el-drawer v-model="historyOpen" title="分类规则版本历史" :size="'min(840px,95vw)'" append-to-body>
    <div id="settings-history" class="history-section">
      <strong>配置版本历史</strong>
      <PaginatedTable :data="configHistory" border size="small" max-height="220">
        <el-table-column prop="version" label="版本" width="75">
          <template #default="{ row }">V{{ row.version }}</template>
        </el-table-column>
        <el-table-column prop="field_name" label="依据字段" width="120"/>
        <el-table-column prop="mapping_count" label="映射数" width="85"/>
        <el-table-column prop="change_note" label="变更说明" min-width="180"/>
        <el-table-column prop="created_at" label="创建时间" min-width="170"/>
      </PaginatedTable>
    </div>
 </el-drawer>
</template>

<style scoped>
.mb-16{margin-bottom:16px}
.settings-card{background:#fff;border:1px solid #e8edf4;border-radius:10px;padding:20px 22px;margin-bottom:16px}
.card-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:18px}
.card-heading>div{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.card-heading strong{font-size:14px;color:#26364d}.card-heading small{font-size:11px;color:#8b99ab}
.config-fields{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:20px}
.config-fields label,.date-field label{display:block;font-size:11px;color:#77869a;margin-bottom:7px}
.mapping-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
.mapping-heading strong{font-size:12px;color:#52627a}
.mapping-footnote{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:10px;color:#8b98aa;margin-top:9px}
.save-row{display:flex;justify-content:flex-end;align-items:center;gap:10px;margin-top:18px}
.history-section{margin-top:22px}.history-section>strong{display:block;font-size:12px;color:#52627a;margin-bottom:10px}
.reclassify-controls{display:flex;align-items:end;gap:10px;flex-wrap:wrap}
.date-field{display:flex;flex-direction:column}
.preview-alert{margin:16px 0 12px}
.result-counts{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:9px;margin-bottom:13px}
.result-counts>div{border:1px solid #e9eef4;border-radius:7px;padding:11px;min-width:0}
.result-counts span{display:block;color:#8491a3;font-size:10px}.result-counts strong{display:block;font-size:20px;color:#2b3b52;margin-top:6px}
.result-counts strong.success{color:#23966e}.result-counts strong.danger{color:#ca5555}
.safety-note{border:1px solid #e8edf4;border-radius:10px;background:#fafbfd;padding:16px 20px;color:#68788e;font-size:11px}
.safety-note strong{color:#3b4e68;font-size:12px}.safety-note ul{padding-left:18px;line-height:2;margin:8px 0 0}
@media(max-width:850px){.result-counts{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:600px){.config-fields{grid-template-columns:1fr}.result-counts{grid-template-columns:repeat(2,minmax(0,1fr))}.save-row{align-items:stretch;flex-direction:column}.save-row .el-input{max-width:none!important}}

.settings-shortcuts{display:flex;gap:6px;border-bottom:1px solid #e2e8f0;margin:4px 0 16px}
.settings-shortcuts a{display:inline-block;padding:10px 14px;border-radius:6px;color:#475569;font-size:12px}.settings-shortcuts a:hover{background:#eff6ff;color:#2563eb}
#settings-mapping,#settings-history,#settings-reclassify{scroll-margin-top:70px}
.settings-card{border:1px solid #e2e8f0;border-radius:8px}.config-fields{gap:12px}.mapping-heading{margin-top:18px}
@media(max-width:700px){.settings-shortcuts{overflow-x:auto}.settings-shortcuts a{white-space:nowrap}}
</style>
<style scoped>
.settings-shell{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:14px 20px 22px}
.unified-tabs{margin-bottom:12px}
.settings-shell :deep(.el-tabs__nav-wrap){overflow:auto}
.settings-shell :deep(.el-tabs__item){font-weight:500}
.inline-actions,.tool-item{display:flex;align-items:center;justify-content:space-between;gap:12px}
.tool-item{border:1px solid #e2e8f0;border-radius:9px;padding:15px 18px;margin:12px 0}
.tool-item strong,.tools-intro strong{font-size:14px;color:#0f172a}
.tool-item p,.tools-intro p,.compact-note{margin:5px 0 0;font-size:12px;color:#64748b}
.tools-intro{margin:14px 0 20px}.tool-link{color:#2563eb;font-size:13px}
.settings-shell :deep(.settings-card){border:none;padding:10px 0 14px;background:transparent}
.settings-shell :deep(.card-heading){margin-bottom:12px}
.settings-shell :deep(.config-fields){grid-template-columns:minmax(0,420px)}
.settings-shell :deep(.config-fields label){font-size:12px}
@media(max-width:680px){.settings-shell{padding:10px}.tool-item{align-items:flex-start;flex-direction:column}}
</style>
