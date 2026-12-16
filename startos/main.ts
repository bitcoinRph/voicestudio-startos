import { readFile } from 'node:fs/promises'
import {
  assertUpstreamImageConfig,
  egressAssetsDir,
  egressRunDir,
  jailCommand,
  proxyCommand,
  proxyProbeCommand,
} from './egress'
import {
  buildEnvironment,
  decodeAddresses,
  encodeAddresses,
} from './environment'
import { credentialsJson } from './fileModels/credentials.json'
import { storeJson } from './fileModels/store.json'
import { checkHealth } from './health'
import { i18n } from './i18n'
import { sdk } from './sdk'
import { apiPort, configDir, dataDir, mainHostId, modelsDir } from './utils'

export const main = sdk.setupMain(async ({ effects }) => {
  // useEntrypoint() reads the same metadata path in the pinned SDK. Since the
  // jail replaces that SDK helper, refuse unknown upstream startup commands.
  assertUpstreamImageConfig(
    JSON.parse(
      await readFile('/media/startos/images/voicestudio.json', 'utf8'),
    ),
  )
  // Init generates the key on install, so it is only missing if the file was
  // removed by hand. Without it VoiceStudio would serve every LAN client
  // unauthenticated, so refuse to start.
  const apiKey = await credentialsJson.read((c) => c.apiKey).const(effects)
  if (!apiKey)
    throw new Error(i18n('The API key is missing. Run the API Key action.'))

  const analyticsAllowed =
    (await storeJson.read((s) => s.analyticsAllowed).const(effects)) ?? false

  // Every address StartOS publishes for this host. VoiceStudio checks Origin
  // (CSRF, CORS) and Host (DNS-rebinding guard, MCP transport security)
  // against them. The `ui` interface is exported unconditionally in
  // interfaces.ts, so its address list is the binding's.
  const addresses = decodeAddresses(
    await sdk.host
      .getOwn(effects, mainHostId, (host) =>
        encodeAddresses(
          host?.bindings[apiPort]?.interfaces['ui']?.addressInfo.format(
            'url',
          ) ?? [],
        ),
      )
      .const(),
  )

  const env = buildEnvironment({
    apiKey,
    analyticsAllowed,
    addresses,
    osIp: await sdk.getOsIp(effects),
  })

  const subcontainer = sdk.SubContainer.of(
    effects,
    { imageId: 'voicestudio' },
    sdk.Mounts.of()
      .mountVolume({
        volume: sdk.volumes.main,
        subpath: 'data',
        mountpoint: dataDir,
        readonly: false,
      })
      .mountVolume({
        volume: sdk.volumes.main,
        subpath: 'config',
        mountpoint: configDir,
        readonly: false,
      })
      .mountVolume({
        volume: sdk.volumes.models,
        subpath: null,
        mountpoint: modelsDir,
        readonly: false,
      })
      .mountVolume({
        volume: sdk.volumes.egress,
        subpath: null,
        mountpoint: egressRunDir,
        readonly: true,
      })
      .mountAssets({
        subpath: 'egress',
        mountpoint: egressAssetsDir,
        type: 'directory',
      }),
    'voicestudio-sub',
  )

  // The only egress path: an allowlisting proxy in its own subcontainer (own
  // PID namespace), in the service container's network namespace.
  const proxySub = sdk.SubContainer.of(
    effects,
    { imageId: 'voicestudio' },
    sdk.Mounts.of()
      .mountVolume({
        volume: sdk.volumes.egress,
        subpath: null,
        mountpoint: egressRunDir,
        readonly: false,
      })
      .mountAssets({
        subpath: 'egress',
        mountpoint: egressAssetsDir,
        type: 'directory',
      }),
    'egress-proxy-sub',
  )

  return sdk.Daemons.of(effects)
    .addDaemon('egress-proxy', {
      subcontainer: proxySub,
      exec: { command: proxyCommand() },
      ready: {
        display: null,
        fn: () =>
          sdk.healthCheck.runHealthScript(proxyProbeCommand(), proxySub),
      },
      requires: [],
    })
    .addDaemon('primary', {
      subcontainer,
      // netjail.py moves VoiceStudio into a network namespace with loopback
      // only; it refuses to start the app unless that namespace has no route.
      exec: { command: jailCommand(), env },
      ready: {
        display: i18n('VoiceStudio'),
        // The first start creates the database and loads Python; it can take
        // minutes on a slow disk. A failure inside this window shows as
        // "starting"; a startup that upstream reports as failed, or one that
        // outlasts the window, shows as a failure.
        gracePeriod: 300_000,
        fn: (signal) => checkHealth(signal, apiKey),
      },
      requires: ['egress-proxy'],
    })
})
