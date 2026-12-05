"""Descriptive multi-line motion analysis and configurable traditional checks."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence


class MotionType(str, Enum):
    PARALLEL = "parallel"
    SIMILAR = "similar"
    CONTRARY = "contrary"
    OBLIQUE = "oblique"


@dataclass(frozen=True, slots=True)
class CounterpointRuleSet:
    max_leap_semitones: int | None = 12
    avoid_parallel_perfect_intervals: bool = False
    reject_voice_crossing: bool = False
    strong_positions: frozenset[int] = frozenset()
    require_stepwise_dissonance_resolution: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "strong_positions", frozenset(self.strong_positions))
        if self.max_leap_semitones is not None and (
            isinstance(self.max_leap_semitones, bool)
            or not isinstance(self.max_leap_semitones, int)
            or self.max_leap_semitones < 0
        ):
            raise ValueError("max_leap_semitones deve ser não negativo ou None.")
        if any(
            isinstance(index, bool) or not isinstance(index, int) or index < 0
            for index in self.strong_positions
        ):
            raise ValueError("strong_positions deve conter índices não negativos.")


@dataclass(frozen=True, slots=True)
class CounterpointIssue:
    code: str
    position: int
    voices: tuple[str, ...]
    explanation: str


@dataclass(frozen=True, slots=True)
class CounterpointReport:
    motion_types: tuple[MotionType, ...]
    issues: tuple[CounterpointIssue, ...]
    consonant_vertical_intervals: int
    dissonant_vertical_intervals: int
    independent_motion_ratio: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "motion_types", tuple(self.motion_types))
        object.__setattr__(self, "issues", tuple(self.issues))

    @property
    def passes_configured_rules(self) -> bool:
        return not self.issues


def motion_type(
    first_before: int,
    second_before: int,
    first_after: int,
    second_after: int,
) -> MotionType:
    first_motion = first_after - first_before
    second_motion = second_after - second_before
    if first_motion == 0 or second_motion == 0:
        return MotionType.OBLIQUE
    if (first_motion > 0) != (second_motion > 0):
        return MotionType.CONTRARY
    if abs(first_motion) == abs(second_motion):
        return MotionType.PARALLEL
    return MotionType.SIMILAR


def consonance_by_midi(first: int, second: int) -> bool:
    """A conventional tonal pitch-class heuristic; spelling/style may change it."""
    interval_class = abs(first - second) % 12
    return interval_class in {0, 3, 4, 7, 8, 9}


def analyze_counterpoint(
    voices: Sequence[Sequence[int]],
    *,
    names: Sequence[str] | None = None,
    rules: CounterpointRuleSet = CounterpointRuleSet(),
) -> CounterpointReport:
    if len(voices) < 2:
        raise ValueError("A análise de contraponto exige ao menos duas vozes.")
    length = len(voices[0])
    if length < 2 or any(len(voice) != length for voice in voices):
        raise ValueError("Todas as vozes devem ter a mesma quantidade de pelo menos duas notas.")
    if any(
        isinstance(pitch, bool) or not isinstance(pitch, int) or not 0 <= pitch <= 127
        for voice in voices
        for pitch in voice
    ):
        raise ValueError("As vozes devem conter pitches MIDI inteiros entre 0 e 127.")
    voice_names = tuple(names or (f"voice-{index + 1}" for index in range(len(voices))))
    if len(voice_names) != len(voices):
        raise ValueError("Informe um nome por voz.")

    issues: list[CounterpointIssue] = []
    motions: list[MotionType] = []
    consonant_count = 0
    dissonant_count = 0
    total_pair_steps = 0
    independent_pair_steps = 0
    vertical_consonance: dict[tuple[int, int, int], bool] = {}

    for position in range(length):
        for lower_index, upper_index in (
            (i, j) for i in range(len(voices)) for j in range(i + 1, len(voices))
        ):
            lower, upper = voices[lower_index][position], voices[upper_index][position]
            consonant = consonance_by_midi(lower, upper)
            vertical_consonance[(lower_index, upper_index, position)] = consonant
            consonant_count += consonant
            dissonant_count += not consonant
            if lower > upper:
                issue = CounterpointIssue(
                    "voice_crossing",
                    position,
                    (voice_names[lower_index], voice_names[upper_index]),
                    "A voz inferior está acima da voz superior na posição alinhada.",
                )
                if rules.reject_voice_crossing:
                    issues.append(issue)

            if position in rules.strong_positions and not consonant:
                issues.append(
                    CounterpointIssue(
                        "strong_beat_dissonance",
                        position,
                        (voice_names[lower_index], voice_names[upper_index]),
                        "Intervalo dissonante segundo a convenção configurada para posição forte.",
                    )
                )
            if (
                rules.require_stepwise_dissonance_resolution
                and not consonant
                and position + 1 < length
            ):
                resolves = vertical_consonance.get((lower_index, upper_index, position + 1))
                if resolves is None:
                    resolves = consonance_by_midi(
                        voices[lower_index][position + 1], voices[upper_index][position + 1]
                    )
                movements = (
                    abs(voices[lower_index][position + 1] - lower),
                    abs(voices[upper_index][position + 1] - upper),
                )
                if not resolves or not any(value <= 2 for value in movements):
                    issues.append(
                        CounterpointIssue(
                            "unresolved_dissonance",
                            position,
                            (voice_names[lower_index], voice_names[upper_index]),
                            "A dissonância não resolve em consonância por grau conjunto.",
                        )
                    )

    for position in range(length - 1):
        for first_index, second_index in (
            (i, j) for i in range(len(voices)) for j in range(i + 1, len(voices))
        ):
            before_first = voices[first_index][position]
            before_second = voices[second_index][position]
            after_first = voices[first_index][position + 1]
            after_second = voices[second_index][position + 1]
            movement = motion_type(before_first, before_second, after_first, after_second)
            motions.append(movement)
            total_pair_steps += 1
            independent_pair_steps += movement in {MotionType.CONTRARY, MotionType.OBLIQUE}
            leaps = (
                abs(after_first - before_first),
                abs(after_second - before_second),
            )
            if rules.max_leap_semitones is not None and any(
                leap > rules.max_leap_semitones for leap in leaps
            ):
                issues.append(
                    CounterpointIssue(
                        "large_leap",
                        position + 1,
                        (voice_names[first_index], voice_names[second_index]),
                        "Salto excede o limite configurado.",
                    )
                )
            before_perfect = abs(before_first - before_second) % 12 in {0, 7}
            after_perfect = abs(after_first - after_second) % 12 in {0, 7}
            if (
                rules.avoid_parallel_perfect_intervals
                and before_perfect
                and after_perfect
                and movement == MotionType.PARALLEL
            ):
                issues.append(
                    CounterpointIssue(
                        "parallel_perfect",
                        position + 1,
                        (voice_names[first_index], voice_names[second_index]),
                        "Quintas/oitavas paralelas sinalizadas pela regra de estilo habilitada.",
                    )
                )

    ratio = independent_pair_steps / total_pair_steps if total_pair_steps else 0.0
    return CounterpointReport(
        tuple(motions), tuple(issues), consonant_count, dissonant_count, ratio
    )
