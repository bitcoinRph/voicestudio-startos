import { setupManifest } from '@start9labs/start-sdk'
import { long, short } from './i18n'

// Upstream's x86_64 image, pinned by index digest. Bump with versions/current.ts.
// It is the CUDA build: it runs on the CPU, and uses an NVIDIA GPU when the
// server has one and StartOS passes it through.
const image =
  'ghcr.io/debpalash/voicestudio:0.6.1@sha256:84ceb32078bc2f6bb74940c8452ad5affcad60ad14985464f3d99bb893046a99'

export const manifest = setupManifest({
  id: 'voicestudio',
  title: 'VoiceStudio',
  license: 'AGPL-3.0-only',
  packageRepo: 'https://github.com/bitcoinRph/voicestudio-startos',
  upstreamRepo: 'https://github.com/debpalash/VoiceStudio',
  marketingUrl: 'https://voicestudio.sh',
  donationUrl: 'https://github.com/sponsors/debpalash',
  description: { short, long },
  // main: voices, projects, dubs, database and store.json (backed up).
  // models: model weights and engine installs (re-downloadable, not backed up).
  // public: credentials.json, read by dependent services.
  // egress: runtime proxy socket, not exposed through a writable app mount.
  volumes: ['main', 'models', 'public', 'egress'],
  images: {
    voicestudio: {
      source: {
        dockerBuild: {
          workdir: '.',
          dockerfile: 'Dockerfile',
          buildArgs: { IMAGE: image },
        },
      },
      arch: ['x86_64'],
      emulateMissing: false,
      nvidiaContainer: true,
    },
  },
  hardwareAcceleration: true,
})
