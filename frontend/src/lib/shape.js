// Tolerant normalisers for backend payloads.
//
// The API contract is documented in AGENTS.md, but a prototype must never
// blank-screen because one key is missing, renamed, or served by an older
// backend build. Every field is therefore read through a fallback chain, and
// the whole UI only ever consumes the normalised shapes below:
//
//   Suggestion: {key, nr, titel, path, relevans, handlingsfacet, begrundelse,
//                udgaar, evidence: {vejledning, stikord, handlingsfacetter,
//                retskildereferencer, matched_text}}
//   Emne:       Suggestion + {vejledning, stikord, handlingsfacetter,
//                             retskildereferencer} at the top level
//   Hierarchy:  [{nr, titel, grupper: [{nr, titel, emner: [{nr, titel, udgaar}]}]}]
//   SuggestResponse: {mode, notice, suggestions: Suggestion[], llmRanking:
//                     Suggestion[]}
//
// `suggestions` is always the measured-distance order. `llmRanking` is the same
// emner in the language model's own order (best first, ticket 0016 / ADR-0010)
// and is only exposed in AI modes — off mode must never see a second ordering.

import { isAiMode } from './modes.js'

function asArray(value) {
  return Array.isArray(value) ? value : []
}

function firstString(...values) {
  for (const value of values) {
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return ''
}

function firstDefined(...values) {
  return values.find((value) => value !== undefined && value !== null)
}

function toNumberOrNull(value) {
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

function isObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

/** Vejledning is XHTML in the source data; render it as plain text, never as HTML. */
export function stripTags(value) {
  if (typeof value !== 'string') return ''
  return value
    .replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/\s+/g, ' ')
    .replace(/\s+([.,;:!?])/g, '$1')
    .trim()
}

/** Handlingsfacet may arrive as a string or as {nr, titel}. */
export function facetLabel(facet) {
  if (!facet) return ''
  if (typeof facet === 'string') return facet.trim()
  if (!isObject(facet)) return ''
  const nr = firstString(facet.nr, facet.nummer, facet.kode)
  const titel = firstString(facet.titel, facet.navn, facet.label)
  return [nr, titel].filter(Boolean).join(' ')
}

export function facetList(value) {
  return asArray(value).map(facetLabel).filter(Boolean)
}

/** Retskilde may arrive as a string or as {titel, paragraf}. */
export function retskildeLabel(reference) {
  if (!reference) return ''
  if (typeof reference === 'string') return reference.trim()
  if (!isObject(reference)) return ''
  const titel = firstString(reference.titel, reference.title, reference.navn)
  const paragraf = firstString(reference.paragraf, reference.kapitel, reference.bestemmelse)
  if (!titel) return paragraf
  if (!paragraf) return titel
  return /^§|^kap/i.test(paragraf) ? `${titel} ${paragraf}` : `${titel} § ${paragraf}`
}

function stringList(value) {
  return asArray(value)
    .map((item) => {
      if (typeof item === 'string') return item.trim()
      if (isObject(item)) return firstString(item.ord, item.stikord, item.titel, item.navn)
      return ''
    })
    .filter(Boolean)
}

export function hierarchyPath({ hovedgruppe_nr, hovedgruppe_titel, gruppe_nr, gruppe_titel }) {
  const hovedgruppe = [hovedgruppe_nr, hovedgruppe_titel].filter(Boolean).join(' ')
  const gruppe = [gruppe_nr, gruppe_titel].filter(Boolean).join(' ')
  return [hovedgruppe, gruppe].filter(Boolean).join(' → ')
}

/** "17.21.03" -> {hovedgruppe: "17", gruppe: "17.21"} — used when the API omits the ancestors. */
export function parentNumbers(nr) {
  const parts = typeof nr === 'string' ? nr.split('.').filter(Boolean) : []
  return {
    hovedgruppe: parts[0] ?? '',
    gruppe: parts.length >= 2 ? `${parts[0]}.${parts[1]}` : '',
  }
}

export function normaliseEvidence(raw) {
  const source = isObject(raw) ? raw : {}
  return {
    vejledning: stripTags(firstString(source.vejledning, source.emne_vejledning, source.gruppe_vejledning)),
    stikord: stringList(source.stikord),
    handlingsfacetter: facetList(source.handlingsfacetter ?? source.facetter),
    retskildereferencer: asArray(source.retskildereferencer ?? source.retskilder)
      .map(retskildeLabel)
      .filter(Boolean),
    matched_text: stripTags(firstString(source.matched_text, source.udsnit, source.snippet)),
  }
}

export function normaliseSuggestion(raw, index = 0) {
  const source = isObject(raw) ? raw : {}
  const nr = firstString(source.kle_nummer, source.kle, source.nr, source.emne_nr, source.nummer)
  const parents = parentNumbers(nr)
  const hovedgruppe_nr = firstString(source.hovedgruppe_nr, parents.hovedgruppe)
  const gruppe_nr = firstString(source.gruppe_nr, parents.gruppe)
  const hovedgruppe_titel = firstString(source.hovedgruppe_titel, source.hg_titel)
  const gruppe_titel = firstString(source.gruppe_titel)
  const begrundelse = firstString(source.begrundelse, source.reasoning)

  return {
    key: nr || `result-${index}`,
    nr,
    titel: firstString(source.emne_titel, source.titel, source.emne, source.navn) || 'Emne uden titel',
    hovedgruppe_nr,
    hovedgruppe_titel,
    gruppe_nr,
    gruppe_titel,
    path:
      firstString(source.sti, source.path) ||
      hierarchyPath({ hovedgruppe_nr, hovedgruppe_titel, gruppe_nr, gruppe_titel }),
    relevans: toNumberOrNull(firstDefined(source.relevans, source.distance, source.afstand, source.score)),
    handlingsfacet: facetLabel(source.handlingsfacet) || null,
    begrundelse: begrundelse || null,
    udgaar: Boolean(firstDefined(source.udgaar, source.udgaaet, source.gaaet_ud)),
    evidence: normaliseEvidence(firstDefined(source.evidence, source.beviser, source.bevismateriale)),
  }
}

/** Serves both /api/suggest and /api/search — same result shape minus begrundelse. */
export function normaliseSuggestions(payload) {
  const raw = Array.isArray(payload)
    ? payload
    : asArray(firstDefined(payload?.suggestions, payload?.forslag, payload?.results, payload?.hits, payload?.emner, payload?.data))
  return raw.map(normaliseSuggestion)
}

/**
 * Full /api/suggest payload: the suggestions plus the mode the run used and any
 * degradation notice. The notice tells the user the LLM failed after its retry
 * and the list is retrieval-only (ticket 0013) — it must never be dropped.
 *
 * `llmRanking` carries the model's own ordering (ticket 0016) and is empty
 * unless an AI mode is active: off mode, a missing key and every degraded run
 * (notice set) fall back to the single measured-distance list.
 */
export function normaliseSuggestResponse(payload) {
  const source = isObject(payload) ? payload : {}
  const mode = firstString(source.mode, source.provider) || 'off'
  const rawRanking = asArray(firstDefined(source.llm_ranking, source.llm_raekkefoelge))
  return {
    mode,
    notice: firstString(source.notice, source.bemærkning),
    suggestions: normaliseSuggestions(source),
    llmRanking: isAiMode(mode) ? rawRanking.map(normaliseSuggestion) : [],
  }
}

export function normaliseEmne(payload) {
  if (!isObject(payload)) return null
  // Detail responses may be wrapped, e.g. {emne: {...}}.
  const source = isObject(payload.emne) ? payload.emne : payload
  const suggestion = normaliseSuggestion(source)
  const ownPath = [suggestion.nr, suggestion.titel].filter(Boolean).join(' ')

  return {
    ...suggestion,
    // Detail breadcrumb includes the emne itself, unlike the suggestion path.
    path: [suggestion.path, ownPath].filter(Boolean).join(' → '),
    udgaar: suggestion.udgaar,
    vejledning: stripTags(firstString(source.vejledning, source.emne_vejledning)) || suggestion.evidence.vejledning,
    stikord: stringList(source.stikord).length ? stringList(source.stikord) : suggestion.evidence.stikord,
    handlingsfacetter: facetList(firstDefined(source.handlingsfacetter, source.facetter)).length
      ? facetList(firstDefined(source.handlingsfacetter, source.facetter))
      : suggestion.evidence.handlingsfacetter,
    retskildereferencer: asArray(firstDefined(source.retskildereferencer, source.retskilder))
      .map(retskildeLabel)
      .filter(Boolean)
      .concat(
        asArray(firstDefined(source.retskildereferencer, source.retskilder)).length
          ? []
          : suggestion.evidence.retskildereferencer,
      ),
  }
}

export function normaliseHierarchy(payload) {
  const raw = Array.isArray(payload)
    ? payload
    : asArray(firstDefined(payload?.hovedgrupper, payload?.tree, payload?.emneplan, payload?.data))

  return raw.map((hovedgruppe) => {
    const hgNr = firstString(hovedgruppe?.nr, hovedgruppe?.kle_nummer, hovedgruppe?.nummer, hovedgruppe?.id)
    return {
      nr: hgNr,
      titel: firstString(hovedgruppe?.titel, hovedgruppe?.navn),
      grupper: asArray(firstDefined(hovedgruppe?.grupper, hovedgruppe?.children)).map((gruppe) => {
        const grNr = firstString(gruppe?.nr, gruppe?.kle_nummer, gruppe?.nummer, gruppe?.id)
        return {
          nr: grNr,
          titel: firstString(gruppe?.titel, gruppe?.navn),
          emner: asArray(firstDefined(gruppe?.emner, gruppe?.children)).map((emne) => ({
            nr: firstString(emne?.nr, emne?.kle_nummer, emne?.nummer, emne?.id),
            titel: firstString(emne?.titel, emne?.emne_titel, emne?.navn),
            udgaar: Boolean(firstDefined(emne?.udgaar, emne?.udgaaet)),
          })),
        }
      }),
    }
  })
}
