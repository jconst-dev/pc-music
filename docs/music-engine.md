# Music engine

This is the reference for everything on the music side of Hardware Pulse: how
telemetry becomes musical intent, how the composers turn that intent into notes,
and how notes reach the synthesizer on time. It describes the current code in
`src/hardware_pulse/music/` and `src/hardware_pulse/telemetry/musical_mapping.py`.

Related documents: [architecture.md](architecture.md) (whole-system view),
[installation.md](installation.md) (every environment variable),
[user-guide.md](user-guide.md) (dashboard and Studio), [api.md](api.md) (HTTP
routes), [music-research.md](music-research.md) (musical sources cited below),
[platform-support.md](platform-support.md) and [roadmap.md](roadmap.md).

Throughout this document, *heuristic* means a rule or weight chosen by design and
not calibrated by listening. No composer, genre or engine has been validated by
human listening yet (see [§13](#13-known-musical-limitations)).

---

## 1. Overview and pipeline

```text
collectors → TelemetrySampler (immutable snapshots)
  → MusicalTelemetryMapper (worker "hardware-pulse-musical-mapping")
      eligibility → temporal features → normalization → 12 dimensions → smoothing
  → MappingSnapshot
  → composer (legacy | autonomous | orchestrated | genre | long-form)
      planning thread, one to a few phrases ahead
  → MusicalEvent (pitch, velocity, beats, channel, program, CCs, controls)
  → CompositionSequencer (16th-note dispatch steps, 60 ms lookahead)
  → MusicalScheduler (monotonic deadlines, bounded lateness)
  → AudioEngine (single FluidSynth owner thread) → PCM / DSP
```

Principles that hold across every layer:

- **No sensor is ever a note.** Telemetry is aggregated and smoothed into
  normalized dimensions; composers make decisions at phrase (or larger)
  boundaries. A CPU spike never triggers a note, a chord change or a tempo jump.
- **Deterministic.** Mapping uses no ML, no LLM, no remote service and no
  randomness. Composers use a local, seeded `random.Random`; with the same seed,
  configuration and sequence of accepted snapshots, planned events are
  reproducible (wall-clock timing of live sessions is not).
- **Nothing musical runs on the note-on path or in the audio callback.**
  Statistics run in the mapper worker, planning runs in a composer thread, and the
  sequencer only removes ready events.
- **Missing data is never zero.** `WARMING_UP`, stale, unavailable or rejected
  inputs never become an activity value; composers fall back to an explicit
  neutral policy and record the reason.
- **Bounded.** Every history, memory, queue, candidate search and log has a fixed
  cap that does not grow with session length.

---

## 2. Musical telemetry mapping

`MusicalTelemetryMapper` consumes the immutable snapshots already published by
`TelemetrySampler`. It never opens system sources, touches audio, or changes
events, chords or the scheduler. It runs on its own worker
(`PC_MUSIC_MAPPING_UPDATE_INTERVAL`, default 0.25 s), separate from collection,
the API and the MIDI scheduler. Its output, `MappingSnapshot`, is immutable.

The mapping rules are configurable artistic hypotheses. They do not claim that
hardware usage has a universal musical meaning.

### 2.1 Eligibility

A rule matches only when metric name, unit, kind, source, measurement scope and
environment scope all match. A sample is rejected, with an observable reason,
when its timestamp is in the future, it is older than the smaller of
`maximum_sample_age_seconds` and the source's `stale_after_seconds`, it is not
numeric or not finite, its status is not `AVAILABLE`, or its device does not
match. A zero counts only when the source published zero with `AVAILABLE`.

Each sample is ingested once per identity `(metric, device_id, source,
timestamp_monotonic, timestamp_utc)`; a later snapshot repeating the same reading
does not extend history, counters, trends or peaks.

| Accepted metric | Source · unit · kind | Scope | Window / transform | Feeds |
|---|---|---|---|---|
| `cpu.utilization.total_percent` | psutil · percent · gauge | snapshot environment; `system` (or legacy absent); no device | clamped 0–100; short horizon | energy, tension, rhythmic density, dynamics, transition pressure |
| `memory.used_percent` | psutil · percent · gauge | `system` | clamped 0–100 | tension, texture density |
| `gpu.utilization_percent` | NVML · percent · gauge | `device` (`nvidia-N`) | arithmetic mean of available devices, never summed | energy, tension, texture, brightness |
| `linux.pressure.cpu.some.avg10_percent` | linux.proc_pressure · percent · gauge | `system` (Linux) | kernel PSI average; minimum 10 s window | tension, stability |
| `linux.pressure.memory.some.avg10_percent` | linux.proc_pressure · percent · gauge | `system` (Linux) | kernel PSI average; minimum 10 s window | tension, harmonic complexity, stability |
| `memory.swap.sin`, `memory.swap.sout` | psutil · cumulative bytes · counter | `system` | delta over monotonic time with baseline/reset; logarithmic rate normalization | pressure/paging for tension and harmonic complexity |
| `network.aggregate.bytes_sent_rate`, `…bytes_received_rate` | psutil · bytes/s · rate | aggregate alias, no `device_id` | collector rate used as is; only the selected aggregate interface | melodic activity, novelty |
| `storage.device.read_bytes_rate`, `…write_bytes_rate` | psutil · bytes/s · rate | `device_id` required | collector rate; mean across visible devices or explicit selection | rhythmic density, syncopation |
| `storage.linux.average_queue_depth` | linux.proc_diskstats · requests · gauge | `device` (Linux) | collector's own window; linear scale | syncopation |
| `sensor.temperature_celsius` | psutil · °C · gauge | `device` (or legacy) | reference range 20–90 °C | optional brightness and dynamics |

Notes on the matrix:

- Default collector cadences: CPU/network/storage 250 ms, RAM/GPU 500 ms, PSI
  and temperature 2 s. A short mapper horizon never shortens a window the source
  already aggregated (PSI `avg10` stays a 10 s mean).
- **Storage**: `PC_MUSIC_MAPPING_STORAGE_DEVICE` restricts disk rules to one
  device. Without it, reads and writes are normalized per metric family and
  averaged across visible devices; disks are never summed. The diskstats queue
  feeds only syncopation.
- **Network**: the aggregate must carry the collector's alias derivation and a
  matching `network.interface.kind`. Unknown kinds and loopback are rejected;
  `lo` is eligible only when `PC_MUSIC_MAPPING_NETWORK_INTERFACE=lo` is set
  explicitly. Aggregate and per-interface components are never used together.
- **Scopes**: the environment `scope` (`wsl_guest`, `host_native`, `container`…)
  is distinct from `measurement_scope` (`system`, `device`, `thread`, `process`).
  A rule requires the metric's scope to match the snapshot environment, so a WSL
  PSI reading stays a guest reading. A new platform adapter must declare its own
  rules rather than reinterpret a metric of another scope.

**Observable but not eligible.** Metrics without a rule are ineligible even when
`AVAILABLE`, and the diagnostic snapshot names the reason. Deliberately excluded:

| Candidate | Why it has no rule |
|---|---|
| CPU frequency, CPU times, context switches, interrupts | frequency may be nominal or unavailable; the counters correlate with utilization and would count it twice |
| `memory.available_bytes`, `used_bytes`, page faults, commit | overlap with used percent, swap and PSI; commit is overcommit accounting, not physical RAM; faults are not physical I/O |
| `network.interface.*` components, `speed_mbps` | components can duplicate bridge/veth traffic; speed is nominal |
| GPU memory, VRAM, temperature, clocks, `gpu.power_watts` | per-device values correlated with utilization; GPU watts are not total machine power |
| fan RPM, temperature limits, `battery.*` | no consistent physical origin; battery state is discrete |
| `process.*`, `sampler.collector.*` | feedback risk: sampler, scheduler, composer and synth affect them (global CPU still includes the app; it is not subtracted) |
| `perf.thread.*`, static inventory (`system.*`, counts, totals) | perf measures only the collector thread; inventory is not activity |
| total physical energy, DRAM bandwidth | no validated provider; never estimated from other metrics. The `energy` dimension is musical intent, not electrical energy |

### 2.2 Counter kinds and history

- `GAUGE` uses the published value. `RATE` uses the collector's per-second value
  as is (never `delta(rate)`, never divided by time again).
- `COUNTER` keeps the last `(timestamp, value)` pair and emits
  `(C₂ − C₁)/(t₂ − t₁)`. The first sample, a non-increasing time, or a decreasing
  value produce no signal; a drop resets the baseline.
- `DELTA`, `INVENTORY`, booleans/text and non-finite values never feed music.
- Series are keyed by `(name, device_id)`. Defaults: at most 2048 points per
  series (`HISTORY_CAPACITY`), 256 series (`MAXIMUM_METRIC_SERIES`), points older
  than 300 s expire (`HISTORY_SECONDS`, must cover the long horizon). Eviction,
  expiry and scope change clear the series' history, counter baseline,
  normalizer and caches. Monotonic time drives ages, windows, deltas, EMA, dwell
  and slew; UTC is kept for identification.

### 2.3 Horizons and features

Each `MetricFeature` publishes four summaries over real timestamps. The effective
window is `max(configured horizon, source window_seconds)`; a source updating
every 2 s gets no synthetic intermediate points.

| Horizon | Default | Valid range | Default recompute interval |
|---|---:|---:|---:|
| immediate | 0.5 s | 0.25–1 s | 0.25 s |
| short (main rule horizon) | 5 s | 2–10 s | 0.5 s |
| medium | 30 s | 15–60 s | 1 s |
| long | 180 s | 60–300 s | 5 s |

| Feature | Definition |
|---|---|
| current / min / max | valid values inside the effective window; current is the latest |
| mean | trapezoidal, weighted by monotonic duration between irregular points |
| median / p05 / p95 | empirical percentiles of the real points (no time interpolation) |
| MAD | `median(|x − median(x)|)` |
| trend | least-squares slope `cov(t,x)/var(t)` per second |
| volatility | square root of the trapezoidal temporal variance |
| peaks | count above `median + 3 × max(MAD, |median| × 0.01, 1e-9)` |
| persistence | fraction of points above the deadzone |
| active duration | sum of intervals between consecutive active points, clipped to the window |
| relative intensity | `(current − min)/(max − min)` clamped; 0 when constant |
| confidence | `clamp(max(min(n/4,1) × 0.5, coverage) × freshness × source_window_quality)`; coverage = first-to-last span / horizon |

**Incremental cache.** A new sample updates the current value and normalization
immediately, but each horizon's statistics are recomputed only when that
horizon's interval expires (`PC_MUSIC_MAPPING_*_FEATURE_INTERVAL`, 0.05–60 s
each; independent of the worker interval). Horizons that resolve to the same
effective window share one exact summary at the fastest requested interval; a
synthetic `mapping` horizon covers rule windows that match none of the four.
Exact formulas are kept (no approximate percentiles). Each feature exposes
`computed_at_monotonic`, `statistics_last_sample_monotonic`,
`last_timestamp_monotonic`, `cache_age_seconds` and `reused`, so a cached
statistic is never presented as recomputed; confidence is still refreshed by
freshness on every publication. Dimension aggregation is cached per dimension
behind a fingerprint of its sources, values, normalizations and trends (at most
12 entries); smoothing, dwell, hysteresis, slew, degradation and stale fading
still run on every update. Weights, directions and groups are prepared once at
construction. Per-recompute cost is `O(n)` scan plus `O(n log n)` sorts over the
window's points; a reused summary is `O(1)`.

### 2.4 Normalization

All inputs to dimensions are clamped to 0–1 and pass a deadzone (default 0.015).

- Percent and PSI: `clamp(percent/100)`; CPU/GPU/RAM are never rescaled by
  session extremes.
- Queue: `clamp(requests / STORAGE_QUEUE_SCALE)` (default 4 requests).
- Temperature: `clamp((°C − 20)/(90 − 20))`, a hypothesis applied only when an
  eligible sample exists.
- Byte rates and swap-derived rates:
  `base = clamp(log1p(max(0, rate)) / log1p(scale))`, with scales 10 000 000 B/s
  (network) and 50 000 000 B/s (storage/paging). After eight points in the main
  horizon a robust adaptive ceiling applies: median, p95 and MAD are mapped to
  the same log space; target ceiling `clamp(max(0.25, p95, median + 3·MAD))`;
  the ceiling moves toward it with `alpha = 1 − exp(−Δt / adaptation_seconds)`
  (default 60 s); an observation above `median + 6·max(MAD, 0.005)` is capped
  temporarily at `outlier_cap` (0.2); output is `base / ceiling` (ceiling ≥ 0.25),
  clamped to 1. The scale and effective `normalizer_ceiling` are published with
  each `NormalizedSignal`. This is a gradual heuristic, not an anomaly detector.
- **CPU trend.** For energy, rhythmic density and dynamics the CPU contribution
  is `clamp(cpu_normalized + cpu_trend / CPU_TREND_SCALE)` (default 100
  percentage points per second, range 1–1000): level and movement are one
  contribution, not two weighted sources. Transition pressure uses
  `clamp(|cpu_trend| / 20 pp/s)`.

### 2.5 The twelve dimensions

Every dimension is `normalized_0_to_1` and carries status, quality/confidence,
window, last measurement time, sources, transformations, weights and per-metric
contributions.

| Dimension | Default sources and weights | Musical reading (hypothesis) |
|---|---|---|
| `energy` | CPU 0.65; GPU mean 0.35 | overall activity |
| `tension` | CPU 0.4; RAM used 0.3; GPU 0.3; PSI + swap grouped as one pressure/paging family 0.15 | load and contention |
| `rhythmic_density` | CPU 0.35; storage read 0.30; storage write 0.30 | event density |
| `melodic_activity` | network sent 0.5; received 0.5 | melodic movement |
| `harmonic_complexity` | memory PSI 0.45; swap in/out 0.45 each, grouped as pressure/paging | harmonic richness |
| `texture_density` | RAM used 0.70; GPU 0.30 | number of voices |
| `brightness` | GPU 0.30; temperature 0.20 | register |
| `dynamics` | CPU 0.55; temperature 0.20 | loudness |
| `syncopation` | storage write 0.45; queue depth 0.55 | rhythmic displacement |
| `stability` | inverse of CPU/memory PSI (same pressure family) | less contention → more stability |
| `novelty` | network sent/received 0.35 each (no content inspection) | change and transformation |
| `transition_pressure` | magnitude of CPU trend over 20 pp/s | readiness for structural change |

A dimension is the weighted mean of its present normalized signals.
Multi-device values are averaged inside their family first; weights are then
renormalized over the families actually present, so a missing source never
enters as zero (with only CPU available, CPU takes the whole weight). Tension
groups PSI and swap into one family to avoid counting correlated pressure twice.

`MappingSnapshot.consumed_by_composer` lists the dimensions the selected composer
can consume (`energy`/`tension` for legacy, all 12 for the other modes). It does
not claim each value is eligible in every snapshot; the composer records what it
actually used (`dimensions_used`, sources, fallback reasons).

### 2.6 Smoothing and degradation

- **Smoothing:** time-dependent EMA `alpha = 1 − exp(−Δt/τ)` with attack
  τ = 2 s (`SMOOTHING_SECONDS`) and recovery τ = 4 s (`RECOVERY_SECONDS`).
- **Dwell** 0.5 s before a new target is adopted; **hysteresis** 0.02 band that
  keeps the previous target; **slew** limit 0.25 per second.
- **Partial loss:** remaining source groups are renormalized and the dimension is
  marked degraded if a previously accepted source disappeared or became
  incompatible. The first optional unavailability of a GPU with no history does
  not degrade CPU/RAM.
- **Total loss:** the dimension becomes `STALE` and its last value fades linearly
  over `STALE_HOLD_SECONDS` (5 s) from the last measurement. Composers accept only
  `AVAILABLE`, so a held value is for observability, never a new musical change.
  A fresh valid sample returns the dimension to `AVAILABLE`.

### 2.7 Configuration and diagnostics

All mapping variables are `PC_MUSIC_MAPPING_*` (full list and ranges in
[installation.md](installation.md)); they can also be set through
`MusicalMappingConfig`. Key ones: `ENABLED` (true), `UPDATE_INTERVAL`, the four
`*_HORIZON` and `*_FEATURE_INTERVAL` values, `NETWORK_INTERFACE`,
`STORAGE_DEVICE`, `CPU_WEIGHT`/`MEMORY_WEIGHT`/`GPU_WEIGHT`/`PRESSURE_WEIGHT`
(0.4/0.3/0.3/0.15 for tension), `DIMENSION_WEIGHTS` and `DIMENSION_DIRECTIONS`
(JSON overrides keyed `"dimension:metric"`, limited to declared pairs; direction
`1` or `-1`), the scales, `DEADZONE`, `HYSTERESIS`, `DWELL_SECONDS`,
`SMOOTHING_SECONDS`/`RECOVERY_SECONDS`, `SLEW_PER_SECOND`, `STALE_HOLD_SECONDS`,
`NORMALIZER_ADAPTATION_SECONDS` and `OUTLIER_CAP`.

`GET /api/stats` includes `musical_mapping` (dimensions, per-horizon features,
normalized signals with adaptive ceilings, contributions, rejections capped at
512 per snapshot, duplicates, accept counters, cache counters, degradation). The
route only serializes published snapshots. `MetricFeature.unit` is the raw unit,
`signal_unit` the derived one (e.g. bytes/s from a byte counter).

Headless diagnostic using the real sampler and mapper (no composer, audio,
FluidSynth or SoundFont):

```bash
./.venv/bin/python -m hardware_pulse.diagnostics --duration 5
./.venv/bin/python -m hardware_pulse.diagnostics --duration 5 --advanced   # opt-in perf source
./.venv/bin/python -m hardware_pulse.diagnostics --duration 10 --network-interface eth0 --storage-device sdd
```

---

## 3. Composer modes

`application.main()` selects exactly one composer from configuration:

| Configuration | Composer | What it does |
|---|---|---|
| `PC_MUSIC_COMPOSER_MODE=legacy` (config default) | `ComposerEngine` | fixed progressions; consumes only `energy`/`tension` |
| `autonomous` | `AutonomousComposerEngine` | theory-based phrase planner using all 12 dimensions ([§6](#6-autonomous-composer)) |
| `autonomous` + `PC_MUSIC_ORCHESTRATION_ENABLED=true` | `OrchestratedComposerEngine` | GM orchestration adapter over the autonomous composer ([§11](#11-orchestration-layer-opt-in)) |
| `autonomous` + `PC_MUSIC_GENRES_ENABLED=true` | `GenreComposerEngine` | multi-line genre composer ([§7](#7-genre-composer)) with genre engines ([§8](#8-genre-engines)) |
| … + `PC_MUSIC_LONGFORM_ENABLED=true` | `LongFormComposerEngine` | subclass of the genre composer driven by `LongFormDirector` ([§10](#10-long-form-composition)) |

Constraints, enforced at startup with an explicit configuration error: genres
and orchestration both require `autonomous`; genres and orchestration are
mutually exclusive (both would make instrumentation decisions over the same
material); long-form requires genres. `scripts/start.sh` runs autonomous +
genres + long-form with `PC_MUSIC_GENRE_MODE=manual`.

All composers implement the same contract toward the sequencer
(`get_next_step`, `bpm`, `skip_steps`, snapshots), so the sequencer, scheduler,
recording and event observers are shared.

### 3.1 Legacy composer

`ComposerEngine` is the original procedural composer with explicit beat and
state semantics. It uses 4/4 with 4 steps per beat (16 per bar); each of its four
progressions has four chords, one per bar, so a progression cycle is four bars.
The first state is progression 0, chord Cmaj9, step 0; chords change at the next
bar, and a random progression change may happen only at a cycle boundary (seeded
`random.Random`).

Its snapshot counters: `steps_emitted` (steps processed with an event list,
possibly empty), `steps_skipped` (expired positions advanced without events),
`steps_processed` (their sum; anchors absolute position), `beats_completed`
(`steps_processed // 4`), `measures_completed` (`// 16`), `cycles_completed`
(`measures // 4`), `next_step_index` (0–15) and `next_beat_position`.

Durations per role: keys 3.70 beats, pads 4.0, bass 1.75, kick/snare 0.20,
hi-hat 0.08, short keys 0.50, leads 0.12/0.25/0.50.

In this mode the sequencer's `after_step` reads the latest ready
`MappingSnapshot` and applies `energy`/`tension` after scheduling the current
step. Tension is converted to the legacy 0–100 scale and keeps the existing
state/section thresholds; energy drives activity thresholds. If tension is
unavailable and energy is available, energy may drive activity while stored
tension is preserved; with neither, no control is updated. The legacy method
`update_composition_state(TelemetrySnapshot)` remains for compatibility.

The voicing table (pitch classes interpreted from MIDI pitches; doublings are
part of the voicing; extensions may be omitted when function is kept):

| Chord | MIDI pitches | Reading |
|---|---|---|
| Cmaj9 | 48, 60, 64, 67, 71, 74 | C E G B D |
| Am9 | 45, 57, 60, 64, 67, 71 | A C E G B |
| Dm9 | 50, 57, 60, 64, 65, 69 | D A C E F A (fifth doubled) |
| Dm11 | 50, 57, 60, 64, 65, 67, 72 | D A C E F G C (E = 9th, G = 11th) |
| G13 | 43, 55, 59, 64, 65, 71 | G B E F; omits 5th/9th/11th, keeps 3rd, 13th, ♭7 |
| Fmaj7 | 53, 65, 69, 72, 76 | F A C E |
| B♭13 | 46, 58, 62, 65, 68, 79 | B♭ D F A♭ G; omits 9th and 11th |
| A7alt | 45, 57, 61, 67, 70, 77 | A C♯ G B♭(♭9) F(♯5) |
| G7♭13 | 43, 55, 59, 63, 65, 71 | G B E♭(♭13) F; omits 5th and 9th |
| E♭dim7 | 51, 63, 66, 69, 72 | E♭ G♭ A C |
| A♭maj7 | 44, 56, 60, 63, 67 | A♭ C E♭ G |
| D♭maj7 | 49, 61, 65, 68, 72 | D♭ F A♭ C |
| Gm7♭5 | 55, 67, 70, 73, 77 | G B♭ D♭ F |
| C7alt | 48, 60, 64, 70, 73, 75 | C E B♭ D♭(♭9) E♭(♯9) |

The theory core validates these fourteen labels/voicings without replacing the
table.

---

## 4. Music theory core

`hardware_pulse.music.theory` is a pure, deterministic, standard-library-only
package. It does not read sensors, generate events by itself, choose progressions
or touch native libraries. Public models are frozen dataclasses; formulas are
computed, not stored per key. Composers call it at planning time only. The rules
implement a documented subset of Western conventions, not a universal theory;
sources are in [music-research.md](music-research.md).

### 4.1 Pitches, intervals, scales, keys

- `Note(letter, accidental, octave)`: accidentals −2…+2; `Note.parse()` accepts
  `#`, `b`, `##`/`x`, `bb`. Without an octave a note is a spelling/pitch class;
  MIDI conversion needs an octave. C4 = MIDI 60, A4 = 69; frequency
  `A4 × 2^((midi − 69)/12)` with A4 = 440 Hz by default. Equality compares full
  spelling; `same_pitch_class()` and `same_sound()` compare sound.
  `transpose_semitones()` is chromatic (with sharp/flat preference);
  `transpose_by_interval()` preserves diatonic spelling.
- `Interval(number, quality, direction)`: `interval_between()` counts letters
  first, then semitones, so C♯–D♭ is a diminished second and F♯–C a diminished
  fifth while C–F♯ is an augmented fourth. Qualities P, M, m, A, d; doubly
  augmented/diminished intervals raise an explicit error.
- `build_scale(tonic, formula)` with `SCALE_FORMULAS`: major/Ionian, natural
  minor/Aeolian, harmonic minor, melodic minor, major and minor pentatonic,
  blues, chromatic, whole tone, both octatonics, Dorian, Phrygian, Lydian,
  Mixolydian, Locrian, plus melodic-minor and harmonic-minor modes and other
  colours added to the core (e.g. Lydian dominant, altered, Phrygian dominant,
  bebop). Melodic minor has an explicit convention: `jazz` (ascending form both
  ways) or `classical` with natural descending form.
- `KeyContext` relates tonic and mode to degrees (distinct from a `Scale`
  collection). Conventional signatures exist for major and natural minor up to
  seven accidentals; otherwise `None`. Circle-of-fifths distance,
  `relative()`/`parallel()` for major/natural minor.

### 4.2 Chords and voicings

- `build_chord(root, quality, extensions, alterations, omissions, bass)`.
  Qualities: major, minor, diminished, augmented, sus2, sus4, maj7, dominant 7,
  m7, mMaj7, half-diminished, dim7, aug7 (aliases `m7b5`, `dim7`, `aug7`,
  `major7`, `minor7`, `minor_major7`, `7`). Extensions 6/9/11/13 (a 9/11/13 on a
  seventh chord includes intermediate stacked thirds; `add_chord` adds only the
  named tone). Alterations `b5 #5 b9 #9 #11 b13`; b5 with #5, invalid
  omissions and removing the root are rejected. "alt" alone is not a formula.
- `ChordStructure.realize(root_midi, inversion, bass_midi, doublings)` →
  `ChordVoicing` (validated MIDI range, order, classes).
- `theory/voicings.py`: idiomatic voicings as MIDI sets — drop-2/drop-3/drop-2+4,
  shells (root + 3rd + 7th), rootless A (3-5-7-9) and B (7-9-3-5, 13th replacing
  the 5th on dominants), quartal, upper-structure triads.
- `theory/tensions.py`: chord tones, available tensions and avoid notes
  (genre-independent). On non-dominant chords a note a semitone above a chord
  tone is an avoid note and a whole step above is an available tension; on
  dominants only notes a semitone above the guide tones are avoided. Several
  engines filter their melodic scales through `available()`.

### 4.3 Harmony, cadences, modulation

- `build_diatonic_chord(scale, degree, voices=3|4)` and `harmonize_scale()`
  stack thirds on heptatonic scales only (pentatonic, whole-tone, octatonic or
  chromatic collections are refused). In natural minor v is minor; harmonic
  minor yields a major V with the leading tone.
- `analyze_chord()` returns degree, Roman numeral and an introductory function.
  Major: I/vi tonic, ii/IV predominant, V dominant, vii° dominant when its
  diminished leading-tone quality is present, iii prolongation. Minor: i/III/VI
  tonic, ii°/iv predominant, V (with major third) and vii° dominant; natural v
  gets no strong dominant. Other modes return an ambiguous/contextual function.
  `functional_possibilities()` lists what may follow; it never chooses.
- `secondary_dominant()` (V/ii in C = A7), `borrowed_chords()` (parallel
  major/minor), `tritone_substitute()` (A7 → E♭7),
  `dominant_tendency_resolutions()` (A7 → D: C♯→D, G→F♯).
- `identify_cadence()` recognizes authentic V–I/i, plagal IV/iv–I/i, half
  (ends on V), deceptive V–vi/VI and ii–V–I, reporting `local_resolution`,
  `phrase_end` (supplied by the caller) and `context_sufficient` separately: a
  V–I gesture does not prove formal closure.
- `compare_keys()` gives circle distance, common tones and pivot triads;
  `nearby_keys()` ranks a bounded candidate list; `Tonicization` and
  `Modulation` are records. The package never decides that a piece modulated.
- `theory/progressions.py`: generative tonal, modal and chromatic progressions,
  cadences, reharmonization and modulation plans over a light `ChordSymbol`.
- `theory/key_finding.py`: Krumhansl–Schmuckler key estimation (duration-weighted
  pitch-class histogram against the Krumhansl & Kessler profiles) and chord
  recognition from notes — analysis only; it ignores harmony and order.

### 4.4 Voice leading and counterpoint

- `score_voice_leading()` explains per-voice and total movement, common tones,
  leaps, crossings, spacing and configured tendency resolutions;
  `VoiceLeadingWeights` changes costs without making parallels or leaps illegal.
- `generate_voicings()` enumerates chord tones per `VoiceRange`, bounded to 8
  voices, 4096 candidates and 1 000 000 search nodes, sorted by score then pitch
  tuple. Results are "best among visited", not a global optimum.
- `analyze_counterpoint()` classifies parallel/similar/contrary/oblique motion,
  consonance by pitch class ({0, 3, 4, 7, 8, 9} semitones), dissonance,
  crossing and leaps on unspelled MIDI lines. `CounterpointRuleSet` optionally
  flags parallel perfects, crossings, strong-beat dissonance and unresolved
  dissonance. Default use is descriptive.
- `theory/counterpoint_gen.py` generates first species (dynamic programming with
  style-configurable costs), second species (passing/neighbour tones on weak
  halves), imitation/canon at an interval and delay, and a free counter-melody
  (contrary motion, moving while the melody holds).

### 4.5 Rhythm, timing, melody, expression, forms

- `theory/rhythm.py`: `Beat`/`Duration` as exact `Fraction`s of a quarter note;
  `TimeSignature` for simple, compound and asymmetric meters (2/4, 3/4, 4/4, 6/8,
  9/8, 12/8, 5/4, 7/8 with explicit grouping such as 2+2+3); `RhythmicEvent`,
  `place_rhythmic_event()` (metric accent), `RhythmicPattern` (detects
  syncopation), `Swing`, `Tuplet`.
- `theory/timing.py`: integer-tick generators (960 per quarter) — timelines and
  claves, Euclidean rhythms, polyrhythm, polymeter, hemiola, syncopation, swing,
  microtiming and rubato.
- `theory/melody.py`: phrase/sentence/period structure, motivic development,
  non-chord tones and ornaments (trill, mordent, turn, appoggiatura,
  acciaccatura, enclosure).
- `theory/expression.py`: dynamics ppp–fff mapped to velocity (an equal-step
  convention, not a standard) and articulation duration ratios.
- `theory/forms.py`: forms as data — binary, ternary, rondo, sonata, theme and
  variations, strophic, AABA 32-bar, verse–chorus, 12-bar blues, head–solos–head,
  build/drop. Engines instantiate them; the core only states what each form is.

### 4.6 Analysis

Structural measures (scale membership, common tones, out-of-scale notes, motion,
complexity) are reproducible counts. `evaluate_transition()` combines named
contributions (common tones, motion, scale adherence, function, cardinality)
into `tension_heuristic`; `stability_heuristic` is its complement, not an
independent observation. Neither measures perceived tension. In modal,
chromatic or non-tonal music a Roman-numeral reading may be ambiguous or
inappropriate.

An isolated benchmark (no sampler, no audio) exists:
`PYTHONPATH=src .venv/bin/python benchmarks/music_theory.py --iterations 100`.
The core has no cache.

---

## 5. Shared intent and eligibility

Every composer other than legacy reads dimensions through
`intent_from_snapshot` (`music/composition/context.py`). A dimension is used only
when it is `AVAILABLE`, finite, within `PC_MUSIC_COMPOSER_DIMENSION_MAX_AGE`
(10 s), above `MIN_CONFIDENCE` and `MIN_QUALITY` (0.2 each), has declared sources
and is not degraded. A future timestamp, stale sample or degraded snapshot is
refused with its own reason. Without an eligible snapshot (mapper disabled or
unavailable), the neutral policy applies: the configured key is kept, missing
preferences use 0.5, and the fallback reason is recorded. Neutral values are
never presented as telemetry.

---

## 6. Autonomous composer

`AutonomousComposerEngine` (`music/composition/`) plans phrases from the theory
core. It is split into intent/context, harmony, melody, bass, rhythm, motifs,
memory, evaluation, selection, planning and execution modules; theory formulas
are reused, never duplicated.

### 6.1 Flow

1. The runtime starts the sampler and publishes a first mapping.
2. `start()` fills a finite queue of phrases before the scheduler starts.
3. A dedicated worker keeps the buffer (`BUFFER_PHRASES`, 2–3) and wakes when at
   most one phrase remains.
4. `get_next_step(step_index)` only removes the ready event bucket and signals
   the worker; it never builds chords, melodies or candidates. `skip_steps()`
   advances the cursor and drops expired events; `stop()` signals and joins the
   worker.
5. A new snapshot affects only future decisions. Unstarted phrases may be
   invalidated and replanned at the next phrase boundary only after three
   *distinct* snapshots confirm a change above threshold (a repeated snapshot
   does not count). Events already handed to the scheduler are never moved.
6. If the worker falls behind, unplanned steps are silent and counted
   (`planning_gaps`); no activity is fabricated.

### 6.2 Dimension usage

| Dimension | Use |
|---|---|
| `energy` | MIDI velocity and overall event intensity |
| `tension` | desired tension, direction and cadence preference (never changes the key) |
| `rhythmic_density` | number of events, bass and percussion occupancy |
| `melodic_activity` | lead event density and willingness to move |
| `harmonic_complexity` | three- or four-voice diatonic structures |
| `texture_density` | keyboard voice count and pad presence |
| `brightness` | melody register |
| `dynamics` | velocity within MIDI limits |
| `syncopation` | rhythmic syncopation and bass approach notes |
| `stability` | probability of repeating a recognizable motif |
| `novelty` | probability of transforming a motif |
| `transition_pressure` | preference for dominant preparation at structural positions |

### 6.3 Planning

- A phrase is 2–8 bars (`PHRASE_MEASURES`, default 4) in 4/4, 16 steps per bar,
  one step per sixteenth. Theory `Fraction`/`RhythmicPattern` values are
  converted to `start_beat`/`duration_beats`.
- A phrase starts on a tonic-function chord when the mode has one and ends on a
  tonic candidate. In between, candidates come from `functional_possibilities()`
  over the diatonic chords of `harmonize_scale()`/`build_diatonic_chord()`; there
  is no table of full progressions. Secondary dominants, modal mixture and
  modulation stay theoretical resources here and are not applied automatically.
- Each chord gets a bounded voicing search (`MAX_VOICINGS`, 1–16) reusing the
  previous voicing for voice leading.
- Melody uses the context scale; pulse positions favour chord tones, weak
  positions may use scale tones; leaps over an octave are avoided; the last
  phrase note seeks a tone of the cadence chord. Patterns do not fill all 16
  slots, so rests are intentional.
- Bass combines root and, by density, third or fifth; high syncopation may add a
  diatonic approach to the next chord. Percussion keeps the GM instruments and
  uses aggregated density/syncopation.

### 6.4 Candidates, budget and evaluation

Per bar, the planner examines a truncated set of functional degrees, voicings,
rhythmic patterns and melodic continuations, ordered by the local RNG; searches
stop at candidate or node limits and no global Cartesian product is formed.
`OPERATION_BUDGET` (default 1024, 64–100 000) is split across bars and reserved
for harmony, rhythm, melody and voicing search; `operations_used` counts visited
candidates plus the maximum voicing-node reservation, a conservative
reproducible ceiling, not a CPU instruction count. The plan records
`candidates_visited`, `candidates_rejected` and `candidates_evaluated`.

Evaluation criteria (weights 0–10, partially overridable with the JSON in
`PC_MUSIC_COMPOSER_EVALUATION_WEIGHTS`):

| Criterion | Role |
|---|---|
| harmonic coherence | function, chord classes, structural accents |
| musical continuity | common tones, range, steps between notes |
| telemetry fit | match to eligible dimensions |
| motivic identity | similarity to presented material |
| development | resolution, contour and contextual transformation |
| variety | reduce mechanical repetition without maximizing novelty |

Hard constraints are independent of scores: existing instrument, pitch 0–127,
velocity 1–127, finite non-negative start, finite positive duration. A
dissonance that passes them may be accepted as a contextual preference. The
score is a local, explainable heuristic, not a measure of artistic quality.

### 6.5 Musical memory

`MusicalMemory` is in-memory deques only (no disk, no session persistence, no
telemetry). Defaults: 128 recent events, 8 phrases, 8 motifs, plus a bounded
window of harmonic degrees and tension. Short horizon: recent events, last degree
and voicing; medium: motifs and phrases for repetition and transformation; long
(summarized): configured tonal context and a short degree/tension window — not
full history and not learning. `MusicalMemorySnapshot` exposes counts, up to 16
recent lead pitches with intervals, rhythmic positions, durations, motifs,
degrees and a short tension window. No raw metrics, process names, payloads or
identifiers are stored; memory is discarded at shutdown.

Motifs are scale pitches in the lead register with durations in sixteenth steps,
generated from the local seed. Transformations: repetition, diatonic
transposition, chromatic transposition, interval inversion, retrograde,
augmentation, diminution, fragmentation, extension and rhythmic variation.
Chromatic transposition keeps the semitone shift and may leave the scale;
diatonic adaptation (projecting to the nearest scale degree) is a separate
operation. Every transformation revalidates MIDI and duration limits.

### 6.6 Configuration and observability

`PC_MUSIC_COMPOSER_*`: `MODE`, `SEED` (0), `KEY`/`SCALE` (C/major),
`PHRASE_MEASURES` (4), `CANDIDATES` (8, 1–16), `OPERATION_BUDGET` (1024),
`BUFFER_PHRASES` (2), `DIMENSION_MAX_AGE` (10 s), `MIN_CONFIDENCE`/`MIN_QUALITY`
(0.2), `MAX_VOICINGS` (4), `MEMORY_EVENTS` (128), `MEMORY_PHRASES`/
`MEMORY_MOTIFS` (8), `EVALUATION_WEIGHTS`. BPM comes from `PC_MUSIC_BPM`.

The composition snapshot reports key, chord, phrase/bar, goal, motif, dimensions
and sources used, up to 64 recent evaluations with the selected candidate
marked, search counts, last generation time, memory, steps, planned events,
replans, gaps and failures.

---

## 7. Genre composer

`GenreComposerEngine` (`music/genres/`) is a multi-line composer: its planner
writes every line itself and decides formation, channels and programs while
composing. It plans one to two phrases ahead on its own thread.

### 7.1 Activation and configuration

```bash
PC_MUSIC_COMPOSER_MODE=autonomous
PC_MUSIC_GENRES_ENABLED=true
PC_MUSIC_GENRE=jazz                 # default lofi; any of the 16 runtime genres
PC_MUSIC_GENRE_MODE=manual          # or auto
PC_MUSIC_GENRE_ALLOWED=jazz,lofi    # auto mode; empty = AUTO_GENRES
PC_MUSIC_GENRE_MIN_DWELL_PHRASES=4
PC_MUSIC_GENRE_HYSTERESIS=0.08
PC_MUSIC_GENRE_MAX_POLYPHONY=32
PC_MUSIC_GENRE_METER=7/8            # optional: fixes the meter
PC_MUSIC_GENRE_GROUPING=2+2+3       # optional, requires METER
PC_MUSIC_GENRE_BPM=0                # 0 = derived from genre/energy; else beat-unit BPM
```

### 7.2 Runtime genres

`GENRE_NAMES` (`music/genres/profiles.py`) has 16 runtime genres: `lofi`,
`jazz`, `ambient`, `rock`, `metal`, `electronic`, `classical`, `orchestral`,
`hard_rock`, `progressive_rock`, `alternative_rock`, `blues_rock`, `pop_rock`,
`power_metal`, `progressive_metal`, `symphonic_metal`.

`AUTO_GENRES` — the default set for telemetry-driven automatic selection — is
the first eight. The eight newer specialized styles are **manual-only by
default** until validated by ear. "Manual-only" is only a default: manual
selection (`PUT /api/genre`, Studio) works, the Studio lists every genre
(including in the "allowed in automatic mode" box), and if the user allows a
style, automatic selection picks it by affinity like any other.

The eight original profiles differ structurally, not only by BPM and timbre:

| Genre | Harmony | Rhythm / meter | Melody | Bass / accompaniment | Percussion |
|---|---|---|---|---|---|
| Lo-Fi | maj7, 6/9, maj9, m7–m11, 9/13; chromatic approach, borrowing, deceptive | 4/4, swing 3/5, laid-back | relaxed, rests, anticipations | sparse with anticipation; strummed keys | soft kick/side-stick |
| Jazz | ii–V–I, extensions, 7♭9/7alt/7♯11, tritone sub, tonicization, passing dim | 4/4 or 3/4, swing 2/3, triplets, 3:2 | chromatic approach, enclosure | walking bass; shell comping avoiding melody attacks | ride, hi-hat foot, snare comping |
| Ambient | add9, maj7♯11, m9/m11, sus; modal (Lydian/Dorian), pedals | 4/4, 3/4, 6/8; 3:2 and 4:3 | long notes, few attacks | sustained pedal; open/quartal pad; polyrhythmic shimmer | optional, sparse |
| Rock | power chords, triads, add9; Mixolydian/Aeolian, borrowing | 4/4 (12/8 shuffle) | repeated riff with variation; glissando | bass locked to kick; marcato power chords | backbeat, crash, fills |
| Metal | power chords, tonic pedal, Phrygian/Aeolian/harmonic, secondary leading tone | 4/4, 7/8, 5/4, 12/8; 16ths; 3:2, 4:3 | riff, tremolo, trill | palm-muted 16ths with group accents | bounded double kick, ride |
| Electronic | triads/add9/m7, sus, borrowing, pedal | 4/4 four-on-the-floor, 3:2 | short repeated/transformed hook | synth-bass ostinato; arpeggio (hemiola); stabs | kick every beat, clap, polyrhythmic claves |
| Classical | functional triads and sevenths; secondary dominants, leading tones, tonicization | 4/4, 3/4, 6/8, 2/4 | lyrical, antecedent/consequent, suspensions, appoggiaturas, trills | functional bass with inversions and passing tones; Alberti | none |
| Orchestral | add9/madd9, modal borrowing, deceptive, pedal | 4/4, 3/4, 6/8, 9/8 | lyrical with climax | strings (sustain/tremolo/pizzicato), contrabass, harp, selective brass and timpani | bass drum/cymbals at climax and cadence |

`lofi`, `ambient`, `electronic`, `classical` and `orchestral` play through these
generic generators. `rock`, `metal`, `jazz` and the eight newer styles have
specialized engines ([§8](#8-genre-engines)).

### 7.3 Phrase pipeline

```text
GenreSelector → plan_genre_phrase:
  formation → harmonic skeleton (or engine progression) → drums → melody
  → reharmonization → bass / harmony / pad / counter / arpeggio / reinforcement / timpani
  → instrument adaptation → articulation → humanization → limits → dynamics
→ MusicalEvent (channel, GM program, CC7/10/11, controls) → sequencer
```

| Module | Responsibility |
|---|---|
| `timing.py` | `Meter`, integer ticks (960/quarter), accents, beats, subdivision, swing, tuplets, polyrhythm, exact conversions |
| `profiles.py` | typed `GenreProfile`s (harmonic, rhythmic and melodic language, roles, formation, dynamics, humanization, affinity) |
| `harmony.py` | chord vocabulary over `theory.chords`, functional grammar, devices, melody-checked reharmonization |
| `lines.py` | generic melody, bass, accompaniment, pad, counter-melody, arpeggio, reinforcement, timpani, drums |
| `formation.py` | formation policy (number of lines ≠ note density) |
| `articulation.py` | articulation realization, deterministic humanization, safety limits |
| `selection.py` | manual/auto selection with hysteresis, dwell and bounded history |
| `directive.py` | optional `PhraseDirective` from the long-form director |
| `planner.py` | one complete phrase, timed per stage |
| `engine.py` | runtime composer contract and snapshots |

### 7.4 Time, meter and dispatch

- Positions are integers at 960 ticks per quarter (divisible by 2, 3, 4, 5, 8,
  16, 32), so quarters, eighths, sixteenths, triplets, dots, ties,
  anticipations and syncopation are exact.
- Meters: 2/4, 3/4, 4/4, 5/4 (3+2, 2+3), 7/8 (2+2+3, 2+3+2, 3+2+2), 6/8, 9/8,
  12/8. 7/4, 11/8 and 13/8 are not available.
- **BPM unit:** simple meters count the quarter, compound meters (6/8, 9/8,
  12/8) the dotted quarter, 7/8 the eighth. The scheduler stays in quarters per
  minute; `Meter.quarter_bpm()` converts (6/8 at 60 = 90 quarters/min). Both are
  exposed. 6/8 and 3/4 share bar length but differ in accents (0/1440 vs
  0/960/1920), subdivision and beat unit.
- The sequencer's 16-step loop is a **dispatch grid** of 240 ticks; bars come
  from the `Meter` (7/8 = 14 steps, 5/4 = 20, 12/8 = 24). Each event is converted
  once from an absolute integer tick, so there is no accumulated drift.
- Swing delays only the second eighth of each pair (Lo-Fi 3/5, Jazz 2/3) and only
  in binary subdivision. Tuplets replace whole beats; 3:2 and 4:3 polyrhythms
  coincide at cycle start.
- Without long-form, tempo changes only on a genre change (phrase boundary).

### 7.5 Harmony and reharmonization

1. **Skeleton:** up to six candidates from the genre's weighted grammar with a
   cadence (authentic, half, plagal, deceptive, modal, Phrygian, open), scored on
   cadence coherence, common tones, target tension and variety versus the previous
   phrase (repetition tolerance is higher in rock/metal/electronic). Phrases
   alternate antecedent/consequent (antecedents favour half cadences). Engines
   that set `OWNS_PROGRESSION` replace this step with their own progression.
2. **Qualities:** each diatonic degree becomes a spec from the genre vocabulary;
   `harmonic_complexity` moves the choice from simple to rich. Spelling is
   validated by the theory core; ♭II/♭III/♭VI/♭VII roots use flats; a spelling
   failure falls back to a triad with a recorded reason. Voicings drop the fifth
   first; shells use 3rd/7th/tension.
3. **Devices per slot:** secondary dominant, secondary leading-tone dim7,
   tonicization (ii/x–V/x), tritone substitution, chromatic approach, passing dim,
   modal borrowing, deceptive cadence, suspended chord, pedal (slash chords).
   Tonicization is local; the phrase key does not change.
4. **Reharmonization after the melody:** each alternative is scored by
   compatibility with the melody notes over its slot (chord tone 1.0, available
   tension 0.65, avoid note on a strong beat 0); alternatives below 0.55 are
   rejected. The opening tonic is preserved, a budget of 12–45 % of slots per
   phrase follows complexity, and a genre-affinity gate applies. Each decision is
   in the snapshot (`reharmonization`).

### 7.6 Melody

Per-bar rhythm comes from density/activity and the genre's syncopation, with
optional triplets; riffs and hooks may repeat bars (`melody_repeated_bars`);
classical reuses the antecedent rhythm in the consequent. Step 1 chooses
**structural notes** (strong beats, chord onsets, final note) among chord tones,
guided by contour (arch peaking around 62 %, wave, riff, hook) and the previous
motif transformed (repetition, transposition, inversion, retrograde). Step 2
fills with **classified notes**: passing, neighbour, chromatic approach,
anticipation, suspension (resolving down by step), appoggiatura or diatonic step.
Four candidates are evaluated (strong-beat fit, step vs. preference, leap
recovery, single climax, repetition, motivic identity). Involuntary repetitions
above the genre limit are broken and counted (`melody_repetition_breaks`).

### 7.7 Lines, channels and counterpoint

Each line has its own GM function, register, rhythm and fixed channel
(`ROLE_CHANNELS`): `harmony` 0, `pad` 1, `bass` 2, `melody` 3, `counter` 4,
`arpeggio` 5, `reinforcement` 6, `timpani` 7, `drums` 9. Melody, harmony, pad,
bass and drums keep the legacy channels and instrument names (`lead`, `keys`…) so
per-role mute, lead capture and diagnostics address the same sources.

Line types: counter-melody (`contrary`), guide-tone line (`guide_tones`, jazz),
response in melody rests (`response`, inverted fragment), complementary comping
(avoids melody attacks), arpeggio/ostinato, pad/texture, selective brass
reinforcement (climax bar and cadence only), timpani (tonic/dominant) and
complementary percussion. The counter-melody picks chord tones below the melody
minimizing a motion cost (contrary 0, oblique 0.6, similar 1.6, parallel 3.0;
parallel fifths/octaves +6), preferring thirds/sixths; motions are counted
(`counter_motion_*`). Under long-form, `imitation`, `thematic` and `canon` modes
are added ([§10.8](#108-structural-harmony-and-counterpoint)).

### 7.8 Formation

The number of lines follows `0.6·texture + 0.25·energy + 0.15·dynamics` within
the genre's minimum/preferred/maximum and its `entry_order`; each line's note
density follows `rhythmic_density`. Low texture means **sparse accompaniment**
(e.g. melody + keys), not a solo; the minimum formation includes the main line in
lo-fi, jazz, ambient, classical and orchestral. At most two lines change per
phrase. Intentional solos exist only in jazz and classical (rare, per-genre
`solo_break_probability` in `profiles.py`) with melodic activity > 0.6, and are
labelled. Without eligible telemetry the
preferred formation is used explicitly; a missing dimension uses 0.5 with a
reason.

### 7.9 Articulation, MIDI controls and humanization

`MusicalEvent.controls` carries typed `ControlPoint`s from an allow-list
(CC1, CC5, CC11, CC64, CC65 and pitch bend); arbitrary MIDI cannot be expressed.
The scheduler sends offset-0 points right before the note-on, queues the rest on
the same tempo map, and resets every controller a note touched when it ends
unless another sounding note on the channel still uses it. Pitch bend is signed
14-bit; with the GM default range of ±2 semitones, 4096 = one semitone. The range
is never changed via RPN, so a synth with another range bends by a different
interval.

| Articulation | Realization |
|---|---|
| normal, tenuto | duration/velocity as written |
| legato | lasts until the next attack, never overlapping the same note |
| staccato | 50 % duration |
| marcato | velocity +14, 75 % duration |
| accent | velocity +10 |
| palm mute | short, softer note (timbre depends on the preset) |
| sustain | CC64 127 at the attack, released at note end |
| strum | staggered attacks per voice |
| tremolo | measured 32nd repetition, bounded |
| trill | alternation with the upper scale neighbour |
| glissando | short approach scale |
| ornament | brief upper-neighbour appoggiatura |
| pizzicato | GM program 45 when the role uses strings; otherwise a short note (counted fallback) |
| expression | CC11 per event (affects the whole channel) |
| vibrato | CC1 ramp over the second half of the note (notes ≥ 240 ticks) |
| portamento | CC65 127 + CC5 time, legato duration |
| bend | pitch-bend scoop from −1 semitone to centre in the first quarter of the note |
| bend_full | whole-step bend from −2 semitones (GM range limit) to the target in the first half |

The audible effect of every articulation depends on the SoundFont preset.

**Humanization** is deterministic (seed `seed·1 000 003 + phrase`): bounded
±N-tick offsets per genre plus laid-back feel in lo-fi; kick/snare on whole beats
stay anchored; a dynamic arch (crescendo to the climax, decrescendo at the
cadence); velocity jitter and CC11. **Agogic shaping** (classical, orchestral,
jazz, lo-fi, ambient) delays the climax note slightly and the phrase-final note,
at most 36 ticks (≤ 3.75 % of a beat), melody only, applied once to absolute
ticks (no drift). Everything stays inside the phrase.

### 7.10 Runtime safety

- Every note ends by the end of its phrase, so program changes at phrase
  boundaries are safe.
- Same channel/pitch: a simultaneous duplicate is dropped, an overlap trimmed.
- Per-role limits (e.g. monophonic bass) trim the oldest voice before dropping.
- Global polyphony (default 32): lower-priority roles yield first.
- Percussion is restricted to GM notes 35–81 on channel index 9; programs per
  channel stay fixed while a genre plays.
- Drops by reason (`polyphony_role`, `polyphony_global`, `duplicate_channel_pitch`,
  `overlap_same_channel_pitch`, `outside_phrase`, …) are separate from adjustments
  (`clipped_at_phrase_end`, `overlap_trimmed`).
- Bounded queues per step; 1024 timing samples; 16 decisions; 8 phrases. A
  planning failure becomes counted silence.

### 7.11 Genre selection

`GenreSelector` is manual or opt-in automatic. Automatic selection compares
*eligible musical dimensions* (never raw sensors) with each genre's affinity
profile; no metric maps directly to a genre. A change needs the hysteresis margin
(`GENRE_HYSTERESIS`, 0.08) and the minimum dwell (`GENRE_MIN_DWELL_PHRASES`, 4).
With no eligible dimension, the current genre is kept and the reason is explicit.
Changes apply only at phrase boundaries. `PUT /api/genre` switches between
`{"mode":"manual","genre":"jazz"}` and `{"mode":"auto","allowed":[…]}` (local
origin only) from the next unplanned phrase. Without long-form, already planned
phrases are not redone, so a change can take up to about two phrases; long-form
retracts the unstarted phrase ([§10.12](#1012-genre-transitions)).

---

## 8. Genre engines

### 8.1 Contract

The phrase planner keeps the shared pipeline (skeleton, melody candidates,
reharmonization, articulation realization, limits, humanization, structural
dynamics); a **genre engine** (`music/engines/contracts.py`) owns the generation
strategy of the lines it specializes. `GenreEngine` is the base class, delegating
every line to the generic generators:

- lines: `drums(frame, spec)` → notes and kick positions (the bass locks to
  them), `bass(frame, spec, kicks, previous_pitch)`, `harmony(frame, spec,
  melody)`, `melody(...)`, `counter(...)`, `pad(...)`;
- form: `begin_phrase(...)` returns the engine's section name for the phrase
  (or translates `director_section` when a long-form director owns the form);
  `required_roles(section)`; `DIRECTOR_SECTIONS`;
- harmony and keys: `OWNS_PROGRESSION` and `progression(...)` (the engine decides
  the chord progression instead of the shared skeleton); `phrase_key(...)` (an
  engine may modulate, never overriding a director's tonal plan);
  `phrase_meter(...)` (an engine may change meter at its own section boundaries,
  never under a director; the beat unit and tempo stay);
- `dynamics_curve(section)` (ignored when the director supplies a curve).

`EngineInfo` holds `style_id`, label, family, version, status,
`runtime_genre`, `specialized_roles`, techniques and limitations; `as_dict()`
lists `generic_roles` as the capabilities not specialized. `TechniqueSupport`
documents each instrumental technique stage by stage: whether the engine knows
where it belongs, which articulation name it writes, how it is represented in
MIDI, and what the synthesizer is expected to reproduce (with its external
limit). A future instrument engine can replace the MIDI realization keyed by the
same articulation name without changing composition.

Engine principles: one instance per composer (memory never shared between
concurrent composers; the planner creates a fresh one when none is passed);
`EngineMemory` keeps at most 8 items per bucket (grooves, riffs, fills, licks)
to avoid immediate repetition; all randomness comes from `frame.rng`, so a seed
reproduces a phrase; engines run on the planner thread, never in the audio path;
runtime genre ids stay stable, so recording, journal, MIDI/WAV export and stems
need no engine-specific code. Recording manifests record engine provenance.

### 8.2 Registry and status policy

`engines/registry.py` catalogs **43 styles** in families rock, metal, jazz,
brazilian, pop, electronic, classical, atmospheric, blues, reggae, funk and soul.
`engine_for(runtime_genre)` returns a fresh specialized engine or the generic
base; `summary()` reports counts by status.

| Status | Meaning |
|---|---|
| `planned` | no specialized engine; if a closest legacy runtime genre exists, the style is not offered as itself |
| `in_progress` | specialized lines exist for some roles only |
| `blocked` | real external impediment |
| `technically_complete` | every applicable requirement has functional evidence (tests) |
| `auditively_validated` | after human listening — never inferred from tests |

Current state: **11 specialized engines, all `technically_complete`, none
`auditively_validated`**:

| Style id | Runtime genre | Version | Specialized roles |
|---|---|---|---|
| `classic_rock` | `rock` | 0.3.0 | drums, bass, harmony, melody, counter, pad |
| `hard_rock` | `hard_rock` | 0.1.0 | drums, bass, harmony, melody, counter |
| `progressive_rock` | `progressive_rock` | 0.1.0 | drums, bass, harmony, melody, counter, pad |
| `alternative_rock` | `alternative_rock` | 0.1.0 | drums, bass, harmony, melody, counter |
| `blues_rock` | `blues_rock` | 0.1.0 | drums, bass, harmony, melody, counter |
| `pop_rock` | `pop_rock` | 0.1.0 | drums, bass, harmony, melody, counter, pad |
| `heavy_metal` | `metal` | 0.4.0 | drums, bass, harmony, melody, counter, pad |
| `power_metal` | `power_metal` | 0.1.0 | drums, bass, harmony, melody, counter, pad |
| `progressive_metal` | `progressive_metal` | 0.1.0 | drums, bass, harmony, melody, counter, pad |
| `symphonic_metal` | `symphonic_metal` | 0.1.0 | drums, bass, harmony, melody, counter, pad |
| `jazz` | `jazz` | 0.4.0 | drums, bass, harmony, melody, counter |

`lofi`, `ambient`, `electronic`, `classical` and `orchestral` are `planned` in
the catalog and play through the generic genre generators. The remaining 27
styles are `planned` with no runtime genre. A new subgenre needs its own runtime
profile (or a profile variant); the registry already separates `style_id` from
`runtime_genre`.

### 8.3 Shared engine infrastructure

- `engines/form.py`: engines declare form *templates* (section sequences with
  optional repeats). A composition is one pass through a template; the next
  composition uses a different template, so consecutive pieces differ in length
  and order. A section tells line generators what to do (state the theme, vary
  it, improvise, play the riff, rest) and its intensity relative to energy.
- `engines/melodic.py`: the `Improviser` builds a line *target to target*: the
  phrase is cut into question/answer cells, each with a rhythm from the genre
  vocabulary and a breath; strong positions are chord-tone targets ranked by the
  vocabulary (guide tones in jazz, roots/fifths in rock) near a contour goal that
  rises to a climax; weak positions are connectors (scale, chromatic, arpeggio,
  neighbour); questions end open, answers stable; recently used licks (interval
  4-grams in `EngineMemory`) are rejected.
- `engines/riffs.py`: style-neutral riff events (`pedal` low note or `stab`
  power chord, interval above the bar root, octave shift) and pure development
  operations that keep identity while changing one dimension: `fragment` (head
  repeated), `displace` (accent shifted by an eighth), `augment` (half time),
  `accelerate` (pedal becomes tremolo), `power_swap` (pedal ↔ power chord),
  `extend` (tail becomes a sustained stab), `register_up`, `vary` (melodic
  variation of a stab).
- `engines/rock_harmony.py`, `jazz_harmony.py`, `jazz_theme.py`: engine-owned
  harmony and head composition.
- Evaluation (offline only): `engines/sampling.py` builds multi-phrase
  compositions with one engine instance; `engines/identity.py` and
  `engines/analysis.py` measure style identity, variety, coherence and
  repetition **from performed notes only** (role, tick, pitch, velocity,
  duration), never from genre ids, programs, tempo or generator tags. The
  identity classifier standardizes documented [0, 1] features by the calibration
  set's within-style deviation and assigns the nearest style centroid; separation
  is centroid distance over internal dispersion. Note classes: chord tone,
  available tension, approach, intentional dissonance, anticipation, unjustified;
  plus resolution rate and riff development (exact, transposed, fragment,
  rhythmic, new). When a half-bar of `harmony` is a broken chord (≥ 3 single-note
  attacks and ≥ 3 pitch classes) — or riff dyads over the same bass note — the
  heard chord is the union of the notes actually played; nothing is inferred.
  The analyzer is genre-neutral and does not know the key, so intentional genre
  conflicts (blue notes over major chords, chromatic metal chugs) still count as
  unjustified; no exceptions were added to hide them.
  Known metric limits: the "development" group reads only the `melody` role
  (riff development is reported separately); a repeated pedal riff reads easily
  as "fragment"; accent displacement is not detected; `augment` uses the first
  half of the riff and counts as a fragment; the `pad` role is excluded from the
  implied harmony (drone pads read as pedals). Engines were not tuned to the
  metrics.

### 8.4 Classic Rock (`classic_rock` → `rock`, v0.3.0)

- **Harmony** (engine-owned, `RockHarmonist`): corpus vocabulary from de Clercq &
  Temperley — I, IV, V, ♭VII, vi/VI, IV more frequent than V, fourth motion both
  ways; plagal IV–I sectional cadences, double plagal ♭VII–IV–I, Aeolian
  ♭VI–♭VII–i. Sections are four-bar loops: a verse returns with its loop
  (identity) and may swap one chord with the same function (development); the
  bridge leaves the tonic and ends on V; the chorus closes IV–I before a new
  section. Verse/chorus dynamic contrast.
- **Modulation:** late "truck driver" lift (+1/+2 semitones, no return) in some
  songs with at least two choruses (chance drawn per song in `rock.py`); never
  under the long-form director.
- **Drums:** backbeat on 2 and 4 is a hard constraint in 4/4 (half-time keeps it
  on 3); kick *cells* from an idiomatic vocabulary (always on beat 1); bars in an
  A A A′ B riff form (A′ varies one kick, B carries the fill); ghost notes,
  hi-hat openings and ride/hat choice by complexity and energy; five procedural
  fill types, never the same fill twice in a row. Grooves straight, driving,
  half-time, floor tom.
- **Bass:** locks to the kick, root-centred with fifth/octave moves and a scale
  or chromatic approach into every chord change; more melodic in verses.
- **Rhythm guitar (`harmony`):** power chords (root, fifth, octave — never
  thirds) or triads by section, with a per-phrase cell: ringing, palm-muted
  eighth chug, syncopated stabs or push. Optional organ per song.
- **Melody/solo:** improviser with a pentatonic + blue-note vocabulary; a hook
  per section stored literally for returns; the bridge derives from the verse hook
  (inversion/fragmentation/augmentation); solo sections with 16th bursts, half-
  and whole-step bends, vibrato and slides. Counter: guitar answers only in
  melody gaps.
- **12/8:** specialized compound groove (dotted backbeat, root–fifth bass).
  Other meters fall back to the generic generators.
- **Telemetry:** energy → groove, density, harmonic rhythm, bends, solo
  intensity, dynamics.

### 8.5 Hard Rock (`hard_rock`, v0.1.0)

Not "louder classic rock" nor "lighter metal":

| | Classic Rock | Heavy Metal | Hard Rock |
|---|---|---|---|
| Riff | triads/strum | pedal + modal stabs, independent of harmony | **outlines the progression** (follows each bar's root): power-chord call + low blues response ending on the root |
| Feel | straight | straight | straight **or shuffle** (2:1 triplet offbeats) |
| Harmony | corpus vocabulary | Aeolian/Phrygian, tritone, pedal | Mixolydian I–♭VII–IV–I / I–♭VII–IV–V, I–IV–V, one-chord riff, double plagal, ascending pentatonic i–♭III–IV–♭VI, 12-bar blues in the solo |
| Bass | locked to kick | doubles the riff | eighth-note backing, occasional unison, boogie (fifth–sixth) |
| Drums | rock grooves | Garza feels, blast | strong, double and delayed backbeats; crash on pushes |
| Solo | — | harmonic minor / Phrygian dominant | blues scale over a whole 12-bar chorus, bends |

- **Form:** four templates, all with an intro on the riff — solo between the
  second chorus and third verse (`classic`), extended outro solo (`outro_solo`),
  solo after the first chorus (`early_solo`, rare), and `classic_bridge`.
- **Riff types**, composed once per section: call-and-response, anthem (chorus,
  ringing chords with a push), drive (solo), boogie (shuffle, one chord). The push
  anticipates the next bar's chord. Returning sections repeat riff and loop
  literally. Development: `fragment`, `displace`, `extend`, `vary`.
- In the verse the vocal line (played by the lead guitar) takes odd bars and the
  riff response answers in even bars. Low complexity favours one-chord or I–IV–V.
  The solo spans three phrases that add up to a 12-bar blues; harmonized dual
  leads in thirds.
- **Techniques:** power chord, palm mute, shuffle, boogie, bend, vibrato, legato,
  dual lead; slide is not written. Programs GM 29/30/34. No pad (no source
  describes one).
- No engine-initiated modulation (no source); under the director, keys are
  deferred to section boundaries. Only 4/4 is specialized; other meters use the
  generic composer with an explicit warning.

### 8.6 Progressive Rock (`progressive_rock`, v0.1.0)

- **Form:** a suite in movements — `overture` (theme A), `verse` (theme B),
  `interlude` (long solo over a vamp, 2–3 phrases), `development` (theme A
  transformed), `finale` (theme A over the overture's chords), `coda`; templates
  `suite_a`, `suite_b`, `suite_c`.
- **Meter per movement** (`phrase_meter`, called after `phrase_key`): the
  interlude uses the song's odd meter (7/8 2+2+3, 7/8 3+2+2 or 5/4 3+2); the
  development uses it in some songs (drawn per song). The quarter-note BPM never changes. Under
  the director, the director's meter always wins.
- **Key:** the development modulates by common chord to the dominant (the old
  tonic becomes IV), by chromatic mediant (+3/−4) with a guaranteed common tone,
  or directly up a whole step; the finale returns home. Under the director, deferred
  to section boundaries.
- **Harmony:** modal loops with extended chords (m9, m11, maj7, maj9, add9,
  sus2/sus4, 9, maj7♯11), no power chords; the interlude is a 1–2 chord vamp.
- **Organ (`harmony`, GM 17/18):** one chord per meter group with voice leading;
  in the interlude a 3- or 5-eighth ostinato against the bar (polymeter),
  transposed to the chord sounding at each instant and built from chord tones.
- **Bass:** root on the first group, fifth on later groups, step approach to the
  next chord; doubles the ostinato in the interlude.
- **Drums:** backbeat in 4/4; in odd meters kick on the groups and snare on the
  start of the last group; at higher energy one off-beat snare accent per bar;
  tom fill at phrase end; tacet in the coda at low energy.
- **Melody:** synth lead (GM 81) plays the themes in phrases following the meter
  groups; theme A is developed by inversion, fragmentation, augmentation or
  retrograde; the interlude solo uses the mode filtered by available tensions plus
  chord tones. **Counter:** imitation a sixth below, one group late, in the
  development and finale. **Pad:** Mellotron imitation (GM 49/53) in overture,
  development, finale and coda. Guitar GM 30/27.
- **Limits:** the finale repeats theme A's rhythm and first 3–5 pitches, then the
  improviser re-fits notes to the contour, so the return is not literal; tempo is
  constant within the suite; Mellotron and Hammond are GM approximations.

### 8.7 Alternative Rock (`alternative_rock`, v0.1.0)

- **Forms** (all with dynamic contrast): `quiet_loud` (soft verse, loud chorus),
  `build` (rising pre-chorus ending in three stop-start hits), `loud_verse` (a loud
  verse that grows gradually). Extended coda.
- **Harmony:** six sourced loop shapes — non-functional major triads on I, ♭III,
  IV, ♭VI; Aeolian ♭VI–♭VII–I; double plagal ♭VII–IV–I; I–♭VII–I neighbour over a
  tonic pedal; pedal under moving triads; chromatic mediants (one common tone).
  The 7♯9 "Hendrix chord" appears as colour driven by tension, voiced 1–3–♭7–♯9.
- **Texture:** quiet verses founded on bass and drums with clean jangle
  arpeggios (sus2/add9 colour, a design choice; durations cut at the bar line);
  loud sections with eighth-note power-chord downstrokes; a feedback drone
  counter-line in loud sections (design). Clean guitar GM 28, distorted 30,
  bass 34.
- **Bass:** melodic three-note pattern under the verse, eighths in the chorus.
- **Drums:** rim in the verse, snare in the chorus, crescendo into the chorus,
  stop-start hits.
- **Melody:** pentatonic plus chord tones, filtered by the core's
  available-tension rule; not bound to chord tones (melody–harmony independence).
  No solos (the source puts the focus on riffs). Hook per section; the loud verse
  reuses the verse hook; loop, pedal and bass cell fixed per section.
- **Modulation:** optional last-chorus lift of a half or whole step (drawn per
  song). Energy drives intro and verse.
- **Limits:** fuzz, feedback and drop D are GM approximations; shoegaze,
  post-punk and jangle appear as textures, not separate styles; a restated hook
  keeps its intervals over a new chord (shared-improviser residue).

### 8.8 Blues Rock (`blues_rock`, v0.1.0)

- **Form:** the whole song lives in blues forms — 12-bar (last line V–IV–I–I),
  quick change (IV in bar 2), 8-bar (I V7 IV7 IV7 I V7–IV7 I V7), 16-bar
  (bars 1–4 extended) and the minor blues (i7 i7 i7 i7 iv7 iv7 i7 i7 ♭VI7 V7 i7 i7)
  in minor mode. Script: intro on the form's last line → two sung AAB choruses →
  solo of 2–3 choruses → final chorus ending on I. A continuing chorus ends on V
  (turnaround).
- **Harmony:** dominant sevenths throughout; m7 on i/iv of the minor blues.
- **Melody:** minor pentatonic over the major structure, the blues scale over
  all changes in the solo. Blue-note b3→3 scoop via `bend`; `bend_full` in solos.
  AAB lines: A stored per song, A′ repeated over IV, B concludes. Inside each
  4-bar line the voice takes bars 1–2 and the guitar answers in bars 3–4 (design).
- **Rhythm:** straight eighths by default, sometimes a shuffle (drawn per song);
  backbeat on 2 and 4, crash at chorus start, turnaround fill.
- **Bass:** boogie in the theme, walking with chromatic approach in the solo.
  **Comping:** boogie 1–5/1–6/1–♭7/1–6 on every half bar.
- **Solo:** several choruses whose intensity grows chorus by chorus (design);
  energy drives solo intensity and the ride choice. Guitars GM 29/30, bass 34.
- **Limits:** microtonal blue notes approximated by a semitone bend; 12/8 falls
  back to the generic composer; no engine modulation (no source); the analyzer
  keeps counting the genre's intentional ♭3/4th-over-I conflict.

### 8.9 Pop Rock (`pop_rock`, v0.1.0)

- **Harmony:** functional, diatonic major-key harmony (not modal, no power
  chords): I–V–vi–IV and rotations, I–V–♭VII–IV; the '50s I–vi–IV–V, I–IV–vi–V,
  I–vi–ii–V at two beats per chord (half-bar harmonic rhythm, driven by energy),
  borrowed iv in I–vi–iv–V, bass descending in thirds; ♭VI–♭VII–I passing triads
  and double plagal.
- **Form:** verse (tonic prolongation), pre-chorus on IV/ii with V7/V into the
  chorus, chorus (hook, backing vocals, pad, thicker texture), middle eight ending
  on V, final chorus, fade-out outro. Templates: `standard`, `post_chorus`, and
  `solo_break` (a solo paraphrasing the verse melody).
- **Gear change:** phrase modulation up a half or whole step at the last chorus,
  no transition material (optional, drawn per song).
- **Parts (design):** strummed full triads with voice leading; root–fifth bass
  with the descending-thirds line on the '50s loop; quarters in the verse,
  eighths in the chorus; backbeat, double backbeat at high energy, fill into each
  chorus, crash; chorus melody a step higher; backing vocal a diatonic third above
  the lead in the chorus. The verse reuses its melody; the chorus hook returns
  literally. Guitars GM 25/27, choir 53, pad 49/89, bass 34.

### 8.10 Heavy Metal (`heavy_metal` → `metal`, v0.4.0)

- **Form** (Hudson): `compound_aaba` — buildup intro, optional pre-verse,
  verse/chorus ×2, bridge with riff B, solo and optional breakdown, optional
  re-intro, altered A′ reprise, chorus, outro; `double_bridge` (a second bridge);
  `aab` (ends in the bridge).
- **Riffs**, composed by a procedural figure generator separate from the
  improviser, one per section. Each metric group is filled with figures — gallop
  (8th + two 16ths), reverse gallop, eighth chugs, tremolo 16ths, accented stabs
  — so the riff follows any supported meter (4/4, 7/8 2+2+3, 5/4 3+2, 12/8).
  Pitches: a palm-muted low tonic pedal alternating with accented power-chord
  stabs on the chord root or characteristic degrees (♭2 Phrygian, ♭3, ♭5, 4, 5),
  in an A A A′ B bar form. Sections inherit riffs from a source section
  (`RIFF_SOURCE`): re-intro and pre-verse from the intro, reprise and breakdown
  from the verse, solo from the bridge. The secondary riff contrasts with the main
  one (the verse's dominant figure is rare in it).
- **Riff development** (`TREATMENTS`): a per-bar plan per section using the
  `riffs.py` operations; tension grows toward the bridge (literal → displace →
  fragment → accelerate); the breakdown uses the verse riff augmented. Returning
  sections repeat their plan (literal return); the re-intro is always literal,
  only the reprise is altered (A′). Transposition and recontextualization come
  from harmony: the pedal follows the chord root.
- **Guitar call and response:** in verse, pre-verse, bridge and reprise, at
  medium-to-high energy, the second guitar answers in the last metric group of bars 2 and
  4 using the riff's stab degrees; twin thirds at the end of solos.
- **Harmony** (engine-owned): power-chord loops — Aeolian I–♭VI–♭VII, I–♭VII–♭VI,
  I–♭VI–IV–♭VII; Phrygian I–♭II–I, I–♭II–III, I–♭II–VII; tritone/chromatic
  relations in the bridge; pedal.
- **Bridge lift** (optional, drawn per song with `MODULATION_PROBABILITY` in
  `metal.py`, only without a director):
  bridge, solo and breakdown rise 1 or 2 semitones, prepared by a power chord a
  semitone above the new tonic (♭II→i); return at the re-intro or reprise,
  prepared the same way. Riff, bass, solo and twin thirds follow; works in all
  four meters.
- **Drums** (Garza feels per section: half, normal, double, skank, blast): kick in
  unison with riff attacks or continuous double-kick 16ths at high energy; blast
  only at very high energy; a backbeat mark ends the buildup. Bass doubles riff roots
  an octave below. Low energy stays metal (half-time, sparse heavy chugs,
  china/crash), never a soft pop groove. Skank and blast are swapped for another
  feel outside 4/4 (counted).
- **Solo:** scale coloured by mode (harmonic minor / Phrygian dominant), bends,
  vibrato, legato runs.

| Technique | Engine | MIDI | Synth (external limit) |
|---|---|---|---|
| palm mute | pedal notes | short note (≤ 220 ticks), velocity −6 | approximate: GM has no muted sample |
| tremolo picking | yes | real 16ths | notes |
| gallop | yes | real 8th + two 16ths | notes |
| power chords | yes | root + 5th (+ octave) | distortion depends on GM 30/31 preset |
| pedal tones | yes | repeated low note | notes |
| harmonized guitars | yes | second voice in thirds | notes |
| vibrato | long target | CC1 ramp | depends on the SoundFont's CC1→LFO modulator |
| bend | long solo target | pitch bend −2 st → target | GM range ±2; larger bends impossible |
| legato | fast solo scales | duration to next attack | no real hammer-on |
| slide | **no** | not written | — |

**Director boundaries:** bar — nothing structural; phrase — formation; section
— metal section, key and meter (the director changes meter and key only at its
own boundaries); composition — new riffs, loops, hooks and modulation plan. A key
requested inside a director section is deferred to the next section boundary
(`key_change_deferred` / `key_change_applied` in `director_log`); with a
director the engine never modulates on its own. Riffs are stored per meter, so a
director meter change generates the riff for that meter.

### 8.11 Power Metal (`power_metal`, v0.1.0)

Distinct from heavy metal (major or harmonic-minor harmony, slow harmonic rhythm,
choral choruses, no pedal riffs) and from hard rock (no blues, double kick,
gallop).

- **Harmony:** major loops and circle progressions at once per bar or slower;
  minor keys use harmonic minor with a major V; diminished sevenths as pivots.
- **Riffs:** gallop (8th + two 16ths) of palm-muted power chords in the verse;
  open chords in the chorus. **Bass:** roots in gallop or eighths.
- **Drums:** double kick in continuous 16ths in chorus and solo (and everywhere
  at high energy) with snare on 2 and 4; elsewhere short double-kick bursts.
- **Melody:** high tenor line with the leading-tone scale; a choir layer an
  octave/third above the lead in the chorus (design); the chorus hook also opens
  the intro and returns.
- **Solos:** guitar, then keyboard with sweep arpeggios (design trade; sweep
  approximated by arpeggios, no tapping); twin guitar in thirds; the solo develops
  the motif.
- **Form** (design): `anthem`, `short`, `epic` (intro, verse, pre-chorus, chorus,
  solo, final chorus, outro).
- **Modulation:** vii°7 pivot to a key a step up before the final chorus
  (optional, drawn per song with `LIFT_PROBABILITY` in `power_metal.py`; design).
  4/4 only. Guitars GM 30/29, lead 30/81, choir 53,
  keys 49/48, bass 34.

### 8.12 Progressive Metal (`progressive_metal`, v0.1.0)

Distinct from heavy metal (the riff is an odd cycle of 5–13 sixteenths running
against the drums' 4/4 until it realigns; clean sections with extended chords; a
whole section in an odd meter), from progressive rock (palm-muted weight in the
7-string register down to B1, kick following the riff cycle, half-time snare,
♭2/♭5 dissonance) and from power metal (no gallop or major anthems; displaced
pulse).

- **Rhythm:** the polymetric cycle phase is carried across phrases and advanced
  only in `begin_phrase`, keeping guitar, bass and kick in sync; 5–7 tuplets in
  solos; in the bridge, 3:2 hemiola and a 4:3 pulse regrouping (the dotted eighth
  becomes the felt beat); one tempo per activation.
- **Harmony:** power chords on ♭2/♭6/♭5 roots in heavy sections; clean sections
  with m9/maj7♯11/maj9/m11/add9 and arpeggios.
- **Melody:** mode filtered by `available()` plus the chord root's ♭2 in heavy
  sections. **Bass** in unison with the riff, down to MIDI 23.
- **Drums:** 4/4 core, snare on 3, kick at cycle starts; driving cymbal groove in
  clean sections at low energy.
- **Solos:** guitar then keyboard ("trading solos"); the solo develops the motif.
- **Form** (design): `epic`, `djent`, `suite`; the main riff returns after the
  clean section.
- Real odd meters only 7/8 and 5/4; other cycles exist only over 4/4. Guitar GM
  30/29 down to B1 (35), lead 30/81, keys 49/48.

### 8.13 Symphonic Metal (`symphonic_metal`, v0.1.0)

- **Concept:** orchestra over metal; the band (guitars, bass, drums) plays
  relatively simple parts with "simpler, catchier melodies"; a double-bass
  chorus in the death-metal-influenced manner.
- **Lead:** operatic soprano line (C4–D6, GM 53 voice, vibrato); choir backing
  (GM 52, sustained legato chords).
- **Orchestra:** strings as a polyphonic layer; first violins or strings in
  unison carry melody; cellos accompany; rapid 16th-note string arpeggios move to
  the forefront in the chorus (GM 48).
- **Harmony** (design loops): minor verse loops (including a harmonic-minor V);
  the chorus on the major chords of the key — the "major-key fanfare".
- **Form** (design): `anthem` and `epic` templates with an orchestral overture,
  verses, choruses, an orchestral interlude where the strings restate the chorus
  hook, bridge, doubled final chorus and outro.
- **Not rendered:** growled "beauty and the beast" vocals (no GM timbre) and a
  separate brass section (the fanfare is major chords in choir/strings).

### 8.14 Jazz (`jazz`, v0.4.0)

A jazz piece is a **tune** played chorus after chorus over a chart
(`jazz_harmony.py`: AABA 32, jazz 12-bar blues or rhythm changes): optional intro
(turnaround) → **composed head** (`jazz_theme.py`) → solo choruses (horn, piano,
trading fours) over the chart **reharmonized by rule** each chorus → **head out**
(literal return) → tag (head fragmented over iii–VI–ii–V | I). Composition and
improvisation are separate modules.

- **Head:** a two-bar basic idea with at least one syncopation (offbeat or
  anticipation tied over the bar line) and a contour (arch, rise, fall, neighbour)
  with at most one leap recovered by step. Each A is a **parallel period**:
  antecedent = idea + sequence ending **open** (never the tonic); consequent =
  idea + fragmented, accelerating continuation ending **closed** (1 or 3 of I). A2
  repeats A1 where chords match; A3 = A2 literally. The **bridge** uses the idea
  inverted and augmented, higher, with the tune's **single climax** (bar 5–6 of
  the bridge) and a descent preparing the return. Blues head = call, call over IV,
  answer closing on the tonic. Key notes (strong beats, long notes,
  anticipations) are chord tones or available tensions; an anticipation belongs
  to the next chord. Each four-bar phrase swells and relaxes.
- **Reharmonization** (`reharmonize_chorus`): 12 sourced devices with
  preconditions — secondary dominant, inserted and secondary ii–V, tritone
  substitution, passing diminished, diatonic iii↔I substitution, minor iv,
  backdoor ♭VII7, V7alt / V7♭9 for minor targets, VI7 and Tadd Dameron
  turnarounds, chromatic slide. A change is accepted only if the guide-tone line
  does not worsen by more than 2 semitones (4 for backdoor/slide) and the head's
  key notes stay available over the new chord. The count and the device level
  (basic → advanced) grow with harmonic complexity; the previous chorus's changes
  are penalized; randomness only breaks ties. Heads are never reharmonized.
- **Improvisation:** targets (3rd, 7th, 5th, 9th) on strong beats; connectors
  (scale, chromatic, arpeggio, neighbour); 2- and 3-note enclosures
  (above–below diatonic/chromatic, one above–two below, two above–one below);
  chord-scale per chord (altered over 7alt); the previous phrase's idea opens the
  next one developed (inversion, fragment, augmentation, diminution, retrograde),
  also across choruses; tension rises across the chorus and the solo, alternate
  phrases are more restrained, low intensity leaves space; avoid notes only as
  passing tones (otherwise moved to the nearest available tone).
- **Instrument profiles** from the phrase's melody program: sax (breath after
  each idea, legato, vibrato on long notes), trumpet (shorter, less dense
  phrases, accents, leaps ≤ 7 semitones), vibraphone (staccato, no vibrato),
  piano (long lines, more triplets), guitar; tessitura is the intersection with
  the instrument range. The head is the same on any instrument (only
  articulation changes). No pad (not idiomatic).
- **Rhythm section 4/4:** walking bass by beat function (beat 1 a chord tone,
  middle beats by chord/scale step, the last beat before a change approaches the
  next root by half step or from its fifth), two-feel at low energy; comping with
  guide-tone shells at low complexity, rootless A/B otherwise, chosen by smallest
  movement, with Charleston, anticipation, sustained and sparse rhythms avoiding
  melody attacks; swung ride, hi-hat on 2 and 4, feathered kick, varying snare
  comping, triplet fill.
- **Jazz waltz 3/4:** one-feel bass at low energy, alternating two-bar groups
  (spacious + walking) or walking in three; ride 1, 2-and, 3-and and variants
  swapped every two bars; hi-hat on 2 (+3); comping 1–2&, 2–3, sustained, sparse,
  anticipation. Only 4/4 and 3/4 are specialized; any other meter uses the generic
  composer with a warning (`jazz_meter_unsupported`).
- **Trading fours:** alternating four-bar blocks; in the drummer's blocks only
  drums play (triplet solo, crash). **Backgrounds:** from the third solo chorus,
  after the chorus's first A, long-note guide-tone lines; in the last eight bars
  of a high-intensity chorus, stabs in the soloist's gaps.
- **Director:** director roles are *requests* applied at chorus boundaries,
  never mid-chorus: development → one more solo chorus (up to 192 bars per tune);
  climax → the next solo chorus becomes trading; recapitulation/resolution → head
  out; coda → head out and tag. A director modulation is deferred to the boundary
  and prepared by a ii–V of the new key in the chorus's last bar; director
  cadences only where the tune has a section end; an unlabelled key change means
  a new composition and therefore a new tune. Logged in `engine.director_log`.
  Previous forms are avoided for the next tune.
- **Limits:** the GM kit has no brushes (soft sticks are used); SoundFont sax and
  trumpet have no growl, fall or scoop.

---

## 9. Instrumentation

`music/ensemble.py` defines `Instrumentation` with three modes over the roles
`melody`, `harmony`, `bass`, `drums`, `counter`, `pad`:

- **`auto`** — the genre profile chooses roles and programs.
- **`custom`** — only the roles the user selected sound, each on the chosen GM
  program; `drums` takes no program. If none of the chosen roles exists in the
  current genre, the first chosen program plays the melody.
- **`solo`** — one instrument covering the roles its nature allows: keyboards
  (piano, organ, chromatic percussion) and harp take melody, harmony and bass;
  guitars take melody and harmony; anything else takes the melody alone. If the
  chosen role rests for a whole section (e.g. a metal riff passage with no
  melody), the solo instrument takes over the bass/riff line so the piece never
  falls silent for whole phrases.

In custom and solo modes `music/instruments.py` adapts each user-chosen line
(`adapt_line`): notes outside the instrument's practical range move by octaves
into it (pitch class kept), and techniques the instrument lacks become their
idiomatic substitute (palm mute and pizzicato → staccato, portamento → legato,
sustain → tenuto, bends/vibrato/strum/tremolo/trill/glissando/ornament →
normal). Ranges are per-program for orchestral instruments (violin 55–103,
cello 36–76, flute 60–96, trumpet 54–84, harp 23–103…) and per GM family
otherwise, widened slightly for synth families. Octave moves and technique
substitutions are counted. In `auto` mode lines are left untouched.

Instrumentation is set from the Composition Studio (a *theme* = genre +
instrumentation; playlists of themes, advanced per completed composition under
long-form) and applies from the next unplanned phrase. Studio limits
(`studio.py`): at most 200 themes and 50 playlists, 1–100 items per playlist,
names of 1–60 characters, and 1–20 compositions per playlist item. See
[user-guide.md](user-guide.md).

---

## 10. Long-form composition

`LongFormComposerEngine` inherits from `GenreComposerEngine` and overrides only
the phrase-planning step and the BPM source. There is one decision chain per
composition:

```text
MusicalTelemetryMapper → LongFormDirector (structure)
  → PhraseDirective → plan_genre_phrase (notes, chords, rhythms, articulations)
  → MusicalEvent → CompositionSequencer → MusicalScheduler → AudioEngine
```

`PhraseDirective` is immutable and every field is optional; an empty
`PhraseDirective()` reproduces plain genre phrases exactly. The director runs on
the existing planner thread.

### 10.1 Hierarchy

| Level | Where | Decides |
|---|---|---|
| composition | `LongFormDirector._new_composition` | identity, form, tonal trajectory, themes, programs |
| section | `_enter_section` | key region and modulation, meter, instrumental emphasis |
| period | phrase position in the section | cadences, theme sequence |
| phrase | `next_phrase` → `PhraseDirective` | structural dimensions, dynamic and tempo curves, formation |
| motif | `_themes_for` → `ThemePlacement` | which cell, transformation, transposition |
| event | genre planner / engine | notes, voicings, articulations, humanization |

### 10.2 Identity

`CompositionIdentity` holds id, seed and genre; initial and current key, mode,
meter and beat; form and tonal trajectory; primary theme (A) and secondary
themes (B, C); rhythmic traits (swing, syncopation, density); harmonic complexity
base; formation and dynamic profiles; section tension contour; development
preferences; programs; and a bounded structural history (32 events). Themes are
one-bar cells **generated procedurally** from the genre's rhythmic and melodic
language; no existing music is used. Each new primary theme is compared with an
archive of up to 4 previous ones; up to 4 candidates are generated and the first
with novelty ≥ 0.25 (or the most novel) is kept.

### 10.3 Forms and sections

`FormKind`: `binary`, `ternary`, `ternary_expanded`, `rondo` (ABACA),
`variations`, `arc` (introduction, exposition, development, climax, resolution),
`cyclic`, `progressive`, `free`. Forms are grammars of section roles, not stored
pieces. Section lengths are scaled to the target duration
(`PC_MUSIC_LONGFORM_MINUTES`) within each section's bounds. `free` is a
constrained random walk over allowed role transitions that must end in a
resolution or coda. Each genre has heuristic form weights (`GENRE_FORMS`, e.g.
cyclic for ambient, progressive for metal, ternary_expanded for classical).
Sonata form, fugue and full canon forms are not implemented.

Section roles: introduction, exposition, development, contrast, transition,
recapitulation, climax, resolution, coda, variation. `SectionGoals` per role:
min/max phrases; start/end tension and dynamics; density and formation fraction;
harmonic complexity; thematic use; final cadence; harmonic, melodic, rhythmic and
instrumental goals; tempo factor; and permission to modulate, change meter, use a
pedal, a counterpoint mode and a final rest. A section ends when it completes its
planned phrases; telemetry can shorten it only after a confirmed structural
change ([§10.10](#1010-telemetry-horizons)). Sections never change on every
telemetry update.

Genre engines translate director section roles into their own sections
(`DIRECTOR_SECTIONS`), so there is one form authority per composition.

### 10.4 Thematic memory

`ThemeMemory` (capacity 12, configurable 3–32) stores per entry: cell, contour
and characteristic interval; recent transformations (≤ 8); harmonic contexts
(≤ 4); instruments and registers (≤ 4 each); sections where it appeared (≤ 8);
uses and phrases since last use; realized similarity (≤ 8). Primary and secondary
themes are fixed for the composition; when full, the derived cell with the lowest
`importance × (1 + 0.2·uses) / (1 + 0.15·age)` leaves; near-duplicates
(similarity ≥ 0.97) replace their entry; a new composition archives the primary
themes and clears the memory. No raw telemetry, no database.

### 10.5 Thematic development and similarity

- **Cell transformations:** inversion, retrograde, augmentation, diminution,
  fragmentation, extension, rhythmic variation, melodic variation, metric
  displacement, ornamentation, and motif combination (head of A + tail of B).
- **Placement transformations** (recorded as labels): diatonic
  (`degree_shift`) and chromatic (`semitone_shift`) transposition, sequence (same
  cell next bar, transposed), register (`octave_shift`), instrumentation
  (alternative melody program), harmonic variation (more complexity and
  reharmonization).
- **Similarity** (`themes.similarity`): direct similarity combines rhythm
  (Jaccard), contour, interval size and cell length on an absolute 16th grid;
  related similarity also accepts mirrors (inversion, retrograde) at weight 0.9.
  `thematic_similarity.py` adds a transformation-aware comparison that *aligns*
  cells as `(interval, log2 IOI)` steps — transposition- and register-invariant,
  with a small search over global tempo ratios for uniform
  augmentation/diminution — and also reads the candidate as inversion or
  retrograde.
- **Identity floor:** a development is accepted only if the transformed cell
  still *contains* the source under `thematic_similarity` (containment ≥ 0.86,
  `DEVELOPMENT_CONTAINMENT_FLOOR` in `longform/director.py`); each rejected
  candidate is counted (`limits_hit.transformation_too_distant`) and, if none
  passes, a milder melodic variation is used. Each candidate transformation of the
  section is tried at most once per phrase.

### 10.6 Statement and return

- Exposition and contrast state theme A (B in the contrast) in bar 0 and restate
  it in bar 2 as a **four-bar period**: cell + open tail | cell + closing tail
  (tails deterministic per cell, also on returns). Odd phrases sequence the
  restatement.
- Recapitulation returns A with its original rhythm; later phrases may change
  register, timbre (alternative melody program at section start) or harmony
  (always replanned). With `thematic` counterpoint the partner theme enters in
  the counter-line.
- Returns are measured on the notes actually written: a return is
  "recognizable" at direct similarity ≥ 0.7 to the original.

### 10.7 Tonal planning and modulation

Each region (home, contrast, development, climax) gets a key chosen by genre
affinity for the relation (relative, parallel, dominant, subdominant, mediant,
submediant, chromatic mediant, modal shift, supertonic), weighted by common
tones, pivot count (`compare_keys`) and the desired distance for the region.
Recapitulation, resolution and coda return home.

Preparation strategies (`longform/tonal.py`):

- **pivot chord** (`modulation_from_pivot`), the transition phrase starting on
  the pivot's degree in the target key;
- **common tone**, entering through the dominant, including a tonic common tone
  for chromatic mediants;
- **dominant preparation**;
- **enharmonic diminished seventh** (target tonics 3/6/9 semitones away) and
  **enharmonic augmented triad** (4/8 semitones);
- **direct chromatic** transition, only in metal, electronic, orchestral and jazz;
- **modal shift** when the tonic is shared.

Stages: preparation (the previous section's last phrase cadences on the dominant
when the next region modulates), transition (authentic cadence in the target,
starting on a real entry chord) and confirmation (the next phrase also ends
authentically; `modulations_confirmed`). Four tonal levels are kept apart: local
tonicization and modal borrowing (genre devices inside a phrase, counted as
`local_device_*`), mode change, and structural modulation. Keys change only at
phrase boundaries, so planned notes are never invalidated.

### 10.8 Structural harmony and counterpoint

- The last phrase of a section uses the section's structural cadence
  (`cadence_forced`); a deceptive cadence at the climax delays resolution.
- Complexity varies per section as `complexity_offset + 0.2·(tension − 0.5)`.
- Introduction and coda use a tonic pedal.
- Counterpoint modes: `imitation` (the counter answers the melody one bar later,
  an octave below, scale-adjusted, dropping notes that would form parallel fifths,
  octaves or unisons); `thematic` (the partner theme); `canon` (strict canon at
  the octave or fifth below, with a strong-beat dissonance measure and a recorded
  fallback to imitation when it is exceeded). The genre modes `contrary`,
  `response` and `guide_tones` remain. No fugue generator.

### 10.9 Meter, tempo and dynamics

- **Meter changes** only at section boundaries in sections that allow them
  (contrast, development, variation; most likely in metric variation); the
  recapitulation returns to the home meter. The change preserves the beat-unit
  duration: the beat-unit BPM is kept and the quarter BPM recomputed and rounded
  (rounding error below 6 %).
- **Swing:** contrast sections of swung genres may play straight
  (`rhythm:straight_contrast`), always in binary subdivision.
- **Tempo:** per-bar map (`tempo_curve`), at most 2 % change per bar; section
  target = base beat × section factor × (1 + 0.04 · persistent energy deviation),
  clamped to the genre range; final ritardando of 8 %; bounded ±1 BPM alternating
  rubato only in classical, ambient, orchestral and jazz, and only in
  introduction, resolution and coda. `bpm` returns the BPM of the bar under the
  cursor and the sequencer calls `set_bpm`, which re-anchors the monotonic clock;
  events stay on absolute integer ticks (no drift). CPU spikes never change BPM
  directly.
- **Dynamics and expression** are separate quantities: velocity follows the
  phrase velocity curve (0.3–1.5), CC11 its own expression curve (20–127), CC7 a
  fixed per-role mix, note density `melodic_activity`, instrumental density the
  section formation limits, harmonic tension the complexity. Final values are
  clamped to 1–127.
- **Formation per section** limits the formation to a fraction of the genre
  range: reduced intro and coda, tutti climax, reduced resolution. Family
  emphasis: counter or arpeggio in the contrast, counter in the development.
  **Timbre changes** occur at section start (recapitulation, contrast,
  instrumental variation) and persist through the section; accompaniment roles may
  also change mid-section. Solos only in variation and development. Global cap:
  `PC_MUSIC_LONGFORM_MAX_ROLES`.

### 10.10 Telemetry horizons

`HorizonState` separates four horizons: **local** (the phrase's dimensions);
**intermediate** (EMA α = 0.6); **persistent** (EMA α = 0.15, confirmed after 3
phrases when the mean deviation of energy, tension, texture and dynamics exceeds
0.18) which nudges section intensity in ±0.05 steps up to ±0.15; **structural**
(deviation above 0.30 for 6 phrases) which ends the current section at this
phrase — never at the first or last phrase of a section, during a modulation, or
in the final section. Structural dimensions weigh 65 % and telemetry 35 %.
Automatic genre change happens only on a section's last phrase with valid data.
Without valid telemetry the fallback is explicit
(`fallbacks.telemetry_unavailable`) and horizons decay to 0.5. Hardware load
never maps directly onto tension.

### 10.11 Tension and resolution

Structural tension is a planned curve over sections; local tension is
*measured* on each planned phrase and reported separately:

| Component | Weight |
|---|---|
| harmonic (D/PD functions, chromatic devices, extensions) | 0.25 |
| melodic (leaps) | 0.15 |
| rhythmic (off-beat attacks) | 0.15 |
| density | 0.15 |
| register | 0.10 |
| dynamics | 0.10 |
| tonal instability (modulation in progress) | 0.10 |

A phrase may resolve locally while the structure is still rising.

### 10.12 Genre transitions

States `requested → planned → (preparing) → effective → confirmed` (or
`cancelled` by the user before becoming effective). Compatibility is scored on
six dimensions (tonal, metric, tempo, instrumentation, harmonic vocabulary,
dynamics). At ≥ 0.6 the change goes to the next phrase boundary; below, one
preparation phrase in the old genre (decrescendo, authentic cadence, reduced
formation) comes first. On request, the engine **retracts the planned phrase that
has not started** — its events never reached the scheduler — and restores RNG,
director, continuity and counters from a per-phrase checkpoint, so latency is at
most the rest of the current phrase plus the optional preparation phrase. Started
phrases are never dropped; checkpoints never cross a composition boundary. On the
effective change: keep tonic and mode if the new genre accepts the mode, keep the
meter if accepted, fit the beat to the new genre's range, keep the themes as
shared motifs. Confirmation comes after one full phrase in the new genre. Manual
mode is preserved across compositions.

### 10.13 Continuity and lifecycle

- Notes never exceed their phrase; event ids are unique; positions monotonic;
  melodic and bass continuity carried across phrases; program changes only at
  section starts for the melody; tempo continuous with the beat preserved across
  meter changes.
- Lifecycle `STARTING → DEVELOPING → CONCLUDED`. On conclusion there is an
  explicit rest of `max(section rest, PC_MUSIC_LONGFORM_REST_BARS)` bars, then a
  new composition without restarting the program: derived seed, a tonic different
  from the last 3, a different form when possible, and new themes checked for
  novelty.
- **Transition between compositions** (`PC_MUSIC_LONGFORM_TRANSITION`):
  `bridge` (default) — the pad (or harmony) holds the root and fifth of the final
  chord softly through the rest and ends one step before the next piece, so the
  next program changes never cut a sounding note (one sustained MIDI dyad, not a
  crossfade of two audio paths); `silence` — the rest is silent.
- **Continuous mode** (`PC_MUSIC_LONGFORM_CONTINUOUS`, or
  `NEW_COMPOSITIONS=false`): instead of concluding, a new cycle of sections with
  theme B or C is appended and only the active tail of the form is kept.
- `POST /api/longform/new-composition` starts a new composition on demand.

### 10.14 Bounds and configuration

Bounds: 8 planned phrases, 8 phrase plans, 8 rests, 12 themes (3–32), 4 archived
identities, 24 section-log entries, 24 decisions, 64 tension and similarity
samples each, 128 tempo samples, 8 recent compositions, 32 identity history
events, 8 transitions, 512–1024 planning-time samples; one deep copy of the
director per planned phrase as checkpoint.

| Variable | Default | Range |
|---|---|---|
| `PC_MUSIC_LONGFORM_ENABLED` | false | requires genres |
| `PC_MUSIC_LONGFORM_FORM` | auto | auto or one of the 9 forms |
| `PC_MUSIC_LONGFORM_MINUTES` | 6 | 0.5–120 (approximate per composition) |
| `PC_MUSIC_LONGFORM_SECTION_MIN_PHRASES` / `_MAX_PHRASES` | 1 / 6 | 1 ≤ min ≤ max ≤ 16 |
| `PC_MUSIC_LONGFORM_MODULATION` | true | |
| `PC_MUSIC_LONGFORM_METER_CHANGE` | true | |
| `PC_MUSIC_LONGFORM_GENRE_CHANGE` | true | automatic change only in auto genre mode |
| `PC_MUSIC_LONGFORM_MAX_ROLES` | 0 (genre limit) | 0–9 |
| `PC_MUSIC_LONGFORM_SEED` | composer seed | 0–2³²−1 |
| `PC_MUSIC_LONGFORM_CONTINUOUS` | false | |
| `PC_MUSIC_LONGFORM_NEW_COMPOSITIONS` | true | false = continue continuously at conclusion |
| `PC_MUSIC_LONGFORM_REST_BARS` | 2 | 0–8 |
| `PC_MUSIC_LONGFORM_THEME_CAPACITY` | 12 | 3–32 |
| `PC_MUSIC_LONGFORM_TRANSITION` | bridge | bridge or silence |

The `PC_MUSIC_GENRE*` variables still apply; a fixed meter or BPM also disables
meter change and beat adjustment. `GET /api/longform` (local only) exposes
identity, form, current section with goals and progress, the sounding phrase's
key/meter/BPM/tempo map/formation/cadence, tonal plan and stage, local and
structural tension, thematic memory and similarities, genre transition,
telemetry horizons, decisions, limits hit, fallbacks and planning times, without
personal data or host name. `/api/stats` includes `longform`.

---

## 11. Orchestration layer (opt-in)

`OrchestratedComposerEngine` is an adapter over the autonomous composer, enabled
by `PC_MUSIC_ORCHESTRATION_ENABLED=true` with `autonomous` mode (and without
genres). It chooses a formation at phrase boundaries and adapts the composer's
events before the sequencer; it writes no new lines.

- **GM catalog** (`orchestration/catalog.py`): `GM_PROGRAMS` lists the 128 GM
  names (MIDI index 0–127, human number 1–128) in 16 families; a name does not
  confirm the loaded SoundFont contains that preset. Percussion is separate: the
  47 GM notes 35–81 on channel index 9 (human channel 10); the kit depends on the
  SoundFont. Closed/open hi-hat handling is a conventional compatibility rule,
  not confirmed choke support. Consecutive retriggers of the same percussion pitch
  are capped by the note profile (currently four hits per beat). This catalog is
  the single source of GM names and families for the whole project.
- **Profiles:** one `InstrumentProfile` per program (family, suggested and
  comfortable range, role suitability, suggested polyphony, duration, attack
  spacing, velocity range, sustain, performance hints) — heuristics from GM
  families and documented exceptions, not acoustic measurements of presets.
- **Roles:** the autonomous composer provides five sources (lead, harmonic
  accompaniment, bass, pad, main percussion); one program is chosen per existing
  source, so the effective limit is five roles.
- **Selection:** each phrase boundary scores compatible GM candidates per role
  and allowed families (`PC_MUSIC_ORCHESTRATION_ALLOWED_FAMILIES`); scores and
  reasons are in the snapshot. A bounded random choice near the top is
  deterministic for the same seed, phrase and state. Hysteresis (0.18) and a
  minimum dwell (2 phrases) reduce changes; during dwell the previous program is
  kept if still eligible. Dimensions: energy (active-attack families), tension
  (dramatic families), texture density (how many of the five roles play),
  rhythmic density and syncopation (rhythmic families), melodic activity
  (melodic profile for the lead), harmonic complexity (harmonic suitability for
  keys), brightness, novelty (recent-use penalty and change decisions),
  transition pressure (higher-priority change), dynamics (bounded velocity
  modulation, never timing); stability is recorded but unused. Without eligible
  dimensions the legacy formation is explicit (programs 4, 89, 35 and 28;
  percussion on channel 10).
- **Channels and voices:** `MidiChannelAllocator` manages at most 16 channels,
  reserves channel 10 for percussion and prevents sharing a channel between
  active leases. Program changes are serialized on the audio worker and refused
  while a note sounds on that channel; a note-on whose expected program differs
  from the effective one is suppressed and counted. If a dynamic selection fails
  the worker tries GM program 0 and records the fallback; if even that is not
  confirmed, the note-on is suppressed. Register adjustment keeps pitch class; an
  initial `score_voice_leading` pass reduces leaps within the comfortable range;
  inter-role limits try to fix crossings and count those that remain.
  Counterpoint counters (parallel/similar/contrary/oblique) are diagnostics only.
  Global (`MAX_POLYPHONY`, 24) and per-profile polyphony, attack spacing (for
  retriggers of the same program and pitch), out-of-range pitches and
  simultaneous channel/pitch duplicates are enforced and counted.
- **Performance:** short events are marked staccato and shortened to 72 % (not
  below the profile minimum); tenuto keeps duration; sustain only for profiles
  declaring it; accents by velocity on selected downbeats and bounded percussion
  shaping. No timing jitter or pitch bend in this layer. Volume and pan per role
  use CC7/CC10; CC11 stays at 100. Mute and solo act on the five roles without
  restarting the stream.
- **API** (local origin only): `GET /api/orchestration`,
  `PUT /api/orchestration/roles/{role}/mute`, `PUT /api/orchestration/solo`,
  `PUT /api/orchestration/roles/{role}/mix` (`volume`/`pan` 0–127).
- **Bounds:** up to 128 profiles, 16 channels, 16 recent formations, 1024
  planning durations, a bounded fallback history.

---

## 12. Events, sequencer, scheduler and mixer

### 12.1 `MusicalEvent`

An immutable note-on plus its scheduled note-off, positioned in quarter-note
beats: `event_id`, `instrument`, `pitch` (0–127), `velocity` (1–127),
`start_beat` (finite, ≥ 0), `duration_beats` (finite, > 0, ≤ 64), and optional
`channel` (0–15; defaults from the instrument: keys 0, pad 1, bass 2, lead 3,
drums 9), `role`, `program_index_0_based` (0–127), `midi_bank` (0–16383),
`soundfont_id`, `articulation`, `channel_volume` (CC7, default 100),
`channel_pan` (CC10, 64), `channel_expression` (CC11, 100) and `controls`
(typed `ControlPoint`s, [§7.9](#79-articulation-midi-controls-and-humanization)).
Booleans, text, empty ids, unknown instruments and out-of-range values are
rejected. Every composer emits this single event type.

### 12.2 Sequencer

`CompositionSequencer` hands 16th-note steps to the scheduler **ahead** of their
absolute deadlines with a lookahead (`PC_MUSIC_SEQUENCER_LOOKAHEAD_MS`, default
60 ms, 0–500). With lookahead 0, any stall of the sequencer thread would become
dispatch lateness; the lookahead lets the scheduler wait on exact deadlines in its
own thread. Steps whose beat has already passed are skipped through the composer
(`skip_steps`) and never played late in a burst. Pause freezes the beat clock
(early events wait and play on the right beat on resume); `set_bpm` rebuilds the
queue so early events are retimed. Genre changes still happen at phrase
boundaries; the lookahead only advances already-decided events by ≤ 60 ms.

### 12.3 Scheduler

`MusicalScheduler` derives deadlines from an anchor pair (monotonic time, beat)
and the current BPM. Changing BPM re-anchors at the current position and
recomputes pending deadlines, so processing time never accumulates as drift. Each
event reserves its note-on and note-off in a bounded queue ordered by deadline;
at equal deadlines, note-off precedes note-on. Simultaneous notes need no sleeps
between calls.

Late policy:

1. A note-on later than 75 ms (`max_lateness_seconds`) is dropped.
2. A note-on whose note has already ended is dropped.
3. A late note-off is sent immediately to release the note.
4. Missed producer positions are skipped by the sequencer; there is no catch-up
   burst.
5. Queue overflow is reported, not hidden; a backend failure marks the scheduler
   failed and starts release/cleanup.

Pause freezes the beat, sends note-off to sustained notes and drops their
continuation; pending deadlines shift by the paused time. When the backend
exposes `play_note_at`/`stop_note_at`, the deadline and dispatch time travel with
the MIDI call so the PCM backend can measure time to the next synthesized block
and frame quantization; FluidSynth receives commands between render calls (no
sample-accurate offset is claimed).

**Note ownership:** an active note is identified by (channel, pitch). Repeating a
pitch on a channel releases the previous occurrence first and cancels its old
note-off; different pitches may overlap. Cancelling an active event sends
note-off immediately. Control points are owned and reset per channel; CC64 is
released on mute/all-notes-off before CC123. Shutdown releases known notes and
sends CC123 on each explicitly assigned channel. There is no 128-note sweep and no
fallback to channel 0.

The scheduler snapshot keeps up to 8192 note-on lateness samples (max, p95,
count). These describe host dispatch, not device latency or jitter; see
[architecture.md](architecture.md) for the audio path. This is a best-effort
Python scheduler, not hard real-time.

### 12.4 Mixer

`music/mixer.py` exposes lines as `line:<role>`. In the genre and long-form
composers each role owns a fixed channel, so a formation change never moves a
control to another channel. Mute/solo use the audio backend's channel mute on the
synth owner thread, releasing every sounding note of the channel (no stuck
notes). Volume/pan overrides are sent immediately as CC7/CC10 (affecting sounding
notes) and persist over later per-event channel controls; clearing returns to the
latest event values. In orchestration mode channels are dynamic, so the mix is
delegated to its role controls. This is per-channel MIDI CC, not independent PCM
mixing or stems.

---

## 13. Known musical limitations

- **Nothing is validated by ear.** No composer, genre profile or engine has had
  a human listening evaluation; no engine is `auditively_validated`. All weights,
  affinities, thresholds, probabilities (lifts, gear changes, shuffles), form
  templates and dimension mappings are heuristics not calibrated by listening.
  Identity and coherence metrics are structural proxies, not quality scores.
- **Telemetry → music is a hypothesis.** The 12 dimensions name design choices,
  not causal relations between hardware activity and musical meaning.
- **SoundFont dependence.** Presets, timbre, distortion, the response to CC1/CC5/
  CC65, pitch-bend range, percussion kit and mix balance all depend on the loaded
  SoundFont; program names in the catalog do not prove preset availability.
  Palm mute is an approximation; there are no brushes, no real hammer-ons, no
  slides, no growls, fall or scoop; bends are limited to the GM ±2 semitone range;
  microtonal blue notes are semitone bends; sweep picking is an arpeggio.
- **No sung voice.** Vocal lines are played by instruments or GM voice timbres
  without lyrics; growled vocals are not rendered.
- **Meters.** 7/4, 11/8 and 13/8 are unavailable. Most engines specialize only
  4/4 (jazz 4/4 and 3/4; rock and heavy metal also 12/8; heavy metal 7/8 and 5/4;
  progressive styles 7/8 and 5/4); other meters fall back to generic generators
  with an explicit warning or counter.
- **Engine-specific gaps.** Hard rock and blues rock never modulate on their own
  (no source); progressive rock's finale return is not literal and its tempo is
  constant per suite; progressive metal keeps one tempo per activation; restated
  hooks keep their intervals over new chords in several engines (shared
  improviser).
- **Long-form.** No sonata form, fugue or full canon forms; harmonic
  reinterpretation is limited to pivots and enharmonic dim7/augmented sets; the
  inter-composition transition is a sustained dyad, not an audio crossfade.
- **Orchestration layer.** Limited to the autonomous composer's five sources;
  stability is unused; it is mutually exclusive with genres.
- **Timing.** The scheduler is best-effort Python; lateness statistics describe
  host dispatch, not audible latency. A note-on more than 75 ms late is dropped.
- **Mixing.** Per-channel MIDI only: no per-instrument DSP, no separate PCM stems
  in the realtime path.
- **Platform evidence.** Mapping sources differ per platform (e.g. PSI and
  diskstats are Linux-only; GPU via NVML only); see
  [platform-support.md](platform-support.md).

Planned work (more engines, auditive validation, instrument engines) is tracked
in [roadmap.md](roadmap.md).
