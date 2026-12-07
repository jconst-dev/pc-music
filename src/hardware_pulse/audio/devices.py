"""Explicit output-device discovery and format validation."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any

from hardware_pulse.audio.pcm import AudioFormat


class AudioDeviceError(RuntimeError):
    """The requested output endpoint is absent or incompatible."""


@dataclass(frozen=True, slots=True)
class AudioDeviceState:
    name: str
    index: int | None
    max_output_channels: int
    default_samplerate: float
    reported_latency_seconds: float | None
    state: str


def load_sounddevice() -> Any:
    try:
        return importlib.import_module("sounddevice")
    except (ImportError, OSError) as exc:
        raise AudioDeviceError(
            "sounddevice/PortAudio indisponível. Instale o extra `audio` e um runtime "
            "PortAudio compatível."
        ) from exc


def validate_output_device(
    sounddevice: Any, device: str | int | None, audio_format: AudioFormat
) -> tuple[Any, str, int | None]:
    try:
        info = sounddevice.query_devices(device=device, kind="output")
        max_channels = int(info.get("max_output_channels", 0))
        if max_channels < audio_format.channels:
            raise AudioDeviceError("O dispositivo escolhido não oferece saída estéreo.")
        sounddevice.check_output_settings(
            device=device,
            channels=audio_format.channels,
            dtype=audio_format.sample_format,
            samplerate=audio_format.sample_rate,
        )
        name = str(info.get("name", "dispositivo padrão"))
        index = device if isinstance(device, int) and not isinstance(device, bool) else None
        return info, name, index
    except AudioDeviceError:
        raise
    except Exception as exc:
        raise AudioDeviceError(f"Dispositivo/sample rate indisponível: {exc}") from exc
