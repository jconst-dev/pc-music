"""Bounded, deterministic voicing search and transparent movement scoring."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

from hardware_pulse.music.theory.chords import ChordStructure


@dataclass(frozen=True, slots=True)
class VoiceRange:
    low_midi: int
    high_midi: int

    def __post_init__(self) -> None:
        if (
            isinstance(self.low_midi, bool)
            or isinstance(self.high_midi, bool)
            or not isinstance(self.low_midi, int)
            or not isinstance(self.high_midi, int)
            or not 0 <= self.low_midi <= self.high_midi <= 127
        ):
            raise ValueError("VoiceRange deve ser uma faixa MIDI válida entre 0 e 127.")


@dataclass(frozen=True, slots=True)
class VoiceLeadingWeights:
    movement: float = 1.0
    leap_over_semitones: float = 1.5
    crossing: float = 8.0
    wide_spacing: float = 0.05
    common_tone_reward: float = 1.0
    tendency_failure: float = 4.0
    maximum_leap_semitones: int = 7
    preferred_spacing_semitones: int = 12
    parallel_perfects: float = 0.0  # cost per parallel 5th/8ve pair (chorale style)

    def __post_init__(self) -> None:
        numeric = (
            self.movement,
            self.leap_over_semitones,
            self.crossing,
            self.wide_spacing,
            self.common_tone_reward,
            self.tendency_failure,
            self.parallel_perfects,
        )
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
            for value in numeric
        ):
            raise ValueError("Pesos de voice leading devem ser finitos e não negativos.")
        if (
            isinstance(self.maximum_leap_semitones, bool)
            or isinstance(self.preferred_spacing_semitones, bool)
            or not isinstance(self.maximum_leap_semitones, int)
            or not isinstance(self.preferred_spacing_semitones, int)
            or self.maximum_leap_semitones < 0
            or self.preferred_spacing_semitones < 1
        ):
            raise ValueError("Limites de salto e espaçamento inválidos.")


@dataclass(frozen=True, slots=True)
class VoiceLeadingScore:
    total: float
    movement_semitones: int
    voice_movements: tuple[int, ...]
    common_tones: int
    large_leaps: int
    crossings: int
    wide_gaps: int
    unresolved_tendencies: int
    explanation: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "voice_movements", tuple(self.voice_movements))
        object.__setattr__(self, "explanation", tuple(self.explanation))


@dataclass(frozen=True, slots=True)
class VoicingCandidate:
    pitches: tuple[int, ...]
    score: VoiceLeadingScore

    def __post_init__(self) -> None:
        object.__setattr__(self, "pitches", tuple(self.pitches))


def parallel_perfect_pairs(previous: Sequence[int], current: Sequence[int]) -> int:
    """Voice pairs moving in parallel perfect fifths or octaves/unisons."""
    count = 0
    for i in range(len(previous)):
        for j in range(i + 1, len(previous)):
            before = abs(previous[j] - previous[i]) % 12
            after = abs(current[j] - current[i]) % 12
            moved = previous[i] != current[i] and previous[j] != current[j]
            same_dir = (current[i] - previous[i]) * (current[j] - previous[j]) > 0
            if moved and same_dir and before == after and after in (0, 7):
                count += 1
    return count


#: style presets: chorale forbids parallels and favours smooth motion; rock/pop
#: power-chord styles move parallel by design; jazz comping favours minimal motion
STYLE_WEIGHTS: dict[str, VoiceLeadingWeights] = {
    "chorale": VoiceLeadingWeights(parallel_perfects=10.0, tendency_failure=6.0),
    "jazz_comping": VoiceLeadingWeights(
        movement=1.4,
        common_tone_reward=1.5,
        maximum_leap_semitones=4,
        preferred_spacing_semitones=9,
    ),
    "pop": VoiceLeadingWeights(tendency_failure=1.0),
    "power_chords": VoiceLeadingWeights(
        movement=0.3, common_tone_reward=0.0, tendency_failure=0.0, maximum_leap_semitones=12
    ),
    "orchestral": VoiceLeadingWeights(
        parallel_perfects=4.0, wide_spacing=0.02, preferred_spacing_semitones=16
    ),
}


def score_voice_leading(
    previous: Sequence[int],
    current: Sequence[int],
    *,
    weights: VoiceLeadingWeights = VoiceLeadingWeights(),
    tendency_resolutions: Iterable[tuple[int, int]] = (),
) -> VoiceLeadingScore:
    if len(previous) != len(current) or not previous:
        raise ValueError("Os voicings anterior e atual devem ter a mesma quantidade de vozes.")
    if any(
        isinstance(pitch, bool) or not isinstance(pitch, int) or not 0 <= pitch <= 127
        for pitch in (*previous, *current)
    ):
        raise ValueError("As vozes devem ser notas MIDI entre 0 e 127.")
    movements = [abs(after - before) for before, after in zip(previous, current, strict=True)]
    tendencies = tuple(tendency_resolutions)
    if any(
        isinstance(source, bool)
        or isinstance(target, bool)
        or not isinstance(source, int)
        or not isinstance(target, int)
        or not 0 <= source < 12
        or not 0 <= target < 12
        for source, target in tendencies
    ):
        raise ValueError("Tendency resolution deve usar pares de classes de altura 0–11.")
    movement = sum(movements)
    common = sum(before % 12 == after % 12 for before, after in zip(previous, current, strict=True))
    large_leaps = sum(value > weights.maximum_leap_semitones for value in movements)
    crossings = sum(current[index] >= current[index + 1] for index in range(len(current) - 1))
    gaps = [current[index + 1] - current[index] for index in range(len(current) - 1)]
    wide_gaps = sum(value > weights.preferred_spacing_semitones for value in gaps)
    parallels = parallel_perfect_pairs(previous, current)
    unresolved = sum(
        1
        for before, after in zip(previous, current, strict=True)
        if any(before % 12 == source and after % 12 != target for source, target in tendencies)
    )
    terms = (
        movement * weights.movement,
        large_leaps * weights.leap_over_semitones,
        crossings * weights.crossing,
        wide_gaps * weights.wide_spacing,
        -common * weights.common_tone_reward,
        unresolved * weights.tendency_failure,
        parallels * weights.parallel_perfects,
    )
    explanation = (
        f"movimento total: {movement} semitons",
        f"notas comuns: {common}",
        f"saltos acima do limite configurado: {large_leaps}",
        f"cruzamentos: {crossings}",
        f"espaçamentos acima do preferido: {wide_gaps}",
        f"resoluções de tendência ausentes: {unresolved}",
    )
    if weights.parallel_perfects:
        explanation += (f"quintas/oitavas paralelas: {parallels}",)
    return VoiceLeadingScore(
        sum(terms),
        movement,
        tuple(movements),
        common,
        large_leaps,
        crossings,
        wide_gaps,
        unresolved,
        explanation,
    )


def generate_voicings(
    chord: ChordStructure,
    ranges: Sequence[VoiceRange],
    *,
    previous: Sequence[int] | None = None,
    weights: VoiceLeadingWeights = VoiceLeadingWeights(),
    tendency_resolutions: Iterable[tuple[int, int]] = (),
    max_candidates: int = 32,
    max_search_nodes: int = 20_000,
) -> tuple[VoicingCandidate, ...]:
    """Enumerate a bounded candidate set, score it, and return deterministic order."""
    if not ranges or len(ranges) > 8 or any(not isinstance(item, VoiceRange) for item in ranges):
        raise ValueError("Informe de 1 a 8 faixas de voz válidas.")
    if previous is not None and (len(previous) != len(ranges) or not previous):
        raise ValueError("previous deve ter uma nota MIDI por faixa de voz.")
    if (
        isinstance(max_candidates, bool)
        or not isinstance(max_candidates, int)
        or not 1 <= max_candidates <= 4096
    ):
        raise ValueError("max_candidates deve estar entre 1 e 4096.")
    if (
        isinstance(max_search_nodes, bool)
        or not isinstance(max_search_nodes, int)
        or not 1 <= max_search_nodes <= 1_000_000
    ):
        raise ValueError("max_search_nodes deve estar entre 1 e 1.000.000.")

    candidates_by_voice: list[tuple[int, ...]] = []
    for voice_index, voice_range in enumerate(ranges):
        allowed_pcs = chord.pitch_classes
        if voice_index == 0 and chord.bass is not None:
            allowed_pcs = allowed_pcs | frozenset((chord.bass.pitch_class,))
        possible = [
            pitch
            for pitch in range(voice_range.low_midi, voice_range.high_midi + 1)
            if pitch % 12 in allowed_pcs
            and (voice_index != 0 or chord.bass is None or pitch % 12 == chord.bass.pitch_class)
        ]
        if previous is not None:
            possible.sort(key=lambda pitch: (abs(pitch - previous[voice_index]), pitch))
        candidates_by_voice.append(tuple(possible))
    if any(not values for values in candidates_by_voice):
        return ()

    result: list[VoicingCandidate] = []
    chosen: list[int] = []
    nodes = 0

    def visit(voice_index: int) -> None:
        nonlocal nodes
        if nodes >= max_search_nodes or len(result) >= max_candidates * 16:
            return
        nodes += 1
        if voice_index == len(candidates_by_voice):
            pitches = tuple(chosen)
            if previous is None:
                score = VoiceLeadingScore(0.0, 0, (), 0, 0, 0, 0, 0, ("sem voicing anterior",))
            else:
                score = score_voice_leading(
                    previous,
                    pitches,
                    weights=weights,
                    tendency_resolutions=tendency_resolutions,
                )
            result.append(VoicingCandidate(pitches, score))
            return
        for pitch in candidates_by_voice[voice_index]:
            chosen.append(pitch)
            visit(voice_index + 1)
            chosen.pop()
            if nodes >= max_search_nodes or len(result) >= max_candidates * 16:
                break

    visit(0)
    result.sort(key=lambda candidate: (candidate.score.total, candidate.pitches))
    return tuple(result[:max_candidates])
