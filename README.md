<p align="center"><img src="icon.svg" alt="VoiceStudio" width="21%"></p>

# VoiceStudio on StartOS

Technical reference for the StartOS package of [VoiceStudio](https://github.com/debpalash/VoiceStudio). End-user steps are in [instructions.md](instructions.md).

## Table of Contents

- [Image and Container Runtime](#image-and-container-runtime)
- [Speech Engines on a CPU](#speech-engines-on-a-cpu)
- [Volume and Data Layout](#volume-and-data-layout)
- [File Models](#file-models)
- [Dependencies](#dependencies)
- [Network Access and Interfaces](#network-access-and-interfaces)
- [Installation and First-Run Flow](#installation-and-first-run-flow)
- [Actions](#actions)
- [Tasks](#tasks)
- [Health Checks](#health-checks)
- [Backups and Restore](#backups-and-restore)
- [Limitations and Differences](#limitations-and-differences)
- [Quick Reference for AI Consumers](#quick-reference-for-ai-consumers)

## Image and Container Runtime

| Arch   | Image                                                                     |
| ------ | ------------------------------------------------------------------------- |
| x86_64 | `ghcr.io/debpalash/voicestudio:<version>` (upstream's CUDA build) plus the PocketTTS layer |

- Upstream's image is pinned by release tag and index digest in `startos/manifest/index.ts` and passed to `Dockerfile` as the `IMAGE` build arg. Current pin: `0.6.1`, the same digest as upstream's `:stable`.
- `Dockerfile` adds one layer: the two wheels in `image/requirements-pockettts.txt` (`pocket-tts` and `beartype`), installed with `--no-deps --require-hashes`. The versions and hashes are the ones upstream's `uv.lock` resolves for its `pockettts` extra. Nothing upstream installed is replaced and no app file is changed. `image/check_pockettts.py` runs in the same layer and fails the build if the image does not hold every requirement PocketTTS declares.
- Built with `@start9labs/start-sdk` 5.0.1. The package requires StartOS 0.4.3 or later.
- It runs on the CPU. With `hardwareAcceleration: true` and `nvidiaContainer: true`, it uses an NVIDIA GPU when the server has one and StartOS passes it through.
- The package runs `assets/egress/netjail.py` before the unchanged upstream entrypoint (`python3 backend/docker_entrypoint.py`). It binds the inbound port, puts the app in a loopback-only network namespace, drops escape capabilities, and refuses to start if the jail cannot be made. A separate package daemon proxies only allowed Hugging Face HTTPS traffic. Both run from the same image; no app source is changed.
- Only x86_64 is built. Upstream's aarch64 image is an NVIDIA-only build, and its ROCm image targets AMD GPUs; add them back as variants if a server needs them.

## Speech Engines on a CPU

The server this package targets has no GPU. Two engines in the image can clone a voice there:

| Engine (`engine` id) | CPU time per second of speech | RAM in use | Languages | Weights licence | Needs |
| -------------------- | ----------------------------- | ---------- | --------- | --------------- | ----- |
| PocketTTS (`pockettts`) | about 0.6–0.7 s | about 2.7 GB (app and engine process) | en, fr, de, pt, it, es | CC-BY-4.0 (commercial use allowed) | licence accepted in the Web UI; a Hugging Face token only for cloning |
| OmniVoice (`omnivoice`, upstream's default) | about 4.7 s at 16 steps | about 4 GB | 600+ | non-commercial (VoiceStudio's licence registry) | weights download (2.4 GB) and licence accepted in the Web UI |

The times were measured on 4 vCPUs (Xeon, 2.3 GHz) with about 30 seconds of speech. PocketTTS was also measured through this version's real backend (`POST /generate`: 11.8 s of speech in 8.4 s; the first call, which downloads the model, took 16.6 s). They were **not** measured on a StartOS server; a slower CPU takes longer.

- PocketTTS runs as a child process of the app (upstream's sidecar protocol), so it is inside the egress jail. It downloads only from Hugging Face (`kyutai/pocket-tts-without-voice-cloning`, `kyutai/tts-voices`, and for cloning the gated `kyutai/pocket-tts`), into `HF_HOME` on the `models` volume.
- Without a reference clip it speaks a built-in voice (one per language) and needs no Hugging Face account. With a voice profile it clones, which needs the gated weights: the owner accepts the access agreement at `huggingface.co/kyutai/pocket-tts` and saves a Hugging Face token in the Web UI. Without them the request fails with upstream's message that names both steps.
- PocketTTS does not do Voice Design. A language outside its six fails with a clear error; it does not fall back to English.
- Until the owner accepts the PocketTTS licence in the Web UI (Model Catalogue), `GET /engines/tts` lists it with `available: false` and every request that names it answers 400. The package accepts no licence.
- Engine choice: the owner selects the engine in the Web UI (stored in `prefs.json` on `main`), or a client sends `engine=pockettts` on `POST /generate` for one request. The package does not set `OMNIVOICE_TTS_BACKEND`: an environment pin would override the Web UI.

## Volume and Data Layout

| Volume   | Mount point           | Contents                                                                                     | Backed up |
| -------- | --------------------- | -------------------------------------------------------------------------------------------- | --------- |
| `main`   | `/app/omnivoice_data` (subpath `data`) | `OMNIVOICE_DATA_DIR`: SQLite DB, voices, outputs, dub jobs, settings          | yes       |
| `main`   | `/root/.config/omnivoice` (subpath `config`) | Upstream's `env` file: settings it applies at the next start (models directory, Hugging Face mirror) | yes |
| `main`   | not mounted (root)    | `store.json`                                                                                 | yes       |
| `models` | `/models`             | `huggingface/` (`HF_HOME`, incl. HF token), `engines/` (`OMNIVOICE_ENGINES_DIR`), `uv/python/` (`UV_PYTHON_INSTALL_DIR`: the interpreters engine environments link to), `torch/`, `cache/` (`XDG_CACHE_HOME`, `UV_CACHE_DIR`, CUDA JIT cache) | no |
| `public` | not mounted           | `credentials.json`, read by dependent services                                               | yes       |
| `egress` | `/run/voicestudio-egress` (read-only in app, writable in proxy) | runtime proxy Unix socket | no |

The egress socket is not exposed through the app's writable `models` mount. The container's own filesystem is rebuilt on every start. Paths that must survive are on mounted volumes; `test/environment.test.ts` pins them.

## File Models

| File               | Volume   | Shape                                 | Purpose                                                          |
| ------------------ | -------- | ------------------------------------- | ---------------------------------------------------------------- |
| `store.json`       | `main`   | `{ analyticsAllowed: boolean }`        | StartOS-level setting; default `false`                           |
| `credentials.json` | `public` | `{ apiKey?: string }`                 | `OMNIVOICE_API_KEY`; generated in init, read by dependents       |

## Dependencies

None. VoiceStudio is a dependency of other packages: HyperFrames declares it optionally.

**Contract for dependents** (stable; keep it compatible):

- package id `voicestudio`, host id `main`, internal port `3900`, plain HTTP on the bridge.
- Resolve `sdk.host.getBridgeAddress(effects, { packageId: 'voicestudio', hostId: 'main', internalPort: 3900 })`. The MCP endpoint accepts the bridge by name (`startos.internal`, SDK 5) and by IP.
- Mount volume `public` read-only and read `credentials.json` → `apiKey`. Send `Authorization: Bearer <apiKey>` on every request. Re-read it after a 401: the key can be rotated.
- Minimum version that publishes the key: `0.5.7:0`. Minimum version that accepts `startos.internal` on the MCP endpoint: `0.6.1:0`.
- Send no `Origin`, `Sec-Fetch-Site` or `Referer` header; VoiceStudio's cross-site guard rejects them on some GET routes.

## Network Access and Interfaces

One host (`main`) bound to port 3900 with StartOS TLS. No proxy auth: VoiceStudio enforces `OMNIVOICE_API_KEY` itself on every non-loopback HTTP and WebSocket request (browser UI exchanges it for an 8-hour session cookie).

| Interface   | id    | Type | Path    | Notes                                                    |
| ----------- | ----- | ---- | ------- | -------------------------------------------------------- |
| Web UI      | `ui`  | ui   | `/`     | Login with the API key                                   |
| REST API    | `api` | api  | `/`     | Native API; OpenAI-compatible under `/v1`                 |
| MCP Server  | `mcp` | api  | `/mcp/` | Streamable HTTP; Bearer key; `X-OmniVoice-Client-Id` optional |

Environment set by `startos/main.ts`:

| Variable                         | Value                                                                  |
| -------------------------------- | ---------------------------------------------------------------------- |
| `OMNIVOICE_API_KEY`              | from `credentials.json`                                                |
| `OMNIVOICE_SERVER_MODE`          | `1`                                                                    |
| `HF_ENDPOINT`                    | `https://huggingface.co` (official endpoint default) |
| `OMNIVOICE_HF_ENDPOINT_MODE`      | `manual` (disables upstream automatic endpoint racing) |
| `OMNIVOICE_ALLOWED_ORIGINS`      | `app://voicestudio` + the origin of every address StartOS publishes    |
| `OMNIVOICE_MCP_ALLOWED_HOSTS`    | every published hostname, `startos.internal` and the OS bridge IP, each as `h` and `h:*` |
| `OMNIVOICE_DATA_DIR`, `HF_HOME`, `TORCH_HOME`, `XDG_CACHE_HOME`, `OMNIVOICE_ENGINES_DIR`, `UV_PYTHON_INSTALL_DIR`, `UV_CACHE_DIR`, `CUDA_CACHE_PATH` | see volume table |
| `OMNIVOICE_ANALYTICS_DISABLED`   | `1` unless **Usage Analytics** is on. Upstream's hard switch for usage analytics and automatic failure reports |

`startos/environment.ts` builds this environment as a pure function. The address list is read with `.const()`, so adding or removing a domain or Tor address restarts VoiceStudio once.

The StartOS proxy connects to the package listener from the bridge. The jail relays that traffic to the app from `127.0.0.2`, which VoiceStudio does **not** exempt from its API-key check. The original client IP is not preserved. Do not set `FORWARDED_ALLOW_IPS` or `OMNIVOICE_TRUST_HOST_LOOPBACK`. The relay does not time a request: VoiceStudio answers a synchronous call (`/generate`, `/v1/audio/transcriptions`, `/dub/translate`, `/dub/download`) only when the work is done, which takes minutes on a CPU. TCP keepalive drops a client that has gone away (about two minutes), a peer that stops reading is dropped after 300 s, and a connection silent both ways is closed after four hours. Outbound tunnels keep the 300 s idle limit. On a kernel without IPv6 the jail accepts the missing IPv6 tables only if IPv6 sockets cannot be made. VoiceStudio uses `X-Forwarded-Proto: https` only to mark its session cookie `Secure`.

### Outbound domain policy

VoiceStudio runs in a separate network namespace with no outbound route (loopback only, except any down and unaddressed kernel tunnel devices). If the namespace or capability drop fails, the app does not start. Its only egress path is a Unix socket to a separate allowlisting proxy daemon. The proxy accepts HTTPS `CONNECT` to `huggingface.co` or `hf.co` and their subdomains on port 443, rejects all other CONNECT names, methods, ports and IP literals **before DNS**, rejects private resolved addresses, and requires the TLS server name to match the CONNECT name. Raw socket probes, saved endpoint settings, redirects to other hosts and direct bypass attempts have no route. The package's defaults still point to official Hugging Face, but the jail and proxy—not those defaults—enforce this routing boundary.

The jail process keeps the service container's sockets, so it makes itself non-dumpable before starting the app: the app runs as the same user, and without that it could take those sockets with `pidfd_getfd` and reach the network directly (`test/egress/fd_theft.py` proves it cannot). The app also gets `PR_SET_PDEATHSIG`, so a killed launcher cannot leave a second VoiceStudio on the same database. The proxy daemon gives up every capability, no-new-privileges and the dumpable flag at startup; it needs none of them to resolve names and connect.

Names under the allowed suffixes that other companies operate, or that forward requests elsewhere, are refused by name: `discuss.huggingface.co` (Discourse hosting), `status.huggingface.co` (status hosting) and `router.huggingface.co`, which forwards inference to third-party providers. A tunnel is only timed out when it is quiet in **both** directions, so a long download or stream is not cut; policy refusals never wait for a tunnel slot, so the readiness probe cannot be starved by parallel downloads.

The restriction has costs: upstream's setup wizard may warn that the network is offline because its raw TCP probe cannot use a proxy. Downloads via the Hugging Face client can work despite that warning. Optional engine installation from PyPI, GitHub or PyTorch; cloud LLM and translation providers; dubbing from arbitrary URLs; and other remote features do not work unless their hosts are explicitly reviewed and added in a later package revision. **This is not a content-provenance guarantee:** the proxy cannot inspect encrypted HTTP Host headers or files from allowed Hugging Face/CDN hosts. A model from any organization hosted there remains reachable, and shared CDN infrastructure has residual domain-fronting risk. This change has passed local namespace and policy tests, **not** a native StartOS install/upgrade and end-to-end model test; do not publish or install this candidate on a restricted server until that acceptance is complete.

**Threat model.** This boundary stops the application's own network choices: saved endpoint settings, mirror quick-picks, raw socket probes, redirects and user-supplied download URLs. It is **not** a sandbox against arbitrary code execution inside VoiceStudio. The app runs as root in its subcontainer and can write that container's filesystem, including the Python runtime, `.pth` files and `/etc/ld.so.preload` the launcher loads. Code that rewrote them and then let the process exit would be restarted by StartOS from the rewritten files, outside the jail. Digest pinning the image does not cover that: an exploited bug in the app, or anything an API-key holder can make it run, is enough. So treat the app as capable of escaping if it is compromised, keep its API key and its exposed interfaces as the real trust boundary, and do not rely on this package to contain a compromised VoiceStudio. Closing it needs the app to run as a non-root user with no capabilities, or a launcher that does not read anything the app can write; both are open work (`UPDATING.md`). Record `kernel.yama.ptrace_scope` and the AppArmor profile during native QA.

## Installation and First-Run Flow

1. Init generates a 40-character key into `credentials.json` and seeds `store.json`.
2. The daemon starts. `/health` answers 503 with the startup step until upstream's deferred startup ends, then 200.
3. In the trusted StartOS UI, the owner opens **API Key**, copies the proposed key from its masked input (or supplies a strong key), then saves it. Saving replaces the bootstrap key and restarts VoiceStudio. Opening/cancelling the form changes nothing. No installed key is read or prefilled, and no key is returned in the action result.
4. The owner logs in to the Web UI with the copied key and completes first-run setup (model download, licence acceptance, optional Hugging Face token). The package accepts no licence.

## Actions

| Action             | id               | Input                    | Result                                                                     |
| ------------------ | ---------------- | ------------------------ | -------------------------------------------------------------------------- |
| API Key            | `api-key`        | required masked `apiKey` text, generated default/button | Persists the submitted key; confirmation only (`result: null`) |
| Connect AI Agents  | `connect-agents` | none                     | MCP URL, `/v1` base URL, configs for Claude Code, Codex, Hermes Agent, OpenClaw (public templates with `YOUR_VOICESTUDIO_API_KEY` placeholders only) |
| Usage Analytics    | `analytics`      | `analyticsAllowed` toggle | Writes `store.json`; restarts the service                                  |

The `api-key` action contract changes in **0.6.1:1**: `{ rotate: boolean }` is no longer accepted, and action results never return keys. Automation must not scrape actions for credentials. Existing installed keys remain unchanged on upgrade/init and when the input form is opened or cancelled. If the owner retained the current key, it still works; if not, copy and save a replacement in the trusted UI. A custom replacement must be 32–128 ASCII letters/digits/underscores/hyphens. Updating external clients is required after rotation; same-server dependents re-read the unchanged `public/credentials.json` contract on restart. Treat input submissions as secret-bearing; do not run or log this action via a CLI/agent.

## Tasks

None. The key is generated, so nothing blocks the first start.

## Health Checks

| Check        | Method                                         | Grace period |
| ------------ | ---------------------------------------------- | ------------ |
| VoiceStudio  | `GET http://127.0.0.1:3900/health` (loopback); on a non-200 answer also `GET /startup/progress` | 5 minutes    |

`startos/health.ts` maps the answers: 200 `status: ok` is ready (the message names the version, device and engine); 503 `status: starting` is starting (the message names the step); a startup that `/startup/progress` reports as `failed` is a failure with upstream's reason; anything else is a failure.

## Backups and Restore

`main` and `public` are backed up. `models` is not; after a restore, weights and engine installs download again on first use, and a Hugging Face token stored in the app must be entered again.

## Limitations and Differences

- Desktop-only features (native file pickers, global shortcuts, desktop runtime management, sidecar engine installs that upstream marks desktop-only) are unavailable, as in upstream's Docker image.
- The API key is upstream's single root credential; dependents receive the same key. There is no consumption-only key.
- MCP `audio_url` (files mode) points at `127.0.0.1`; the package keeps upstream's default `resources` output mode. Remote agents should download `GET /audio/<audio_id>.wav` from the REST interface.
- Some model weights are licensed for non-commercial use only (VoiceStudio shows and records the licence per model): OmniVoice and NLLB among them. PocketTTS's weights are CC-BY-4.0. The owner decides; the package accepts nothing on their behalf.
- Upstream's other optional engines are not in the image. Their in-app installers are desktop-only, and the egress jail blocks PyPI and GitHub.

## Quick Reference for AI Consumers

```yaml
package_id: voicestudio
upstream: https://github.com/debpalash/VoiceStudio
arch: [x86_64]   # CPU; NVIDIA GPU used when present
host_id: main
internal_port: 3900
interfaces: { ui: /, api: /, openai_compatible: /v1, mcp: /mcp/ }
auth: "Authorization: Bearer <apiKey>"   # owner copies masked action INPUT; dependents read public/credentials.json
volumes: { main: backed-up, public: backed-up, models: not-backed-up }
actions: [api-key, connect-agents, analytics]
health: GET /health   # 503 {status: starting} until ready, then 200 {status: ok}
requires: { startos: ">=0.4.3", sdk: "5.0.1" }
upstream_version: 0.6.1
cpu_speech_engine: pockettts   # built in; owner accepts its licence in the Web UI; `engine=pockettts` on POST /generate
agent_skills: skills/
```
