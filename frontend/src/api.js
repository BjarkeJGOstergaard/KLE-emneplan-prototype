// Thin fetch wrapper for the FastAPI backend.
//
// Every call goes through the same-origin "/api" prefix: nginx proxies it in
// the container (frontend/nginx.conf) and the Vite dev server proxies it
// locally (vite.config.js), so the SPA never hardcodes an API host.

const BASE = '/api'

export class ApiError extends Error {
  constructor(message, status, payload) {
    super(message)
    this.name = 'ApiError'
    /** HTTP status, or 0 when the request never reached the backend. */
    this.status = status
    this.payload = payload
  }
}

async function readBody(response) {
  const contentType = response.headers.get('content-type') || ''
  if (contentType.includes('application/json')) {
    try {
      return await response.json()
    } catch {
      return null
    }
  }
  const text = await response.text().catch(() => '')
  return text || null
}

async function request(path, { method = 'GET', body, headers } = {}) {
  let response
  try {
    response = await fetch(`${BASE}${path}`, { method, body, headers })
  } catch (cause) {
    // Network-level failure: backend down, still booting, or DNS broken.
    throw new ApiError('Backend kunne ikke nås', 0, cause)
  }

  const payload = await readBody(response)
  if (!response.ok) {
    const detail = payload && typeof payload === 'object' ? payload.detail ?? payload.error : payload
    const message = typeof detail === 'string' && detail ? detail : `HTTP ${response.status}`
    throw new ApiError(message, response.status, payload)
  }
  return payload
}

const jsonBody = (data) => ({
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(data),
})

export function getHealth() {
  return request('/health')
}

export function getHierarchy() {
  return request('/hierarchy')
}

export function getEmne(nr) {
  return request(`/emner/${encodeURIComponent(nr)}`)
}

export function searchEmner(query) {
  return request(`/search?q=${encodeURIComponent(query)}`)
}

export function reindex() {
  return request('/reindex', { method: 'POST' })
}

/**
 * Ask for KLE suggestions. A chosen file wins over pasted text because only
 * one of the two input shapes can be sent per request (ticket 0002).
 * The multipart field name is "file" per the backend contract.
 */
export function suggest({ text, file } = {}) {
  if (file) {
    const form = new FormData()
    form.append('file', file)
    return request('/suggest', { method: 'POST', body: form })
  }
  return request('/suggest', { method: 'POST', ...jsonBody({ text: text ?? '' }) })
}

/**
 * Danish, user-facing description of a failed call. Views render this verbatim
 * instead of leaking raw HTTP noise into the UI.
 */
export function describeError(error, fallback = 'Der skete en fejl. Prøv igen.') {
  if (!(error instanceof ApiError)) return fallback
  if (error.status === 0) return 'Backend kunne ikke nås — tjek at containeren kører.'
  if (error.status === 404) return 'Endpunktet svarer ikke endnu (404) — funktionen er ikke bygget i denne version.'
  if (error.status === 413) return 'Filen er for stor til at blive behandlet.'
  if (error.status === 415) return 'Filtypen understøttes ikke — brug .txt eller PDF.'
  if (error.status === 422) return 'Serveren afviste inputtet. Tjek at der er tekst eller en fil med.'
  if (error.status >= 500) return 'Serveren fejlede under behandlingen. Prøv igen om lidt.'
  return error.message || fallback
}
