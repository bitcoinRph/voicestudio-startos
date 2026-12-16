import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test, TestContext } from 'node:test'
import { T } from '@start9labs/start-sdk'
import { apiKey } from '../startos/actions/apiKey'
import { connectAgents } from '../startos/actions/connectAgents'
import { credentialsJson } from '../startos/fileModels/credentials.json'
import { sdk } from '../startos/sdk'
import { storeJson } from '../startos/fileModels/store.json'
import { seedCredentials } from '../startos/init/seedCredentials'

const effects = { eventId: 'test-key-input' } as T.Effects
// Fixtures only. Never print supplied/stored keys, including on assertion failure.
const supplied = 'unitTestCredentialNeverUseInProduction0001'

const forbidStoredRead = (t: TestContext) =>
  t.mock.method(credentialsJson, 'read', () => {
    throw new Error('An action must not read stored credentials')
  })

test('init, update and restore preserve an installed credential without returning it', async (t) => {
  t.mock.method(storeJson, 'merge', async () => {})
  t.mock.method(credentialsJson, 'read', () => ({
    const: async () => supplied,
  }))
  let writes = 0
  t.mock.method(credentialsJson, 'merge', async () => {
    writes++
  })
  for (const kind of ['update', 'restore', null] as const) {
    const result = await seedCredentials.init(effects, kind)
    assert.equal(result, undefined)
  }
  assert.equal(writes, 0)
})

test('first install seeds a machine credential without returning it', async (t) => {
  t.mock.method(storeJson, 'merge', async () => {})
  t.mock.method(credentialsJson, 'read', () => ({
    const: async () => undefined,
  }))
  let generated = false
  t.mock.method(
    credentialsJson,
    'merge',
    async (_effects: T.Effects, value: { apiKey: string }) => {
      generated = /^[a-zA-Z0-9]{40}$/.test(value.apiKey)
    },
  )
  const result = await seedCredentials.init(effects, 'install')
  assert.ok(generated, 'persist a strong bootstrap credential')
  assert.equal(result, undefined)
})

test('API Key offers masked generated input without reading or changing an installed key', async (t) => {
  forbidStoredRead(t)
  let writes = 0
  t.mock.method(credentialsJson, 'merge', async () => {
    writes++
  })
  const form = await apiKey.getInput({ effects, prefill: null })
  const field = form.spec.apiKey as T.inputSpecTypes.ValueSpecText | undefined
  assert.equal(field?.type, 'text')
  if (field?.type !== 'text') throw new Error('Expected text input')
  assert.equal(field.masked, true)
  assert.equal(field.required, true)
  assert.deepEqual(field.default, { charset: 'a-z,A-Z,0-9', len: 40 })
  assert.deepEqual(field.generate, field.default)
  assert.equal(form.value, null, 'never prefill an installed key')
  assert.equal(writes, 0, 'opening or cancelling the form must not rotate')
})

test('API Key persists only the submitted key and returns no credential', async (t) => {
  forbidStoredRead(t)
  let persisted = false
  t.mock.method(
    credentialsJson,
    'merge',
    async (_effects: T.Effects, value: { apiKey: string }) => {
      persisted = value.apiKey === supplied
    },
  )
  await apiKey.getInput({ effects, prefill: null })
  const result = await apiKey.run({ effects, input: { apiKey: supplied } })
  assert.ok(persisted, 'save the exact supplied key')
  assert.ok(result && result.version === '1')
  assert.equal(result.result, null)
  assert.equal(JSON.stringify(result).includes(supplied), false)
})

test('missing or unsafe key input cannot rotate or reveal the existing key', async (t) => {
  forbidStoredRead(t)
  let writes = 0
  t.mock.method(credentialsJson, 'merge', async () => {
    writes++
  })
  await apiKey.getInput({ effects, prefill: null })
  for (const input of [
    { rotate: false },
    { rotate: true },
    { apiKey: '' },
    { apiKey: 'short' },
    { apiKey: supplied + '\n' },
  ])
    await assert.rejects(apiKey.run({ effects, input }))
  assert.equal(writes, 0)
})

test('execution validates length and ASCII even without opening the form', async (t) => {
  forbidStoredRead(t)
  let writes = 0
  t.mock.method(credentialsJson, 'merge', async () => {
    writes++
  })
  for (const candidate of [
    '',
    'a'.repeat(31),
    'a'.repeat(129),
    'a'.repeat(32) + ' ',
    'a'.repeat(32) + '\n',
    'a'.repeat(32) + 'é',
  ]) {
    await assert.rejects(apiKey.run({ effects, input: { apiKey: candidate } }))
  }
  assert.equal(writes, 0)
})

test('Connect AI Agents outputs placeholders without reading credentials', async (t) => {
  forbidStoredRead(t)
  let address = 0
  t.mock.method(sdk.host, 'getOwn', () => ({
    once: async () =>
      address++ === 0 ? 'https://voice.local/mcp/' : 'https://voice.local/',
  }))
  const result = await connectAgents.run({ effects, input: null })
  assert.ok(result && result.version === '1' && result.result?.type === 'group')
  const entries = result.result.value
  assert.equal(entries.length, 6)
  for (const entry of entries.slice(2)) {
    assert.ok(entry.type === 'single')
    assert.ok(entry.value.includes('YOUR_VOICESTUDIO_API_KEY'))
    assert.equal(entry.masked, false, 'only public templates are returned')
  }
  assert.equal(JSON.stringify(result).includes(supplied), false)
})

test('Connect AI Agents handles missing addresses without credentials', async (t) => {
  forbidStoredRead(t)
  t.mock.method(sdk.host, 'getOwn', () => ({ once: async () => null }))
  const result = await connectAgents.run({ effects, input: null })
  assert.ok(result && result.version === '1')
  assert.equal(result.result, null)
})

test('credential actions cannot reintroduce stored-key reads or secret interpolation', () => {
  for (const path of [
    'startos/actions/apiKey.ts',
    'startos/actions/connectAgents.ts',
  ]) {
    const source = readFileSync(path, 'utf8')
    assert.doesNotMatch(source, /credentialsJson\.read|generateApiKey\(/)
    assert.doesNotMatch(source, /\$\{(?:key|input\.apiKey)\}/)
    assert.doesNotMatch(source, /value:\s*(?:key|input\.apiKey)\b/)
  }
})
