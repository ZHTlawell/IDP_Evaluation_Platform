<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(defineProps<{
  rotation: number
  resetKey?: string | number
  viewportLabel?: string
}>(), { resetKey: '', viewportLabel: '图片预览区域' })
const emit = defineEmits<{ zoom: [value: number] }>()
const viewport = ref<HTMLElement | null>(null)
const image = ref<HTMLElement | null>(null)
const ready = ref(false)
const dragging = ref(false)
let observer: ResizeObserver | undefined
let naturalW = 0, naturalH = 0, viewW = 0, viewH = 0
let fit = 1, scale = 1, x = 0, y = 0
let renderedScale = 1
let settleTimer: ReturnType<typeof setTimeout> | undefined
let interacting = false
let frame = 0
let zoomTimer: ReturnType<typeof setTimeout> | undefined
let pan: { id: number; x: number; y: number } | null = null
const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value))
const quarterTurn = () => ((props.rotation % 180) + 180) % 180 === 90

function bounds() {
  const w = (quarterTurn() ? naturalH : naturalW) * fit * scale
  const h = (quarterTurn() ? naturalW : naturalH) * fit * scale
  return { x: Math.max(0, (w - viewW) / 2), y: Math.max(0, (h - viewH) / 2) }
}
function constrain() {
  const b = bounds()
  x = clamp(x, -b.x, b.x)
  y = clamp(y, -b.y, b.y)
}
function paint() {
  frame = 0
  const el = image.value
  if (!el) return
  const translate = interacting
    ? 'translate3d(' + x + 'px,' + y + 'px,0)'
    : 'translate(' + x + 'px,' + y + 'px)'
  el.style.transform = translate + ' translate(-50%,-50%) rotate(' + props.rotation + 'deg) scale(' + (scale / renderedScale) + ')'
}
function renderAtScale() {
  const el = image.value
  if (!el || !naturalW || !naturalH) return
  renderedScale = scale
  el.style.width = naturalW * fit * renderedScale + 'px'
  el.style.height = naturalH * fit * renderedScale + 'px'
}
function cancelSettle() {
  if (settleTimer !== undefined) clearTimeout(settleTimer)
  settleTimer = undefined
}
function settle() {
  cancelSettle()
  if (pan) return
  interacting = false
  // Commit the final dimensions and remove the compositor hint in one frame.
  // The logical center, pan offset, zoom and rotation do not change.
  renderAtScale()
  if (image.value) image.value.style.willChange = 'auto'
  cancelAnimationFrame(frame)
  paint()
}
function beginInteraction() {
  cancelSettle()
  interacting = true
  if (image.value) image.value.style.willChange = 'transform'
}
function queueSettle() {
  cancelSettle()
  settleTimer = setTimeout(settle, 150)
}
function schedulePaint() {
  if (!frame) frame = requestAnimationFrame(paint)
}
function syncZoom() {
  if (zoomTimer !== undefined) clearTimeout(zoomTimer)
  zoomTimer = undefined
  emit('zoom', scale)
}
function queueZoom() {
  if (zoomTimer !== undefined) return
  // Toolbar updates are intentionally decoupled from compositor frames.
  zoomTimer = setTimeout(syncZoom, 100)
}
function recalculate(center = false) {
  if (!naturalW || !naturalH || !viewW || !viewH) return
  const w = quarterTurn() ? naturalH : naturalW
  const h = quarterTurn() ? naturalW : naturalH
  fit = Math.min(Math.max(1, viewW - 16) / w, Math.max(1, viewH - 16) / h, 1)
  if (center) x = y = 0
  constrain()
  renderAtScale()
  schedulePaint()
  if (!pan) queueSettle()
}
function measure() {
  const el = viewport.value
  if (!el) return
  viewW = el.clientWidth
  viewH = el.clientHeight
  recalculate()
}
function registerSize(width: number, height: number) {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return
  naturalW = width
  naturalH = height
  ready.value = true
  measure()
  recalculate(true)
}
function zoomTo(next: number, ax = 0, ay = 0) {
  if (!ready.value) return
  next = clamp(Math.round(next * 1000) / 1000, .25, 5)
  if (next === scale) return
  beginInteraction()
  const ratio = next / scale
  x = ax - (ax - x) * ratio
  y = ay - (ay - y) * ratio
  scale = next
  constrain()
  schedulePaint()
  queueZoom()
  queueSettle()
}
function zoomBy(step: number) {
  zoomTo(scale + step)
  syncZoom()
}
function wheel(event: WheelEvent) {
  if (!ready.value || !viewport.value) return
  event.preventDefault()
  // Only the pointer anchor needs a layout read; the image geometry is cached.
  const rect = viewport.value.getBoundingClientRect()
  const delta = event.deltaY * (event.deltaMode === 1 ? 40 : event.deltaMode === 2 ? 100 : 1)
  const step = clamp(-delta * .0007, -.07, .07)
  zoomTo(scale + step, event.clientX - rect.left - viewW / 2, event.clientY - rect.top - viewH / 2)
}
function beginPan(event: PointerEvent) {
  if (event.button !== 0 || !ready.value || !viewport.value || pan) return
  beginInteraction()
  pan = { id: event.pointerId, x: event.clientX, y: event.clientY }
  dragging.value = true
  viewport.value.setPointerCapture(event.pointerId)
  event.preventDefault()
}
function movePan(event: PointerEvent) {
  if (!pan || pan.id !== event.pointerId) return
  x += event.clientX - pan.x
  y += event.clientY - pan.y
  pan.x = event.clientX
  pan.y = event.clientY
  constrain()
  schedulePaint()
}
function stopPan() {
  const id = pan?.id
  pan = null
  dragging.value = false
  if (id !== undefined && viewport.value?.hasPointerCapture(id)) viewport.value.releasePointerCapture(id)
}
function endPan(event: PointerEvent) {
  if (pan?.id === event.pointerId) {
    stopPan()
    queueSettle()
  }
}
function resetView() {
  stopPan()
  scale = 1
  x = y = 0
  settle()
  syncZoom()
}
function keyboardPan(event: KeyboardEvent) {
  if (!ready.value || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  const step = 48
  switch (event.key) {
    case 'ArrowLeft': x += step; break
    case 'ArrowRight': x -= step; break
    case 'ArrowUp': y += step; break
    case 'ArrowDown': y -= step; break
    default: return
  }
  event.preventDefault()
  event.stopPropagation()
  constrain()
  schedulePaint()
}
watch(() => props.rotation, () => recalculate(true))
watch(() => props.resetKey, () => {
  naturalW = naturalH = 0
  ready.value = false
  resetView()
})
onMounted(() => {
  if (!viewport.value) return
  observer = new ResizeObserver(measure)
  observer.observe(viewport.value)
  measure()
  // Cached images may finish loading before the parent receives its ref.
  const img = image.value?.querySelector('img')
  if (img?.complete && img.naturalWidth) registerSize(img.naturalWidth, img.naturalHeight)
})
onBeforeUnmount(() => {
  stopPan()
  cancelAnimationFrame(frame)
  if (zoomTimer !== undefined) clearTimeout(zoomTimer)
  cancelSettle()
  observer?.disconnect()
})
defineExpose({ registerSize, zoomBy, resetView })
</script>

<template>
  <div ref="viewport" class="pan-zoom-viewport" :class="{ dragging }"
    :aria-label="viewportLabel" tabindex="0"
    @wheel="wheel" @pointerdown="beginPan" @pointermove="movePan"
    @pointerup="endPan" @pointercancel="endPan" @lostpointercapture="endPan"
    @keydown="keyboardPan" @dblclick="resetView">
    <div ref="image" class="pan-zoom-rotated"><slot /></div>
    <slot v-if="!ready" name="empty" />
  </div>
</template>

<style scoped>
.pan-zoom-viewport{height:100%;width:100%;min-width:0;min-height:0;position:relative;overflow:clip;contain:layout paint;overscroll-behavior:contain;background:#f1f3f5;cursor:grab;touch-action:none;user-select:none}
.pan-zoom-viewport.dragging{cursor:grabbing}
.pan-zoom-viewport:focus-visible{outline:2px solid #2563eb;outline-offset:-2px}
.pan-zoom-rotated{position:absolute;top:50%;left:50%;width:0;height:0;transform-origin:center;pointer-events:none}
.pan-zoom-rotated :deep(img){display:block;width:100%;height:100%;object-fit:contain;max-width:none!important;max-height:none!important;transform:none!important;pointer-events:none;box-shadow:0 2px 12px #0002}
</style>
