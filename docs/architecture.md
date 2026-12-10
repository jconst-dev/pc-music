# Architecture

Hardware Pulse is one Python process. Real hardware telemetry is sampled, turned into musical
dimensions, composed into MIDI-like events, scheduled on a monotonic clock and synthesized by
FluidSynth into PCM that goes through a DSP chain to the audio device. A local FastAPI server
exposes the state and the controls to a browser dashboard. There is no database, no external
service and no network access beyond loopback.

## Data flow

```mermaid
flowchart LR
    subgraph Telemetry
        COL[collectors/*] --> SAM[TelemetrySampler<br/>immutable snapshots + bounded history]
    end
    SAM --> MAP[MusicalTelemetryMapper<br/>12 musical dimensions]
    MAP --> COMP{Composer<br/>selected at start}
    COMP -->|legacy| LEG[ComposerEngine]
    COMP -->|autonomous| AUT[AutonomousComposerEngine<br/>optional OrchestratedComposerEngine]
    COMP -->|+ genres| GEN[GenreComposerEngine<br/>genre profiles + engines/]
    COMP -->|+ longform| LF[LongFormComposerEngine<br/>LongFormDirector]
    LF --> GEN
    GEN --> INS[ensemble.py / instruments.py<br/>instrumentation]
    LEG --> EV[MusicalEvent]
    AUT --> EV
    INS --> EV
    EV --> SEQ[CompositionSequencer<br/>60 ms lookahead]
    SEQ --> SCH[MusicalScheduler<br/>monotonic deadlines]
    SCH --> AE[AudioEngine]
    subgraph Audio
        AE --> FS[FluidSynth PCM<br/>no driver]
        FS --> DSP[PCMProcessor + Pedalboard DSP<br/>limiter, master]
        DSP --> Q[bounded PCM queue]
        Q --> OUT[PortAudio callback<br/>sounddevice]
    end
    SEQ -. observers .-> REC[RecordingManager<br/>journal + WAV]
    SCH -. observers .-> REC
    AE -. render / device observers .-> REC
    REC --> LIB[(recordings library)]
    LIB --> EXP[exports: MIDI, offline WAV, stems]
    STU[StudioController<br/>themes, playlists, queue] --> GEN
    SAM --> API[FastAPI api/*]
    MAP --> API
    COMP --> API
    AE --> API
    REC --> API
    STU --> API
    API --> WEB[Dashboard web/]
```

## Module layout

```text
src/hardware_pulse/
├── application.py        # main(): builds config, sampler, composer, audio; ApplicationRuntime
├── config.py             # AppConfig.from_env(): every PC_MUSIC_* variable, validated
├── contracts.py          # protocols: TelemetryCollector, CompositionEngine, AudioBackend
├── diagnostics.py        # hardware-pulse-diagnostics: headless telemetry/mapping JSON
├── preferences.py        # persisted dashboard preferences (volume, DSP, mixer, long-form)
├── storage.py            # atomic JSON write shared by preferences and the Studio library
├── studio.py             # Composition Studio: themes, playlists, theme queue
├── telemetry/
│   ├── collectors/       # cpu, memory, network, storage, devices (GPU, sensors, battery),
│   │                     # process, system, counters, linux_advanced (PSI, diskstats, perf)
│   ├── models.py         # samples, statuses, capabilities, immutable snapshots
│   ├── sampler.py        # one worker per collector, bounded history, lifecycle
│   ├── musical_mapping.py# eligibility, features, normalization, 12 dimensions
│   └── system_monitor.py # compatibility facade over the sampler
├── music/
│   ├── composer_engine.py# legacy composer (energy/tension)
│   ├── composition/      # autonomous composer: planner, harmony, melody, rhythm, bass,
│   │                     # motifs, memory, evaluator, selection
│   ├── theory/           # notes, intervals, scales, keys, chords, voicings, tensions,
│   │                     # harmony, cadences, progressions, modulation, key finding,
│   │                     # voice leading, counterpoint, rhythm, timing, melody, forms, analysis
│   ├── genres/           # genre composer: profiles, phrase planner, lines, harmony,
│   │                     # articulation, formation, timing (meters), selection, directive
│   ├── engines/          # GenreEngine contract, registry (43-style catalog), specialized
│   │                     # engines (rock, hard/progressive/alternative/blues/pop rock,
│   │                     # metal, power/progressive/symphonic metal, jazz) and shared
│   │                     # form, riff, melodic, identity and analysis helpers
│   ├── longform/         # LongFormComposerEngine, director, forms, themes, thematic
│   │                     # similarity, tonal plan, tension, identity
│   ├── orchestration/    # opt-in GM orchestration: catalog, profiles, channels, percussion
│   ├── instruments.py    # per-GM-program playable range and idiomatic techniques
│   ├── ensemble.py       # Instrumentation: auto / custom / solo
│   ├── events.py         # MusicalEvent (beat-based, validated)
│   ├── controls.py       # MIDI control points (CC, pitch bend) for articulations
│   ├── sequencer.py      # step producer with lookahead
│   ├── scheduler.py      # monotonic deadlines, note-on/off ownership, late-drop policy
│   ├── mixer.py          # LineMixer: per-line MIDI mute/solo and CC7/CC10 overrides
│   ├── playback.py       # play / pause / resume / stop
│   ├── event_timeline.py # bounded record of dispatched events for the dashboard
│   └── event_diagnostics.py, lead_event_capture.py   # audio diagnostics support
├── audio/
│   ├── audio_engine.py   # PCM backend, lifecycle, MIDI command worker
│   ├── synthesizer.py    # FluidSynth instance (no audio driver), programs, GM drum kit
│   ├── pcm.py            # AudioFormat, PCMBlock contracts
│   ├── processor.py      # gain, protection, levels
│   ├── effects.py        # stateful Pedalboard DSP chain
│   ├── buffer.py         # bounded PCM queue
│   ├── output.py         # PortAudio callback, device enumeration
│   ├── devices.py        # endpoint / rate / channel validation
│   ├── recorder.py       # device-stream recorder (live WAV)
│   ├── pcm_analysis.py   # levels / waveform / spectrum for the dashboard
│   └── diagnostics.py, diagnostic_sessions.py
├── recording/            # journal, model, smf, midi_export, wavio, renderer, library,
│                         # manager, exports
├── api/                  # server.py, dashboard.py, recordings.py, studio.py
└── web/                  # index.html, css/, js/ (ES modules, no framework, no CDN)
```

