import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import {
  assertUpstreamImageConfig,
  egressAllowlist,
  egressSocket,
  jailCommand,
  jailInboundSource,
  proxyCommand,
  proxyProbeCommand,
  upstreamEntrypoint,
} from '../startos/egress'
import { apiPort } from '../startos/utils'

// The tests run from the package directory (see package.json).
const read = (path: string) => readFileSync(path, 'utf8')

test('the proxy admits exactly the Hugging Face domains', () => {
  assert.deepEqual([...egressAllowlist], ['huggingface.co', 'hf.co'])
  const cmd = proxyCommand()
  const allowed = cmd.flatMap((v, i) => (cmd[i - 1] === '--allow' ? [v] : []))
  assert.deepEqual(allowed, ['huggingface.co', 'hf.co'])
  assert.ok(cmd.includes('-I'))
  assert.equal(cmd[cmd.indexOf('--socket') + 1], egressSocket)
})

test('the jail wraps the unchanged upstream entrypoint', () => {
  const cmd = jailCommand()
  const sep = cmd.indexOf('--')
  assert.deepEqual(cmd.slice(sep + 1), upstreamEntrypoint)
  assert.equal(cmd[cmd.indexOf('--listen') + 1], `0.0.0.0:${apiPort}`)
  assert.equal(cmd[cmd.indexOf('--app-port') + 1], String(apiPort))
  assert.equal(cmd[cmd.indexOf('--proxy-socket') + 1], egressSocket)
  assert.ok(cmd.slice(0, sep).includes('-I'))
})

test('relayed callers never look local to VoiceStudio', () => {
  // backend/core/auth.py: _LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
  assert.ok(!['127.0.0.1', '::1', 'localhost'].includes(jailInboundSource))
  const cmd = jailCommand()
  assert.equal(cmd[cmd.indexOf('--app-source') + 1], jailInboundSource)
})

test('the upstream entrypoint matches the pinned Dockerfile contract', () => {
  // deploy/Dockerfile at v0.6.1: ENTRYPOINT ["python3", "backend/docker_entrypoint.py"]
  assert.deepEqual(upstreamEntrypoint, [
    'python3',
    'backend/docker_entrypoint.py',
  ])
})

test('image metadata rejects a changed entrypoint or added CMD', () => {
  assert.doesNotThrow(() =>
    assertUpstreamImageConfig({ entrypoint: upstreamEntrypoint, cmd: null }),
  )
  for (const metadata of [
    null,
    {},
    { entrypoint: ['/bin/sh'] },
    { entrypoint: upstreamEntrypoint, cmd: ['--unsafe'] },
  ]) {
    assert.throws(() => assertUpstreamImageConfig(metadata))
  }
  assert.match(
    read('startos/main.ts'),
    /readFile\('\/media\/startos\/images\/voicestudio\.json'/,
  )
})

test('main.ts runs VoiceStudio only through the jail, after the proxy', () => {
  const main = read('startos/main.ts')
  assert.doesNotMatch(main, /\bsdk\.useEntrypoint\(/, 'no unjailed entrypoint')
  assert.match(main, /exec: \{ command: jailCommand\(\), env \}/)
  assert.match(main, /requires: \['egress-proxy'\]/)
  assert.match(
    main,
    /volume: sdk\.volumes\.egress,\s+subpath: null,\s+mountpoint: egressRunDir,\s+readonly: true/,
  )
  assert.match(
    main,
    /volume: sdk\.volumes\.egress,\s+subpath: null,\s+mountpoint: egressRunDir,\s+readonly: false/,
  )
  assert.equal((main.match(/volume: sdk\.volumes\.models/g) ?? []).length, 1)
  assert.ok(
    !main.includes('egressRunSubpath'),
    'no socket alias in writable models',
  )
})

test('runtime egress socket is excluded from package backups', () => {
  const backup = read('startos/backups.ts')
  assert.match(backup, /sdk\.Backups\.ofVolumes\('main', 'public'\)/)
  assert.ok(!backup.includes("'egress'"))
})

test('the Python proxy policy suite passes', () => {
  const r = spawnSync('python3', ['-I', 'test/egress/test_egress_proxy.py'], {
    encoding: 'utf8',
  })
  assert.equal(r.status, 0, r.stderr)
})

test('the readiness probe script is valid Python', () => {
  const src = proxyProbeCommand()[3]
  const r = spawnSync(
    'python3',
    ['-I', '-c', `import ast,sys; ast.parse(sys.stdin.read())`],
    { input: src, encoding: 'utf8' },
  )
  assert.equal(r.status, 0, r.stderr)
})
