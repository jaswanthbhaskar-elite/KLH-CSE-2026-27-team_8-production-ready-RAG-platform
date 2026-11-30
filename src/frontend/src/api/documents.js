import { ApiError, documentsError, isDocumentError, UNREACHABLE_MESSAGE } from './errors.js'

function requireSuccess(result) {
  if (!result.ok) throw documentsError(result.status, result.body)
  if (result.body === null || typeof result.body !== 'object') {
    throw new ApiError({
      kind: 'unexpected',
      message: `The server sent an unexpected response (HTTP ${result.status}).`,
      status: result.status,
    })
  }
  return result.body
}

/**
 * Turn the text of an upload response into a success body or an ApiError.
 * Exported separately so it can be tested without a browser.
 */
export function interpretUploadResponse(status, text) {
  let body = null
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    body = null
  }
  if (status >= 200 && status < 300 && body && typeof body.document_id === 'string') {
    return body
  }
  if (status >= 200 && status < 300) {
    throw new ApiError({
      kind: 'unexpected',
      message: `The server sent an unexpected response (HTTP ${status}).`,
      status,
    })
  }
  throw documentsError(status, isDocumentError(body) ? body : null)
}

export function createDocumentsApi(client) {
  return {
    async list({ signal } = {}) {
      return requireSuccess(await client.request('/documents', { signal }))
    },

    async get({ documentId, signal }) {
      return requireSuccess(await client.request(`/documents/${encodeURIComponent(documentId)}`, { signal }))
    },

    async remove({ documentId, signal }) {
      return requireSuccess(
        await client.request(`/documents/${encodeURIComponent(documentId)}`, { method: 'DELETE', signal }),
      )
    },

    /**
     * Upload with progress. fetch() cannot report upload progress, so this
     * uses XMLHttpRequest. onProgress receives { loaded, total, done } where
     * done becomes true once every byte is sent and the server is processing.
     * Returns { promise, abort }.
     */
    upload({ scope, file, onProgress }) {
      const xhr = new XMLHttpRequest()
      const promise = new Promise((resolve, reject) => {
        const form = new FormData()
        form.append('file', file)
        form.append('knowledge_scope', scope)

        xhr.open('POST', `${client.baseUrl}/documents/upload`)
        xhr.timeout = 180000
        xhr.setRequestHeader('Accept', 'application/json')
        const csrf = client.getCsrfToken?.()
        if (csrf) xhr.setRequestHeader('X-CSRF-Token', csrf)

        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable) {
            onProgress?.({ loaded: event.loaded, total: event.total, done: event.loaded >= event.total })
          }
        }
        xhr.upload.onload = () => onProgress?.({ loaded: file.size, total: file.size, done: true })

        xhr.onload = () => {
          try {
            resolve(interpretUploadResponse(xhr.status, xhr.responseText))
          } catch (error) {
            reject(error)
          }
        }
        xhr.onerror = () => reject(new ApiError({ kind: 'unreachable', message: UNREACHABLE_MESSAGE }))
        xhr.ontimeout = () =>
          reject(new ApiError({ kind: 'timeout', message: 'The upload took too long. Try a smaller file.' }))
        xhr.onabort = () => reject(new ApiError({ kind: 'aborted', message: 'Upload cancelled.' }))

        xhr.send(form)
      })
      return { promise, abort: () => xhr.abort() }
    },
  }
}
