# HTTP API

The dashboard is a client of a local JSON API served by the same process (FastAPI, default
`http://127.0.0.1:8321`). Routes live in `src/hardware_pulse/api/`: `server.py` (page, stats and
feature-gated control routes), `dashboard.py`, `recordings.py` and `studio.py`. FastAPI's
generated OpenAPI schema is available at `/docs` and `/openapi.json` (also local-only).

## Access policy and limits

- **Local only, every route.** `LocalOnlyMiddleware` rejects with `403` any request whose peer
  address is not loopback, whose `Host` is not a loopback name (protection against DNS
  rebinding), or whose `Origin`, when present, is not loopback and equal to the `Host`. Control
  routes repeat the same check. There is no authentication: any local process of the same user
  can call the API.
- **Body size.** Any request body over **1 MiB** is rejected with `413` by the middleware
  (including chunked bodies). Studio routes cap bodies at **64 KiB**; dashboard control routes
  (`/api/playback`, `/api/audio/*`, `/api/mixer/*`, `/api/longform/settings`) at **4 KiB**.
- Bodies are JSON objects. Errors use FastAPI's `{"detail": "..."}` with `400` (bad JSON), `404`
  (unknown id), `409` (feature inactive or wrong state), `413`, `422` (validation), `503`
  (component unavailable) or `507` (disk full / write failure). Messages are in Portuguese.
- FastAPI's built-in OpenTelemetry instrumentation is disabled.
- There is no push channel: the dashboard polls.

## Feature gates

Some routes exist only when the matching feature is enabled at start-up:

| Gate | Routes |
|---|---|
| `PC_MUSIC_GENRES_ENABLED=true` | `/api/genre` |
| `PC_MUSIC_LONGFORM_ENABLED=true` | `/api/longform*`, `/api/genre/cancel` |
| `PC_MUSIC_ORCHESTRATION_ENABLED=true` | `/api/orchestration*` |
| `PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED=true` | `/api/audio/diagnostics*` |

Studio and instrumentation routes always exist but answer `409` without the genre composer;
recording routes answer `503` when `PC_MUSIC_RECORDINGS_DIR=off`.

## Page and state

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Dashboard page. Static assets are under `/static/`. |
| GET | `/api/stats` | Snapshot of telemetry, audio, music, mapping, genre, long-form and orchestration state. Query: `telemetry` (bool, default true), `compact` (bool; summarizes mapping detail), `sections=a,b` with any of `telemetry, audio, audio_diagnostics, orchestration, genre, longform, music, musical_mapping` (unknown → `422`). Before the first telemetry publication `initialized` is `false`. |
| GET | `/api/state` | Light state for the control bar: playback, audio summary, master controls, composer mode, enabled features, current genre, BPM. |
| GET | `/api/settings` | Effective configuration grouped by category, with the environment variable for each value and whether it needs a restart; plus runtime long-form settings. |
| GET | `/api/performance` | Process CPU (% of one core; first call reports `WARMING_UP`), RSS, threads; planning, scheduler and sequencer counters; event lifecycle counters (accepted, dropped late, dispatched, suppressed, applied, rendered, consumed). |
| GET | `/api/preferences` | Persisted preferences and what was applied at start-up. |
| DELETE | `/api/preferences` | Removes the preferences file; running values stay until restart. |

## Playback and audio

| Method | Path | Body / query | Purpose |
|---|---|---|---|
| POST | `/api/playback` | `{"action": "play"\|"pause"\|"resume"\|"stop"}` | Controls the sequencer. `stop` also sends all-notes-off. |
| GET | `/api/audio/controls` | | Master volume, mute, DSP selection. |
| PUT | `/api/audio/master` | `{"volume"?: 0–0.5, "muted"?: bool}` | Master gain / mute. Volume is persisted; mute is not. |
| PUT | `/api/audio/effects` | `{"effects": [names], "confirm_limiter_off"?: bool}` | Selects DSP effects. Removing `limiter` requires `confirm_limiter_off: true` (else `409`); such a selection is never persisted. |
| GET | `/api/audio/scope` | | Level history, waveform and spectrum computed from recent post-DSP PCM blocks. |
| GET | `/api/audio/engine` | | Audio engine diagnostics, buffer/render timing detail, latency semantics, SoundFont name, device recording state. |

