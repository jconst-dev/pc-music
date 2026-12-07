"""Exact meter, pulse, subdivision, swing and polyrhythm arithmetic in integer ticks.

All Phase 10 positions are integers in ``TICKS_PER_QUARTER`` units. The scheduler
still receives quarter-note beats; conversion happens once per event from an
absolute integer tick, so no floating-point error is ever accumulated. The
sequencer's sixteen-slot loop is only a dispatch grid of 240 ticks; bar and phrase
boundaries come from :class:`Meter`, never from a fixed 16-steps-per-bar rule.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from hardware_pulse.music.theory import MeterKind, TimeSignature

TICKS_PER_QUARTER = 960  # divisible by 2, 3, 4, 5, 8, 16, 32 and 64
DISPATCH_STEP_TICKS = TICKS_PER_QUARTER // 4  # one sequencer step (a sixteenth of a quarter)

SUPPORTED_SIGNATURES: tuple[tuple[int, int], ...] = (
    (2, 4),
    (3, 4),
    (4, 4),
    (5, 4),
    (7, 8),
    (6, 8),
    (9, 8),
    (12, 8),
)
ALLOWED_GROUPINGS: dict[tuple[int, int], tuple[tuple[int, ...], ...]] = {
    (2, 4): ((1, 1),),
    (3, 4): ((1, 1, 1),),
    (4, 4): ((1, 1, 1, 1),),
    (5, 4): ((3, 2), (2, 3)),
    (7, 8): ((2, 2, 3), (2, 3, 2), (3, 2, 2)),
    (6, 8): ((3, 3),),
    (9, 8): ((3, 3, 3),),
    (12, 8): ((3, 3, 3, 3),),
}


@dataclass(frozen=True, slots=True)
class Meter:
    """A time signature with explicit grouping, pulse and subdivision semantics.

    BPM unit: simple meters count the denominator note (quarter in x/4); compound
    meters (6/8, 9/8, 12/8) count the dotted quarter; 7/8 counts the eighth note.
    ``quarter_bpm`` converts that pulse tempo to the scheduler's quarter-note BPM.
    """

    numerator: int
    denominator: int
    grouping: tuple[int, ...]

    def __post_init__(self) -> None:
        key = (self.numerator, self.denominator)
        if key not in ALLOWED_GROUPINGS:
            raise ValueError(f"Compasso não suportado na Fase 10: {key[0]}/{key[1]}.")
        groups = tuple(self.grouping)
        if groups not in ALLOWED_GROUPINGS[key]:
            raise ValueError(f"Agrupamento {groups} inválido para {key[0]}/{key[1]}.")
        object.__setattr__(self, "grouping", groups)
        # Reuse the Phase 6 contract as validation of the grouping arithmetic.
        TimeSignature(self.numerator, self.denominator, groups)

    @classmethod
    def parse(cls, text: str, grouping: tuple[int, ...] | None = None) -> Meter:
        try:
            numerator_text, denominator_text = text.strip().split("/")
            key = (int(numerator_text), int(denominator_text))
        except ValueError as exc:
            raise ValueError(f"Compasso inválido: {text!r}.") from exc
        if key not in ALLOWED_GROUPINGS:
            raise ValueError(f"Compasso não suportado na Fase 10: {text}.")
        return cls(key[0], key[1], grouping or ALLOWED_GROUPINGS[key][0])

    @property
    def label(self) -> str:
        return f"{self.numerator}/{self.denominator}"

    @property
    def grouping_label(self) -> str:
        return "+".join(str(group) for group in self.grouping)

    @property
    def signature(self) -> TimeSignature:
        return TimeSignature(self.numerator, self.denominator, self.grouping)

    @property
    def kind(self) -> MeterKind:
        return self.signature.kind

    @property
    def unit_ticks(self) -> int:
        return TICKS_PER_QUARTER * 4 // self.denominator

    @property
    def bar_ticks(self) -> int:
        return self.numerator * self.unit_ticks

    @property
    def dispatch_steps_per_bar(self) -> int:
        steps, remainder = divmod(self.bar_ticks, DISPATCH_STEP_TICKS)
        if remainder:
            raise AssertionError("Compasso suportado precisa alinhar com a grade de despacho.")
        return steps

    @property
    def subdivision(self) -> str:
        """``binary`` divides pulses in two, ``ternary`` in three, ``mixed`` both."""
        if self.kind == MeterKind.COMPOUND:
            return "ternary"
        if self.denominator == 8:
            return "mixed"
        return "binary"

    @property
    def tempo_unit_ticks(self) -> int:
        if self.kind == MeterKind.COMPOUND:
            return 3 * self.unit_ticks
        return self.unit_ticks

    @property
    def tempo_unit_label(self) -> str:
        return {480: "colcheia", 960: "semínima", 1440: "semínima pontuada"}.get(
            self.tempo_unit_ticks, f"{self.tempo_unit_ticks} ticks"
        )

    @property
    def group_starts(self) -> tuple[int, ...]:
        starts: list[int] = []
        cursor = 0
        for group in self.grouping:
            starts.append(cursor)
            cursor += group * self.unit_ticks
        return tuple(starts)

    @property
    def pulse_starts(self) -> tuple[int, ...]:
        """Felt pulses: groups for compound/asymmetric meters, beats for simple ones."""
        if self.kind == MeterKind.SIMPLE or self.numerator == 5:
            if self.numerator == 5:
                return tuple(index * self.unit_ticks for index in range(5))
            return tuple(index * self.unit_ticks for index in range(self.numerator))
        return self.group_starts

    @property
    def subdivision_ticks(self) -> int:
        """Default subdivision below the pulse: eighths for x/4, eighths in compound."""
        return self.unit_ticks // 2 if self.denominator == 4 else self.unit_ticks

    def accent_weight(self, tick_in_bar: int) -> float:
        """Metric weight in [0, 1]: downbeat > group start > beat > subdivision."""
        tick = tick_in_bar % self.bar_ticks
        if tick == 0:
            return 1.0
        if tick in self.group_starts:
            return 0.72
        if tick % self.unit_ticks == 0:
            return 0.5
        if tick % (self.unit_ticks // 2) == 0:
            return 0.3
        if tick % (self.unit_ticks // 4) == 0:
            return 0.18
        return 0.08

    def is_strong(self, tick_in_bar: int) -> bool:
        return self.accent_weight(tick_in_bar) >= 0.5

    def grid(self, step_ticks: int) -> tuple[int, ...]:
        if step_ticks <= 0 or self.bar_ticks % step_ticks:
            raise ValueError("A subdivisão precisa dividir o compasso exatamente.")
        return tuple(range(0, self.bar_ticks, step_ticks))

    def quarter_bpm(self, pulse_bpm: Fraction | int) -> Fraction:
        return Fraction(pulse_bpm) * Fraction(self.tempo_unit_ticks, TICKS_PER_QUARTER)

    def pulse_bpm(self, quarter_bpm: Fraction | int) -> Fraction:
        return Fraction(quarter_bpm) * Fraction(TICKS_PER_QUARTER, self.tempo_unit_ticks)


def ticks_to_beats(ticks: int) -> Fraction:
    return Fraction(ticks, TICKS_PER_QUARTER)


def ticks_to_seconds(ticks: int, quarter_bpm: Fraction | int) -> Fraction:
    if Fraction(quarter_bpm) <= 0:
        raise ValueError("BPM precisa ser positivo.")
    return Fraction(ticks, TICKS_PER_QUARTER) * 60 / Fraction(quarter_bpm)


def dispatch_step(absolute_tick: int) -> int:
    return absolute_tick // DISPATCH_STEP_TICKS


def swing_tick(tick_in_bar: int, ratio: Fraction, unit_ticks: int) -> int:
    """Delay the second note of each ``unit_ticks`` pair; ratio 1/2 is straight.

    ``ratio`` is the long note's share of the pair (2/3 is triplet swing). Only
    exact off-beat positions move, so on-beat anchors never drift.
    """
    if not Fraction(1, 2) <= ratio < 1:
        raise ValueError("Razão de swing deve estar em [1/2, 1).")
    pair = 2 * unit_ticks
    if tick_in_bar % pair != unit_ticks:
        return tick_in_bar
    return tick_in_bar - unit_ticks + int(ratio * pair)


def tuplet_onsets(start: int, span_ticks: int, count: int) -> tuple[int, ...]:
    if count < 1 or span_ticks % count:
        raise ValueError("A quiáltera precisa dividir o intervalo em ticks inteiros.")
    step = span_ticks // count
    return tuple(start + index * step for index in range(count))


def polyrhythm(a: int, b: int, span_ticks: int, start: int = 0) -> tuple[tuple[int, ...], ...]:
    """Two aligned onset streams (a against b) that coincide at ``start``."""
    return tuplet_onsets(start, span_ticks, a), tuplet_onsets(start, span_ticks, b)
