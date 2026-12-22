import { ref } from 'vue'
import ivs from '../assets/japanese-ivs.json'

const supported: Record<string, number[]> = ivs
// Explicit curated, bidirectional same-name variants. Semantic Unihan relations
// are NOT automatically imported: they can join unrelated historical characters.
const related: Record<string, string[]> = {
  '高': ['髙'],
  '髙': ['高'],
  '神': ['神'],
  '神': ['神'],
  '崎': ['﨑'],
  '﨑': ['崎'],
}
const clusters = /\p{Script=Han}[\u{E0100}-\u{E01EF}\uFE00-\uFE0F]?/gu
export type VariantChoice = { value: string; label: string; code: string }
type Position = { start: number; end: number; value: string; base: string }
type Target = { text: string; start: number; end: number; apply: (value: string) => void }

export function codePoints(value: string): string {
  return [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4,'0')).join(' ')
}

export function variantOptions(base: string): VariantChoice[] {
  const bases = [base, ...(related[base] ?? [])]
  const result: VariantChoice[] = []
  const seen = new Set<string>()
  for (const char of bases) {
    const variants = [char, ...(supported[char] ?? []).map(vs => char + String.fromCodePoint(vs))]
    for (const value of variants) {
      if (seen.has(value)) continue
      seen.add(value)
      result.push({
        value, code: codePoints(value),
        label: value === char ? (char === base ? '基础字形' : '关联异体字') : 'IVS 字形',
      })
    }
  }
  return result
}

export function selectedCharacter(value: string, start: number, end: number): Position | null {
  if (start < 0 || end > value.length || start > end) return null
  const matches = [...value.matchAll(clusters)]
  // Support a full selection, the base code point alone, a selection of an
  // IVS code unit, or a collapsed caret inside an ideograph cluster.
  const selected = matches.find(m => {
    const from = m.index, to = from + m[0].length
    return start === end ? from <= start && start < to
      : start >= from && end <= to
  })
  if (!selected) return null
  return { start: selected.index, end: selected.index + selected[0].length,
    value: selected[0], base: [...selected[0]][0] }
}

export function useJapaneseVariants() {
  const visible = ref(false)
  const options = ref<VariantChoice[]>([])
  const current = ref('')
  const duplicates = ref<string[]>([])
  const showDuplicateCodes = ref(false)
  const displayedOptions = ref<VariantChoice[]>([])
  const activeText = ref('')
  const picker = ref(false)
  let target: Target | null = null

  function deduplicateRenderedChoices(choices: VariantChoice[]) {
    // Preserve all exact codes; only collapse duplicated visual renderings.
    // The user can expand same-looking alternatives to select precise encodings.
    const keep = new Map<string, VariantChoice>()
    const repeats: string[] = []
    try {
      if (!document.fonts.check('56px "IDP Japanese IVS"')) return
      const canvas = document.createElement('canvas')
      canvas.width = 110; canvas.height = 110
      const ctx = canvas.getContext('2d')
      if (!ctx) throw Error('No canvas context')
      for (const choice of choices) {
        ctx.clearRect(0,0,110,110)
        ctx.fillStyle = '#000'
        ctx.font = '56px "IDP Japanese IVS"'
        ctx.textBaseline = 'alphabetic'
        ctx.fillText(choice.value,15,79)
        const pixels = ctx.getImageData(0,0,110,110).data
        // Hash every channel to avoid comparing only display widths.
        let hash = 2166136261
        for (let i=0;i<pixels.length;i++) hash=Math.imul(hash^pixels[i],16777619)
        const key = hash.toString(16)
        const previous = keep.get(key)
        if (!previous) keep.set(key,choice)
        else {
          const base = [...choice.value][0]
          const variantCount = (supported[base] ?? []).length
          // For the Japanese tsuji (辻), explicitly retain the IVS spelling
          // when the default glyph happens to look identical to the IVS.
          if (variantCount > 1 && [...choice.value].length > 1 && [...previous.value].length === 1) {
            repeats.push(previous.value)
            keep.set(key,choice)
          } else repeats.push(choice.value)
        }
      }
      displayedOptions.value = choices.filter(choice => !repeats.includes(choice.value))
      duplicates.value = repeats
    } catch {
      displayedOptions.value = choices
      duplicates.value = []
    }
  }
  function toggleDuplicateCodes() { showDuplicateCodes.value = !showDuplicateCodes.value }

  function capture(event: Event, value: unknown, apply: (value: string) => void): boolean {
    const input = event.target
    if (!(input instanceof HTMLInputElement || input instanceof HTMLTextAreaElement) ||
        input.readOnly || input.disabled || typeof value !== 'string' ||
        input.value !== value) return false
    const start = input.selectionStart, end = input.selectionEnd
    if (start === null || end === null) return false
    const position = selectedCharacter(value, start, end)
    if (!position) { target = null; picker.value = false; return false }
    const choices = variantOptions(position.base)
    if (choices.length < 2) { target = null; picker.value = false; return false }
    target = { text: value, start: position.start, end: position.end, apply }
    current.value = position.value
    activeText.value = position.value
    options.value = choices
    displayedOptions.value = choices
    duplicates.value = []
    showDuplicateCodes.value = false
    // The font is loaded locally by CSS; refresh the popup after it is ready.
    deduplicateRenderedChoices(choices)
    picker.value = true
    return true
  }
  function open(event: MouseEvent | KeyboardEvent, value: unknown, apply: (value: string) => void) {
    if (!capture(event, value, apply)) return
    event.preventDefault()
    visible.value = true
    picker.value = false
  }
  function select(event: Event, value: unknown, apply: (value: string) => void) {
    // Avoid hijacking normal keyboard typing; a selected character, or a caret
    // immediately after a Han character, is sufficient for the compact trigger.
    capture(event, value, apply)
  }
  function openCaptured() {
    if (!target) return
    picker.value = false
    visible.value = true
  }
  function choose(value: string) {
    if (!target || !options.value.some(option => option.value === value)) return
    const {text, start, end, apply} = target
    apply(text.slice(0, start) + value + text.slice(end))
    visible.value = false
    picker.value = false
    target = null
  }
  function clear() { target = null; picker.value = false }
  return { visible, options, displayedOptions, duplicates, showDuplicateCodes,
    toggleDuplicateCodes, current, activeText, picker, open, select,
    openCaptured, choose, clear }
}
