<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { apiGet } from '../../api/client'
import ListPagination from '../../components/ListPagination.vue'

type ExceptionRow = {
  id: string; code: string; stage: string; message: string; status: string
  created_at: string; recognition_date: string | null
  source_relative_path: string | null; bill_id: string | null; bill_stem: string | null
}
const router = useRouter()
const filters = reactive({ status: 'OPEN', recognition_date: '', code: '', q: '' })
const rows = ref<ExceptionRow[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const error = ref('')
const exceptionLabels: Record<string,string> = {
 CLASSIFICATION_UNKNOWN:'账票分类未知',
 RESULT_JSON_MISSING:'缺少识别结果',
 PREPROCESSED_MISSING:'缺少前处理图片',
 JSON_SCHEMA_INVALID:'识别数据结构异常',
 ARTIFACT_ASSOCIATION_FAILED:'文件关联失败'
}
function exceptionLabel(code:string){return exceptionLabels[code] || code.replaceAll('_',' ')}
function dateTime(value:string){return value.replace('T',' ').replace(/\.\d+.*$/,'').slice(0,19)}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const params = new URLSearchParams()
    Object.entries(filters).forEach(([key, value]) => { if (value) params.set(key, value) })
    params.set('page', String(page.value))
    params.set('page_size', '10')
    const result = await apiGet<{ items: ExceptionRow[]; total: number }>('/exceptions?' + params)
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '异常列表加载失败'
  } finally {
    loading.value = false
  }
}
watch(filters, () => { page.value = 1 })
function locate(row: ExceptionRow) {
  if (row.bill_id) void router.push({ path: '/annotation', query: { bill: row.bill_id } })
  else void router.push({ path: '/recognition' })
}
function changePage(next: number) { page.value = next; void load() }
onMounted(() => { void load() })
</script>

<template>
  <section class="page-heading">
    <div><span class="eyebrow">EXCEPTION CENTER / PHASE 3.2</span><h1>异常管理</h1>
      <p>集中查看账票关联、JSON、图片及标注异常，并定位到对应账票</p></div>
      <el-tag type="warning" effect="plain">异常独立于标注状态</el-tag>
  </section>
  <div class="exception-filters">
    <div><label>处理状态</label><el-select v-model="filters.status" style="width:100%">
      <el-option label="待处理" value="OPEN"/><el-option label="已解决" value="RESOLVED"/><el-option label="全部" value="ALL"/>
    </el-select></div>
    <div><label>识别日期</label><el-date-picker v-model="filters.recognition_date" value-format="YYYY-MM-DD" type="date" clearable placeholder="全部日期" style="width:100%"/></div>
    <div><label>异常代码</label><el-input v-model="filters.code" clearable placeholder="例如：RESULT_JSON_MISSING"/></div>
    <div><label>关键词</label><el-input v-model="filters.q" clearable placeholder="文件名、路径或原因" @keyup.enter="load"/></div>
    <div class="actions"><el-button @click="filters.status='OPEN';filters.recognition_date='';filters.code='';filters.q='';page=1;load()">重置</el-button>
      <el-button type="primary" @click="page=1;load()">查询</el-button></div>
  </div>
  <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/>
  <section class="exception-table">
    <div class="table-heading"><strong>异常记录</strong><span>{{ total }} 条</span></div>
    <el-table v-loading="loading" :data="rows" size="small" empty-text="暂无异常记录">
      <el-table-column label="发生时间" min-width="165"><template #default="{row}">{{dateTime(row.created_at)}}</template></el-table-column>
      <el-table-column prop="recognition_date" label="识别日期" width="110"/>
      <el-table-column label="异常类型" min-width="185"><template #default="{row}"><strong class="exception-title">{{exceptionLabel(row.code)}}</strong><small class="exception-code" :title="row.code">{{row.code}}</small></template></el-table-column>
      <el-table-column prop="stage" label="发生阶段" width="150"/>
      <el-table-column label="关联账票" min-width="190">
        <template #default="{ row }">{{ row.bill_stem || '未关联账票' }}</template>
      </el-table-column>
      <el-table-column label="源文件" min-width="190">
        <template #default="{ row }">{{ row.source_relative_path || '-' }}</template>
      </el-table-column>
      <el-table-column prop="message" label="异常原因" min-width="260" show-overflow-tooltip/>
      <el-table-column label="状态" width="90">
        <template #default="{ row }"><el-tag size="small" :type="row.status==='OPEN'?'danger':'success'">{{ row.status==='OPEN'?'待处理':'已解决' }}</el-tag></template>
      </el-table-column>
      <el-table-column label="操作" width="100" fixed="right">
        <template #default="{ row }"><el-button link type="primary" :disabled="!row.bill_id" @click="locate(row)">定位账票</el-button></template>
      </el-table-column>
    </el-table>
    <div class="pagination"><ListPagination :page="page" :total="total" @change="changePage"/></div>
  </section>
</template>

<style scoped>
.exception-filters{background:white;border:1px solid #e8edf3;border-radius:10px;padding:18px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr)) auto;gap:12px;align-items:end;margin-bottom:18px}
.exception-filters label{display:block;font-size:11px;color:#78879b;margin-bottom:7px}
.actions{display:flex;gap:7px}
.exception-table{background:white;border:1px solid #e8edf3;border-radius:10px;padding:17px;min-width:0}
.table-heading{display:flex;justify-content:space-between;margin-bottom:14px;font-size:13px}.table-heading span{font-size:11px;color:#8795a8}
.pagination{display:flex;justify-content:flex-end;padding-top:14px}
@media(max-width:1050px){.exception-filters{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:560px){.exception-filters{grid-template-columns:1fr}}

.exception-title{font-size:12px;display:block;color:#334155}.exception-code{display:block;color:#64748b;font-size:10px;margin-top:3px;overflow:hidden;text-overflow:ellipsis}
.exception-filters{border-color:#e2e8f0;padding:14px;gap:10px;margin-bottom:14px}
.exception-table{padding:16px;border-color:#e2e8f0}
@media(max-width:1100px){.exception-filters{grid-template-columns:repeat(2,minmax(0,1fr))}.exception-filters .actions{grid-column:span 2;justify-content:flex-end}}
@media(max-width:600px){.exception-filters{grid-template-columns:1fr}.exception-filters .actions{grid-column:span 1}}
</style>