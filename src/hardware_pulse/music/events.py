"""Validated, beat-based events for the legacy MIDI instruments."""

import math
from dataclasses import dataclass

from hardware_pulse.music.controls import ControlPoint, validate_controls

CHANNEL_FOR_INSTRUMENT = {
    "keys": 0,
    "pad": 1,
    "bass": 2,
    "lead": 3,
    "drums": 9,
}
MAX_EVENT_DURATION_BEATS = 64.0


@dataclass(frozen=True, slots=True)
class MusicalEvent:
    """A note-on plus its scheduled note-off, positioned in quarter-note beats."""

    event_id: str
    instrument: str
    pitch: int
    velocity: int
    start_beat: float
    duration_beats: float
    channel: int | None = None
    role: str | None = None
    program_index_0_based: int | None = None
    midi_bank: int = 0
    soundfont_id: int | None = None
    articulation: str | None = None
    channel_volume: int = 100
    channel_pan: int = 64
    channel_expression: int = 100
    controls: tuple[ControlPoint, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise ValueError("event_id não pode ser vazio.")
        if not isinstance(self.instrument, str) or not self.instrument.strip():
            raise ValueError("instrument não pode ser vazio.")
        if self.channel is None:
            if self.instrument not in CHANNEL_FOR_INSTRUMENT:
                raise ValueError(f"Instrumento desconhecido: {self.instrument}")
            channel = CHANNEL_FOR_INSTRUMENT[self.instrument]
        else:
            channel = self.channel
            if isinstance(channel, bool) or not isinstance(channel, int):
                raise ValueError("channel deve ser um inteiro MIDI entre 0 e 15.")
        if not 0 <= channel <= 15:
            raise ValueError(f"Canal MIDI inválido: {channel}")
        object.__setattr__(self, "channel", channel)
        if self.role is None:
            object.__setattr__(self, "role", self.instrument)
        elif not isinstance(self.role, str) or not self.role.strip():
            raise ValueError("role precisa ser texto não vazio.")

        if (
            isinstance(self.pitch, bool)
            or not isinstance(self.pitch, int)
            or not 0 <= self.pitch <= 127
        ):
            raise ValueError("pitch deve ser um inteiro MIDI entre 0 e 127.")
        if (
            isinstance(self.velocity, bool)
            or not isinstance(self.velocity, int)
            or not 1 <= self.velocity <= 127
        ):
            raise ValueError("velocity deve ser um inteiro entre 1 e 127.")
        if (
            isinstance(self.start_beat, bool)
            or not isinstance(self.start_beat, (int, float))
            or not math.isfinite(self.start_beat)
            or self.start_beat < 0
        ):
            raise ValueError("start_beat deve ser finito e não negativo.")
        if (
            isinstance(self.duration_beats, bool)
            or not isinstance(self.duration_beats, (int, float))
            or not math.isfinite(self.duration_beats)
            or self.duration_beats <= 0
            or self.duration_beats > MAX_EVENT_DURATION_BEATS
        ):
            raise ValueError(
                f"duration_beats deve ser finita, positiva e no máximo {MAX_EVENT_DURATION_BEATS}."
            )
        if self.program_index_0_based is not None and (
            isinstance(self.program_index_0_based, bool)
            or not isinstance(self.program_index_0_based, int)
            or not 0 <= self.program_index_0_based <= 127
        ):
            raise ValueError("program_index_0_based deve estar entre 0 e 127.")
        if (
            isinstance(self.midi_bank, bool)
            or not isinstance(self.midi_bank, int)
            or not 0 <= self.midi_bank <= 16_383
        ):
            raise ValueError("midi_bank deve estar entre 0 e 16383.")
        if self.soundfont_id is not None and (
            isinstance(self.soundfont_id, bool)
            or not isinstance(self.soundfont_id, int)
            or self.soundfont_id < 0
        ):
            raise ValueError("soundfont_id precisa ser inteiro não negativo quando fornecido.")
        if self.articulation is not None and (
            not isinstance(self.articulation, str) or not self.articulation.strip()
        ):
            raise ValueError("articulation precisa ser texto não vazio quando fornecido.")
        for name in ("channel_volume", "channel_pan", "channel_expression"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 127:
                raise ValueError(f"{name} deve estar entre 0 e 127.")
        object.__setattr__(self, "controls", validate_controls(self.controls, self.duration_beats))

    @property
    def end_beat(self) -> float:
        return self.start_beat + self.duration_beats
