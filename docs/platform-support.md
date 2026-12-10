# Platform support

Hardware Pulse targets Python 3.12 on 64-bit Linux and Windows. This page states what has actually
been run, and where. "Validated" means the code path ran against the real interface in the stated
environment; test fixtures never count as validation.

## Summary

| Environment | Status |
|---|---|
| **Linux (Ubuntu 24.04, under WSL2), x86-64, CPython 3.12** | Main development and test environment. Full test suite, headless sessions (up to 60 min and longer probes), telemetry providers, composition, recording and MIDI export validated. Audio through WSLg is possible but was not the validated audio path. For v1.0, a clean install from a copy of the tree (`uv sync --locked --extra audio`, full test suite, `scripts/start.sh --headless`, local-only policy) was re-run; the Linux audio packages (`libfluidsynth3`, `libportaudio2`, `fluid-soundfont-gm`) were **not** installed on the validation machine, so live Linux audio was not exercised. Their package names and file paths were checked against the official Ubuntu 24.04 package lists. |
| **Native Linux (bare metal)** | Expected to work like the WSL2 environment with better hardware visibility; not separately validated. |
| **Native Windows 11, x64** | **Primary validated platform for v1.0** (2026-12-09/10): clean `uv sync --locked --extra audio`; full test suite; start through `scripts/start.ps1` with FluidSynth 2.6.3 (official build), MuseScore General and a WASAPI output at 48 kHz; 30- and 60-minute sessions with live audio, the 60-minute one with live recording and MIDI/WAV exports; clean shutdown with Ctrl+C. Results below. Listening evaluation is still pending. |
| **macOS** | Not supported or tested. |

Browsers: Chromium (Linux, headless via playwright-core) and Edge (Windows) were tested. Firefox
and WebKit/Safari were not tested.

## Audio by platform

| | Linux | WSL2 | Windows |
|---|---|---|---|
| FluidSynth | `libfluidsynth3` package | same as Linux | official release zip; `bin` on `PATH` or `PC_MUSIC_NATIVE_LIBRARY_DIR` |
| PortAudio | `libportaudio2` package | same, routed to WSLg PulseAudio | bundled in the `sounddevice` wheel |
| Output | default or chosen device | WSLg; may be missing or unreliable | WASAPI device validated |
| SoundFont | e.g. `fluid-soundfont-gm` (FluidR3_GM) | same | e.g. MuseScore General |

Observed on native Windows (single ~20-minute session, audio diagnostics on): dispatch delay p95
15.1 ms (max 58.1 ms, no dropped notes), command-to-render p95 16.0 ms, theoretical block 21.3 ms,
queued audio 64–85 ms, device-reported latency 42.7 ms, one underrun of unattributed cause. The
~15 ms dispatch p95 is consistent with the Windows timer granularity, but this was not proven. On
WSL2 (headless), dispatch p95 is about 0.2–0.4 ms. Acoustic latency was never measured.

### Native Windows sessions (v1.0, 2026-12-09/10)

Ryzen 7 5700G, Windows 11, WASAPI headphones output at 48 kHz, 512-frame blocks. The sessions were
driven through the API with a fixed script, in this order: jazz with automatic instrumentation;
automatic genre mode; rock with custom instrumentation; classical with a solo cello; solo piano;
three Studio themes played as a looping playlist; "next theme"; stopping the queue. The app was
then stopped with a real Ctrl+C.

| | 30 min, PortAudio default latency | 60 min + recording, PortAudio default latency | 60 min + recording, `start.ps1` audio defaults |
|---|---|---|---|
| Process CPU (% of one core), mean / max | 16.3 / 20.2 | 18.9 / 23.9 | 18.3 / 24.3 |
| RSS first → max (growth in 2nd half) | 317 → 336 MiB (0.8) | 318 → 338 MiB (0.3) | 319 → 336 MiB (0.3) |
| Device-reported latency; PCM queue | 22 ms; 43 ms | 22 ms; 43 ms | 111 ms; 171 ms |
| Underruns (start-up + later) | 3 + 1 | 2 + 2 | **0** |
| Device underflows, callback errors, clipped samples | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 |
| Frames consumed per second by the device | ≈ 47 670 | ≈ 47 640 | **≈ 48 000** |
| Notes dispatched; late note-ons dropped | 12 761; 2 | 27 060; 0 | 27 353; 0 |
| Dispatch lateness p95 / max | 14.9 / 91 ms | 15.0 / 70 ms | 15.0 / 55 ms |
| Command-to-render p95 / max | 15 / 46 ms | 16 / 47 ms | 16 / 32 ms |
| Planning gaps / failures | 0 / 0 | 0 / 0 | 0 / 0 |
| Compositions completed; genre transitions | 13; all confirmed | 27; all confirmed | 27; all confirmed |
| Shutdown after Ctrl+C | 1.1 s, clean | 1.1 s, clean | 1.2 s, clean |

**Finding and fix.** With PortAudio's low-latency default, the WASAPI device consumed about
0.7 % fewer frames than real time. The live recording of the 60-minute session was 27 s shorter
than the session, even though no block was dropped. In those short gaps the device received no
audio, and neither the PCM underrun counter nor PortAudio's underflow flag reported them. Short
runs isolated the cause:
- 1024-frame blocks gave ≈ 47 940 frames/s and 2048-frame blocks ≈ 48 000, but larger blocks
  coarsen event timing.
- A 0.1 s device latency gave ≈ 48 000 with 512-frame blocks, provided the PCM queue and prebuffer
  were enlarged (otherwise the PCM queue underran at start-up).

