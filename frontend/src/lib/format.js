// Small formatting helpers used in templates (Danish formatting rules).

export function formatFileSize(bytes) {
  const size = Number(bytes)
  if (!Number.isFinite(size) || size <= 0) return ''
  const kb = size / 1024
  if (kb < 1) return `${Math.max(1, Math.round(size / 1024))} kB`
  const text = kb < 10 ? kb.toFixed(1) : String(Math.round(kb))
  return `${text.replace('.', ',')} kB`
}

export function formatCount(value) {
  const count = Number(value)
  if (!Number.isFinite(count)) return ''
  return new Intl.NumberFormat('da-DK').format(count)
}

/** "1 træf" / "12 træf" — Danish plural form is unchanged. */
export function formatHits(count) {
  const hits = Number(count) || 0
  return `${formatCount(hits)} træf`
}
