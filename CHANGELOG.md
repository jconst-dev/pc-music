# Changelog

All notable changes to this project are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [1.0.0] — Unreleased

First stable release. Version 1.0.0 is set in `pyproject.toml` and `hardware_pulse.__version__`; no release tag has been created yet.

### Added

**Telemetry and mapping**
- Real hardware telemetry: CPU, memory, disk, and network through `psutil`; on Linux, PSI, committed memory, `/proc/diskstats`, and opt-in `perf_event_open` counters; NVIDIA GPU metrics through NVML (optional extra).
- Musical mapping from normalised telemetry dimensions to tempo, intensity, density, register, and timbre, with smoothing and hysteresis.

**Composition**
- Music theory core: scales, chords, voice leading, and harmonic analysis.
- Autonomous composer with motif memory, candidate generation, and evaluation.
- 16 genre profiles. Eleven of them have specialised engines: Classic Rock, Hard Rock, Progressive Rock, Alternative Rock, Blues Rock, Pop Rock, Heavy Metal, Power Metal, Progressive Metal, Symphonic Metal, and Jazz.
- Long-form composition: forms, sections, themes and recapitulation, modulation, and transitions between compositions.
- Advanced orchestration with instrument families, polyphony limits, and hysteresis.

**Composition Studio**
- Instrumentation modes: automatic, custom per role, and solo.
- An instrument catalogue with real ranges and techniques; lines are adapted per instrument.
- Persistent themes and playlists (`studio.json`), and a queue that advances after completed compositions.

**Audio**
- PCM audio pipeline with FluidSynth, an optional DSP chain, device selection, and master volume.
- Audio diagnostics: event timeline, lead capture, PCM analysis, and offline rendering.
- A MIDI-channel mixer with mute and solo per role.

**Recording**
- Session recording, MIDI export with section and theme markers, and offline WAV rendering.

**Dashboard and tooling**
- Local web dashboard with these views: overview, hardware, studio, mapping, mixer, audio, recordings, diagnostics, and settings.
- Start scripts `scripts/start.sh` and `scripts/start.ps1`, including a headless mode.

### Licensing

- Released under the MIT License (`LICENSE`), with third-party licences listed in `THIRD_PARTY_NOTICES.md`.

### Security

- The HTTP server only accepts loopback clients and local `Host` headers.
- Request bodies are limited to 1 MiB globally and to 64 KiB on Studio routes.
- FastAPI's OpenTelemetry instrumentation is disabled; the application sends nothing over the network.

### Fixed

- `PC_MUSIC_AUDIO_PREBUFFER_BLOCKS` values above 1 made audio start-up time out: the PCM producer paused after its first block until the stream started.
- On Windows (WASAPI), PortAudio's low-latency default left the device without audio for about 0.7 % of the time, in short gaps the underrun counter did not report. The new `PC_MUSIC_AUDIO_LATENCY` setting and larger queue and prebuffer defaults in `scripts/start.ps1` remove the measured gap.

### Removed

- The FluidSynth Windows binaries and `fluidsynth.zip` previously stored under `libs/`. Their provenance and licence terms were not recorded, and the application did not use them at runtime. FluidSynth is now installed by the user from official sources.