## Mixer, events, telemetry, catalog

| Method | Path | Body / query | Purpose |
|---|---|---|---|
| GET | `/api/mixer` | | Lines (`line:<role>`) with channel, program, mute/solo, volume, pan, active notes. |
| PUT | `/api/mixer/lines/{line_id}` | `{"muted"?: bool, "volume"?: 0–127, "pan"?: 0–127, "reset"?: true}` | Per-line MIDI mute and CC7/CC10 override. Persisted (mute, volume, pan). |
| PUT | `/api/mixer/solo` | `{"line": id \| null}` | Solo one line or clear solo (not persisted). |
| GET | `/api/events` | `after`, `limit` (default 256) | Dispatched-event timeline, planned events not yet dispatched, current beat. |
| GET | `/api/telemetry/current` | `prefixes=a,b` | Current telemetry snapshot, optionally filtered by metric-name prefix. |
| GET | `/api/telemetry/history` | `metrics=a,b` (1–12), `points` (default 120) | Downsampled history of the given metrics. |
| GET | `/api/catalog` | | GM programs and families, instrument profiles, GM percussion, roles per genre, and which programs the loaded SoundFont actually resolved. |

## Genre and long-form

| Method | Path | Body | Purpose |
|---|---|---|---|
| GET | `/api/genre` | | Genre composer snapshot. |
| PUT | `/api/genre` | `{"mode": "manual"\|"auto", "genre"?: name, "allowed"?: [names]}` | Selects the genre (manual) or the genres automatic mode may choose. Applies at the next phrase boundary. |
| POST | `/api/genre/cancel` | | Cancels a planned genre transition. |
| GET | `/api/longform` | | Long-form snapshot (identity, form, section, themes, tension, planning). |
| POST | `/api/longform/new-composition` | | Requests a new composition at the next boundary. |
| PUT | `/api/longform/settings` | object of long-form settings | Runtime long-form changes; the response says when each field takes effect. Persisted. |

## Studio and instrumentation

| Method | Path | Body | Purpose |
|---|---|---|---|
| GET | `/api/instruments` | | GM instruments with family, range and supported techniques. |
| GET | `/api/instrumentation` | | Current instrumentation. |
| PUT | `/api/instrumentation` | `{"mode": "auto"}` / `{"mode": "custom", "roles": ...}` / `{"mode": "solo", "program": n}` | Sets instrumentation; applies from the next phrase. Roles: `melody, harmony, bass, drums, counter, pad`. |
| GET | `/api/studio` | | Studio state, themes and playlists. |
| POST | `/api/studio/themes` | theme (name, genre, instrumentation) | Creates a theme. |
| PUT | `/api/studio/themes/{theme_id}` | theme | Updates a theme. |
| DELETE | `/api/studio/themes/{theme_id}` | | Deletes a theme. |
| POST | `/api/studio/themes/{theme_id}/apply` | | Applies a theme (genre + instrumentation). |
| POST | `/api/studio/playlists` | playlist (name, items of theme + compositions) | Creates a playlist. |
| PUT | `/api/studio/playlists/{playlist_id}` | playlist | Updates a playlist. |
| DELETE | `/api/studio/playlists/{playlist_id}` | | Deletes a playlist. |
| POST | `/api/studio/playlists/{playlist_id}/play` | `{"position"?: int}` | Starts the queue at an item. |
| POST | `/api/studio/queue/next` | | Advances the queue. |
| POST | `/api/studio/queue/stop` | | Stops the queue. |

Library limits (`studio.py`): 200 themes, 50 playlists, 100 items per playlist, names up to 60
characters, 1–20 compositions per item, 256 KiB library file. The exact field schema is enforced
by `validate_theme` / `validate_playlist` and `Instrumentation.from_dict`.

