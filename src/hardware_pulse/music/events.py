"""Validated, beat-based events for the legacy MIDI instruments."""

import math
from dataclasses import dataclass, field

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
    channel: int = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise ValueError("event_id não pode ser vazio.")
        if not isinstance(self.instrument, str) or self.instrument not in CHANNEL_FOR_INSTRUMENT:
            raise ValueError(f"Instrumento desconhecido: {self.instrument}")
        channel = CHANNEL_FOR_INSTRUMENT[self.instrument]
        if not 0 <= channel <= 15:
            raise ValueError(f"Canal MIDI inválido: {channel}")
        object.__setattr__(self, "channel", channel)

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

    @property
    def end_beat(self) -> float:
        return self.start_beat + self.duration_beats
