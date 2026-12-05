"""Exact beat, meter, accent, rest, swing, and tuplet contracts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from typing import Iterable


class MeterKind(str, Enum):
    SIMPLE = "simple"
    COMPOUND = "compound"
    ASYMMETRIC = "asymmetric"


class MetricAccent(str, Enum):
    STRONG = "strong"
    MEDIUM = "medium"
    WEAK = "weak"


def _fraction(value: Fraction | int | str) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (Fraction, int, str)):
        raise ValueError("Valor rítmico deve ser Fraction, inteiro ou texto fracionário exato.")
    try:
        return value if isinstance(value, Fraction) else Fraction(value)
    except (ValueError, TypeError, ZeroDivisionError) as exc:
        raise ValueError("Valor rítmico deve ser uma fração exata válida.") from exc


@dataclass(frozen=True, slots=True)
class Beat:
    position: Fraction

    def __init__(self, position: Fraction | int | str) -> None:
        normalized = _fraction(position)
        if normalized < 0:
            raise ValueError("Beat não pode ser negativo.")
        object.__setattr__(self, "position", normalized)


@dataclass(frozen=True, slots=True)
class Duration:
    beats: Fraction

    def __init__(self, beats: Fraction | int | str) -> None:
        normalized = _fraction(beats)
        if normalized <= 0:
            raise ValueError("Duração deve ser positiva.")
        object.__setattr__(self, "beats", normalized)


@dataclass(frozen=True, slots=True)
class TimeSignature:
    numerator: int
    denominator: int
    grouping: tuple[int, ...]

    def __init__(
        self,
        numerator: int,
        denominator: int,
        grouping: Iterable[int] | None = None,
    ) -> None:
        if (
            isinstance(numerator, bool)
            or isinstance(denominator, bool)
            or not isinstance(numerator, int)
            or not isinstance(denominator, int)
            or numerator < 1
            or denominator not in {1, 2, 4, 8, 16, 32}
        ):
            raise ValueError("Fórmula de compasso inválida.")
        groups = (
            tuple(grouping)
            if grouping is not None
            else self._default_grouping(numerator, denominator)
        )
        if (
            not groups
            or any(
                isinstance(group, bool) or not isinstance(group, int) or group < 1
                for group in groups
            )
            or sum(groups) != numerator
        ):
            raise ValueError("O agrupamento deve conter inteiros positivos que somem o numerador.")
        object.__setattr__(self, "numerator", numerator)
        object.__setattr__(self, "denominator", denominator)
        object.__setattr__(self, "grouping", groups)

    @staticmethod
    def _default_grouping(numerator: int, denominator: int) -> tuple[int, ...]:
        if denominator == 8 and numerator in {6, 9, 12}:
            return (3,) * (numerator // 3)
        if denominator == 8 and numerator == 7:
            return (2, 2, 3)
        return (1,) * numerator

    @property
    def kind(self) -> MeterKind:
        if (
            self.denominator == 8
            and len(self.grouping) > 1
            and all(group == 3 for group in self.grouping)
        ):
            return MeterKind.COMPOUND
        if self.grouping == (1,) * self.numerator and self.numerator <= 4:
            return MeterKind.SIMPLE
        return MeterKind.ASYMMETRIC

    @property
    def measure_beats(self) -> Fraction:
        """Bar length in the scheduler's quarter-note beat convention."""
        return Fraction(self.numerator * 4, self.denominator)

    @property
    def beat_unit_beats(self) -> Fraction:
        return Fraction(4, self.denominator)

    def accent_at(self, position: Beat | Fraction | int | str) -> MetricAccent:
        beat_position = position.position if isinstance(position, Beat) else _fraction(position)
        if beat_position < 0:
            raise ValueError("Posição métrica não pode ser negativa.")
        within_measure = beat_position % self.measure_beats
        group_starts: list[Fraction] = []
        cursor = Fraction(0)
        for group in self.grouping:
            group_starts.append(cursor)
            cursor += group * self.beat_unit_beats
        if within_measure == 0:
            return MetricAccent.STRONG
        if within_measure in group_starts[1:]:
            return MetricAccent.MEDIUM
        return MetricAccent.WEAK


