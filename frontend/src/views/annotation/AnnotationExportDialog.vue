<script setup lang="ts">
import { computed, ref, reactive } from 'vue'
import { ElMessage } from 'element-plus'
import { apiPost } from '../../api/client'

type ExportScope = { bill_id: string } | { dataset_id: string; folder_path: string }
type Preview = { name: string; eligible: number; skipped: number; total: number }

const visible = ref(false)
const loading = ref(false)
const exporting = ref(false)
const preview = ref<Preview | null>(null)
const scope = ref<ExportScope | null>(null)
const name = ref('')
const error = ref('')
const unsaved = ref(false)
const options = reactive({ json_format: true, excel: true, images: true, original: true })
const valid = computed(() => !!preview.value?.eligible && (options.json_format || options.excel) && !loading.value && !exporting.value)

async function open(target: ExportScope, label: string, dirty: boolean) {
  if (loading.value || exporting.value || visible.value) return
  scope.value = target
  name.value = label
  preview.value = null
  error.value = ''
  unsaved.value = dirty
  Object.assign(options, { json_format: true, excel: true, images: true, original: true })
  visible.value = true
  loading.value = true
  try {
    preview.value = await apiPost<Preview>('/annotation/exports/preview', target)
    name.value = preview.value.name || label
  } catch (err) {
    error.value = err instanceof Error ? err.message : '无法获取导出范围'
  } finally { loading.value = false }
}

async function download() {
  if (!scope.value || !valid.value) return
  exporting.value = true
  error.value = ''
  try {
    const response = await fetch('/api/v1/annotation/exports', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...scope.value, ...options }),
    })
    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      throw new Error(body.error?.message || body.detail || '导出失败 (HTTP ' + response.status + ')')
    }
    if (!response.headers.get('content-type')?.includes('application/zip')) throw new Error('服务器未返回 ZIP 文件')
    const disposition = response.headers.get('content-disposition') || ''
    const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1]
    let filename = name.value + '_标准答案.zip'
    if (encoded) { try { filename = decodeURIComponent(encoded) } catch { /* use readable fallback */ } }
    const blob = await response.blob()
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
    const exported = response.headers.get('X-Exported-Count') || String(preview.value?.eligible ?? 0)
    const skipped = Number(response.headers.get('X-Skipped-Count') || 0)
    if (response.headers.get('X-Export-Has-Issues') === '1' || skipped) {
      ElMessage.warning('已导出 ' + exported + ' 份，部分内容跳过或缺失，请查看 ZIP 中的导出明细')
    } else {
      ElMessage.success('已导出 ' + exported + ' 份标准答案')
    }
    visible.value = false
  } catch (err) {
    error.value = err instanceof Error ? err.message : '导出失败，请重试'
  } finally { exporting.value = false }
}

defineExpose({ open })
</script>

<template>
  <el-dialog v-model="visible" title="导出标准答案" width="460px"
    :close-on-click-modal="false" :close-on-press-escape="!exporting && !loading" :show-close="!exporting && !loading">
    <div class="export-summary">
      <div class="export-object"><span>导出对象</span><strong :title="name">{{ name }}</strong></div>
      <div class="export-count"><span>账票数量</span><strong>{{ loading ? '计算中…' : preview ? preview.eligible + ' 份' : '—' }}</strong></div>
    </div>
    <div class="export-heading">导出内容</div>
    <div class="export-options">
      <el-checkbox v-model="options.json_format" :disabled="exporting">JSON</el-checkbox>
      <el-checkbox v-model="options.excel" :disabled="exporting">Excel</el-checkbox>
      <el-checkbox v-model="options.images" :disabled="exporting">导出图</el-checkbox>
      <el-checkbox v-model="options.original" :disabled="exporting">原始文件</el-checkbox>
    </div>
    <p v-if="preview?.skipped" class="export-note">最新识别记录中 {{ preview.skipped }} 份未保存标准答案，将跳过。</p>
    <p v-if="unsaved" class="export-note">当前账票有未保存修改，本次仅导出已保存版本。</p>
    <p v-if="preview && !preview.eligible" class="export-note">没有可导出的已标注账票。</p>
    <p v-if="!options.json_format && !options.excel" class="export-note">JSON 和 Excel 至少选择一种。</p>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/>
    <template #footer>
      <el-button :disabled="loading || exporting" @click="visible=false">取消</el-button>
      <el-button type="primary" :loading="exporting" :disabled="!valid" @click="download">{{ unsaved ? '导出已保存版本' : '确认导出' }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.export-summary{display:flex;justify-content:space-between;gap:20px;align-items:center;margin-bottom:18px}
.export-object,.export-count{display:flex;gap:10px;align-items:center;min-width:0}
.export-count{flex-shrink:0}
.export-summary span{color:var(--el-text-color-secondary);white-space:nowrap;font-size:13px}
.export-summary strong{font-size:14px;color:var(--el-text-color-primary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.export-heading{font-weight:600;margin-bottom:6px;color:var(--el-text-color-primary)}
.export-options{display:grid;grid-template-columns:1fr 1fr;gap:2px 16px}
.export-note{font-size:12px;color:var(--el-color-warning-dark-2);margin-top:9px;margin-bottom:0}
</style>
