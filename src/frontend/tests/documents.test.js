import assert from 'node:assert/strict'
import { test } from 'node:test'

import { interpretUploadResponse } from '../src/api/documents.js'

const SUCCESS = {
  status: 'ready',
  document_id: '99e7e1c9-0994-488d-a5ea-a72c908c2506',
  filename: 'handbook.pdf',
  file_type: 'pdf',
  knowledge_scope: 'course_materials',
  page_count: 12,
  chunk_count: 14,
  trace_id: 't',
}

test('201 with a document id is a success', () => {
  assert.deepEqual(interpretUploadResponse(201, JSON.stringify(SUCCESS)), SUCCESS)
})

test('a 2xx without a document id is not trusted', () => {
  assert.throws(() => interpretUploadResponse(201, '{}'), (error) => error.kind === 'unexpected')
  assert.throws(() => interpretUploadResponse(200, ''), (error) => error.kind === 'unexpected')
})

test('each structured rejection keeps its code and message', () => {
  const cases = [
    [415, 'unsupported_file_type', 'Unsupported file type. Only .pdf and .txt files are accepted.'],
    [413, 'file_too_large', 'The file exceeds the maximum upload size of 10 MB.'],
    [422, 'no_text', 'The PDF has no extractable text. It may be a scanned document. OCR is not supported, so please upload a PDF with selectable text.'],
    [403, 'not_admin', "Role 'student' is not permitted to manage documents."],
    [401, 'unknown_user', 'User identity is not recognized.'],
  ]
  for (const [status, code, reason] of cases) {
    const text = JSON.stringify({ status: 'rejected', error_code: code, reason, trace_id: 'trace-1' })
    assert.throws(
      () => interpretUploadResponse(status, text),
      (error) => error.kind === 'http' && error.status === status && error.code === code && error.message === reason,
    )
  }
})

test('garbage and empty error bodies are handled without leaking text', () => {
  assert.throws(() => interpretUploadResponse(502, ''), (error) => error.kind === 'unreachable')
  assert.throws(
    () => interpretUploadResponse(418, '<html>teapot</html>'),
    (error) => error.kind === 'unexpected' && !error.message.includes('teapot'),
  )
})
