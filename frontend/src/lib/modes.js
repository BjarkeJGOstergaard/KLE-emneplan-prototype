// AI mode copy. The active mode always comes from /api/health's llm_provider,
// so the UI never claims a mode the backend is not actually running (ADR-0007).

export const MODE_LABELS = {
  off: 'AI slået fra — rene søgeresultater',
  ollama: 'Lokal AI (Ollama)',
  openai: 'Cloud AI (OpenAI)',
}

export const MODE_SHORT = {
  off: 'AI slået fra',
  ollama: 'Lokal AI',
  openai: 'Cloud AI',
}

const AI_NOTE =
  'Sprogmodellen vurderer alle fem kandidater og skriver en begrundelse for hver. Relevans er stadig vektorafstand.'
const AI_SUB =
  'Sprogmodellen vurderer alle fem kandidater og skriver en begrundelse for hver. "Sprogmodel-vurdering"-kolonnen viser modellens egen rangering — relevans-baren er stadig målt vektorafstand.'
const OFF_SUB =
  'Rene søgeresultater. Ingen begrundelse, ingen sprogmodel. Bredere relevans-bar = kortere vektorafstand.'

export function isAiMode(provider) {
  return provider === 'ollama' || provider === 'openai'
}

export function modeLabel(provider) {
  return MODE_LABELS[provider] ?? 'Ukendt AI-tilstand'
}

export function modeShort(provider) {
  return MODE_SHORT[provider] ?? 'Ukendt tilstand'
}

/** One-line explanation shown next to the mode badge in the header. */
export function modeNote(provider) {
  if (isAiMode(provider)) return AI_NOTE
  if (provider === 'off') return 'Ingen sprogmodel er involveret — forslagene er rene søgeresultater.'
  return 'Tilstanden kunne ikke læses fra /api/health — visningen er derfor neutral.'
}

/** Sub-heading above the result list in the Forslag view. */
export function modeSub(provider) {
  return isAiMode(provider) ? AI_SUB : OFF_SUB
}
