import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { manifest } from '../startos'

// The tests run from the package directory (see package.json).
const read = (path: string) => readFileSync(path, 'utf8')
const image =
  /ghcr\.io\/debpalash\/voicestudio:([0-9][^@\s'"]*)@sha256:[0-9a-f]{64}/

test('the image is pinned by release tag and digest, the same in both places', () => {
  const inManifest = read('startos/manifest/index.ts').match(image)
  const inDockerfile = read('Dockerfile').match(image)
  assert.ok(inManifest, 'manifest pin')
  assert.ok(inDockerfile, 'Dockerfile pin')
  assert.equal(inDockerfile[0], inManifest[0])
})

test('the package version is the pinned upstream release', () => {
  const tag = read('startos/manifest/index.ts').match(image)?.[1]
  assert.equal(manifest.version.split(':')[0], tag)
})

test('the built manifest keeps the contract dependents rely on', () => {
  assert.equal(manifest.version, '0.6.1:2')
  assert.equal(manifest.id, 'voicestudio')
  assert.deepEqual([...manifest.volumes].sort(), [
    'egress',
    'main',
    'models',
    'public',
  ])
  assert.deepEqual(manifest.images.voicestudio.arch, ['x86_64'])
})

test('every string has every translation', async () => {
  const { default: dict } = await import('../startos/i18n/dictionaries/default')
  const { default: translations } =
    await import('../startos/i18n/dictionaries/translations')
  const ids = Object.values(dict).sort((a, b) => a - b)
  assert.deepEqual(ids, [...ids.keys()], 'ids are 0..n without gaps')
  for (const [lang, entries] of Object.entries(translations))
    assert.deepEqual(
      Object.keys(entries)
        .map(Number)
        .sort((a, b) => a - b),
      ids,
      lang,
    )
})
