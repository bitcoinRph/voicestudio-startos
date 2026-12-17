import { T } from '@start9labs/start-sdk'
import { i18n } from './i18n'
import { apiPort } from './utils'

type HealthBody = {
  status?: unknown
  label?: unknown
  device?: unknown
  engine?: unknown
  version?: unknown
}
type ProgressBody = { status?: unknown; error?: unknown }

const text = (value: unknown): string | null =>
  typeof value === 'string' && value.trim() ? value.trim() : null

/**
 * Turn upstream's `/health` answer into a StartOS health result. Pure, so
 * `test/health.test.ts` covers every branch.
 *
 * Upstream answers 503 `{ status: 'starting', label }` while its deferred
 * startup runs, then 200 `{ status: 'ok', device, engine, version }`. A check
 * that accepts any HTTP response reports "ready" for the whole 503 phase.
 */
export const interpretHealth = (
  httpStatus: number,
  body: HealthBody | null,
  progress: ProgressBody | null,
): T.NamedHealthCheckResultKindInput => {
  if (httpStatus === 200 && body?.status === 'ok') {
    const details = [text(body.version), text(body.device), text(body.engine)]
      .filter((d) => d !== null)
      .join(' · ')
    return {
      result: 'success',
      message: details
        ? `${i18n('VoiceStudio is ready')} (${details})`
        : i18n('VoiceStudio is ready'),
    }
  }
  if (progress?.status === 'failed') {
    const error =
      progress.error && typeof progress.error === 'object'
        ? (progress.error as { message?: unknown; step?: unknown })
        : null
    const reason = text(error?.message) ?? text(error?.step)
    return {
      result: 'failure',
      message: reason
        ? `${i18n('VoiceStudio failed to start')}: ${reason}`
        : i18n('VoiceStudio failed to start'),
    }
  }
  if (httpStatus === 503 && body?.status === 'starting') {
    const label = text(body.label)
    return {
      result: 'starting',
      message: label
        ? `${i18n('VoiceStudio is starting')}: ${label}`
        : i18n('VoiceStudio is starting'),
    }
  }
  return { result: 'failure', message: i18n('VoiceStudio is not responding') }
}

const base = `http://127.0.0.1:${apiPort}`

const getJson = async <B>(
  path: string,
  signal: AbortSignal,
  apiKey?: string,
): Promise<{ status: number; body: B | null }> => {
  const response = await fetch(`${base}${path}`, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(5_000)]),
    ...(apiKey ? { headers: { Authorization: `Bearer ${apiKey}` } } : {}),
  })
  const body = (await response.json().catch(() => null)) as B | null
  return { status: response.status, body }
}

/**
 * The daemon's `ready` check reaches upstream through the jail's inbound relay
 * as 127.0.0.2. `/health` is public, but `/startup/progress` requires the same
 * API key as every other non-loopback caller. Never include it in a result.
 */
export const checkHealth = async (
  signal: AbortSignal,
  apiKey: string,
): Promise<T.NamedHealthCheckResultKindInput> => {
  try {
    const health = await getJson<HealthBody>('/health', signal)
    if (health.status === 200) return interpretHealth(200, health.body, null)
    // `/startup/progress` tells "still starting" from "startup failed".
    const progress = await getJson<ProgressBody>(
      '/startup/progress',
      signal,
      apiKey,
    ).catch(() => null)
    return interpretHealth(health.status, health.body, progress?.body ?? null)
  } catch {
    return interpretHealth(0, null, null)
  }
}
