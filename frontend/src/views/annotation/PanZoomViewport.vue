<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(defineProps<{
  zoom: number
  rotation: number
  resetKey?: string | number
  viewportLabel?: string
}>(), { resetKey: '', viewportLabel: '图片预览区域' })
const emit = defineEmits<{ zoom: [value: number] }>()
const viewport = ref<HTMLElement | null>(null)
const naturalWidth = ref(0)
const naturalHeight = ref(0)
const viewportWidth = ref(0)
const viewportHeight = ref(0)
let resizeObserver: ResizeObserver | undefined
let pan: { x: number; y: number; id: number } | null = null
const dragging = ref(false)
let panFrame = 0
let dx = 0, dy = 0
let wheelFrame = 0
let wheelStep = 0
let anchorX = 0, anchorY = 0
function flushPan() {
  panFrame = 0
  const el = viewport.value
  if (el) { el.scrollLeft -= dx; el.scrollTop -= dy }
  dx = dy = 0
}
function cancelFrames() {
  cancelAnimationFrame(panFrame)
  cancelAnimationFrame(wheelFrame)
  panFrame = wheelFrame = 0
  dx = dy = wheelStep = 0
}
const wheelMin = 0.25
const wheelMax = 5
const quarterTurn = computed(() => ((props.rotation % 180) + 180) % 180 === 90)
const baseW = computed(() => quarterTurn.value ? naturalHeight.value : naturalWidth.value)
const baseH = computed(() => quarterTurn.value ? naturalWidth.value : naturalHeight.value)
const fit = computed(() => {
  if (!baseW.value || !baseH.value || !viewportWidth.value || !viewportHeight.value) return 1
  return Math.min((viewportWidth.value - 16) / baseW.value,
                  (viewportHeight.value - 16) / baseH.value, 1)
})
const scaledW = computed(() => Math.round(baseW.value * fit.value * props.zoom))
const scaledH = computed(() => Math.round(baseH.value * fit.value * props.zoom))
const renderStyle = computed(() => ({
  width: naturalWidth.value * fit.value + 'px',
  height: naturalHeight.value * fit.value + 'px',
  transform: 'translate(-50%, -50%) rotate(' + props.rotation + 'deg) scale(' + props.zoom + ')',
}))
function registerSize(width: number, height: number) {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return
  naturalWidth.value = Math.round(width)
  naturalHeight.value = Math.round(height)
  void nextTick(centerView)
}
function centerView() {
  const el = viewport.value
  if (!el) return
  el.scrollLeft = (el.scrollWidth - el.clientWidth) / 2
  el.scrollTop = (el.scrollHeight - el.clientHeight) / 2
}
function scrollToAnchor(leftRatio: number, topRatio: number, clientX: number, clientY: number) {
  const el = viewport.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  el.scrollLeft = leftRatio * el.scrollWidth - (clientX - rect.left)
  el.scrollTop = topRatio * el.scrollHeight - (clientY - rect.top)
}
function wheel(event: WheelEvent) {
  if (!naturalWidth.value || !naturalHeight.value) return
  // The preview owns the wheel only while a real image is present.
  event.preventDefault()
  const delta = event.deltaY * (event.deltaMode === 1 ? 40 : event.deltaMode === 2 ? 100 : 1)
  wheelStep += Math.max(-0.05, Math.min(0.05, -delta * 0.0005))
  anchorX = event.clientX
  anchorY = event.clientY
  if (wheelFrame) return
  wheelFrame = requestAnimationFrame(() => {
    wheelFrame = 0
    const el = viewport.value
    const step = wheelStep
    wheelStep = 0
    if (!el) return
    const x = anchorX, y = anchorY
    const rect = el.getBoundingClientRect()
    const rx = (el.scrollLeft + x - rect.left) / el.scrollWidth
    const ry = (el.scrollTop + y - rect.top) / el.scrollHeight
    const next = Math.min(wheelMax, Math.max(wheelMin, Math.round((props.zoom + step) * 1000) / 1000))
    if (next === props.zoom) return
    emit('zoom', next)
    void nextTick(() => scrollToAnchor(rx, ry, x, y))
  })
}
function beginPan(event: PointerEvent) {
  if (event.button !== 0 || !naturalWidth.value) return
  const el = viewport.value
  if (!el) return
  pan = { x: event.clientX, y: event.clientY, id: event.pointerId }
  dragging.value = true
  el.setPointerCapture(event.pointerId)
  event.preventDefault()
}
function movePan(event: PointerEvent) {
  if (!pan || pan.id !== event.pointerId || !viewport.value) return
  dx += event.clientX - pan.x
  dy += event.clientY - pan.y
  pan.x = event.clientX
  pan.y = event.clientY
  if (!panFrame) panFrame = requestAnimationFrame(flushPan)
}
function endPan(event: PointerEvent) {
  if (pan?.id !== event.pointerId) return
  cancelAnimationFrame(panFrame)
  flushPan()
  pan = null
  dragging.value = false
  const el = viewport.value
  if (el?.hasPointerCapture(event.pointerId)) el.releasePointerCapture(event.pointerId)
}
function reset() {
  cancelFrames()
  pan = null
  dragging.value = false
  void nextTick(centerView)
}
watch(() => props.resetKey, () => {
  naturalWidth.value = 0
  naturalHeight.value = 0
  reset()
})
watch(() => props.rotation, () => void nextTick(centerView))
onMounted(() => {
  if (!viewport.value) return
  resizeObserver = new ResizeObserver(() => {
    if (!viewport.value) return
    viewportWidth.value = viewport.value.clientWidth
    viewportHeight.value = viewport.value.clientHeight
  })
  resizeObserver.observe(viewport.value)
  viewportWidth.value = viewport.value.clientWidth
  viewportHeight.value = viewport.value.clientHeight
})
onBeforeUnmount(() => { cancelFrames(); pan = null; resizeObserver?.disconnect() })
defineExpose({ centerView, registerSize })
</script>

<template>
  <div ref="viewport" class="pan-zoom-viewport" :class="{ dragging }"
    :aria-label="viewportLabel" tabindex="0"
    @wheel="wheel" @pointerdown="beginPan" @pointermove="movePan"
    @pointerup="endPan" @pointercancel="endPan" @lostpointercapture="endPan"
    @dblclick="$emit('zoom', 1); centerView()">
    <div class="pan-zoom-frame"
      :style="{ width: scaledW + 'px', height: scaledH + 'px' }">
      <div class="pan-zoom-rotated" :style="renderStyle">
        <slot />
      </div>
      <slot v-if="!naturalWidth || !naturalHeight" name="empty" />
    </div>
  </div>
</template>

<style scoped>
.pan-zoom-viewport{height:100%;width:100%;min-width:0;min-height:0;overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable;background:#f1f3f5;cursor:grab;touch-action:none;user-select:none}
.pan-zoom-viewport.dragging{cursor:grabbing}
.pan-zoom-viewport:focus-visible{outline:2px solid #2563eb;outline-offset:-2px}
.pan-zoom-frame{min-width:100%;min-height:100%;position:relative;box-sizing:content-box;overflow:hidden}
.pan-zoom-rotated{position:absolute;top:50%;left:50%;transform-origin:center;pointer-events:none}
.pan-zoom-rotated :deep(img){display:block;width:100%;height:100%;object-fit:contain;max-width:none!important;max-height:none!important;transform:none!important;pointer-events:none;box-shadow:0 2px 12px #0002}
</style>