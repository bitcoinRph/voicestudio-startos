import { apiPort } from './utils'

// Egress policy, enforced by the package rather than by VoiceStudio settings.
//
// VoiceStudio runs inside a network namespace that has only loopback
// (assets/egress/netjail.py). Its one way out is an allowlisting CONNECT
// proxy in a separate subcontainer (assets/egress/egress_proxy.py). Neither
// HF_ENDPOINT, the Settings mirror, nor the setup wizard can widen that: a
// request to any other host is refused by name or has no route at all.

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
 * (us.aws.cdn.hf.co, cas-server.xethub.hf.co, ...). Nothing else.
 */
export const egressAllowlist = ['huggingface.co', 'hf.co'] as const

/** Upstream image ENTRYPOINT (deploy/Dockerfile at the pinned tag) and WORKDIR. */
export const upstreamEntrypoint = ['python3', 'backend/docker_entrypoint.py']
export const upstreamWorkdir = '/app'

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
  `[::]:${apiPort}`,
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
