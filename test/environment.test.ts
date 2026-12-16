import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  buildEnvironment,
  decodeAddresses,
  desktopOrigin,
  encodeAddresses,
} from '../startos/environment'

const addresses = [
  { origin: 'https://voice.local', hostname: 'voice.local' },
  { origin: 'https://192.168.1.5:49152', hostname: '192.168.1.5' },
]
const input = {
  apiKey: 'k'.repeat(40),
  analyticsAllowed: false,
  addresses,
  osIp: '10.0.3.1',
}

test('address encoding ignores order and duplicates and round-trips', () => {
  const encoded = encodeAddresses([...addresses].reverse().concat(addresses))
  assert.equal(encoded, encodeAddresses(addresses))
  assert.deepEqual(
    decodeAddresses(encoded).sort((a, b) => a.origin.localeCompare(b.origin)),
    [...addresses].sort((a, b) => a.origin.localeCompare(b.origin)),
  )
  assert.deepEqual(decodeAddresses(encodeAddresses([])), [])
})

test('the API key is always set, so no LAN client is unauthenticated', () => {
  assert.equal(buildEnvironment(input).OMNIVOICE_API_KEY, input.apiKey)
})

test('official Hugging Face endpoint and manual mode disable automatic mirror selection', () => {
  const env = buildEnvironment(input)
  assert.equal(env.HF_ENDPOINT, 'https://huggingface.co')
  assert.equal(env.OMNIVOICE_HF_ENDPOINT_MODE, 'manual')
})

test('allowed origins keep the desktop app and list every published origin', () => {
  assert.deepEqual(
    buildEnvironment(input).OMNIVOICE_ALLOWED_ORIGINS.split(','),
    [desktopOrigin, ...addresses.map((a) => a.origin)],
  )
})

test('MCP hosts cover published names and both bridge forms, with any port', () => {
  const hosts = buildEnvironment(input).OMNIVOICE_MCP_ALLOWED_HOSTS.split(',')
  for (const h of [
    'voice.local',
    '192.168.1.5',
    'startos.internal',
    '10.0.3.1',
  ]) {
    assert.ok(hosts.includes(h), h)
    assert.ok(hosts.includes(`${h}:*`), `${h}:*`)
  }
})

test('analytics stay off unless the owner allows the prompt', () => {
  assert.equal(buildEnvironment(input).OMNIVOICE_ANALYTICS_DISABLED, '1')
  assert.equal(
    'OMNIVOICE_ANALYTICS_DISABLED' in
      buildEnvironment({ ...input, analyticsAllowed: true }),
    false,
  )
})

test('everything that must survive a restart is on a mounted volume', () => {
  const env = buildEnvironment(input)
  assert.equal(env.OMNIVOICE_DATA_DIR, '/app/omnivoice_data')
  for (const name of [
    'HF_HOME',
    'TORCH_HOME',
    'XDG_CACHE_HOME',
    'OMNIVOICE_ENGINES_DIR',
    'UV_PYTHON_INSTALL_DIR',
    'UV_CACHE_DIR',
    'CUDA_CACHE_PATH',
  ])
    assert.match(env[name], /^\/models\//, name)
})
