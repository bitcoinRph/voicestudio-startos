<p align="center"><img src="icon.svg" alt="VoiceStudio" width="21%"></p>

# VoiceStudio on StartOS

Technical reference for the StartOS package of [VoiceStudio](https://github.com/debpalash/VoiceStudio). End-user steps are in [instructions.md](instructions.md).

## Table of Contents

- [Image and Container Runtime](#image-and-container-runtime)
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
| x86_64 | `ghcr.io/debpalash/voicestudio:<version>` (upstream's CUDA build)         |

- Upstream's image is used unchanged, pinned by release tag and index digest in `startos/manifest/index.ts` and passed to `Dockerfile` as the `IMAGE` build arg. Current pin: `0.6.1`, the same digest as upstream's `:stable`.
- Built with `@start9labs/start-sdk` 5.0.1. The package requires StartOS 0.4.3 or later.
- It runs on the CPU. With `hardwareAcceleration: true` and `nvidiaContainer: true`, it uses an NVIDIA GPU when the server has one and StartOS passes it through.
- Entrypoint: upstream's (`python3 backend/docker_entrypoint.py`, which execs uvicorn on `0.0.0.0:3900`). Runs as root, as upstream does.
- Only x86_64 is built. Upstream's aarch64 image is an NVIDIA-only build, and its ROCm image targets AMD GPUs; add them back as variants if a server needs them.

## Volume and Data Layout

| Volume   | Mount point           | Contents                                                                                     | Backed up |
| -------- | --------------------- | -------------------------------------------------------------------------------------------- | --------- |
| `main`   | `/app/omnivoice_data` (subpath `data`) | `OMNIVOICE_DATA_DIR`: SQLite DB, voices, outputs, dub jobs, settings          | yes       |
| `main`   | `/root/.config/omnivoice` (subpath `config`) | Upstream's `env` file: settings it applies at the next start (models directory, Hugging Face mirror) | yes |
| `main`   | not mounted (root)    | `store.json`                                                                                 | yes       |
| `models` | `/models`             | `huggingface/` (`HF_HOME`, incl. HF token), `engines/` (`OMNIVOICE_ENGINES_DIR`), `uv/python/` (`UV_PYTHON_INSTALL_DIR`: the interpreters engine environments link to), `torch/`, `cache/` (`XDG_CACHE_HOME`, `UV_CACHE_DIR`, CUDA JIT cache) | no |
| `public` | not mounted           | `credentials.json`, read by dependent services                                               | yes       |

The container's own filesystem is rebuilt on every start. Every path that must survive a restart is on one of these mounts; `test/environment.test.ts` pins that.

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

The StartOS proxy connects to the container from the bridge, so VoiceStudio sees every remote client as a non-loopback caller and asks for the key. The package does not set `FORWARDED_ALLOW_IPS` or `OMNIVOICE_TRUST_HOST_LOOPBACK`: either one could let a proxied request count as local. VoiceStudio reads the proxy's `X-Forwarded-Proto: https` only to mark its session cookie `Secure`.

Outbound: VoiceStudio downloads models from Hugging Face, ffmpeg helpers and engine packages when the owner installs them, plus the update and gallery calls upstream documents. Dubbing translation defaults to Google unless the caller chooses a local provider (Argos, NLLB).

### Domain-policy limitation: installation blocker

The package sets the official Hugging Face endpoint and disables automatic mirror selection. **This is not an egress/domain ban.** Upstream v0.6.1 still probes `hf-mirror.com` in `backend/api/routers/setup/wizard.py` when the official endpoint is unreachable, even in manual mode. `backend/core/user_env.py` can override `HF_ENDPOINT` from saved settings, and `PUT /hf-mirror` can choose a different endpoint during the session. The unchanged upstream image therefore cannot guarantee zero traffic to excluded platforms. Do not install or start this build on a server that prohibits those domains until upstream provides an enforced policy or separately approved network egress enforcement is verified. Disabling automatic selection alone does not satisfy that policy. No model download, licence acceptance, or live-server validation is implied by the package tests.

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
- Some model weights are licensed for non-commercial use only (VoiceStudio shows and records the licence per model). The owner decides; the package accepts nothing on their behalf.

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
agent_skills: skills/
```
