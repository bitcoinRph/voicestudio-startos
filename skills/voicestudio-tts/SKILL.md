---
name: voicestudio-tts
description: Generates speech with VoiceStudio on StartOS via the OpenAI-compatible speech endpoint, native /generate for long text, or MCP generate_speech, then verifies the audio. Use when asked to read text aloud, narrate, make a voiceover, or produce an audio file from text.
---

# Text to speech

Needs a verified connection (`voicestudio-connect`). Pick a voice id first: `GET /v1/audio/voices` (use a `type:"profile"` entry's `id`) or `GET /profiles`. Do not invent ids: an unknown `profile_id` on `/generate` silently falls back to a generic voice, so confirm with `GET /profiles/<id>`.

## Engine on a CPU server

This package runs on a CPU. Check the engine before a long job: `GET /engines/tts` gives `active` and, per backend, `id`, `available`, `reason`.

| Engine id | CPU time per second of speech (4 vCPU) | Languages | Weights licence |
| --------- | -------------------------------------- | --------- | --------------- |
| `pockettts` | about 0.7 s | en, fr, de, pt, it, es | CC-BY-4.0, commercial use allowed |
| `omnivoice` (default) | about 4.7 s | 600+ | non-commercial |

- To use PocketTTS for one request, add `-F engine=pockettts` to `/generate`. To use it everywhere, the owner selects it in the Web UI.
- 400 `TTS engine 'pockettts' is not available: PocketTTS license not accepted`: the owner must accept the licence in the Web UI (Model Catalogue → PocketTTS). Tell the owner; do not accept it yourself.
- Without `profile_id`, PocketTTS speaks its built-in voice for the language. With a cloned profile it needs gated weights; the failure text names the two owner steps (access agreement at `huggingface.co/kyutai/pocket-tts`, Hugging Face token in the Web UI). The built-in voice works without them.
- PocketTTS refuses a language outside its six, and it cannot do Voice Design. For another of its six languages, translate the script yourself and send `language`.

## Short text (<= 4096 chars): OpenAI route

```sh
curl -sS --fail-with-body "$VOICESTUDIO_URL/v1/audio/speech" \
  -H "Authorization: Bearer $VOICESTUDIO_API_KEY" -H 'Content-Type: application/json' \
  -d '{"model":"omnivoice","voice":"<profile id or name>","input":"Hello world","response_format":"wav","language":"en"}' -o out.wav
```

`response_format`: mp3 (default), opus, aac, flac, wav, pcm (24 kHz s16le mono). mp3/opus/aac need ffmpeg on the server. Also: `speed` 0.25-4, `instructions` (max 4096 chars), `seed`. `voice` accepts a profile id or a unique profile name; a name that several profiles share gives 409 `ambiguous_voice`. Language is not taken from the profile on this route; send `language`. Returns audio bytes only: no id, nothing saved server-side.

## Long text: native /generate

The route sets no length limit; text is chunked and crossfaded server-side.

```sh
curl -sS --fail-with-body "$VOICESTUDIO_URL/generate" -H "Authorization: Bearer $VOICESTUDIO_API_KEY" \
  -F 'text=<script.txt' -F profile_id=<id> -F language=en -D hdr.txt -o out.wav
grep -i '^x-audio-id\|^x-audio-duration' hdr.txt
```

Returns WAV only; the take id is in the `X-Audio-Id` header. Re-download later: `GET "$VOICESTUDIO_URL/audio/<id>.wav"` (also `.mp3` / `.ogg` / `.opus`, needs ffmpeg). By default the history keeps 200 takes and prunes the oldest unstarred takes: download immediately. If you omit `language`, the saved language of the profile is used. Optional form fields: `speed`, `instruct`, `seed`, `engine`, `effect_preset` (default `broadcast`), `wav_bits` (`16` default, `24`, `32`), `paragraph_gap_ms` (0-5000, silence at blank lines), `trim_engine_silence`. `-F 'text=<file'` sends the file content as the text. Do not use `text=@file`: curl sends that as a file upload, not as a text field.

## MCP `generate_speech`

Args: `text`, `language?`, `profile_id?`, `instruct?`, `speed` (0.5-2.0, default 1.0), `steps` (default 16), `format` (`wav` default | `ogg` | `opus`), `paragraph_gap_ms` (0-5000, default 0), `trim_engine_silence` (default false). Result JSON always has `audio_id`, `generation_time_s`, `audio_duration_s`, `format`, `output_mode`. Output modes are server-side: `resources` (default) returns `wav_base64` inline (large; avoid for long text); `files`/`both` add `audio_url`/`output_path`. `ogg` and `opus` are refused in `resources` mode, so use `wav` on StartOS. `audio_url` normally points at `127.0.0.1` and is useless remotely. Instead fetch `"$VOICESTUDIO_URL/audio/<audio_id>.wav"` with the Bearer header. `output_path` is on the server, not your machine.

## Verify before reporting success

1. HTTP status was 2xx (`--fail-with-body` aborts otherwise; then `out.wav` holds the error body, delete it).
2. `file out.wav` / `ffprobe -v error -show_entries format=duration -of csv=p=0 out.wav` shows real audio and a plausible duration.
3. Report path, duration, voice, language.

## Failures

- 503 with `Retry-After` / `X-OmniVoice-Retryable: true`: model loading or engine busy. Wait that long and retry (the first call may download the model, up to ~20 min).
- 429 (`/v1/audio/speech` only): GPU queue saturated; honour `Retry-After`. `/generate` reports saturation as 503 with `Retry-After`.
- 403 `model_licence_required`: owner's decision; see `voicestudio-connect`.
- 400 `unsupported_response_format`: ffmpeg missing; use `wav`, `flac`, or `pcm`.
- Long calls: set client timeouts of at least 10 minutes.
