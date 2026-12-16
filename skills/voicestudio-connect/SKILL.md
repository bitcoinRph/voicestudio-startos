---
name: voicestudio-connect
description: Connects to and verifies a VoiceStudio service running on StartOS (health, auth, TLS, MCP config, per-agent voice binding, model readiness, licences). Use before any other VoiceStudio task, or when a call returns 401, 403, a Host rejection, a TLS error, a 409 asr_model_missing, or 403 model_licence_required.
---

# Connect to VoiceStudio on StartOS

Requires `VOICESTUDIO_URL` and `VOICESTUDIO_API_KEY` (see the README conventions). Never print the key.

## 1. Health (no key needed)

```sh
curl -sS --fail-with-body "$VOICESTUDIO_URL/health"
```

## 2. Auth check

```sh
curl -sS --fail-with-body "$VOICESTUDIO_URL/v1/audio/voices" -H "Authorization: Bearer $VOICESTUDIO_API_KEY"
```

| Symptom | Cause and action |
|---|---|
| TLS/certificate error | Trust the StartOS root CA (`--cacert`, `NODE_EXTRA_CA_CERTS`). Never disable verification. |
| 401 `API key required` | Key missing or wrong. Ask the owner to use their retained key. If lost, they must copy a replacement from the masked StartOS "API Key" input before saving, then update clients. The action never returns an installed key. |
| 403 on a POST or guarded GET | Request carried `Origin`/`Referer`/`Sec-Fetch-*`. Remove them; call from a non-browser client. |
| Host rejected (often 4xx, e.g. 421 or 400, mostly on `/mcp/`) | The StartOS package allows exactly the addresses StartOS publishes for VoiceStudio. Use one of them (the "Connect AI Agents" action shows one), not a raw IP or port forward. A domain the owner just added is allowed once the service has restarted. |
| Connection refused/timeout | Service stopped or wrong address; ask the owner. |

## 3. MCP

Endpoint `"$VOICESTUDIO_URL/mcp/"` (keep the trailing slash), Streamable HTTP, header `Authorization: Bearer <key>`. Header `X-OmniVoice-Client-Id: <agent id>` is optional; it selects the per-agent voice. Use the public template from "Connect AI Agents"; the owner replaces its placeholder privately in the client. Never retrieve a key via action output or hand-write keys into committed files. Shapes (docs/mcp.md):

```toml
# Codex ~/.codex/config.toml
[mcp_servers.voicestudio]
url = "https://<host>/mcp/"
http_headers = { "X-OmniVoice-Client-Id" = "codex-cli", "Authorization" = "Bearer <key>" }
```

Hermes: `mcp_servers.voicestudio.url` plus `headers` (same two headers) in `~/.hermes/config.yaml`. Tools that create data: `generate_speech`, `clone_voice`, `design_voice`, `start_dub_prep`. Read-only tools: `describe_voice`, `transcribe`, `list_voices`, `list_personalities`, `list_languages`, `check_health`, `list_engines`, `search_gallery_voices`, `list_projects`, `get_project`, `list_history`, `get_generation`, `list_dub_history`, `list_jobs`, `get_job_status`. There is no translate tool. File arguments (`audio_path`, `ref_audio_path`, `media_path`) are refused unless the server sets `OMNIVOICE_MCP_BASE_PATH`. The StartOS package does not set it. Thus send audio as base64, and use REST for dubbing.

## 4. Per-agent voice

Voice precedence in `generate_speech`: explicit `profile_id`, then the client-id binding, then the default voice. When you omit `language`, the saved language of the voice is used. Bindings are admin REST (the key qualifies):

```sh
curl -sS --fail-with-body "$VOICESTUDIO_URL/api/mcp/bindings" -H "Authorization: Bearer $VOICESTUDIO_API_KEY"
curl -sS --fail-with-body -X PUT "$VOICESTUDIO_URL/api/mcp/bindings" -H "Authorization: Bearer $VOICESTUDIO_API_KEY" \
  -H 'Content-Type: application/json' -d '{"client_id":"codex-cli","label":"Codex","profile_id":"<profile id>"}'   # client_id: 1-128 chars; label, profile_id optional
curl -sS --fail-with-body -X DELETE "$VOICESTUDIO_URL/api/mcp/bindings/codex-cli" -H "Authorization: Bearer $VOICESTUDIO_API_KEY"
```

Bind only with the owner's agreement; prefer a voice with recorded consent.

## 5. Readiness

```sh
curl -sS --fail-with-body "$VOICESTUDIO_URL/models" -H "Authorization: Bearer $VOICESTUDIO_API_KEY"        # .models[]: repo_id, role, installed, incomplete; top level: disk_free_gb
curl -sS --fail-with-body "$VOICESTUDIO_URL/engines/tts" -H "Authorization: Bearer $VOICESTUDIO_API_KEY"   # active, backends[].id/available/reason
```

Report which TTS, ASR, and translation models are `installed:true`. Installing is a large download: ask the owner, then:

```sh
curl -sS --fail-with-body -X POST "$VOICESTUDIO_URL/models/install" -H "Authorization: Bearer $VOICESTUDIO_API_KEY" \
  -H 'Content-Type: application/json' -d '{"repo_id":"<.models[].repo_id from /models>"}'
```

Poll `GET /models/install/status`, then re-read `/models` until `installed:true`. `/models` is cached for 10 s. 400 means an unknown `repo_id`. 429 means a recent failure cooldown; wait. Stop a download with `POST /models/install/cancel` and the same body.

## 6. Licences: owner decision

403 `model_licence_required` means a model licence is unaccepted. The body lists the models in `detail.models`. OmniVoice (`k2-fsa/OmniVoice`) and NLLB (`facebook/nllb-200-distilled-600M`) are marked non-commercial in VoiceStudio's licence registry. Show the owner the terms and ask. Check state with `GET /models/licenses/acceptance/<repo_id>`; read the terms with `GET /models/licenses/details/<repo_id>`. NEVER call `POST /models/licenses/accept` yourself, even though the key technically allows it; do it only if the owner explicitly tells you to accept that named model.