`scripts/start.ps1` now sets `PC_MUSIC_AUDIO_LATENCY=0.1`, `PC_MUSIC_AUDIO_QUEUE_BLOCKS=16` and
`PC_MUSIC_AUDIO_PREBUFFER_BLOCKS=12`. These values only took effect after fixing a separate bug:
any prebuffer above one block used to time out at start-up. The cost is a constant output latency
of about 0.1 s on the device plus up to 0.17 s of queued audio. That affects how quickly controls
respond, not the rhythm.

**Recording integrity (60 min, after the fix).**
- **Live recording:** 3 605.29 s for a session of 3 605.33 s, 0 dropped blocks, no manifest issues.
- **Exports:** the MIDI export has 27 344 note-on/note-off pairs, matching the journal's
  27 344 dispatched and applied events, and lasts 3 608.4 s. The dry and processed WAV renders
  last 3 609.3 s and 3 609.7 s.
- **Levels:** no file has samples at full scale or sample-to-sample jumps above 0.25. Peaks are
  ≈ −26 dBFS at the default master volume of 0.25.
- **Silence:** the processed render contains one stretch of digital silence over 50 ms, consistent
  with the silence between compositions.

These are software counters and file checks. Whether the remaining audio is free of audible
clicks has not been established by listening.

**Earlier observation (default device).** Before the fix, the system default output (44.1 kHz,
209 ms reported latency) showed underruns about every 20–30 s in a short run. WASAPI at 48 kHz
remains the recommended configuration. WASAPI rejects sample rates other than the device's mix
format, with `Invalid sample rate [PaErrorCode -9997]`.

### Long headless sessions (WSL2, v1.0, 2026-12-09)

`tools/phase12_session.py --dashboard` with the autonomous composer, genre engines and long-form
enabled, audio disabled, and a headless Chromium polling the dashboard and switching views:

| | 30 min | 60 min |
|---|---|---|
| Process CPU (% of one core), mean / max | 10.8 / 13.8 | 11.0 / 12.4 |
| RSS first → last (growth in 2nd half) | 63.7 → 78.1 MiB (0) | 63.3 → 78.5 MiB (0.25 MiB) |
| Notes dispatched, late notes dropped | 4 653, 0 | 8 331, 0 |
| Dispatch lateness p95 / max | 1.6 / 35.4 ms | 1.5 / 48.0 ms |
| Phrase planning p95 / max, planning gaps | 11.4 / 24.2 ms, 0 | 10.9 / 59.5 ms, 0 |
| Compositions completed | 8 | 16 |
| Browser: requests failed, console errors | 0 of 4 629, 0 | 0 of 9 076, 0 |
| Browser JS heap first → last, DOM nodes max | 9.2 → 4.3 MiB, 5 089 | 8.7 → 3.7 MiB, 5 089 |

These are scheduler/software measurements in a Linux guest without an audio device; they say nothing
about audio-device behaviour or acoustic latency.

## Telemetry sources

Each metric carries its status; missing sources appear as `UNAVAILABLE`/`UNSUPPORTED`/
`PERMISSION_DENIED`, never as zero. Under WSL2 every Linux source describes the WSL guest, not the
Windows host (scope `wsl_guest`).

| Source | Platforms | State |
|---|---|---|
| CPU, memory, swap, network and disk counters, disk capacity (`psutil`) | Linux, Windows | Implemented; validated on Linux/WSL2. Network and storage under WSL2 belong to the guest namespace. |
| Process CPU / RSS / threads of Hardware Pulse | Linux, Windows | Implemented; CPU is % of one logical core (can exceed 100 %). |
| Average I/O latency per device (ms/op from `psutil`) | Linux, Windows | Implemented where both counters exist. |
| System inventory (platform, CPU model, DRM GPUs) | Linux | Implemented; validated in the guest. |
| RAM module (DIMM) inventory | Windows | Via CIM/PowerShell, queried once; not validated. |
| Linux PSI (`/proc/pressure`) and committed memory (`/proc/meminfo`) | Linux | Implemented and validated (WSL2 kernel 6.6). `cpu.full` reported as `UNSUPPORTED`. |
| `/proc/diskstats` queue depth | Linux | Implemented and validated. |
| `perf_event_open` generic counters (cycles, instructions, IPC, cache, branches, faults, context switches) | Linux x86-64 | Opt-in; measures only the sampler's own thread in user mode; validated with `perf_event_paranoid=2` without extra privileges. Not system-wide. |
| Network interface selection/classification | Linux | Implemented; the aggregate is one explicit or single visible interface, never a sum. |
| NVIDIA GPU (NVML, extra `telemetry-advanced`) | Linux, Windows with NVIDIA driver | Implemented; not validated on a supported GPU. |
| Temperatures, fans, battery (`psutil`) | where the OS exposes them | Implemented; no readings were available in the WSL2 guest. |
| AMD / Intel GPU metrics | — | Not implemented (`UNSUPPORTED`). |
| Windows PDH counters | Windows | Not implemented. |
| Windows ETW | Windows | Not implemented (requires elevated sessions; deliberately deferred). |
| RAM bandwidth, RAPL energy, power | — | Not implemented; never estimated from utilization. |

Privacy: collection reads aggregate counters only — no packet capture, connections, DNS, file
contents or other processes' memory.

## Validating on native Windows

`tools/windows/phase12_1_native.ps1` is the scripted validation procedure (environment checks,
sessions, stability, genres) and `tools/phase12_1_native_summary.py` summarizes its output;
`tools/windows/listening_sheet.csv` is the listening sheet. `tools/phase13_windows_api_check.py`
and `tools/phase13_native_render_check.py` cover the recording API and offline rendering. To
compare telemetry, run `uv run hardware-pulse-diagnostics --duration 10` and compare with
Performance Monitor over the same window. Open items are in [roadmap.md](roadmap.md).