@dataclass(frozen=True, slots=True)
class Tuplet:
    actual_notes: int
    in_time_of: int

    def __post_init__(self) -> None:
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 2
            for value in (self.actual_notes, self.in_time_of)
        ):
            raise ValueError("Quiáltera exige inteiros >= 2.")

    def duration(self, base: Duration) -> Duration:
        return Duration(base.beats * Fraction(self.in_time_of, self.actual_notes))


@dataclass(frozen=True, slots=True)
class Swing:
    ratio: Fraction

    def __init__(self, ratio: Fraction | int | str = Fraction(2, 3)) -> None:
        normalized = _fraction(ratio)
        if not Fraction(1, 2) <= normalized < 1:
            raise ValueError("Swing ratio deve estar no intervalo [1/2, 1).")
        object.__setattr__(self, "ratio", normalized)

    def offset_second_subdivision(self, pair_duration: Duration) -> Beat:
        return Beat(pair_duration.beats * self.ratio)


@dataclass(frozen=True, slots=True)
class RhythmicEvent:
    onset: Beat
    duration: Duration
    is_rest: bool = False
    accent: MetricAccent = MetricAccent.WEAK

    def __post_init__(self) -> None:
        if not isinstance(self.onset, Beat) or not isinstance(self.duration, Duration):
            raise TypeError("Evento rítmico exige Beat e Duration.")
        if not isinstance(self.is_rest, bool) or not isinstance(self.accent, MetricAccent):
            raise TypeError("is_rest e accent devem usar seus tipos declarados.")


def place_rhythmic_event(
    meter: TimeSignature,
    onset: Beat,
    duration: Duration,
    *,
    is_rest: bool = False,
) -> RhythmicEvent:
    """Build an event with the accent level derived from its metric position."""
    if not isinstance(meter, TimeSignature):
        raise TypeError("meter deve ser TimeSignature.")
    return RhythmicEvent(onset, duration, is_rest, meter.accent_at(onset))


@dataclass(frozen=True, slots=True)
class RhythmicPattern:
    meter: TimeSignature
    events: tuple[RhythmicEvent, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "events", tuple(self.events))
        if not isinstance(self.meter, TimeSignature):
            raise TypeError("RhythmicPattern exige TimeSignature.")
        if any(not isinstance(event, RhythmicEvent) for event in self.events):
            raise TypeError("RhythmicPattern aceita apenas RhythmicEvent.")
        ordered = tuple(sorted(self.events, key=lambda event: event.onset.position))
        if ordered != self.events:
            raise ValueError("Eventos rítmicos devem estar ordenados por início.")
        if any(
            event.onset.position + event.duration.beats > self.meter.measure_beats
            for event in self.events
        ):
            raise ValueError("Evento ultrapassa a duração do compasso.")

    @property
    def syncopated_events(self) -> tuple[RhythmicEvent, ...]:
        return tuple(
            event
            for event in self.events
            if not event.is_rest
            and self.meter.accent_at(event.onset) != MetricAccent.STRONG
            and any(
                self._accent_rank(self.meter.accent_at(event.onset.position + elapsed))
                > self._accent_rank(self.meter.accent_at(event.onset))
                for elapsed in self._accent_offsets_after(
                    event.onset.position, event.duration.beats
                )
            )
        )

    @staticmethod
    def _accent_rank(accent: MetricAccent) -> int:
        return {MetricAccent.WEAK: 1, MetricAccent.MEDIUM: 2, MetricAccent.STRONG: 3}[accent]

    def _accent_offsets_after(self, onset: Fraction, duration: Fraction) -> tuple[Fraction, ...]:
        stop = onset + duration
        measure = self.meter.measure_beats
        offsets: set[Fraction] = set()
        first_bar = int(onset // measure)
        last_bar = int(stop // measure)
        for bar in range(first_bar, last_bar + 1):
            bar_start = Fraction(bar) * measure
            cursor = Fraction(0)
            for group in self.meter.grouping:
                boundary = bar_start + cursor * self.meter.beat_unit_beats
                if onset < boundary <= stop:
                    offsets.add(boundary - onset)
                cursor += group
        return tuple(sorted(offsets))
