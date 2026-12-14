<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import ListPagination from './ListPagination.vue'

defineOptions({ inheritAttrs: false })
const props = withDefaults(defineProps<{
  data: unknown[]
  pageSize?: number
  resetKey?: string | number
}>(), { pageSize: 10 })
const page = ref(1)
const maxPage = computed(() => Math.max(1, Math.ceil(props.data.length / props.pageSize)))
const visibleRows = computed(() => props.data.slice((page.value - 1) * props.pageSize, page.value * props.pageSize))

watch(() => props.resetKey, () => { page.value = 1 })
watch(maxPage, () => {
  if (page.value > maxPage.value) page.value = maxPage.value
})
</script>

<template>
  <div class="paginated-table">
    <el-table v-bind="$attrs" :data="visibleRows">
      <slot />
    </el-table>
    <ListPagination :page="page" :total="data.length" :page-size="pageSize" @change="page = $event" />
  </div>
</template>

<style scoped>
.paginated-table { min-width: 0; width: 100%; }
</style>
