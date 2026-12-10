# Installation

This is the detailed installation guide. The README has the short version.

Hardware Pulse is a single local process: telemetry sampler, composer, scheduler, audio engine and
a FastAPI dashboard on `http://127.0.0.1:8321/`. Audio needs three external pieces that the Python
packages do not include: the native FluidSynth library, PortAudio and a General MIDI SoundFont.

## Requirements

- **Python 3.12** (64-bit). `pyproject.toml` declares `>=3.12,<3.13`.
- **uv 0.13.13**. `pyproject.toml` pins `required-version = "==0.13.13"`, so other uv versions
  refuse to sync.
- For audio: native FluidSynth (`libfluidsynth`), PortAudio, a stereo output device and a GM
  SoundFont (`.sf2`).
- A modern browser for the dashboard (tested with Chromium and Edge; see
  [platform-support.md](platform-support.md)).

The dashboard and server work offline: no CDN, web fonts or external requests.

## 1. Install uv

Use the official installer for the pinned version:

```bash
# Linux / WSL
curl -LsSf https://astral.sh/uv/0.13.13/install.sh | sh
```

```powershell
# Windows PowerShell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/0.13.13/install.ps1 | iex"
```

Alternatively, install it into a virtual environment with `python -m pip install uv==0.13.13`.
On Ubuntu, `python3.12 -m venv` requires the `python3.12-venv` package
(`sudo apt install python3.12-venv`); the standalone installer above avoids that.

## 2. Install the Python dependencies

From the repository root:

```bash
uv sync --locked --extra audio
```

- `--locked` installs exactly what `uv.lock` resolves and fails if `pyproject.toml` and the lock
  disagree.
- `--extra audio` adds NumPy, Pedalboard (DSP), pyFluidSynth (binding) and sounddevice (PortAudio
  output). Without it the application can only run headless.
- `--extra telemetry-advanced` adds `nvidia-ml-py` for NVIDIA GPU metrics (optional).
- The `dev` group (pytest, ruff, mido) is installed by default.

uv creates `.venv/` and installs the package in it, with two console scripts:
`hardware-pulse` (the application) and `hardware-pulse-diagnostics` (a headless telemetry/mapping
snapshot).

## 3. Install FluidSynth, PortAudio and a SoundFont

`pyfluidsynth` is only a binding; it loads the native FluidSynth library at runtime.

### Linux (Ubuntu / Debian)

```bash
sudo apt install libfluidsynth3 libportaudio2 fluid-soundfont-gm
export PC_MUSIC_SOUNDFONT=/usr/share/sounds/sf2/FluidR3_GM.sf2
```

`fluid-soundfont-gm` installs the FluidR3 GM SoundFont at `/usr/share/sounds/sf2/FluidR3_GM.sf2`.

### WSL2

Install the same packages as on Linux. Audio leaves WSL through WSLg's PulseAudio server; this
works on many machines but can be unreliable (crackles, missing device, latency). If audio does
not start, run headless (see below) or use native Windows. Telemetry under WSL describes the
WSL guest, not the Windows host (see [platform-support.md](platform-support.md)).

### Windows

1. Download FluidSynth from the official releases page,
   <https://github.com/FluidSynth/fluidsynth/releases>. The validated asset is
   `fluidsynth-v2.6.3-win10-x64-cpp11` (zip). Extract it, e.g. to `C:\Tools\fluidsynth`.
2. Make its `bin` folder (which contains the FluidSynth DLL) findable, either by adding it to
   `PATH` or by pointing `PC_MUSIC_NATIVE_LIBRARY_DIR` at it:

   ```powershell
   $env:PC_MUSIC_NATIVE_LIBRARY_DIR = "C:\Tools\fluidsynth\bin"
   ```

3. PortAudio is bundled in the Windows wheels of `sounddevice`; nothing else to install.
4. Download a SoundFont. MuseScore General is a good GM bank:
   <https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/>. It is MIT-licensed and
   requires attribution; keep its license file with it.

   ```powershell
   $env:PC_MUSIC_SOUNDFONT = "C:\SoundFonts\MuseScore_General.sf2"
   ```

