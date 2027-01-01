import { apiPort } from './utils'

// Egress policy, enforced by the package rather than by VoiceStudio settings.
//
// VoiceStudio runs inside a network namespace that has only loopback
// (assets/egress/netjail.py). Its one way out is an allowlisting CONNECT
// proxy in a separate subcontainer (assets/egress/egress_proxy.py).
// HF_ENDPOINT, saved Settings and the setup wizard cannot widen the route:
// direct sockets have no route and non-allowlisted CONNECT names are refused.
// The TLS SNI must also match the CONNECT host. This is a host-routing guard,
// not proof of encrypted HTTP Host headers or content provenance.

/** Where `assets/egress` is mounted, read-only, in both subcontainers. */
export const egressAssetsDir = '/opt/startos-egress'

/** Non-backed-up egress volume holding the proxy socket. */
export const egressRunDir = '/run/voicestudio-egress'
export const egressSocket = `${egressRunDir}/proxy.sock`

/** Loopback port, inside the jail, that relays to the proxy socket. */
export const jailProxyPort = 3128

/**
 * Source address of relayed inbound connections. Never 127.0.0.1: VoiceStudio
 * exempts exactly "127.0.0.1", "::1" and "localhost" from its API key.
 */
export const jailInboundSource = '127.0.0.2'

/**
 * DNS suffixes the proxy admits (label boundary). Hugging Face's own
 * domains: huggingface.co, and hf.co for its CDN and Xet storage
 * (us.aws.cdn.hf.co, cas-server.xethub.hf.co, ...). Nothing else. Names under
 * those suffixes that other companies serve, or that forward requests to
 * other inference providers (discuss., status., router.), are refused by name
 * in assets/egress/egress_proxy.py.
 */
export const egressAllowlist = ['huggingface.co', 'hf.co'] as const

/** Upstream image ENTRYPOINT (deploy/Dockerfile at the pinned tag) and WORKDIR. */
export const upstreamEntrypoint = ['python3', 'backend/docker_entrypoint.py']
export const upstreamWorkdir = '/app'

/** The SDK reads this exact image metadata path for useEntrypoint(). */
export const assertUpstreamImageConfig = (metadata: unknown): void => {
  if (!metadata || typeof metadata !== 'object')
    throw new Error('VoiceStudio image configuration is missing')
  const config = metadata as { entrypoint?: unknown; cmd?: unknown }
  const entrypoint = config.entrypoint
  if (
    !Array.isArray(entrypoint) ||
    entrypoint.length !== upstreamEntrypoint.length ||
    !entrypoint.every((item, i) => item === upstreamEntrypoint[i])
  )
    throw new Error('VoiceStudio image entrypoint changed; refusing to start')
  if (
    config.cmd != null &&
    (!Array.isArray(config.cmd) || config.cmd.length !== 0)
  )
    throw new Error('VoiceStudio image command changed; refusing to start')
}

export const proxyCommand = (): [string, ...string[]] => [
  'python3',
  '-I',
  `${egressAssetsDir}/egress_proxy.py`,
  '--socket',
  egressSocket,
  ...egressAllowlist.flatMap((s) => ['--allow', s]),
]

export const jailCommand = (): [string, ...string[]] => [
  'python3',
  '-I',
  `${egressAssetsDir}/netjail.py`,
  '--listen',
  `0.0.0.0:${apiPort}`,
  '--app-port',
  String(apiPort),
  '--app-source',
  jailInboundSource,
  '--proxy-socket',
  egressSocket,
  '--proxy-port',
  String(jailProxyPort),
  '--cwd',
  upstreamWorkdir,
  '--',
  ...upstreamEntrypoint,
]

/** Exits 0 only if the proxy answers on its socket and refuses a non-allowlisted name. */
export const proxyProbeCommand = (): [string, ...string[]] => [
  'python3',
  '-I',
  '-c',
  [
    'import socket,sys',
    's=socket.socket(socket.AF_UNIX)',
    's.settimeout(5)',
    `s.connect(${JSON.stringify(egressSocket)})`,
    "s.sendall(b'CONNECT denied.invalid:443 HTTP/1.1\\r\\n\\r\\n')",
    "sys.exit(0 if s.recv(64).startswith(b'HTTP/1.1 403') else 1)",
  ].join('\n'),
]
