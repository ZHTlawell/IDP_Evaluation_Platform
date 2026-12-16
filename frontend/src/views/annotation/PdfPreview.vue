<script setup lang="ts">
import { nextTick, ref, watch, onBeforeUnmount } from 'vue'
import PanZoomViewport from './PanZoomViewport.vue'
import { getDocument, GlobalWorkerOptions } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
GlobalWorkerOptions.workerSrc = workerUrl
const props = defineProps<{url:string; rotation:number}>()
const emit = defineEmits<{zoom:[value:number];reset:[]}>()
function selectPage(index: number) {
  if (index === active.value) return
  active.value = index
  emit('reset')
}
const imageViewport = ref<InstanceType<typeof PanZoomViewport> | null>(null)
defineExpose({
  zoomBy: (step: number) => imageViewport.value?.zoomBy(step),
  resetView: () => imageViewport.value?.resetView(),
})
const sizes = ref<{width:number;height:number}[]>([])
const pages = ref<string[]>([])
const active = ref(0)
watch(() => [active.value, sizes.value[active.value]?.width, sizes.value[active.value]?.height], async () => {
  await nextTick()
  const size = sizes.value[active.value]
  if(size) imageViewport.value?.registerSize(size.width,size.height)
},{flush:'post'})
const loading = ref(false)
const error = ref(false)
let generation = 0
let task: ReturnType<typeof getDocument> | undefined
watch(() => props.url, async url => {
  const id = ++generation
  void task?.destroy().catch(() => {})
  pages.value = []; sizes.value = []; active.value = 0; loading.value = true; error.value = false
  try {
    task = getDocument(url)
    const pdf = await task.promise
    for(let i=1;i<=pdf.numPages;i++){
      if(id!==generation) return
      const page = await pdf.getPage(i)
      const viewport = page.getViewport({scale:1.7})
      const canvas = document.createElement('canvas')
      canvas.width = Math.ceil(viewport.width); canvas.height = Math.ceil(viewport.height)
      await page.render({canvasContext:canvas.getContext('2d')!,viewport}).promise
      if(id!==generation) return
      sizes.value.push({width:canvas.width,height:canvas.height})
      pages.value.push(canvas.toDataURL('image/png'))
    }
  } catch { if(id===generation) error.value=true }
  finally { if(id===generation) loading.value=false }
}, {immediate:true})
onBeforeUnmount(()=>{generation++;void task?.destroy().catch(()=>{})})
</script>
<template>
  <div class="pdf-preview">
    <aside class="pdf-pages">
      <button v-for="(page,i) in pages" :key="i" :class="{selected:active===i}" @click="selectPage(i)"><img :src="page"/><span>{{i+1}}</span></button>
    </aside>
    <div class="pdf-page">
      <PanZoomViewport :key="props.url + ':' + active" ref="imageViewport"
        :rotation="rotation" :reset-key="props.url + ':' + active"
        viewport-label="PDF 页面预览区域" @zoom="emit('zoom', $event)">
        <img v-if="pages[active]" :src="pages[active]" alt="PDF 页面"/>
        <template #empty><span>{{error?'PDF 加载失败':loading?'正在加载 PDF…':'暂无页面'}}</span></template>
      </PanZoomViewport>
    </div>
  </div>
</template>
<style scoped>
.pdf-preview{display:flex;width:100%;height:100%;min-height:0;background:#edf0f3;overflow:hidden}
.pdf-pages{width:84px;flex:none;padding:8px;overflow:auto;background:#e4e8ed;border-right:1px solid #d5dae0}
.pdf-pages button{display:block;width:100%;padding:0;margin-bottom:8px;border:1px solid #cbd5e1;background:white;border-radius:4px;overflow:hidden;cursor:pointer}
.pdf-pages button.selected{border-color:#2563eb;color:white;background:#2563eb}
.pdf-pages img{display:block;width:100%;height:auto;max-height:100px;object-fit:contain;transform:none!important}
.pdf-pages span{display:block;font-size:11px;padding:2px}
.pdf-page{flex:1;min-width:0;min-height:0;display:flex;overflow:hidden;color:#64748b}

</style>