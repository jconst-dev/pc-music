# Development

## Repository layout

```text
src/hardware_pulse/   the package (see architecture.md)
tests/                pytest suite (headless: no audio device, no real sensors needed)
tests/browser/        Playwright (playwright-core) browser tests for the dashboard and recordings
benchmarks/           standalone measurement scripts
tools/                validation and analysis scripts (benchmarks, reports, native checks)
tools/windows/        PowerShell procedure for native Windows validation
scripts/              start.sh / start.ps1
docs/                 documentation
main.py, server.py, audio_engine.py, composer_engine.py, system_monitor.py
                      compatibility shims for the pre-package layout
                      (tests/test_legacy_compatibility.py)
pyproject.toml, uv.lock
```

Set up with `uv sync --locked --extra audio` (see [installation.md](installation.md)).

## Tests

```bash
PC_MUSIC_PREFERENCES_FILE=off uv run pytest
```

`PC_MUSIC_PREFERENCES_FILE=off` keeps the suite from reading or writing your real preferences
file. The suite runs headless: tests that need FluidSynth or a device use fakes or are skipped
when the native runtime is absent. Run a subset with `uv run pytest tests/test_genres.py -k rock`.

The browser tests need Node.js and `playwright-core` with a Chromium/Edge build, and a running
server; see the header of each `.cjs` file in `tests/browser/`.

## Lint and format

```bash
uv run ruff check .
uv run ruff format .
```

Configuration is in `pyproject.toml`: line length 100, target Python 3.12, rules `E`, `F`, `I`.

## Conventions

- Import nothing hardware- or audio-related at module import time; backends start explicitly.
- Keep memory bounded (deques, capped caches) and keep work off the audio callback and the
  scheduler's dispatch path.
- Never substitute simulated telemetry or audio for real data; report missing data as a status.
- Composition must be deterministic for a given seed: take randomness only from the planner RNG.
- Messages shown to users (API errors, UI) are in Portuguese; code, docstrings and docs in English.

## Adding a genre engine

Genre engines live in `src/hardware_pulse/music/engines/`. The contract is in
`engines/contracts.py`:

- `EngineInfo` — `style_id`, `label`, `family`, `version`, `status` (`EngineStatus`),
  `runtime_genre` (the runtime profile in `music/genres/profiles.py` the shared pipeline uses),
  `specialized_roles`, `techniques`, `limitations`.
- `GenreEngine` — base class whose line methods delegate to the generic generators in
  `music/genres/lines.py`: `drums(frame, spec)` (returns notes and kick positions),
  `bass(frame, spec, kicks, previous_pitch)`, `harmony(frame, spec, melody)`,
  `melody(frame, spec, previous_pitch, previous_motif, themes=...)`, `counter(...)`, `pad(...)`.
  Form hooks: `DIRECTOR_SECTIONS` (long-form section role → engine section name),
  `begin_phrase(...)` (returns the section for this phrase), `required_roles(section)`,
  `OWNS_PROGRESSION`, `phrase_key(...)`.
- `EngineMemory` — bounded anti-repetition memory (grooves, riffs, fills, licks; 8 per bucket).
  One engine instance per composer.

Steps:

1. Research the style and record the sources and the rules they support in
   [music-research.md](music-research.md). Implement only rules a source supports.
2. Create `engines/<style>.py` with a subclass of `GenreEngine`, a class attribute `info`, and
   overrides for the lines you specialize. List exactly those in `specialized_roles`; the rest
   stay generic and are reported as such.
3. Use only `frame.rng` for randomness; use the theory modules in `music/theory/` instead of
   re-implementing scales, chords or voice leading.
4. If the style needs its own runtime profile (roles, channels, programs, meters, modes,
   affinities), add a `GenreProfile` in `music/genres/profiles.py`. Its name becomes a runtime
   genre id (`GENRE_NAMES`). Add it to `AUTO_GENRES` only after it has been validated by ear.
