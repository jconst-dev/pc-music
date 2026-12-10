# Hardware Pulse

**English** · [Português (Brasil)](README.pt-BR.md)

Hardware Pulse composes music in real time from your computer's own telemetry. CPU load, memory pressure, disk and network activity become tempo, harmony, density, and instrumentation. The music is rendered locally with FluidSynth and a General MIDI SoundFont, and a local web dashboard lets you watch the hardware, steer the composer, and record what you hear.

It is procedural and rule-based: music theory, genre models, and long-form planning. It uses no machine learning, no language models, and no network services.

![Overview of the dashboard](docs/screenshots/ui/01-overview.png)

## Contents

- [Features](#features)
- [Quick start](#quick-start)
- [Installation](#installation)
- [Usage](#usage)
- [Configuration](#configuration)
- [Tests](#tests)
- [Architecture](#architecture)
- [Project structure](#project-structure)
- [Limitations](#limitations)
- [Documentation](#documentation)
- [Troubleshooting](#troubleshooting)
- [Roadmap](#roadmap)
- [License](#license)
- [Author](#author)

## Features

**Telemetry**
- CPU, memory, disk, and network through `psutil`.
- On Linux, pressure stall information, committed memory, per-device disk statistics, and opt-in `perf_event_open` counters.
- NVIDIA GPU metrics through NVML (optional `telemetry-advanced` extra).

**Mapping**
- Normalised telemetry dimensions drive tempo, intensity, density, register, and timbre.
- Smoothing and hysteresis keep the music from jittering.

**Composition**
- **Autonomous composer** with harmonic analysis, motif memory, and candidate evaluation.
- **16 genre profiles**: Lo-Fi, Jazz, Ambient, Rock, Hard Rock, Blues Rock, Progressive Rock, Alternative Rock, Pop Rock, Metal, Power Metal, Progressive Metal, Symphonic Metal, Electronic, Classical, and Orchestral.
  - 11 of them have a specialised engine with their own riffs, voicings, and forms.
  - Automatic, telemetry-driven selection uses 8 of them. The others can be selected manually.
- **Long-form composition**: sections, themes and their recapitulation, modulation, and transitions between complete compositions.

**Composition Studio**
- Instrumentation can be automatic, custom per role, or a single solo instrument.
- Lines are adapted to each instrument's real range and techniques.
- Reusable *themes* (genre plus instrumentation) and *playlists*, with a queue that advances after a set number of completed compositions.

**Audio**
- FluidSynth synthesis with an optional effects chain (`pedalboard`).
- Device selection, master volume, and audio diagnostics.
- A MIDI-channel mixer with mute and solo.

**Recording and export**
- Record the live session.
- Export to MIDI with section and theme markers, and render WAV offline.

**Dashboard**
- Views: overview, hardware, studio, mapping, mixer, audio, recordings, diagnostics, and settings.
- The interface text is in Brazilian Portuguese.
- It only accepts local connections.

## Quick start

You need Python 3.12, [uv](https://docs.astral.sh/uv/), the FluidSynth runtime, and a General MIDI SoundFont.

**Linux (Ubuntu 24.04 / Debian)**
```sh
sudo apt install libfluidsynth3 libportaudio2 fluid-soundfont-gm
git clone https://github.com/jconst-dev/pc-music.git
cd pc-music
uv sync --locked --extra audio
PC_MUSIC_SOUNDFONT=/usr/share/sounds/sf2/FluidR3_GM.sf2 scripts/start.sh
```

**Windows (PowerShell)**: first install FluidSynth and download a SoundFont, as described in [Windows](#windows).
```powershell
git clone https://github.com/jconst-dev/pc-music.git
cd pc-music
uv sync --locked --extra audio
$env:PC_MUSIC_SOUNDFONT = "C:\SoundFonts\MuseScore_General.sf2"
.\scripts\start.ps1
```

Open **http://127.0.0.1:8321/** and press <kbd>Ctrl</kbd>+<kbd>C</kbd> in the terminal to stop.
To try it without sound (composition, API, and dashboard only), run `scripts/start.sh --headless` or `.\scripts\start.ps1 -Headless`.

## Installation

### Requirements

| Component | Version | Notes |
|---|---|---|
| Python | 3.12 (exactly; `>=3.12,<3.13`) | uv can install it for you: `uv python install 3.12` |
| uv | 0.13.13 (pinned in `pyproject.toml`; other versions are refused) | Installers below; [uv docs](https://docs.astral.sh/uv/getting-started/installation/) |
| FluidSynth | 2.x shared library | Needed only for audio |
| PortAudio | 19.x | Linux only. Windows and macOS wheels of `sounddevice` bundle it |
| SoundFont | Any General MIDI `.sf2` | Not distributed with the project |

uv creates the virtual environment itself, so the system `python3 -m venv` is not needed.

> [!NOTE]
> On stock Ubuntu, `python3.12 -m venv` fails without the `python3.12-venv` package. This doesn't affect uv.

### Linux

```sh
# 1. System libraries and a free GM SoundFont (FluidR3_GM, MIT licence)
sudo apt install libfluidsynth3 libportaudio2 fluid-soundfont-gm

# 2. uv, at the version pinned by the project
curl -LsSf https://astral.sh/uv/0.13.13/install.sh | sh

# 3. Project and dependencies
git clone https://github.com/jconst-dev/pc-music.git
cd pc-music
uv sync --locked --extra audio
```

`fluid-soundfont-gm` installs `/usr/share/sounds/sf2/FluidR3_GM.sf2`. On other distributions, install the packages that provide `libfluidsynth.so.3` and `libportaudio.so.2`.

### WSL

WSL2 behaves like Linux; use the same steps. Audio goes through WSLg's PulseAudio server and depends on how your WSL is set up. If you get no sound, the dashboard, composition, and recording still work in headless mode (`scripts/start.sh --headless`), and you can export to MIDI or WAV.

Telemetry inside WSL describes the Linux guest, not the Windows host.

### Windows

1. Install [Git](https://git-scm.com/download/win) and uv 0.13.13:
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/0.13.13/install.ps1 | iex"
   ```
2. Install the FluidSynth runtime.
   - Download a Windows build from the [official FluidSynth releases](https://github.com/FluidSynth/fluidsynth/releases) and extract it, for example to `C:\Tools\fluidsynth`.
   - Then make its `bin` folder (the one that contains `libfluidsynth-3.dll`) visible to Hardware Pulse, either by adding it to `PATH` or by setting `PC_MUSIC_NATIVE_LIBRARY_DIR`:
     ```powershell
     $env:PC_MUSIC_NATIVE_LIBRARY_DIR = "C:\Tools\fluidsynth\bin"
     ```
3. Download a SoundFont, for example **MuseScore_General.sf2** from the [official MuseScore mirror](https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/) (MIT licence; keep `MuseScore_General_License.md` with it).
4. Clone and install:
   ```powershell
   git clone https://github.com/jconst-dev/pc-music.git
   cd pc-music
   uv sync --locked --extra audio
   ```

5. Recommended: use a WASAPI output at 48 kHz. With the default device, recurring audio underruns were measured on Windows. Find the index of a `Windows WASAPI` output with `uv run python -c "import sounddevice as sd; print(sd.query_devices())"`, then set `$env:PC_MUSIC_AUDIO_DEVICE = "<index>"` and `$env:PC_MUSIC_SAMPLE_RATE = "48000"`. `start.ps1` also applies larger audio buffers on Windows; see [docs/installation.md](docs/installation.md#windows).

If PowerShell blocks the start script, allow local scripts for the current session only: `Set-ExecutionPolicy -Scope Process RemoteSigned`.

See [docs/installation.md](docs/installation.md) for details and [docs/platform-support.md](docs/platform-support.md) for what has been validated on each platform.

## Usage

### Start

| | Linux / WSL | Windows (PowerShell) |
|---|---|---|
| With audio | `PC_MUSIC_SOUNDFONT=/path/to/file.sf2 scripts/start.sh` | `$env:PC_MUSIC_SOUNDFONT="C:\path\file.sf2"; .\scripts\start.ps1` |
| Without audio | `scripts/start.sh --headless` | `.\scripts\start.ps1 -Headless` |

The scripts enable the autonomous composer, genre engines, and long-form composition, then run `uv run hardware-pulse`. Variables you have already exported take precedence over the scripts' values.

You can also run `uv run hardware-pulse` directly with your own variables. Without them, the program starts in the simpler legacy composer mode.

### Play, change, and stop

1. Open **http://127.0.0.1:8321/**. The interface is in Portuguese; view names are given here with their on-screen label in italics. Music starts as soon as the server is running.
2. Open **Studio** (*Estúdio de composição*) to pick a genre, change the instrumentation (auto, custom, or solo), save themes, and build playlists.
3. Use the **Mixer** (*Mixer de instrumentos*) to mute or solo parts, and **Audio** (*Motor de áudio*) to change the device and volume.
4. Use **Recordings** (*Gravações*) to record the session, then export it to MIDI or WAV.
5. To stop, press <kbd>Ctrl</kbd>+<kbd>C</kbd> in the terminal.

The [user guide](docs/user-guide.md) walks through every view.

### Diagnostics

```sh
uv run hardware-pulse-diagnostics --duration 10
```
This prints the telemetry sources available on the machine as JSON. It needs no audio.

## Configuration

All settings are environment variables prefixed with `PC_MUSIC_`. The program does not read a `.env` file. The most common ones:

| Variable | Default | Purpose |
|---|---|---|
| `PC_MUSIC_SOUNDFONT` | none | Path to the `.sf2` SoundFont (required for audio) |
| `PC_MUSIC_AUDIO_BACKEND` | `pcm` | `disabled` runs without an audio device |
| `PC_MUSIC_NATIVE_LIBRARY_DIR` | none | Folder containing the FluidSynth library (Windows) |
| `PC_MUSIC_COMPOSER_MODE` | `legacy` | `autonomous` enables the full composer (set by the start scripts) |
| `PC_MUSIC_GENRES_ENABLED` | `false` | Enables genre engines (set by the start scripts) |
| `PC_MUSIC_LONGFORM_ENABLED` | `false` | Enables long-form composition (set by the start scripts) |
| `PC_MUSIC_GENRE_MODE` | `manual` | `manual` keeps the chosen genre; `auto` follows telemetry |
| `PC_MUSIC_GENRE` | | Initial genre id, for example `jazz` or `symphonic_metal` |
| `PC_MUSIC_HOST` / `PC_MUSIC_PORT` | `127.0.0.1` / `8321` | Listening address (loopback only) |
| `PC_MUSIC_PREFERENCES_FILE` | per-user state directory | Saved preferences and Studio library; `off` disables persistence |
| `PC_MUSIC_RECORDINGS_DIR` | per-user data directory | Where recordings are written; `off` disables recording |
| `PC_MUSIC_LOG_LEVEL` | `INFO` | Log verbosity |

On Windows, preferences and recordings live in `%LOCALAPPDATA%\hardware-pulse\`. Elsewhere, preferences live in `~/.local/state/hardware-pulse/` (or under `$XDG_STATE_HOME`) and recordings in `~/.local/share/hardware-pulse/recordings/` (or under `$XDG_DATA_HOME`).

The full list is in [docs/installation.md](docs/installation.md#environment-variables).

## Tests

```sh
uv sync --locked --extra audio      # dev dependencies are installed by default
PC_MUSIC_PREFERENCES_FILE=off uv run pytest
uv run ruff check
uv run ruff format --check src
```
On Windows PowerShell, set the variable first: `$env:PC_MUSIC_PREFERENCES_FILE="off"; uv run pytest`.

The tests need no SoundFont and no audio device. Tests that need the audio extra are skipped when it isn't installed.

## Architecture

```mermaid
flowchart LR
    subgraph Telemetry
        S[Samplers<br/>psutil · PSI · diskstats · perf · NVML] --> H[Telemetry history]
    end
    subgraph Music
        H --> M[Musical mapping<br/>dimensions → intent]
        M --> C{Composer}
        C -->|legacy| L[Rule-based generator]
        C -->|autonomous| A[Autonomous composer<br/>harmony · memory · evaluation]
        A --> G[Genre engines + planner]
        G --> LF[Long-form director<br/>sections · themes · transitions]
        I[Instrumentation<br/>auto · custom · solo] --> G
        ST[Studio<br/>themes · playlists · queue] --> I
        L --> SQ
        LF --> SQ[Scheduler / sequencer]
    end
    subgraph Audio
        SQ --> MX[MIDI mixer] --> FS[FluidSynth + SoundFont] --> FX[DSP chain] --> DEV[Audio device]
        SQ --> REC[Recorder] --> EXP[MIDI export · offline WAV]
    end
    subgraph Interface
        API[FastAPI · loopback only] --> WEB[Web dashboard]
        API <--> H
        API <--> ST
        API <--> MX
        API <--> REC
    end
```

The [architecture documentation](docs/architecture.md) describes each layer, and [docs/music-engine.md](docs/music-engine.md) covers the composition engine.

## Project structure

```
src/hardware_pulse/
├── telemetry/        hardware samplers, history, and telemetry → music mapping
├── music/            composer, genre engines, long-form, theory, instruments, mixer, scheduler
├── audio/            FluidSynth backend, devices, DSP, diagnostics
├── recording/        session recording, MIDI export, offline rendering
├── api/              FastAPI routes and local-only policy
├── config.py         environment variables
├── web/              dashboard (HTML, CSS, vanilla JS)
├── studio.py         themes, playlists, and queue
└── application.py    startup and wiring
scripts/              start.sh, start.ps1
tests/                pytest suite
tools/                benchmarks and validation scripts
docs/                 documentation
```

## Limitations

- **Listening validation is incomplete.** Genre identity has been measured with procedural metrics, not tuned by systematic listening. Occasional clicks reported during playback are still being investigated.
- **Synthesis quality depends on the SoundFont.** Every timbre is a General MIDI preset; there are no sample libraries and no per-instrument audio stems.
- **Windows.** Windows is the main validated platform. v1.0 ran 30- and 60-minute native sessions with live audio, recording and export (see [platform support](docs/platform-support.md)). On Windows, telemetry uses `psutil` only (no PDH or ETW), and the audio output carries about 0.1 s of extra latency by design (see [Windows](#windows)).
- **Linux audio.** The v1.0 validation on Linux ran headless (WSL2). The audio packages listed above were checked against Ubuntu's official package lists but were not exercised with live sound in that validation.
- **Latency.** The latency shown in the dashboard is what the software reports (buffer and queue), not measured acoustic latency.
- **Local only.** The dashboard has no authentication. It is protected only by accepting loopback connections, so any local process can reach it.
- **Single user.** The dashboard polls the server; there is no WebSocket or multi-user support.

## Documentation

| Document | Contents |
|---|---|
| [Installation](docs/installation.md) | Platform-specific setup, every environment variable, troubleshooting |
| [User guide](docs/user-guide.md) | Dashboard views, Studio, recording and export |
| [Architecture](docs/architecture.md) | Layers, threads, audio pipeline |
| [Music engine](docs/music-engine.md) | Composer, genres, long-form, instrumentation |
| [Music research](docs/music-research.md) | Sources behind each genre model |
| [API](docs/api.md) | Every HTTP endpoint |
| [Platform support](docs/platform-support.md) | What is validated where |
| [Development](docs/development.md) | Tests, tooling, adding a genre |
| [Roadmap](docs/roadmap.md) | Planned work |
| [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) | |

## Troubleshooting

| Symptom | Fix |
|---|---|
| `PC_MUSIC_SOUNDFONT is not set` | Set it to an existing `.sf2` file, or use headless mode |
| FluidSynth library not found | Linux: `sudo apt install libfluidsynth3`. Windows: point `PC_MUSIC_NATIVE_LIBRARY_DIR` at FluidSynth's `bin` folder |
| `PortAudio library not found` (Linux) | `sudo apt install libportaudio2` |
| Underruns on Windows | Use a WASAPI device at 48 kHz (see [Windows](#windows), step 5) |
| No sound, but no errors | Check the selected device in **Audio**, the master volume, and the system mixer. On WSL, try headless mode |
| Port 8321 already in use | Set `PC_MUSIC_PORT` to another port |
| `uv sync` refuses the uv version | Install uv 0.13.13 (`uv self update 0.13.13`) |
| `403` when opening the dashboard | Use `127.0.0.1` or `localhost` from the same machine; remote access is blocked on purpose |

More cases are covered in [docs/installation.md](docs/installation.md#troubleshooting).

## Roadmap

Planned work includes listening-based calibration of the genre engines, investigating the remaining playback clicks, native Windows telemetry (PDH), and more genres. See [docs/roadmap.md](docs/roadmap.md).

## License

Hardware Pulse is released under the [MIT License](LICENSE). Third-party components keep their own licences; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

The live audio path uses the optional [`pedalboard`](https://github.com/spotify/pedalboard) package, which is licensed under the GPL v3. This repository does not include or redistribute it: `uv sync --extra audio` installs it from PyPI. If you distribute a package that bundles Hardware Pulse with `pedalboard` (a frozen executable or a container image, for example), that distribution must meet the GPL v3's terms.

## Author

**Alex Constantino** · [github.com/jconst-dev](https://github.com/jconst-dev)
