import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  allowedPurposes,
  allowedScopes,
  canManageDocuments,
  canManageUsers,
  roleLabel,
  SCOPES,
} from '../src/config/roles.js'
import { fileExtension, formatBytes, formatRelativeTime, plural, scoreFraction, shortId } from '../src/utils/format.js'

test('UI policy mirrors the backend tables', () => {
  assert.deepEqual(allowedScopes('student'), ['academic_regulations', 'course_materials'])
  assert.deepEqual(allowedScopes('researcher'), ['research_documents', 'course_materials'])
  assert.equal(allowedScopes('admin').length, 4)
  assert.deepEqual(allowedPurposes('student'), ['academic', 'general'])
  assert.deepEqual(allowedPurposes('researcher'), ['academic', 'research', 'general'])
  assert.deepEqual(allowedPurposes('admin'), ['academic', 'research', 'general'])
})

test('only the administrator manages users', () => {
  assert.equal(canManageUsers('admin'), true)
  assert.equal(canManageUsers('student'), false)
  assert.equal(canManageUsers('researcher'), false)
})

test('only the administrator manages documents', () => {
  assert.equal(canManageDocuments('admin'), true)
  assert.equal(canManageDocuments('student'), false)
  assert.equal(canManageDocuments('researcher'), false)
  assert.equal(canManageDocuments('visitor'), false)
})

test('unknown roles get nothing', () => {
  assert.deepEqual(allowedScopes('visitor'), [])
  assert.deepEqual(allowedPurposes('visitor'), [])
  assert.equal(roleLabel('visitor'), 'Unknown')
})

test('every role scope is a known scope id', () => {
  const known = new Set(SCOPES.map((scope) => scope.id))
  for (const role of ['student', 'researcher', 'admin']) {
    for (const scope of allowedScopes(role)) assert.ok(known.has(scope))
  }
})

test('formatBytes', () => {
  assert.equal(formatBytes(0), '0 B')
  assert.equal(formatBytes(872), '872 B')
  assert.equal(formatBytes(1536), '1.5 KB')
  assert.equal(formatBytes(184233), '180 KB')
  assert.equal(formatBytes(10 * 1024 * 1024), '10 MB')
  assert.equal(formatBytes(-1), '-')
  assert.equal(formatBytes(NaN), '-')
})

test('formatRelativeTime', () => {
  const now = Date.parse('2026-11-16T12:00:00Z')
  assert.equal(formatRelativeTime('2026-11-16T11:59:50Z', now), 'just now')
  assert.equal(formatRelativeTime('2026-11-16T11:30:00Z', now), '30 min ago')
  assert.equal(formatRelativeTime('2026-11-16T07:00:00Z', now), '5 h ago')
  assert.equal(formatRelativeTime('2026-11-14T12:00:00Z', now), '2 d ago')
  assert.equal(formatRelativeTime('not a date', now), '-')
})

test('small helpers', () => {
  assert.equal(plural(1, 'chunk'), '1 chunk')
  assert.equal(plural(3, 'chunk'), '3 chunks')
  assert.equal(shortId('99e7e1c9-0994-488d'), '99e7e1c9')
  assert.equal(fileExtension('Report.PDF'), '.pdf')
  assert.equal(fileExtension('noext'), '')
  assert.equal(scoreFraction(0.42), 0.42)
  assert.equal(scoreFraction(-1), 0)
  assert.equal(scoreFraction(3), 1)
  assert.equal(scoreFraction(null), 0)
})