5. Register the factory in `_engines()` in `engines/registry.py` and point the catalog entry's
   `runtime_genre` at the profile.
6. Add `tests/test_<style>.py` checking the musical properties (not just that functions run).
7. Set `status` honestly: `technically_complete` only when every applicable requirement has
   functional evidence; `auditively_validated` only after human listening.
8. Check the style with the analysis tools: `tools/phase13_1_identity_report.py`,
   `tools/phase13_1_style_report.py`, `tools/phase13_1_dissonance_audit.py` and the export check
   `tools/phase13_genre_exports.py`.

Recording, export and the long-form director need no change: phrases carry the engine name,
version and status as provenance.

## Benchmarks

Standalone scripts in `benchmarks/`; run them from the repository root with `src` on the path:

```bash
PYTHONPATH=src uv run python benchmarks/music_theory.py --iterations 100
```

| Script | Measures |
|---|---|
| `benchmarks/music_theory.py` | Cost of the theory primitives. |
| `benchmarks/autonomous_composer.py` | Phrase planning cost of the autonomous composer. |
| `benchmarks/autonomous_session.py` | A headless autonomous composition session. |
| `benchmarks/audio_pipeline.py` | DSP and callback cost offline at several block sizes against the `frames / sample_rate` budget (uses a mathematical sine; does not measure FluidSynth or a device). |

Use `--help` on each for its options.

## Tools

Scripts in `tools/` are validation and analysis aids. Their names carry the project stage that
introduced them. All run with `uv run python tools/<name>.py --help`.

| Tool | Purpose |
|---|---|
| `bounded_stats.py` | Bounded histograms used by the long benchmarks. |
| `phase9_benchmark.py` | Headless session of the orchestration layer with real telemetry and a silent sink. |
| `phase10_benchmark.py` | Controlled genre comparison on labelled fixture dimensions, and real-telemetry sessions. |
| `phase11_benchmark.py` | Objective long-form evaluation over seeds and genres, and real-telemetry sessions. |
| `phase12_session.py` | Runs the real server and samples CPU/RSS and scheduler counters, with or without the dashboard open. |
| `phase12_dashboard_driver.cjs` | Keeps the dashboard open in headless Chromium, rotating views (used by `phase12_session.py`). |
| `phase12_1_scheduler_probe.py` | Isolates dispatch lateness and dropped note-ons with a silent sink. |
| `probe_windows.py` | Per-window instrumentation for long scheduler-probe runs. |
| `phase12_1_gc_census.py` | GC pause and allocation census correlated with scheduler lateness (diagnostic, profiles on purpose). |
| `phase12_1_adaptation_session.py` | Records real telemetry → mapping → composition decisions over time. |
| `phase12_1_genre_metrics.py` | Structural metrics of the genres over several seeds. |
| `phase12_1_similarity_eval.py`, `phase12_1_similarity_calibration.py` | Evaluation and calibration of the thematic similarity metric and its floors. |
| `phase12_1_pcm_check.py` | Objective checks on WAV files (clicks, clipping, dropouts). |
| `phase12_1_native_summary.py` | Summarizes the output of the native Windows validation procedure. |
| `phase13_genre_exports.py` | Record → export validation across genres and seeds on a simulated clock. |
| `phase13_native_render_check.py` | Offline render timing probe and genre renders with the real FluidSynth. |
| `phase13_windows_api_check.py` | Drives the recording API of a running native server. |
| `phase13_1_identity_report.py` | Style identity / variety / coherence / repetition report. |
| `phase13_1_style_report.py` | Independent style features: engines vs generic lines. |
| `phase13_1_dissonance_audit.py` | Lists melody notes the coherence analyzer classifies as unjustified, grouped by cause. |
| `windows/phase12_1_native.ps1`, `windows/listening_sheet.csv` | Native Windows validation procedure and listening sheet. |
