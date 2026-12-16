import assert from 'node:assert/strict'
import { test } from 'node:test'
import { checkHealth, interpretHealth } from '../startos/health'

test('200 ok is ready and names the version, device and engine', () => {
  const r = interpretHealth(
    200,
    { status: 'ok', version: '0.6.1', device: 'cpu', engine: 'omnivoice' },
    null,
  )
  assert.equal(r.result, 'success')
  assert.match(r.message ?? '', /0\.6\.1 · cpu · omnivoice/)
})

test('503 starting is not ready and shows the startup step', () => {
  const r = interpretHealth(
    503,
    { status: 'starting', label: 'Loading models' },
    { status: 'starting', error: null },
  )
  assert.equal(r.result, 'starting')
  assert.match(r.message ?? '', /Loading models/)
})

test('a startup that upstream reports as failed is a failure with its reason', () => {
  const r = interpretHealth(
    503,
    { status: 'starting', label: 'Database' },
    { status: 'failed', error: { step: 'db', message: 'disk full' } },
  )
  assert.equal(r.result, 'failure')
  assert.match(r.message ?? '', /disk full/)
})

test('the relayed startup progress request authenticates and shows a real failure', async () => {
  const prior = globalThis.fetch
  const seen: { path: string; auth: string | null }[] = []
  const key = 'synthetic-key-not-a-real-credential'
  globalThis.fetch = async (input, init) => {
    const path = new URL(String(input)).pathname
    seen.push({
      path,
      auth: new Headers(init?.headers).get('Authorization'),
    })
    return path === '/health'
      ? Response.json(
          { status: 'starting', label: 'database' },
          { status: 503 },
        )
      : Response.json(
          { status: 'failed', error: { message: 'database unavailable' } },
          { status: 200 },
        )
  }
  try {
    const result = await checkHealth(new AbortController().signal, key)
    assert.equal(result.result, 'failure')
    assert.match(result.message ?? '', /database unavailable/)
    assert.ok(!(result.message ?? '').includes(key))
    assert.deepEqual(seen, [
      { path: '/health', auth: null },
      { path: '/startup/progress', auth: `Bearer ${key}` },
    ])
  } finally {
    globalThis.fetch = prior
  }
})

test('no answer, or an answer that is not VoiceStudio, is a failure', () => {
  assert.equal(interpretHealth(0, null, null).result, 'failure')
  assert.equal(interpretHealth(200, null, null).result, 'failure')
  assert.equal(interpretHealth(200, { status: 'nope' }, null).result, 'failure')
  assert.equal(interpretHealth(502, null, null).result, 'failure')
})
