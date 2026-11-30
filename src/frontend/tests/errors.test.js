import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  ApiError,
  documentsError,
  normalizeCitations,
  normalizeQueryResult,
  UNREACHABLE_MESSAGE,
} from '../src/api/errors.js'

const TRACE = '3f2b8c1e-5d4a-4e7b-9a61-0c2d8e4f7a10'

test('needs_review response with sources keeps exactly what the backend sent', () => {
  const result = normalizeQueryResult({
    status: 200,
    body: {
      status: 'needs_review',
      answer: null,
      citations: [
        {
          document_id: 'doc-1',
          filename: 'handbook.pdf',
          chunk_id: 'doc-1_chunk_0003',
          page_number: 2,
          score: 0.6231,
          excerpt: 'Tuition fees must be paid',
        },
      ],
      refusal_reason: 'Relevant sources were found, but answer generation is not implemented yet.',
      trace_id: TRACE,
    },
  })
  assert.equal(result.status, 'needs_review')
  assert.equal(result.answer, null)
  assert.equal(result.traceId, TRACE)
  assert.equal(result.reason, 'Relevant sources were found, but answer generation is not implemented yet.')
  assert.deepEqual(result.citations, [
    {
      key: 'doc-1_chunk_0003',
      documentId: 'doc-1',
      filename: 'handbook.pdf',
      chunkId: 'doc-1_chunk_0003',
      pageNumber: 2,
      score: 0.6231,
      excerpt: 'Tuition fees must be paid',
    },
  ])
})

test('refused response (HTTP 200) is returned, not thrown', () => {
  const result = normalizeQueryResult({
    status: 200,
    body: { status: 'refused', answer: null, citations: [], refusal_reason: 'Access denied.', trace_id: TRACE },
  })
  assert.equal(result.status, 'refused')
  assert.equal(result.reason, 'Access denied.')
  assert.deepEqual(result.citations, [])
})

test('422 and 500 bodies in the query shape are returned with their HTTP status', () => {
  for (const status of [422, 500]) {
    const result = normalizeQueryResult({
      status,
      body: { status: 'refused', answer: null, citations: [], refusal_reason: 'Invalid request.', trace_id: TRACE },
    })
    assert.equal(result.httpStatus, status)
    assert.equal(result.status, 'refused')
  }
})

test('an empty answer string is treated as no answer', () => {
  const result = normalizeQueryResult({
    status: 200,
    body: { status: 'needs_review', answer: '', citations: [], refusal_reason: null, trace_id: TRACE },
  })
  assert.equal(result.answer, null)
})

test('a body without a status or trace id is rejected as unexpected', () => {
  for (const body of [{}, { detail: 'Not Found' }, { status: 'weird', trace_id: TRACE }, { status: 'refused' }, [], 'x']) {
    assert.throws(
      () => normalizeQueryResult({ status: 404, body }),
      (error) => error instanceof ApiError && error.kind === 'unexpected' && error.status === 404,
    )
  }
})

test('an empty 5xx reply (proxy cannot reach the backend) is reported as unreachable', () => {
  for (const status of [500, 502, 503, 504]) {
    assert.throws(
      () => normalizeQueryResult({ status, body: null }),
      (error) => error.kind === 'unreachable' && error.message === UNREACHABLE_MESSAGE,
    )
  }
})

test('citations: only objects survive and missing fields stay empty, never invented', () => {
  const list = normalizeCitations([null, 'text', 7, [], { excerpt: 'only an excerpt' }, { filename: 'a.txt', page_number: '3', score: 'high' }])
  assert.equal(list.length, 2)
  assert.deepEqual(list[0], {
    key: 'source-0',
    documentId: null,
    filename: null,
    chunkId: null,
    pageNumber: null,
    score: null,
    excerpt: 'only an excerpt',
  })
  assert.equal(list[1].filename, 'a.txt')
  assert.equal(list[1].pageNumber, null)
  assert.equal(list[1].score, null)
  assert.equal(list[1].excerpt, '')
})

test('citations: non-arrays give an empty list', () => {
  for (const value of [undefined, null, 'x', {}, 5]) assert.deepEqual(normalizeCitations(value), [])
})

test('citations: page numbers must be integers and scores finite numbers', () => {
  const [a, b, c] = normalizeCitations([
    { filename: 'a', page_number: 1.5, score: Infinity },
    { filename: 'b', page_number: 4, score: 0 },
    { filename: 'c', page_number: null, score: NaN },
  ])
  assert.equal(a.pageNumber, null)
  assert.equal(a.score, null)
  assert.equal(b.pageNumber, 4)
  assert.equal(b.score, 0)
  assert.equal(c.pageNumber, null)
  assert.equal(c.score, null)
})

test('documents error: structured body becomes an ApiError with code, message and trace', () => {
  const error = documentsError(413, {
    status: 'rejected',
    error_code: 'file_too_large',
    reason: 'The file exceeds the maximum upload size of 10 MB.',
    trace_id: TRACE,
  })
  assert.equal(error.kind, 'http')
  assert.equal(error.status, 413)
  assert.equal(error.code, 'file_too_large')
  assert.equal(error.message, 'The file exceeds the maximum upload size of 10 MB.')
  assert.equal(error.traceId, TRACE)
})

test('documents error: unknown shapes never leak raw bodies', () => {
  const error = documentsError(404, { detail: 'Not Found' })
  assert.equal(error.kind, 'unexpected')
  assert.match(error.message, /HTTP 404/)
  assert.doesNotMatch(error.message, /Not Found/)
})

test('documents error: empty 5xx is unreachable', () => {
  assert.equal(documentsError(500, null).kind, 'unreachable')
})
