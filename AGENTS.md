# AGENTS.md

This is the StartOS service package for VoiceStudio. It builds a `.s9pk` from upstream's published images. It holds no VoiceStudio source: upstream is <https://github.com/debpalash/VoiceStudio>.

Develop it inside a StartOS packaging workspace (`start-cli s9pk init-workspace` in a parent directory). The full guide is at <https://docs.start9.com/packaging>; start every task at its recipe index.

Keep `README.md` (technical reference for an AI support or administering agent) and `instructions.md` (end-user docs) in sync with your changes. Record what you verified in commit messages and PR bodies, not in new files.

## This repo

- **This branch holds only the package.** GitHub still lists the repository as a fork of upstream VoiceStudio, and its `main` branch is a copy of upstream. Do not merge `main` into this branch or this branch into `main`: they share no files. Read upstream's source at the pinned release tag when you need it.
- **Commits carry only the owner's git identity.** No agent co-author trailers, "Generated with" lines or session links in commits, PR bodies or comments.
- **The image is upstream's plus one layer.** `Dockerfile` takes the pinned tag as a build arg and adds PocketTTS: the two hash-pinned wheels in `image/requirements-pockettts.txt`, installed with `--no-deps`, checked by `image/check_pockettts.py`. That layer exists because a CPU-only server has no other way to get a fast engine (upstream's installer is desktop-only and the jail blocks PyPI). It replaces nothing upstream installed. Do not add layers to fix app behaviour or to change an upstream file; set environment variables in `startos/main.ts` or fix it upstream. Package-level egress isolation is separate: `assets/egress/netjail.py` runs the unchanged app entrypoint in a loopback-only network namespace, and `egress_proxy.py` is the only route out. Do not replace this with launcher environment settings, which cannot block raw socket probes or saved mirror overrides. Preserve the fail-closed behavior and test on native StartOS before claiming installation safety.
- **VoiceStudio enforces auth itself.** Do not add `addSsl.auth` to the binding: the Web UI logs in with the API key and a proxy challenge would block it. Keep `OMNIVOICE_API_KEY` set; without it every LAN client is unauthenticated.
- **The host checks need the published addresses.** `OMNIVOICE_ALLOWED_ORIGINS` and `OMNIVOICE_MCP_ALLOWED_HOSTS` come from the host's address list. A new interface that serves browser or MCP traffic on another port needs the same treatment.
- **`utils.ts` constants and `public/credentials.json` are a contract** with dependents (HyperFrames). Changing `mainHostId`, `apiPort`, the volume name or the file shape breaks them; raise their `versionRange` if you must.
- **`models` is deliberately not backed up.** Put nothing there that cannot be downloaded again.
- **The container's filesystem does not survive a restart.** A path the app writes and must keep needs a mount or an environment variable that moves it onto a volume (`startos/environment.ts`). Upstream's Docker users keep such paths across restarts, so upstream does not treat them as lost.
- **Do not make proxied requests look local.** No `FORWARDED_ALLOW_IPS`, no `OMNIVOICE_TRUST_HOST_LOOPBACK`: VoiceStudio never asks a loopback caller for the key.
- **`/health` answers 503 while VoiceStudio starts.** Keep `startos/health.ts`; `checkWebUrl` without `accept` reports ready for any HTTP answer.
- **Logic lives in pure functions with tests.** `startos/environment.ts` and `startos/health.ts` are covered by `test/`; run `npm run check && npm test` before you push. The Python parts have their own suites: `python3 -I -m unittest discover -s test/egress -p 'test_*.py'` and the same with `-s test/image`.
- **Do not pin the speech engine in the environment.** `OMNIVOICE_TTS_BACKEND` overrides the owner's choice in the Web UI. Clients that want PocketTTS for one request send `engine=pockettts`.
- **Agent skills** live in `skills/`. They document VoiceStudio's API as an agent reaches it through StartOS. Re-check them against the running version's `/openapi.json` when you bump upstream.
- **x86_64 only, CPU first.** The owner's server has no GPU. The CUDA image runs on the CPU and uses an NVIDIA GPU if one is added. Upstream's ROCm and arm64 images are not built.
- **Build in CI.** The image is about 5.5 GB compressed; `.github/workflows/build.yml` builds it.
