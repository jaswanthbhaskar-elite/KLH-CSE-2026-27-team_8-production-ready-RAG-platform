import assert from 'node:assert/strict'
import test from 'node:test'

import { createAuthApi } from '../src/api/auth.js'
import { createClient, sessionProblemCode } from '../src/api/client.js'
import {
  classifyLogin,
  mfaErrorMessage,
  mustRestart,
  normalizeOtp,
  normalizeRecoveryCode,
  recoveryCodesText,
  validateOtp,
  validateRecoveryCode,
} from '../src/utils/mfa.js'
import { fakeFetch, fakeResponse } from './helpers.js'

const USER = { user_id: 'u1', email: 'a@klh.edu.in', role: 'admin' }

test('a challenge is never treated as a signed-in session', () => {
  const challenge = { status: 'mfa_required', challenge_token: 'tok', expires_in: 300, trace_id: 't' }
  assert.deepEqual(classifyLogin(challenge), { kind: 'mfa', step: 'verify', challengeToken: 'tok', expiresIn: 300 })
  assert.equal(classifyLogin({ ...challenge, status: 'mfa_enrollment_required' }).step, 'enroll')
  // a body that mixes a user into a challenge is not trusted either way
  assert.equal(classifyLogin({ ...challenge, user: USER }).kind, 'unexpected')
  assert.equal(classifyLogin({ ...challenge, challenge_token: '' }).kind, 'unexpected')
})

test('only a body with a user and a CSRF token is a session', () => {
  assert.equal(classifyLogin({ user: USER, csrf_token: 'c' }).kind, 'session')
  assert.equal(classifyLogin({ user: USER }).kind, 'unexpected')
  assert.equal(classifyLogin({ csrf_token: 'c' }).kind, 'unexpected')
  for (const bad of [null, undefined, 'x', 5, [], {}, { status: 'ok' }, { status: 'mfa_required' }]) {
    assert.equal(classifyLogin(bad).kind, 'unexpected')
  }
})

test('one-time codes accept the spacing authenticator apps show', () => {
  assert.equal(normalizeOtp('123 456'), '123456')
  assert.equal(validateOtp('123 456'), null)
  assert.equal(validateOtp('123456'), null)
  for (const bad of ['', '   ', '12345', '1234567', 'abcdef', '12a456', '١٢٣٤٥٦']) assert.ok(validateOtp(bad), bad)
})

test('recovery codes are normalised and checked against the server alphabet', () => {
  assert.equal(normalizeRecoveryCode(' abcde-23456 '), 'ABCDE23456')
  assert.equal(validateRecoveryCode('abcde-23456'), null)
  for (const bad of ['', 'ABCDE-2345', 'ABCDE-234567', 'ABCDE-2345O', 'ABCDE-2345I', 'ABCDE-2345l', 'ABCDE-23450', 'ABCDE-23451']) {
    assert.ok(validateRecoveryCode(bad), bad)
  }
})

test('login sends the portal only when given, and never anything else', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, { status: 'mfa_required', challenge_token: 't' }))
  const api = createAuthApi(createClient({ fetchImpl }))
  await api.login({ email: 'a@klh.edu.in', password: 'pw', portal: 'admin' })
  await api.login({ email: 'a@klh.edu.in', password: 'pw' })
  assert.deepEqual(JSON.parse(fetchImpl.calls[0].init.body), { email: 'a@klh.edu.in', password: 'pw', portal: 'admin' })
  assert.deepEqual(JSON.parse(fetchImpl.calls[1].init.body), { email: 'a@klh.edu.in', password: 'pw' })
})

test('MFA calls use the documented endpoints and bodies', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, { ok: true }))
  const api = createAuthApi(createClient({ fetchImpl }))
  await api.mfaVerify({ challengeToken: 'c', code: '123456' })
  await api.mfaVerify({ challengeToken: 'c', method: 'recovery_code', code: 'ABCDE23456' })
  await api.mfaEnrollStart({ challengeToken: 'c', password: 'pw' })
  await api.mfaEnrollConfirm({ challengeToken: 'c', code: '123456' })
  const sent = fetchImpl.calls.map((call) => [call.url, call.init.method, JSON.parse(call.init.body)])
  assert.deepEqual(sent, [
    ['/api/auth/mfa/verify', 'POST', { challenge_token: 'c', method: 'totp', code: '123456' }],
    ['/api/auth/mfa/verify', 'POST', { challenge_token: 'c', method: 'recovery_code', code: 'ABCDE23456' }],
    ['/api/auth/mfa/enroll/start', 'POST', { challenge_token: 'c', password: 'pw' }],
    ['/api/auth/mfa/enroll/confirm', 'POST', { challenge_token: 'c', code: '123456' }],
  ])
  // no identity, role or user id ever goes from the browser
  for (const [, , body] of sent) assert.equal(Object.keys(body).some((k) => /user|role|email/.test(k)), false)
})

test('server refusals surface their error code', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(401, { status: 'refused', error_code: 'invalid_mfa_code', reason: 'no', trace_id: 't' }))
  const api = createAuthApi(createClient({ fetchImpl }))
  await assert.rejects(api.mfaVerify({ challengeToken: 'c', code: '000000' }), (error) => error.code === 'invalid_mfa_code' && error.status === 401)
})

test('a wrong code or password typed into a form does not end the session', () => {
  for (const path of ['/auth/mfa/verify', '/auth/mfa/enroll/start', '/auth/mfa/enroll/confirm', '/auth/login']) {
    assert.equal(sessionProblemCode(path, 401, { error_code: 'mfa_challenge_invalid' }), null, path)
  }
  assert.equal(sessionProblemCode('/auth/mfa/recovery-codes', 401, { error_code: 'invalid_credentials' }), null)
  assert.equal(sessionProblemCode('/auth/mfa/recovery-codes', 401, { error_code: 'invalid_mfa_code' }), null)
  // a genuinely lost session still signs the person out, including an admin session without MFA proof
  assert.equal(sessionProblemCode('/auth/mfa/recovery-codes', 401, { error_code: 'not_authenticated' }), 'not_authenticated')
  assert.equal(sessionProblemCode('/admin/users', 401, { error_code: 'mfa_required' }), 'not_authenticated')
  assert.equal(sessionProblemCode('/documents', 401, null), 'not_authenticated')
})

test('error messages are plain and an expired challenge sends the person back to the password', () => {
  assert.ok(mustRestart({ code: 'mfa_challenge_invalid' }))
  assert.ok(!mustRestart({ code: 'invalid_mfa_code' }))
  assert.match(mfaErrorMessage({ code: 'invalid_mfa_code' }), /not accepted/)
  assert.match(mfaErrorMessage({ code: 'not_admin_account' }), /student sign-in/)
  assert.equal(mfaErrorMessage({ code: 'too_many_attempts', message: 'Try again in 5 minutes.' }), 'Try again in 5 minutes.')
})

test('the recovery-code download lists every code and names the account', () => {
  const text = recoveryCodesText(['AAAAA-22222', 'BBBBB-33333'], 'a@klh.edu.in')
  assert.match(text, /a@klh\.edu\.in/)
  assert.match(text, /AAAAA-22222\nBBBBB-33333/)
  assert.match(text, /works once/)
})