## Recording and export

| Method | Path | Body | Purpose |
|---|---|---|---|
| GET | `/api/recording` | | Active recording status. |
| POST | `/api/recording/start` | `{"title"?, "scope"?: "session"\|"composition"\|"compositions"\|"interval", "count"?: 1–50, "seconds"?, "audio"?: bool, "wav_format"?: "pcm16"\|"pcm24"\|"float32"}` | Starts a recording (event journal, plus device audio if `audio`). `409` if one is active. |
| POST | `/api/recording/pause`, `/resume`, `/stop`, `/cancel` | | Controls the active recording. Cancel discards it. |
| GET | `/api/recordings` | | Library list and free disk space (MB). |
| GET | `/api/recordings/{rec_id}` | | Manifest. |
| PUT | `/api/recordings/{rec_id}/title` | `{"title": str}` | Renames. |
| POST | `/api/recordings/{rec_id}/delete` | `{"confirm": rec_id}` | Deletes (the id must be repeated). |
| POST | `/api/recordings/{rec_id}/exports` | `{"kind": "midi"\|"midi_lines"\|"wav"\|"stems", ...}` | Queues an export job. MIDI: `mode` (`performance`\|`planned`), `midi_type` (0\|1), `roles`. WAV/stems: `variant` (`dry`\|`processed`), `format`, `sample_rate` (44100\|48000), `channels` (1\|2), `roles`. Queue holds 4 jobs. |
| GET | `/api/recording-jobs` | | Export jobs. |
| GET | `/api/recording-jobs/{job_id}` | | One job. |
| POST | `/api/recording-jobs/{job_id}/cancel` | | Cancels a job. |
| GET | `/api/recordings/{rec_id}/files/{name}` | `download`(bool) | Serves a recording file (`.mid`, `.wav`, `.json`, `.jsonl`) from a validated path. |

## Orchestration layer (opt-in)

| Method | Path | Body | Purpose |
|---|---|---|---|
| GET | `/api/orchestration` | | Orchestration snapshot. |
| PUT | `/api/orchestration/roles/{role}/mute` | `{"muted": bool}` | Role in `keys, pad, bass, lead, drums`. |
| PUT | `/api/orchestration/solo` | `{"role": role \| null}` | |
| PUT | `/api/orchestration/roles/{role}/mix` | `{"volume"?: 0–127, "pan"?: 0–127}` | |

## Audio diagnostics (opt-in)

| Method | Path | Body | Purpose |
|---|---|---|---|
| GET | `/api/audio/diagnostics` | | Diagnostic state of the audio engine. |
| PUT | `/api/audio/diagnostics/roles/{instrument}` | `{"muted": bool}` | Mutes a legacy role or any genre line. |
| PUT | `/api/audio/diagnostics/effects` | `{"effects": [names]}` | DSP selection without the limiter guard (empty = bypass). |
| GET | `/api/audio/diagnostics/session` | | Diagnostic session state. |
| POST | `/api/audio/diagnostics/capture` | `{"duration_seconds": int}` (default 60) | Captures lead-line events. |
| PUT | `/api/audio/diagnostics/capture/stop` | | |
| GET | `/api/audio/diagnostics/capture/report` | | |
| POST | `/api/audio/diagnostics/replay` | `{"program_index_0_based": int}` | Replays the capture with another program (A/B). |
| POST | `/api/audio/diagnostics/synth-tests` | `{"program_index_0_based": int}` | Controlled synth tests. |
| POST | `/api/audio/diagnostics/offline-render` | `{"program_index_0_based": int}` | Renders the capture offline. |
| PUT | `/api/audio/diagnostics/job/stop` | | |
| POST | `/api/audio/diagnostics/restore` | | Restores the configuration changed by the session. |
| GET | `/api/audio/diagnostics/offline-render.wav` | | Rendered WAV. |