The repository root also has `main.py`, `server.py`, `audio_engine.py`, `composer_engine.py` and
`system_monitor.py`: thin compatibility shims for the pre-package layout, covered by
`tests/test_legacy_compatibility.py`. `src/` is the implementation.

## Runtime and threads

`application.main()` loads `AppConfig`, picks the composer (see
[music-engine.md](music-engine.md#3-composer-modes)) and starts `ApplicationRuntime`, which:

1. starts the telemetry sampler (one worker per collector category; a slow or failing collector
   never blocks the others);
2. computes a first mapping and starts the mapping worker;
3. wires the dashboard services onto the composer: `EventTimeline`, `LineMixer`,
   `PlaybackController`, `PreferencesStore` (applied over config defaults), `RecordingManager`
   and, when the composer supports instrumentation, `StudioController`;
4. starts the composer's planning thread, the API server thread, the scheduler and the
   sequencer, which runs on the main thread until stopped.

Shutdown is idempotent: studio and recordings are closed (recordings finalized), the scheduler
stops and releases notes, the mapping thread and composer planner are joined with timeouts, the
audio engine ramps to mute and closes the stream, and the collectors are shut down.

Composition happens on planner threads, ahead of time. The step path only reads prepared events.
The audio callback never composes, synthesizes or logs.

## Telemetry

Each collector publishes metrics with their own timestamp, unit, source, scope, device and status
(`AVAILABLE`, `WARMING_UP`, `STALE`, `UNAVAILABLE`, `UNSUPPORTED`, `PERMISSION_DENIED`, `ERROR`).
Missing data is reported as a status, never as zero. The sampler keeps a bounded history; the
API reads published snapshots and never triggers collection. Collection uses aggregate counters
only: no packet capture, connection lists, file contents or keystrokes. Sources and their platform
availability are in [platform-support.md](platform-support.md).

## Audio pipeline

```text
MusicalEvent → MusicalScheduler → bounded MIDI command queue
  → FluidSynth (single owner thread, no driver) → int16 → float32 stereo
  → DSP chain → protection & levels → bounded PCM block queue → PortAudio callback → device
```

- One producer thread owns the FluidSynth instance and the Pedalboard chain. Commands (note-on/off,
  program, CC, pitch bend, all-notes-off) are applied between blocks, so timing is block-aligned,
  not sample-accurate; the engine measures the command-to-render delay.
- The callback copies the next block or outputs counted silence (underrun). The queue is bounded
  and drops the oldest block on overrun.
- Format: float32 interleaved stereo; output is clamped at ±0.98 and clipped samples are counted.
- FluidSynth produces one stereo mix. Per-line control is MIDI (mute, CC7 volume, CC10 pan); there
  are no live per-line PCM stems.
- The GM drum kit (bank 128) is bound to channel 9 explicitly after the SoundFont loads.
- `PC_MUSIC_AUDIO_BACKEND=disabled` runs without importing NumPy, Pedalboard, FluidSynth or
  sounddevice. With `pcm`, any failure (missing SoundFont, rejected format, missing device) stops
  start-up; there is no silent fallback.

### DSP chain

Applied to the stereo mix with persistent plugin state:

1. compressor (threshold driven by `energy`, ratio 3:1);
2. low-pass filter (cutoff driven by `brightness`);
3. distortion (drive driven by `tension`, capped at 4 dB);
4. bitcrusher (16 down to 8 bits, driven by `tension`);
5. delay (0.25 s, feedback 0.15, mix driven by `texture_density`);
6. reverb (wet driven by `texture_density`);
7. limiter (−1 dB threshold, 50 ms release);
8. smoothed master fader and the ±0.98 numerical ceiling.

Control targets are smoothed (250 ms) in the producer. A mapping dimension only drives DSP if it is
available, not degraded, fresh and above the confidence/quality thresholds; otherwise its target
stays neutral (0.5). Effects can be selected individually from the dashboard; removing the limiter
needs explicit confirmation. `PC_MUSIC_AUDIO_EFFECTS_ENABLED=false` bypasses the chain.

### Latency semantics

The audio engine reports separately: theoretical block time (`buffer_size / sample_rate`), nominal
queued audio, the latency PortAudio reports for the device, and the command-to-render delay.
Acoustic latency is not measured. Python offers no hard real-time guarantee.

## Recording, export and offline rendering

Recording reuses existing observation points; there is no second composer or second PCM path.

```text
CompositionSequencer.event_observer ─┐
MusicalScheduler.event_observer ─────┼─ fan-out ─→ RecordingManager ─→ PerformanceJournal ─→ events.jsonl
AudioEngine MIDI render observer ────┘
AudioEngine device callback ─→ DeviceStreamRecorder ─→ incremental WAV writer ─→ audio.wav

events.jsonl ─→ model ─→ midi_export ─→ exports/*.mid
                     └→ renderer (own FluidSynth + DSP) ─→ exports/*.wav
```

- **Journal** (`events.jsonl`): planned events, dispatched and dropped note-ons (with reason),
  early cuts, synth application/suppression, tempo anchors and musical context (phrase, bar, key,
  genre, composition, section, engine and version). Written by its own thread; observers only
  append to a bounded deque. Queue overflow is counted and reported in the manifest.
- **Live audio** (`audio.wav`, optional): the final post-DSP mix delivered to the device, written
  incrementally in pcm16 (TPDF dither), pcm24 or float32. It is the only capture of what was
  actually heard.
- **Note lifecycle** in the model: `played`, `cut`, `dropped`, `suppressed`, `planned_only`. A
  dropped note is never exported as played.
- **Scopes**: `session` (until stopped or the maximum length), `composition`, `compositions`
  (N), `interval` (seconds of unpaused time). Pausing a recording does not pause the music.
- **Crash recovery**: a recording interrupted by a crash is listed as `interrupted`; audio is
  recovered up to the last block on disk, and exports still work with an "incomplete journal"
  warning.
- **Exports** run on one worker thread with a queue of four jobs; files are written atomically:
  - MIDI type 1 or 0, `performance` (what was played) or `planned` (all accepted notes), whole mix
    or per line (`midi_lines`);
  - offline WAV `dry` (FluidSynth × master, no effects) or `processed` (DSP with constant
    controls — an approximation, because live DSP controls are not journaled);
  - stems: one offline render per line, sharing the session origin so they align with the mix.
    Stems are not live captures, and `processed` stems do not sum to the mix.
- The offline renderer uses its own FluidSynth and DSP instances and can run while music plays.
- The library lives in `PC_MUSIC_RECORDINGS_DIR`, with path validation and a free-space check.

## Persistence

- `preferences.json`: master volume, DSP selection (never a selection without the limiter),
  per-line mixer overrides and long-form settings. Applied over the environment defaults at
  start-up; runtime changes are written back. Playback state is never restored.
- `studio.json` (next to the preferences file): themes and playlists.
- Both are versioned and written atomically (`storage.atomic_write_json`); an unreadable or
  incompatible file is moved aside and defaults are used, and this is reported.

## API and dashboard

The API (`api/`) is documented in [api.md](api.md). Every route is local-only. The dashboard
(`web/`) is plain ES modules with canvas charts, no framework and no CDN; it polls the API with
per-view intervals and shows statuses instead of inventing values. Its views are described in
[user-guide.md](user-guide.md).

## Design rules

- Bounded memory everywhere: histories, queues, journals, caches, engine memories.
- Nothing musical or I/O-heavy on the note-on path or the audio callback.
- Deterministic composition for a given seed and input.
- Missing or degraded telemetry is neutral, never treated as activity.
- No simulated telemetry or audio presented as real.