5. Recommended: use a WASAPI output at 48 kHz. With the default device, v1.0 showed recurring
   underruns in a native test (see [platform support](platform-support.md#native-windows-sessions-v10-2026-12-0910)).
   List the devices and pick the index of a `Windows WASAPI` output:

   ```powershell
   uv run python -c "import sounddevice as sd; print(sd.query_devices())"
   #  20 Headphones (High Definition Audio Device), Windows WASAPI (0 in, 2 out)
   $env:PC_MUSIC_AUDIO_DEVICE = "20"
   $env:PC_MUSIC_SAMPLE_RATE = "48000"
   ```

   `scripts/start.ps1` also enlarges the device buffer and the PCM queue
   (`PC_MUSIC_AUDIO_LATENCY=0.1`, `PC_MUSIC_AUDIO_QUEUE_BLOCKS=16`,
   `PC_MUSIC_AUDIO_PREBUFFER_BLOCKS=12`). With PortAudio's low-latency default the WASAPI device
   received no audio for about 0.7 % of the time, in short gaps that the underrun counter does not
   report; with these values the measured gap disappeared. Variables you set yourself take
   precedence.

No SoundFont or native binary is shipped in this repository.

## 4. Start

The start scripts enable the full Composition Studio (autonomous composer, genre engines,
long-form composition, manual genre mode) and then run `uv run hardware-pulse`. Variables already
set in your shell take precedence over these defaults.

```bash
scripts/start.sh              # audio: requires PC_MUSIC_SOUNDFONT
scripts/start.sh --headless   # no audio device
```

```powershell
.\scripts\start.ps1           # audio: requires PC_MUSIC_SOUNDFONT
.\scripts\start.ps1 -Headless # no audio device
```

Both scripts exit with an error if `PC_MUSIC_SOUNDFONT` is unset and headless mode was not
requested. Then open <http://127.0.0.1:8321/> on the same computer. Stop with Ctrl+C.

Running `uv run hardware-pulse` directly uses the plain configuration defaults, which select the
`legacy` composer (see [music-engine.md](music-engine.md)).

### Headless mode

`PC_MUSIC_AUDIO_BACKEND=disabled` (what `--headless` sets) runs telemetry, composition, the API and
the dashboard without importing the audio runtimes or opening a device. Nothing is audible;
recordings still capture the event journal, and MIDI export works. Offline WAV rendering needs
FluidSynth and a SoundFont.

## Environment variables

There is no `.env` loading. Relative paths are resolved against `PC_MUSIC_RESOURCE_ROOT` (default:
the package directory), never against the current working directory. Booleans accept
`true/false`, `yes/no`, `on/off`, `1/0`. Invalid values stop start-up with a configuration error.

### Server and general

| Variable | Default | Notes |
|---|---|---|
| `PC_MUSIC_HOST` | `127.0.0.1` | Bind address. The API rejects non-loopback clients anyway. |
| `PC_MUSIC_PORT` | `8321` | 1–65535. |
| `PC_MUSIC_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. |
| `PC_MUSIC_RESOURCE_ROOT` | package directory | Base for relative paths. |
| `PC_MUSIC_PREFERENCES_FILE` | per-user state dir | `off` disables persistence. Default: `%LOCALAPPDATA%\hardware-pulse\preferences.json` on Windows, `$XDG_STATE_HOME` (or `~/.local/state`)`/hardware-pulse/preferences.json` elsewhere. The Studio library `studio.json` lives next to it. |
| `PC_MUSIC_RECORDINGS_DIR` | per-user data dir | `off` disables recording. Default: `%LOCALAPPDATA%\hardware-pulse\recordings` on Windows, `$XDG_DATA_HOME` (or `~/.local/share`)`/hardware-pulse/recordings` elsewhere. |

### Audio

| Variable | Default | Notes |
|---|---|---|
| `PC_MUSIC_AUDIO_BACKEND` | `pcm` | `pcm` (real output) or `disabled` (headless). |
| `PC_MUSIC_SOUNDFONT` | unset | Path to an existing `.sf2`. Required for `pcm`. |
| `PC_MUSIC_NATIVE_LIBRARY_DIR` | unset | Directory holding the native FluidSynth library (Windows). |
| `PC_MUSIC_AUDIO_DEVICE` | system default | Output device name or non-negative PortAudio index. |
| `PC_MUSIC_SAMPLE_RATE` | `44100` | 8000–192000 Hz; checked against the device. |
| `PC_MUSIC_BUFFER_SIZE` | `512` | 64–8192 frames per block. |
| `PC_MUSIC_AUDIO_CHANNELS` | `2` | Only stereo is accepted. |
| `PC_MUSIC_AUDIO_QUEUE_BLOCKS` | `4` | PCM queue capacity, 1–64 blocks. `scripts/start.ps1` sets `16` on Windows. |
| `PC_MUSIC_AUDIO_PREBUFFER_BLOCKS` | `1` | Blocks ready before the stream opens, 1–queue size. `scripts/start.ps1` sets `12` on Windows. |
| `PC_MUSIC_AUDIO_LATENCY` | PortAudio's low-latency default | Device-side output latency in seconds (0–1). `scripts/start.ps1` sets `0.1` on Windows. |
| `PC_MUSIC_AUDIO_MASTER_VOLUME` | `0.25` | 0–0.5. |
| `PC_MUSIC_AUDIO_EFFECTS_ENABLED` | `true` | `false` bypasses the DSP chain. |
| `PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED` | `false` | Enables the audio diagnostic routes and dashboard controls. |
| `PC_MUSIC_AUDIO_RECORD_PATH` | unset | Optional raw device-stream recording path used by the audio engine. |
| `PC_MUSIC_AUDIO_RECORD_MAX_SECONDS` | `3900` | 1–14400. |
| `PC_MUSIC_AUDIO_DRIVER` | unset | Accepted for compatibility; the PCM path outputs through PortAudio, not a FluidSynth driver. |
| `PC_MUSIC_SEQUENCER_LOOKAHEAD_MS` | `60` | 0–500 ms of scheduling headroom. |

### Composition

| Variable | Default | Notes |
|---|---|---|
| `PC_MUSIC_BPM` | `80` | 1–300; base tempo of the legacy/autonomous composers. |
| `PC_MUSIC_COMPOSER_MODE` | `legacy` | `legacy` or `autonomous` (start scripts: `autonomous`). |
| `PC_MUSIC_COMPOSER_SEED` | `0` | Integer seed. |
| `PC_MUSIC_COMPOSER_KEY` | `C` | Initial key. |
| `PC_MUSIC_COMPOSER_SCALE` | `major` | `major`, `natural_minor`, `harmonic_minor`, `melodic_minor`, `dorian`, `phrygian`, `lydian`, `mixolydian`, `locrian`. |
| `PC_MUSIC_COMPOSER_PHRASE_MEASURES` | `4` | 2–8. |
| `PC_MUSIC_COMPOSER_CANDIDATES` | `8` | 1–16 candidates per decision. |
| `PC_MUSIC_COMPOSER_OPERATION_BUDGET` | `1024` | 64–100000. |
| `PC_MUSIC_COMPOSER_BUFFER_PHRASES` | `2` | 2–3 phrases planned ahead. |
| `PC_MUSIC_COMPOSER_DIMENSION_MAX_AGE` | `10` | Seconds; older dimensions are ignored. |
| `PC_MUSIC_COMPOSER_MIN_CONFIDENCE` / `_MIN_QUALITY` | `0.2` | 0–1. |
| `PC_MUSIC_COMPOSER_MEMORY_EVENTS` / `_PHRASES` / `_MOTIFS` | `128` / `8` / `8` | Memory bounds. |
| `PC_MUSIC_COMPOSER_MAX_VOICINGS` | `4` | 1–16. |
| `PC_MUSIC_COMPOSER_EVALUATION_WEIGHTS` | empty | JSON object of evaluation-criterion weights (0–10). |
| `PC_MUSIC_GENRES_ENABLED` | `false` | Genre composer (needs `autonomous`; start scripts: `true`). |
| `PC_MUSIC_GENRE_MODE` | `manual` | `manual` or `auto`. |
| `PC_MUSIC_GENRE` | `lofi` | Initial genre (one of the 16 runtime genres). |
| `PC_MUSIC_GENRE_ALLOWED` | empty | Comma-separated genres for automatic mode. |
| `PC_MUSIC_GENRE_MIN_DWELL_PHRASES` | `4` | 1–64. |
| `PC_MUSIC_GENRE_HYSTERESIS` | `0.08` | 0–1. |
| `PC_MUSIC_GENRE_MAX_POLYPHONY` | `32` | 4–64. |
| `PC_MUSIC_GENRE_METER` / `_GROUPING` | empty | Force a meter (and its grouping). |
| `PC_MUSIC_GENRE_BPM` | `0` | 0 = automatic, else 30–240. |
| `PC_MUSIC_LONGFORM_ENABLED` | `false` | Long-form composition (needs genres; start scripts: `true`). |
| `PC_MUSIC_LONGFORM_FORM` | `auto` | `auto`, `binary`, `ternary`, `ternary_expanded`, `rondo`, `variations`, `arc`, `cyclic`, `progressive`, `free`. |
| `PC_MUSIC_LONGFORM_MINUTES` | `6` | Target length, 0.5–120. |
| `PC_MUSIC_LONGFORM_SECTION_MIN_PHRASES` / `_MAX_PHRASES` | `1` / `6` | 1 ≤ min ≤ max ≤ 16. |
| `PC_MUSIC_LONGFORM_MODULATION` / `_METER_CHANGE` / `_GENRE_CHANGE` | `true` | Allow these changes inside a composition. |
| `PC_MUSIC_LONGFORM_MAX_ROLES` | `0` | 0 = no cap, else 1–9. |
| `PC_MUSIC_LONGFORM_SEED` | unset | 0–2^32-1. |
| `PC_MUSIC_LONGFORM_CONTINUOUS` | `false` | Continuous mode. |
| `PC_MUSIC_LONGFORM_NEW_COMPOSITIONS` | `true` | Start a new composition when one ends. |
| `PC_MUSIC_LONGFORM_REST_BARS` | `2` | 0–8 bars between compositions. |
| `PC_MUSIC_LONGFORM_THEME_CAPACITY` | `12` | 3–32. |
| `PC_MUSIC_LONGFORM_TRANSITION` | `bridge` | `bridge` or `silence` between compositions. |
| `PC_MUSIC_ORCHESTRATION_ENABLED` | `false` | Opt-in GM orchestration layer for the plain autonomous composer; mutually exclusive with genres. |
| `PC_MUSIC_ORCHESTRATION_MAX_INSTRUMENTS` / `_MAX_POLYPHONY` | `5` / `24` | |
| `PC_MUSIC_ORCHESTRATION_MIN_DWELL_PHRASES` / `_HYSTERESIS` | `2` / `0.18` | |
| `PC_MUSIC_ORCHESTRATION_MIN_CONFIDENCE` / `_MIN_QUALITY` / `_MAX_DIMENSION_AGE` | `0.2` / `0.2` / `10` | |
| `PC_MUSIC_ORCHESTRATION_ALLOWED_FAMILIES` | empty | Comma-separated GM families. |

### Telemetry

| Variable | Default | Notes |
|---|---|---|
| `PC_MUSIC_TELEMETRY_{CPU,MEMORY,NETWORK,STORAGE_IO,GPU,PROCESS,SENSORS,BATTERY,STORAGE_CAPACITY}_INTERVAL` | 0.25, 0.5, 0.25, 0.25, 0.5, 1.0, 2.0, 5.0, 30.0 s | Per-collector interval, 0.05–3600 s. |
| `PC_MUSIC_TELEMETRY_INTERVAL` | unset | If set, applies to every category without its own variable. |
| `PC_MUSIC_TELEMETRY_LINUX_PRESSURE_ENABLED` / `_INTERVAL` | `true` / `2.0` | Linux PSI and committed memory. |
| `PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_ENABLED` / `_INTERVAL` | `true` / `1.0` | `/proc/diskstats` queue depth. |
| `PC_MUSIC_TELEMETRY_LINUX_PERF_ENABLED` / `_INTERVAL` | `false` / `1.0` | Opt-in `perf_event_open` counters (sampler thread only). |
| `PC_MUSIC_TELEMETRY_NETWORK_AGGREGATE_INTERFACE` | unset | Interface used for `network.aggregate.*`. |

### Musical mapping

| Variable | Default | Notes |
|---|---|---|
| `PC_MUSIC_MAPPING_ENABLED` | `true` | Telemetry → musical dimensions worker. |
| `PC_MUSIC_MAPPING_NETWORK_INTERFACE` | unset | Network source for mapping (also selects the aggregate interface). |
| `PC_MUSIC_MAPPING_STORAGE_DEVICE` | unset | Restrict storage sources to one device id. |
| `PC_MUSIC_MAPPING_HISTORY_CAPACITY` / `_MAXIMUM_METRIC_SERIES` | `2048` / `256` | Memory bounds. |
| `PC_MUSIC_MAPPING_DIMENSION_WEIGHTS` / `_DIMENSION_DIRECTIONS` | empty | JSON objects keyed `"<dimension>:<metric>"`; weights 0–10, directions `1`/`-1`. |
| `PC_MUSIC_MAPPING_<NAME>` | see `MusicalMappingConfig` | Numeric tuning: `UPDATE_INTERVAL`, `IMMEDIATE/SHORT/MEDIUM/LONG_HORIZON`, `*_FEATURE_INTERVAL`, `HISTORY_SECONDS`, `MAXIMUM_SAMPLE_AGE`, `SMOOTHING_SECONDS`, `RECOVERY_SECONDS`, `NORMALIZER_ADAPTATION_SECONDS`, `OUTLIER_CAP`, `SLEW_PER_SECOND`, `DWELL_SECONDS`, `DEADZONE`, `HYSTERESIS`, `STALE_HOLD_SECONDS`, `NETWORK_RATE_SCALE`, `STORAGE_RATE_SCALE`, `STORAGE_QUEUE_SCALE`, `CPU/MEMORY/GPU/PRESSURE_WEIGHT`, `CPU_TREND_SCALE`. |

The meaning of the mapping and composition settings is in [music-engine.md](music-engine.md).

## Headless diagnostics

```bash
uv run hardware-pulse-diagnostics --duration 5
uv run hardware-pulse-diagnostics --duration 5 --advanced     # also tries Linux perf
uv run hardware-pulse-diagnostics --duration 10 --network-interface eth0 --storage-device sdd
```

Prints a JSON snapshot of real telemetry, capabilities, mapping features, dimensions and
rejections, without FluidSynth, a SoundFont or an audio device.

## Troubleshooting

| Symptom | What to check |
|---|---|
| `PC_MUSIC_SOUNDFONT is not set` from the start script | Set it to an existing `.sf2`, or start with `--headless` / `-Headless`. |
| `SoundFont não encontrado` / configuration error at start | The path does not exist; relative paths resolve against `PC_MUSIC_RESOURCE_ROOT`, not the current directory. Use an absolute path. |
| FluidSynth library not found | Linux: `sudo apt install libfluidsynth3`. Windows: put FluidSynth's `bin` on `PATH` or set `PC_MUSIC_NATIVE_LIBRARY_DIR`; use the 64-bit build with 64-bit Python. |
| PortAudio error / no output device | Linux: `sudo apt install libportaudio2`; check the device with your desktop's sound settings; set `PC_MUSIC_AUDIO_DEVICE`. WSL: WSLg audio may be unavailable, use headless or native Windows. |
| Sample rate rejected | Set `PC_MUSIC_SAMPLE_RATE` to a rate the device supports (e.g. `48000`). |
| Underruns on Windows with the default device | Select the WASAPI output (Audio engine view, or `PC_MUSIC_AUDIO_DEVICE`) and set `PC_MUSIC_SAMPLE_RATE=48000`; see [platform support](platform-support.md#native-windows-sessions-v10-2026-12-0910). |
| Crackles / underruns | Raise `PC_MUSIC_BUFFER_SIZE` (e.g. 1024) and/or `PC_MUSIC_AUDIO_QUEUE_BLOCKS`; check the Audio engine view for underruns. |
| Silence while "Playing" | Check master volume / mute in the control bar, line mutes in the mixer, and that the SoundFont has GM presets. |
| uv refuses to sync | Install uv 0.13.13 exactly (`required-version`). |
| `python3.12 -m venv` fails on Ubuntu | `sudo apt install python3.12-venv`, or use the standalone uv installer. |
| Dashboard returns 403 | Only loopback clients with a loopback `Host` are accepted; open `http://127.0.0.1:8321/` on the same machine. |
| Port already in use | Set `PC_MUSIC_PORT`. |
| Studio, genre or long-form controls disabled | Start with the start scripts, or set `PC_MUSIC_COMPOSER_MODE=autonomous`, `PC_MUSIC_GENRES_ENABLED=true`, `PC_MUSIC_LONGFORM_ENABLED=true`. |
| Recording returns 503 | `PC_MUSIC_RECORDINGS_DIR=off` or the directory is not writable. |
