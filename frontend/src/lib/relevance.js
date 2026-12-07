// Relevans-bar maths.
//
// `relevans` is a retrieval vector distance: LOWER is better. Results are shown
// as relative bar widths only — never numbers, never colours (ADR-0006). The
// scale is stretched across the current result set so the best match is always
// the widest bar, and the worst still stays visible.

const MIN_BAR_WIDTH = 18

function toDistance(value) {
  // Guard against null/'' which Number() would happily turn into 0 (best match).
  if (value === null || value === undefined || value === '') return null
  const distance = Number(value)
  return Number.isFinite(distance) ? distance : null
}

/**
 * @param {Array<{relevans?: number|null}>} items ranked results
 * @param {string} key distance field name
 * @returns {number[]} bar width in percent for each item, 0 when unknown
 */
export function toBarWidths(items, key = 'relevans') {
  const values = (items ?? []).map((item) => toDistance(item?.[key]))
  const known = values.filter((value) => value !== null)

  // No distance from the backend: draw empty tracks rather than inventing a score.
  if (!known.length) return values.map(() => 0)

  const min = Math.min(...known)
  const max = Math.max(...known)

  return values.map((value) => {
    if (value === null) return 0
    const normalised = max === min ? 1 : (max - value) / (max - min) // 1 = shortest distance
    return Math.round(MIN_BAR_WIDTH + (100 - MIN_BAR_WIDTH) * normalised)
  })
}
