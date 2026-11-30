// Error type and response normalisation. Pure functions, no browser APIs.
//
// The backend answers in two shapes:
//   /query      -> { status, answer, citations, refusal_reason, trace_id }  (also for 422 and 500)
//   /documents  -> { status, error_code, reason, trace_id }                  (for every error)

export const UNREACHABLE_MESSAGE =
  'Cannot reach the backend. Check that the API is running (uvicorn main:app --reload in src/backend).'

export class ApiError extends Error {
  /**
   * kind: 'unreachable' | 'timeout' | 'aborted' | 'http' | 'unexpected'
   */
  constructor({ kind, message, status = null, code = null, traceId = null }) {
    super(message)
    this.name = 'ApiError'
    this.kind = kind
    this.status = status
    this.code = code
    this.traceId = traceId
  }
}

export async function readJson(response) {
  let text = ''
  try {
    text = await response.text()
  } catch {
    return null
  }
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

function isObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

const QUERY_STATUSES = new Set(['answered', 'refused', 'needs_review'])

export function isQueryResponse(body) {
  return isObject(body) && QUERY_STATUSES.has(body.status) && typeof body.trace_id === 'string'
}

export function isDocumentError(body) {
  return isObject(body) && typeof body.error_code === 'string' && typeof body.reason === 'string'
}

/** A gateway or proxy failure has no JSON body and a 5xx status. */
function looksLikeUnreachable(status, body) {
  return body === null && [500, 502, 503, 504].includes(status)
}

/**
 * Build an ApiError from a /documents response that is not a success.
 * Never invents details: if the shape is unknown the message says so.
 */
export function documentsError(status, body) {
  if (isDocumentError(body)) {
    return new ApiError({
      kind: 'http',
      message: body.reason,
      status,
      code: body.error_code,
      traceId: typeof body.trace_id === 'string' ? body.trace_id : null,
    })
  }
  if (looksLikeUnreachable(status, body)) {
    return new ApiError({ kind: 'unreachable', message: UNREACHABLE_MESSAGE, status })
  }
  return new ApiError({
    kind: 'unexpected',
    message: `The server sent an unexpected response (HTTP ${status}).`,
    status,
  })
}

/**
 * Keep only what the backend actually sent. Missing fields stay null and
 * nothing is filled in, so a citation can never be fabricated here.
 */
export function normalizeCitations(list) {
  if (!Array.isArray(list)) return []
  return list.filter(isObject).map((item, index) => ({
    key: typeof item.chunk_id === 'string' ? item.chunk_id : `source-${index}`,
    documentId: typeof item.document_id === 'string' ? item.document_id : null,
    filename: typeof item.filename === 'string' ? item.filename : null,
    chunkId: typeof item.chunk_id === 'string' ? item.chunk_id : null,
    pageNumber: Number.isInteger(item.page_number) ? item.page_number : null,
    score: typeof item.score === 'number' && Number.isFinite(item.score) ? item.score : null,
    excerpt: typeof item.excerpt === 'string' ? item.excerpt : '',
  }))
}

/**
 * Turn a /query HTTP result into a response object for the chat, or throw.
 * Returns { httpStatus, status, answer, citations, reason, errorCode, model, traceId }.
 */
export function normalizeQueryResult({ status, body }) {
  if (isQueryResponse(body)) {
    return {
      httpStatus: status,
      status: body.status,
      answer: typeof body.answer === 'string' && body.answer.length > 0 ? body.answer : null,
      citations: normalizeCitations(body.citations),
      reason: typeof body.refusal_reason === 'string' ? body.refusal_reason : null,
      errorCode: typeof body.error_code === 'string' ? body.error_code : null,
      model: typeof body.model === 'string' ? body.model : null,
      traceId: body.trace_id,
    }
  }
  // 401/403 from the session layer use the shared { status, error_code, reason, trace_id } shape.
  if (isDocumentError(body) && (status === 401 || status === 403)) {
    return {
      httpStatus: status,
      status: 'refused',
      answer: null,
      citations: [],
      reason: body.reason,
      errorCode: body.error_code,
      model: null,
      traceId: typeof body.trace_id === 'string' ? body.trace_id : null,
    }
  }
  if (looksLikeUnreachable(status, body)) {
    throw new ApiError({ kind: 'unreachable', message: UNREACHABLE_MESSAGE, status })
  }
  throw new ApiError({
    kind: 'unexpected',
    message: `The server sent an unexpected response (HTTP ${status}).`,
    status,
  })
}
