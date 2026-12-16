/**
 * Model disagreement is derived only from immutable RESULT valueList candidates.
 * Never compare against a manually edited standard answer.
 * Multiple outputs from the SAME model do not constitute cross-model disagreement.
 */
export type ModelValueCandidate = { model: string; value: unknown }

function normalizeText(value: string): string {
  const text = value.normalize('NFKC').trim().replace(/\s+/g, ' ')
  // Normalize only unambiguous date representations, not arbitrary slash-containing IDs.
  const date = /^(\d{4})[\-/年](\d{1,2})[\-/月](\d{1,2})(?:日)?$/.exec(text)
  if (date) {
    const month = Number(date[2])
    const day = Number(date[3])
    if (month >= 1 && month <= 12 && day >= 1 && day <= 31)
      return `${date[1]}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
  }
  return text
}

export function normalizedModelValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return ''
  if (typeof value === 'string') return normalizeText(value)
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  // A structured value can be compared without relying on the presentation string.
  if (Array.isArray(value)) return JSON.stringify(value.map(normalizedModelValue))
  if (typeof value === 'object') {
    const record = value as Record<string, unknown>
    return JSON.stringify(Object.keys(record).sort().map(key => [key, normalizedModelValue(record[key])]))
  }
  return String(value)
}

/** At least two separately identified model names must disagree. */
export function hasModelDisagreement(candidates: readonly ModelValueCandidate[] | undefined): boolean {
  if (!candidates?.length) return false
  const byModel = new Map<string, Set<string>>()
  for (const option of candidates) {
    if (!option || typeof option.model !== 'string') continue
    const name = option.model.trim()
    if (!name || name === '未标识模型') continue
    const values = byModel.get(name) ?? new Set<string>()
    values.add(normalizedModelValue(option.value))
    byModel.set(name, values)
  }
  if (byModel.size < 2) return false
  // Intra-model ambiguity is not itself cross-model disagreement.
  // If a model emits several values, its entire value set is compared with other models.
  const valueSets = [...byModel.values()].map(values => [...values].sort().join('\u0000'))
  return valueSets.some(values => values !== valueSets[0])
}
