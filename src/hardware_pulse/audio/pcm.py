"""Small, explicit PCM contracts used between the renderer and device callback."""

from __future__ import annotations

import math
import struct
import sys
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

EFFECT_NAMES = (
    "compressor",
    "lowpass",
    "distortion",
    "bitcrusher",
    "delay",
    "reverb",
    "limiter",
)


@dataclass(frozen=True, slots=True)
class AudioFormat:
    sample_rate: int = 44_100
    channels: int = 2
    sample_format: str = "float32"

    def __post_init__(self) -> None:
        if isinstance(self.sample_rate, bool) or not isinstance(self.sample_rate, int):
            raise ValueError("sample_rate deve ser um inteiro.")
        if not 8_000 <= self.sample_rate <= 192_000:
            raise ValueError("sample_rate deve estar entre 8000 e 192000 Hz.")
        if self.channels != 2:
            raise ValueError("O pipeline PCM da Fase 8 exige dois canais estéreo.")
        if self.sample_format != "float32":
            raise ValueError("O único formato PCM suportado é float32.")


@dataclass(frozen=True, slots=True)
class PCMBlock:
    """Interleaved native-endian float32 PCM; values are finite and in [-1, 1]."""

    audio_format: AudioFormat
    frames: int
    data: bytes
    generated_at_monotonic: float
    sequence: int

    def __post_init__(self) -> None:
        if not isinstance(self.audio_format, AudioFormat):
            raise TypeError("audio_format precisa ser AudioFormat.")
        if isinstance(self.frames, bool) or not isinstance(self.frames, int) or self.frames < 1:
            raise ValueError("frames deve ser um inteiro positivo.")
        if not isinstance(self.data, bytes):
            raise TypeError("data precisa ser bytes imutáveis.")
        if len(self.data) != self.frames * self.audio_format.channels * 4:
            raise ValueError("O tamanho PCM não corresponde a frames, canais e float32.")
        if not math.isfinite(self.generated_at_monotonic) or self.generated_at_monotonic < 0:
            raise ValueError("generated_at_monotonic precisa ser finito e não negativo.")
        if (
            isinstance(self.sequence, bool)
            or not isinstance(self.sequence, int)
            or self.sequence < 0
        ):
            raise ValueError("sequence precisa ser um inteiro não negativo.")

        byte_order = "<" if sys.byteorder == "little" else ">"
        for (value,) in struct.iter_unpack(f"{byte_order}f", self.data):
            if not math.isfinite(value) or not -1.0 <= value <= 1.0:
                raise ValueError("PCM deve conter apenas float32 finito no intervalo [-1, 1].")

    @property
    def duration_seconds(self) -> float:
        return self.frames / self.audio_format.sample_rate


@dataclass(frozen=True, slots=True)
class AudioControls:
    """Smoothed sound controls; absent telemetry uses explicit neutral defaults."""

    master_volume: float = 0.25
    energy: float = 0.5
    tension: float = 0.5
    brightness: float = 0.5
    texture_density: float = 0.5
    effects_enabled: bool = True
    muted: bool = False
    dimensions_used: tuple[str, ...] = ()
    enabled_effects: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        for name in ("master_volume", "energy", "tension", "brightness", "texture_density"):
            value = getattr(self, name)
            minimum = 0.0 if name == "master_volume" else 0.0
            maximum = 1.0
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} precisa ser numérico.")
            if not math.isfinite(value) or not minimum <= value <= maximum:
                raise ValueError(f"{name} precisa estar entre {minimum} e {maximum}.")
        if not isinstance(self.effects_enabled, bool) or not isinstance(self.muted, bool):
            raise ValueError("effects_enabled e muted precisam ser booleanos.")
        if not isinstance(self.dimensions_used, tuple) or any(
            not isinstance(name, str) or not name for name in self.dimensions_used
        ):
            raise ValueError("dimensions_used contém um nome inválido.")
        if self.enabled_effects is not None and (
            not isinstance(self.enabled_effects, tuple)
            or any(
                not isinstance(name, str) or name not in EFFECT_NAMES
                for name in self.enabled_effects
            )
            or len(set(self.enabled_effects)) != len(self.enabled_effects)
        ):
            raise ValueError("enabled_effects contém efeitos desconhecidos ou duplicados.")


class AudioPipelineState(StrEnum):
    DISABLED = "disabled"
    INITIALIZING = "initializing"
    RUNNING = "running"
    FAILED = "failed"
    STOPPED = "stopped"


@dataclass(frozen=True, slots=True)
class AudioSynthCommand:
    """Validated MIDI/control operation crossing from scheduler to synth owner."""

    kind: Literal[
        "note_on",
        "note_off",
        "control_change",
        "pitch_bend",
        "channel_mute",
        "channel_controls",
        "program_select",
        "all_notes_off",
        "shutdown",
    ]
    submitted_at_monotonic: float
    deadline_monotonic: float
    channel: int | None = None
    pitch: int | None = None
    velocity: int | None = None
    controller: int | None = None
    value: int | None = None
    program: int | None = None
    bank: int | None = None
    instrument_id: str | None = None
    pan: int | None = None
    expression: int | None = None
    event_id: str | None = None

    def __post_init__(self) -> None:
        allowed = {
            "note_on",
            "note_off",
            "control_change",
            "pitch_bend",
            "channel_mute",
            "channel_controls",
            "program_select",
            "all_notes_off",
            "shutdown",
        }
        if self.kind not in allowed:
            raise ValueError("Tipo de comando de áudio desconhecido.")
        for name in ("submitted_at_monotonic", "deadline_monotonic"):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
            ):
                raise ValueError(f"{name} precisa ser finito e não negativo.")
        if self.kind in {
            "note_on",
            "note_off",
            "control_change",
            "pitch_bend",
            "channel_mute",
            "channel_controls",
            "program_select",
        }:
            self._validate_range("channel", self.channel, 0, 15)
        if self.kind in {"note_on", "note_off"}:
            self._validate_range("pitch", self.pitch, 0, 127)
        if self.kind == "note_on":
            self._validate_range("velocity", self.velocity, 1, 127)
        if self.kind == "control_change":
            self._validate_range("controller", self.controller, 0, 127)
            self._validate_range("value", self.value, 0, 127)
        if self.kind == "pitch_bend":
            self._validate_range("value", self.value, -8192, 8191)
        if self.kind == "channel_mute":
            self._validate_range("value", self.value, 0, 1)
        if self.kind == "program_select":
            self._validate_range("program", self.program, 0, 127)
            self._validate_range("bank", self.bank, 0, 16_383)
            if self.instrument_id is not None and (
                not isinstance(self.instrument_id, str) or not self.instrument_id
            ):
                raise ValueError("instrument_id deve ser texto não vazio quando fornecido.")
        if self.kind == "note_on" and self.program is not None:
            self._validate_range("program", self.program, 0, 127)
            self._validate_range("bank", self.bank, 0, 16_383)
        if self.kind == "channel_controls":
            self._validate_range("value", self.value, 0, 127)
            self._validate_range("pan", self.pan, 0, 127)
            self._validate_range("expression", self.expression, 0, 127)
        if self.event_id is not None and (
            not isinstance(self.event_id, str) or not self.event_id.strip()
        ):
            raise ValueError("event_id precisa ser uma string não vazia quando fornecido.")

    @staticmethod
    def _validate_range(name: str, value: int | None, minimum: int, maximum: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
            raise ValueError(f"{name} precisa ser inteiro entre {minimum} e {maximum}.")
