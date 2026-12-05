"""Explainable structural analysis and explicitly heuristic assessments."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from hardware_pulse.music.theory.chords import ChordStructure
from hardware_pulse.music.theory.counterpoint import consonance_by_midi
from hardware_pulse.music.theory.harmony import ChordAnalysis, HarmonicFunction
from hardware_pulse.music.theory.notes import Note
from hardware_pulse.music.theory.scales import Scale
from hardware_pulse.music.theory.voice_leading import VoiceLeadingScore, score_voice_leading


@dataclass(frozen=True, slots=True)
class ScaleMembership:
    member_notes: tuple[Note, ...]
    outside_notes: tuple[Note, ...]
    degrees: tuple[int | None, ...]


@dataclass(frozen=True, slots=True)
class ChordCompatibility:
    common_pitch_classes: frozenset[int]
    outside_pitch_classes: frozenset[int]
    coverage: float
    explanation: str


@dataclass(frozen=True, slots=True)
class AnalysisWeights:
    common_tone: float = 0.3
    voice_movement: float = 0.25
    scale_fit: float = 0.2
    function_tension: float = 0.15
    chord_size: float = 0.1

    def __post_init__(self) -> None:
        values = (
            self.common_tone,
            self.voice_movement,
            self.scale_fit,
            self.function_tension,
            self.chord_size,
        )
        if (
            any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
                for value in values
            )
            or sum(values) <= 0
        ):
            raise ValueError(
                "Pesos de análise devem ser finitos, não negativos e somar algo positivo."
            )


@dataclass(frozen=True, slots=True)
class HeuristicContribution:
    name: str
    value: float
    weight: float
    explanation: str


@dataclass(frozen=True, slots=True)
class TransitionAnalysis:
    common_pitch_classes: frozenset[int]
    voice_leading: VoiceLeadingScore | None
    scale_compatibility: ChordCompatibility
    tension_heuristic: float
    stability_heuristic: float
    contributions: tuple[HeuristicContribution, ...]
    disclaimer: str = "Heurística explicável; não mede percepção humana universal."


@dataclass(frozen=True, slots=True)
class StructuralComplexity:
    chord_count: int
    distinct_pitch_classes: int
    alteration_count: int
    extension_count: int
    mean_chord_cardinality: float


def analyze_scale_membership(notes: Sequence[Note], scale: Scale) -> ScaleMembership:
    if any(not isinstance(note, Note) for note in notes):
        raise TypeError("A análise de escala aceita somente Note.")
    member = tuple(note for note in notes if scale.contains(note))
    outside = tuple(note for note in notes if not scale.contains(note))
    degrees = tuple(scale.degree(note) for note in notes)
    return ScaleMembership(member, outside, degrees)


def chord_compatibility(chord: ChordStructure, scale: Scale) -> ChordCompatibility:
    common = chord.pitch_classes & frozenset(scale.pitch_classes)
    outside = chord.pitch_classes - frozenset(scale.pitch_classes)
    coverage = len(common) / len(chord.pitch_classes) if chord.pitch_classes else 0.0
    explanation = (
        f"{len(common)} de {len(chord.pitch_classes)} classes do acorde pertencem à escala; "
        f"classes externas: {', '.join(str(value) for value in sorted(outside)) or 'nenhuma'}."
    )
    return ChordCompatibility(common, outside, coverage, explanation)


def common_tones(first: ChordStructure, second: ChordStructure) -> frozenset[int]:
    return first.pitch_classes & second.pitch_classes


def dissonant_pitch_pairs(pitches: Sequence[int]) -> tuple[tuple[int, int], ...]:
    if any(
        isinstance(pitch, bool) or not isinstance(pitch, int) or not 0 <= pitch <= 127
        for pitch in pitches
    ):
        raise ValueError("Pitches devem ser inteiros MIDI entre 0 e 127.")
    return tuple(
        (first, second)
        for index, first in enumerate(pitches)
        for second in pitches[index + 1 :]
        if not consonance_by_midi(first, second)
    )


def evaluate_transition(
    previous: ChordAnalysis,
    current: ChordAnalysis,
    *,
    previous_voicing: Sequence[int] | None = None,
    current_voicing: Sequence[int] | None = None,
    weights: AnalysisWeights = AnalysisWeights(),
) -> TransitionAnalysis:
    common = previous.chord.pitch_classes & current.chord.pitch_classes
    compatibility = chord_compatibility(current.chord, current.key.scale)
    voice_score = None
    movement_fit = 1.0
    if previous_voicing is not None or current_voicing is not None:
        if previous_voicing is None or current_voicing is None:
            raise ValueError("Informe os dois voicings ou nenhum.")
        voice_score = score_voice_leading(previous_voicing, current_voicing)
        movement_fit = 1.0 / (
            1.0 + voice_score.movement_semitones / max(1, len(previous_voicing) * 12)
        )

    function_tension = {
        HarmonicFunction.TONIC: 0.1,
        HarmonicFunction.PROLONGATION: 0.35,
        HarmonicFunction.PREDOMINANT: 0.6,
        HarmonicFunction.DOMINANT: 0.9,
        HarmonicFunction.AMBIGUOUS: 0.5,
    }[current.function]
    chord_size = min(1.0, max(0.0, (len(current.chord.pitch_classes) - 3) / 4))
    common_fit = len(common) / max(1, len(current.chord.pitch_classes))
    factors = (
        ("common_tones", common_fit, weights.common_tone, "proporção de classes mantidas"),
        (
            "voice_movement",
            movement_fit,
            weights.voice_movement,
            "movimento menor recebe adequação maior",
        ),
        (
            "scale_fit",
            compatibility.coverage,
            weights.scale_fit,
            "proporção de notas na coleção tonal",
        ),
        ("function", function_tension, weights.function_tension, "tendência tonal introdutória"),
        ("chord_size", chord_size, weights.chord_size, "cardinalidade acima da tríade"),
    )
    denominator = sum(weight for _, _, weight, _ in factors)
    contributions = tuple(
        HeuristicContribution(name, value, weight, explanation)
        for name, value, weight, explanation in factors
    )
    weighted = sum(value * weight for _, value, weight, _ in factors) / denominator
    tension = min(1.0, max(0.0, weighted))
    return TransitionAnalysis(
        common, voice_score, compatibility, tension, 1.0 - tension, contributions
    )


def structural_complexity(chords: Sequence[ChordStructure]) -> StructuralComplexity:
    return StructuralComplexity(
        chord_count=len(chords),
        distinct_pitch_classes=len(set().union(*(chord.pitch_classes for chord in chords)))
        if chords
        else 0,
        alteration_count=sum(len(chord.alterations) for chord in chords),
        extension_count=sum(len(chord.extensions) for chord in chords),
        mean_chord_cardinality=(
            sum(len(chord.pitch_classes) for chord in chords) / len(chords) if chords else 0.0
        ),
    )
