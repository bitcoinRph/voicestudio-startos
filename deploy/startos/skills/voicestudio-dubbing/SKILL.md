---
name: voicestudio-dubbing
description: Runs the full headless video or audio dubbing pipeline on VoiceStudio over StartOS REST (upload, transcribe with speaker voices, translate locally, generate, download MP4/WAV/SRT/VTT). Use when asked to dub, translate, localize, or re-voice a video or audio file into another language.
---

# Dubbing (REST only)

MCP cannot run a dub. Its `start_dub_prep` tool only ingests a file from the server's MCP base path, which the StartOS package does not set. MCP has no transcribe-for-dub, translate, or render tool. `list_dub_history`, `list_jobs`, and `get_job_status(job_id)` are read-only and can poll the task ids below.

Preflight: `voicestudio-connect` done; an ASR model, the TTS model, and a LOCAL translation provider are installed and licences accepted by the owner. All tasks share ONE worker queue: jobs run serially, so another caller's job delays yours. Set `H="Authorization: Bearer $VOICESTUDIO_API_KEY"` and `B="$VOICESTUDIO_URL"` (do not echo them). Always use `--fail-with-body`.

## 1. Upload and prep

```sh
R=$(curl -sS --fail-with-body "$B/dub/upload" -H "$H" -F video=@in.mp4 -F source_lang=en)   # field name is literally "video"; audio files OK with -F input_type=audio; -F separate_background=false skips the speech/background split
JOB=$(echo "$R" | jq -r .job_id); T=$(echo "$R" | jq -r .task_id)    # 202; T = prep_<JOB>
```

Poll `GET $B/jobs/$T` every 3-5 s until `.status` is `done` (other values: `pending`, `running`; terminal: `failed`, `cancelled`; show `.error`). `source_lang` is ISO or `auto`. `POST /dub/ingest-url` (`{"url":...}`, optional `source_lang`) accepts public URLs only; private/internal URLs are refused, so upload files instead.

## 2. Transcribe with speaker voices

```sh
curl -sSN --fail-with-body "$B/dub/transcribe-stream/$JOB?per_segment_refs=true" -H "$H" > stream.txt
```

SSE; blocks until `event: done`. `per_segment_refs` defaults to true. Optional `num_speakers` (1-20) fixes the speaker count. Take the data line of `event: final`: `segments[]` (`id,start,end,text,speaker_id,profile_id?`), `source_lang`, `full_transcript`. `profile_id` of form `auto:<speaker>` is a voice cloned from the original speaker. `aborted`/`error` events: stop and report (a missing ASR model arrives as an `error` event, not as an HTTP error). `warning` events report degraded speaker labels or speakers that use the default voice; include them in your report. Do NOT use `POST /dub/transcribe/$JOB`: it yields no speaker voices.

## 3. Translate (LOCAL provider, explicit)

Always send `provider`. The server default is `google` (cloud); use it, or any cloud provider, only after the owner's explicit yes. Local: `argos` or `nllb`.

```sh
curl -sS --fail-with-body "$B/dub/translate" -H "$H" -H 'Content-Type: application/json' \
 -d '{"job_id":"'$JOB'","target_lang":"es","provider":"argos","quality":"fast","segments":[{"id":"1","text":"..."}]}'
```

- 409 `argos_pack_missing` (lists `pairs`): the language pack is not installed. You cannot install it remotely: `POST /engines/translation/argos/packs/install` is loopback-only and answers 403 `desktop origin required`. Tell the owner the missing pairs, or use `nllb`. Check packs with `POST /engines/translation/argos/packs/status` and `{"source_lang":"en","target_langs":["es"]}`.
- `nllb` needs `facebook/nllb-200-distilled-600M` installed and its (non-commercial) licence accepted by the owner.
- Send each segment `id` as a JSON string. Response `translated[]` with `id`,`text`, plus `source_lang`, `target_lang`, `quality_used`; a per-row `error` means that row stayed in the source language. Re-check those.
- `quality` `cinematic|autofit|agent` need an LLM provider; otherwise they return the fast result with `quality_used:"fast"` and `cinematic_skipped`. 400 `source_language_required`: pass `source_lang`. 400 `unsupported_translation_language` (`nllb`): the language is not supported.

## 4. Generate

Build `dubreq.json` from the `final` segments and translated text:

```json
{"segments":[{"start":0.0,"end":2.4,"text":"<translated>","profile_id":"auto:spk1"}],"language":"es","language_code":"es","timing_strategy":"concise","voice_match":"per_line"}
```

Keep each segment's `profile_id` (`auto:...`) for original voices, or set one saved profile id on every segment, or omit for the engine default. `timing_strategy`: `concise` (default), `smart_fit`, `stretch_video`, `strict_slot`. `voice_match`: `per_line` (default), `consistent` (one reference per speaker), `source_slice`. `segments` must not be empty. With `concise`, speech that overflows its slot fails the job; set `"auto_fit_overflow":true` to compress it instead.

```sh
TASK=$(curl -sS --fail-with-body "$B/dub/generate/$JOB" -H "$H" -H 'Content-Type: application/json' -d @dubreq.json | jq -r .task_id)
```

Poll `GET $B/jobs/$TASK` until `done` (can take many minutes; queued behind other jobs; give up only after the owner agrees). Cancel: `POST /tasks/cancel/$TASK`. Do not resubmit a slow job; that queues a duplicate.

## 5. Download

```sh
curl -sS --fail-with-body "$B/dub/download/$JOB?include_tracks=es&default_track=es&preserve_bg=true" -H "$H" -o dubbed.mp4
curl -sS --fail-with-body "$B/dub/download-audio/$JOB?lang=es&preserve_bg=true" -H "$H" -o dubbed.wav
curl -sS --fail-with-body "$B/dub/srt/$JOB?lang=es" -H "$H" -o dubbed.srt     # also /dub/vtt/
```

Muxing is synchronous and slow: use a long timeout. Audio-only jobs: `out_format` wav|m4a|mp3|flac.

## QC and report

`ffprobe` outputs (video present, audio duration close to source). Spot-check translated rows for `error`. The `done` event of the generate task has `fit_status` and `sync_scores`. Read it from `GET $B/jobs/$TASK/events` (`events[].payload`; max 500 events per page, continue with `?after_seq=<last seq>`). Report: paths, target language, provider used (state it was local), voices used, any rows that fell back, and anything you could not verify by listening.
