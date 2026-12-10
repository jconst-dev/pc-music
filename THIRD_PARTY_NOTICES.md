# Third-party notices

Hardware Pulse itself is released under the [MIT License](LICENSE). It does not bundle third-party code, binaries, or sound assets in this repository. The components below are installed separately: Python packages by `uv sync` from PyPI, the others by the user. Each keeps its own licence.

The versions below are the ones pinned in `uv.lock` for this release. The licences were taken from each package's published metadata.

## Python runtime dependencies

| Package | Version | Licence | Used for |
|---|---|---|---|
| fastapi | 0.165.1 | MIT | HTTP API |
| starlette | 1.10.0 | BSD-3-Clause | FastAPI foundation |
| pydantic / pydantic-core | 2.14.4 / 2.50.5 | MIT | FastAPI validation |
| uvicorn | 0.55.0 | BSD-3-Clause | ASGI server |
| h11 | 0.16.0 | MIT | HTTP/1.1 protocol (uvicorn) |
| click | 8.5.1 | BSD-3-Clause | uvicorn dependency |
| anyio | 4.16.0 | MIT | Async I/O (starlette) |
| idna | 3.21 | BSD-3-Clause | anyio dependency |
| typing-extensions | 4.16.0 | PSF-2.0 | Typing back-ports |
| typing-inspection / annotated-types / annotated-doc | 0.4.5 / 0.8.0 / 0.0.7 | MIT | pydantic and FastAPI helpers |
| opentelemetry-api | 1.46.1 | Apache-2.0 | Required by FastAPI. Hardware Pulse turns FastAPI's instrumentation off and exports no telemetry |
| psutil | 7.2.2 | BSD-3-Clause | Hardware telemetry |

## Optional `audio` extra

| Package | Version | Licence | Used for |
|---|---|---|---|
| numpy | 2.5.5 | BSD-3-Clause, with bundled components under 0BSD, MIT, Zlib, and others (see the package) | PCM buffers and analysis |
| pyfluidsynth | 1.4.0 | MIT | Python binding to FluidSynth |
| sounddevice | 0.5.6 | MIT | Audio output through PortAudio |
| cffi / pycparser | 2.1.1 / 3.12 | MIT-0 / BSD-3-Clause | sounddevice dependency |
| **pedalboard** | 0.9.26 | **GPL-3.0** | Effects chain (filter, compressor, delay, reverb, limiter) |

> [!IMPORTANT]
> `pedalboard` is licensed under the GPL v3, and it statically includes further GPL-licensed components (JUCE, the VST3 SDK, Rubber Band, LAME, and others; see its README). Hardware Pulse imports it at run time whenever the live PCM audio pipeline or offline rendering starts, even with every effect switched off. It is not imported in headless mode (`PC_MUSIC_AUDIO_BACKEND=disabled`).
>
> This repository neither includes nor redistributes `pedalboard`: users install it from PyPI themselves. The GPL v3 places no conditions on making, running or privately using a copy (§2, §9). Its obligations apply to *conveying* a covered work (§0), and including a covered work in an aggregate doesn't extend the licence to the other parts (§5). The Free Software Foundation, however, considers that a program importing a GPL library forms a combined work. If you distribute a build that contains both Hardware Pulse and `pedalboard`, distribute that combination under the GPL v3, with its source and licence texts. The MIT licence of Hardware Pulse's own code permits this.

## Optional `telemetry-advanced` extra

| Package | Version | Licence | Used for |
|---|---|---|---|
| nvidia-ml-py | 13.615.71 | BSD (per its PyPI metadata) | NVIDIA GPU metrics through NVML |

## Development dependencies

These are not needed at runtime.

| Package | Version | Licence |
|---|---|---|
| pytest (with pluggy, iniconfig, packaging, pygments) | 9.2.0 | MIT (pluggy and iniconfig MIT; packaging Apache-2.0 OR BSD-2-Clause; pygments BSD-2-Clause) |
| ruff | 0.17.6 | MIT |
| mido | 1.3.3 | MIT |

## Native components installed by the user

| Component | Licence | Notes |
|---|---|---|
| [FluidSynth](https://www.fluidsynth.org/) 2.x | LGPL-2.1-or-later | Loaded dynamically as a shared library (`libfluidsynth`). It is not distributed with this project |
| [PortAudio](https://www.portaudio.com/) 19.x | MIT-style (PortAudio licence) | On Linux it is a system package; the Windows and macOS `sounddevice` wheels include it |

## SoundFonts

No SoundFont is included. The installation guide points to the following ones:

| SoundFont | Licence | Source |
|---|---|---|
| FluidR3_GM (Debian/Ubuntu package `fluid-soundfont-gm`) | MIT | Frank Wen; distributed by Debian/Ubuntu |
| MuseScore_General | MIT | S. Christian Collins, based on FluidR3 by Frank Wen; [official mirror](https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/) |

The MuseScore_General licence requires its acknowledgements and copyright notices to be included in any derivative work. If you distribute audio or SoundFont derivatives, read `MuseScore_General_License.md`, which is distributed alongside the SoundFont.

## Web dashboard

The dashboard is written in plain HTML, CSS, and JavaScript. It loads no third-party scripts, fonts, or CDNs.
