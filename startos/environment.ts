import { apiPort, bridgeHostname, dataDir, modelsDir } from './utils'

// Origin of the Electron desktop app, which can use this server as its
// remote backend. Setting OMNIVOICE_ALLOWED_ORIGINS replaces upstream's
// default list (backend/core/csrf.py), so it is restated here.
export const desktopOrigin = 'app://voicestudio'

export type PublishedAddress = { origin: string; hostname: string }

/**
 * One stable string for the address set, so a reactive read restarts the
 * service only when the set really changes. Order and duplicates are ignored.
 */
export const encodeAddresses = (urls: readonly PublishedAddress[]): string =>
  [...new Set(urls.map((u) => `${u.origin} ${u.hostname}`))].sort().join(',')

export const decodeAddresses = (encoded: string): PublishedAddress[] =>
  encoded
    ? encoded.split(',').map((pair) => {
        const [origin, hostname] = pair.split(' ')
        return { origin, hostname }
      })
    : []

export type EnvironmentInput = {
  apiKey: string
  analyticsAllowed: boolean
  addresses: readonly PublishedAddress[]
  /** The bridge gateway's IP, for dependents that dial it by address. */
  osIp: string
}

/**
 * The daemon's environment. Pure, so `test/environment.test.ts` can pin the
 * security-relevant values without a StartOS server.
 */
export const buildEnvironment = ({
  apiKey,
  analyticsAllowed,
  addresses,
  osIp,
}: EnvironmentInput): Record<string, string> => {
  const origins = [...new Set(addresses.map((a) => a.origin))]
  const hostnames = [...new Set(addresses.map((a) => a.hostname))]
  // The MCP transport checks Host itself (DNS-rebinding guard). Dependents
  // dial the bridge by name (packages built with SDK 5) or by IP (older ones).
  const mcpHosts = [...new Set([...hostnames, bridgeHostname, osIp])].flatMap(
    (h) => [h, `${h}:*`],
  )

  const env: Record<string, string> = {
    OMNIVOICE_API_KEY: apiKey,
    OMNIVOICE_DATA_DIR: dataDir,
    OMNIVOICE_SERVER_MODE: '1',
    OMNIVOICE_BIND_HOST: '0.0.0.0',
    OMNIVOICE_PORT: String(apiPort),
    OMNIVOICE_ALLOWED_ORIGINS: [desktopOrigin, ...origins].join(','),
    OMNIVOICE_MCP_ALLOWED_HOSTS: mcpHosts.join(','),
    // Disable upstream's automatic official/community endpoint race.
    HF_ENDPOINT: 'https://huggingface.co',
    OMNIVOICE_HF_ENDPOINT_MODE: 'manual',
    // Re-downloadable weights and engine installs live on the `models`
    // volume, which backups skip.
    HF_HOME: `${modelsDir}/huggingface`,
    TORCH_HOME: `${modelsDir}/torch`,
    XDG_CACHE_HOME: `${modelsDir}/cache`,
    OMNIVOICE_ENGINES_DIR: `${modelsDir}/engines`,
    // Engine installs create their virtual environments with uv. An engine
    // that needs another Python than the image's gets a uv-managed one, and
    // its environment links to that interpreter. uv's default location is in
    // the container's own filesystem, which StartOS rebuilds on every start,
    // so each such engine would break at the first restart. The image also
    // points uv's cache at that filesystem; keep both beside the engines.
    UV_PYTHON_INSTALL_DIR: `${modelsDir}/uv/python`,
    UV_CACHE_DIR: `${modelsDir}/cache/uv`,
    // CUDA's JIT cache survives restarts; inert without an NVIDIA GPU.
    CUDA_CACHE_PATH: `${modelsDir}/cache/nv`,
  }
  // Upstream's hard switch: it stops usage analytics and the separately
  // opted-in automatic failure reports, and hides both consent prompts.
  if (!analyticsAllowed) env.OMNIVOICE_ANALYTICS_DISABLED = '1'
  return env
}
