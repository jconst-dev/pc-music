"""Typed MIDI control points attached to a note (Phase 12.1).

A ``ControlPoint`` is a continuous controller or pitch-bend value sent at a
fixed offset (in quarter-note beats) from the start of its note. Only an
explicit allow-list of controllers can be expressed; arbitrary MIDI messages
cannot. The scheduler sends points with offset 0 immediately before the
note-on, queues the rest on the same tempo map, and resets every controller
the note touched when it ends, unless another sounding note on the same
channel still uses it.

Pitch bend values are signed 14-bit (-8192..8191, 0 = centre). With the GM
default bend range of ±2 semitones, 4096 is one semitone; the range itself is
not changed (no RPN), so a SoundFont/synth with another range bends by a
different interval — that is reported, not hidden.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

CONTROLLERS = {
    1: "modulation",  # vibrato depth on most GM presets
    5: "portamento_time",
    11: "expression",
    64: "sustain_pedal",
    65: "portamento_switch",
}
PITCH_BEND = "pitch_bend"
CC = "cc"
# Value restored when the last note using a controller ends.
RESET_VALUES = {1: 0, 5: 0, 11: 127, 64: 0, 65: 0}
PITCH_BEND_CENTER = 0
SEMITONE_BEND = 4096  # with the GM default ±2 semitone range


@dataclass(frozen=True, slots=True)
class ControlPoint:
    offset_beats: float
    kind: str
    value: int
    controller: int | None = None

    def __post_init__(self) -> None:
        if (
            isinstance(self.offset_beats, bool)
            or not isinstance(self.offset_beats, (int, float))
            or not math.isfinite(self.offset_beats)
            or self.offset_beats < 0
        ):
            raise ValueError("offset_beats deve ser finito e não negativo.")
        if isinstance(self.value, bool) or not isinstance(self.value, int):
            raise ValueError("value do controle deve ser inteiro.")
        if self.kind == CC:
            if self.controller not in CONTROLLERS:
                raise ValueError(
                    f"Controlador não permitido: {self.controller}. "
                    f"Permitidos: {sorted(CONTROLLERS)}."
                )
            if not 0 <= self.value <= 127:
                raise ValueError("Valor de CC deve estar entre 0 e 127.")
        elif self.kind == PITCH_BEND:
            if self.controller is not None:
                raise ValueError("pitch_bend não usa controller.")
            if not -8192 <= self.value <= 8191:
                raise ValueError("pitch bend deve estar entre -8192 e 8191.")
        else:
            raise ValueError("kind deve ser 'cc' ou 'pitch_bend'.")

    @property
    def key(self) -> tuple[str, int | None]:
        """Identity of the controller this point drives on its channel."""
        return (self.kind, self.controller)

    def reset_value(self) -> int:
        if self.kind == PITCH_BEND:
            return PITCH_BEND_CENTER
        return RESET_VALUES[self.controller]


def cc(offset_beats: float, controller: int, value: int) -> ControlPoint:
    return ControlPoint(float(offset_beats), CC, int(value), controller)


def bend(offset_beats: float, value: int) -> ControlPoint:
    return ControlPoint(float(offset_beats), PITCH_BEND, int(value))


def controls_as_dicts(controls: tuple[ControlPoint, ...]) -> list[dict]:
    """JSON-safe view of a note's control points for reports and capture."""
    return [
        {
            "offset_beats": point.offset_beats,
            "kind": point.kind,
            "controller": point.controller,
            "value": point.value,
        }
        for point in controls
    ]


def controls_from_dicts(records: list[dict] | None) -> tuple[ControlPoint, ...]:
    return tuple(
        ControlPoint(
            float(item["offset_beats"]), item["kind"], int(item["value"]), item.get("controller")
        )
        for item in records or ()
    )


def validate_controls(controls: tuple, duration_beats: float) -> tuple[ControlPoint, ...]:
    if not isinstance(controls, tuple):
        raise ValueError("controls deve ser uma tupla de ControlPoint.")
    if len(controls) > 64:
        raise ValueError("No máximo 64 pontos de controle por nota.")
    for point in controls:
        if not isinstance(point, ControlPoint):
            raise ValueError("controls aceita somente ControlPoint.")
        if point.offset_beats >= duration_beats:
            raise ValueError("Pontos de controle precisam ocorrer antes do fim da nota.")
    return tuple(sorted(controls, key=lambda p: p.offset_beats))
