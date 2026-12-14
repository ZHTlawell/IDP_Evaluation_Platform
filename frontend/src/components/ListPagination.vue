<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  page: number
  total: number
  pageSize?: number
}>(), { pageSize: 10 })
const emit = defineEmits<{ (event: 'change', page: number): void }>()
const maxPage = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
function change(page: number) {
  if (page !== props.page && page >= 1 && page <= maxPage.value) emit('change', page)
}
</script>

<template>
  <div class="list-pagination">
    <el-pagination
      small background
      layout="prev, pager, next"
      :current-page="page"
      :page-size="pageSize"
      :total="total"
      :hide-on-single-page="false"
      @current-change="change"
    />
    <span class="page-summary">共 {{ total }} 条 · 第 {{ Math.min(page, maxPage) }} / {{ maxPage }} 页 · 每页 {{ pageSize }} 条</span>
  </div>
</template>

<style scoped>
.list-pagination{display:flex;justify-content:flex-end;align-items:center;gap:12px;flex-wrap:wrap;padding:12px 0 2px}
.page-summary{font-size:12px;color:#64748b}
@media(max-width:600px){.list-pagination{justify-content:center}.page-summary{font-size:11px}}
</style>
