"""Key proximity, common-tone/pivot analysis, tonicization, and modulation records."""

from __future__ import annotations

import math
from dataclasses import dataclass

from hardware_pulse.music.theory.chords import ChordStructure
from hardware_pulse.music.theory.harmony import harmonize_scale
from hardware_pulse.music.theory.keys import KeyContext
from hardware_pulse.music.theory.notes import Note


@dataclass(frozen=True, slots=True)
class PivotChord:
    source_degree: int
    target_degree: int
    source_chord: ChordStructure
    target_chord: ChordStructure
    common_pitch_classes: frozenset[int]


@dataclass(frozen=True, slots=True)
class Tonicization:
    target: KeyContext
    applied_chord: ChordStructure
    duration_beats: float | None = None


@dataclass(frozen=True, slots=True)
class Modulation:
    source: KeyContext
    target: KeyContext
    pivot: PivotChord | None
    evidence: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class KeyTransition:
    target: KeyContext
    circle_distance: int
    common_tones: tuple[Note, ...]
    pivot_chords: tuple[PivotChord, ...]


def compare_keys(source: KeyContext, target: KeyContext) -> KeyTransition:
    source_tones = {note.pitch_class: note for note in source.scale.notes}
    target_tones = {note.pitch_class: note for note in target.scale.notes}
    common_pcs = source_tones.keys() & target_tones.keys()
    source_chords = harmonize_scale(source.scale)
    target_chords = harmonize_scale(target.scale)
    pivots: list[PivotChord] = []
    for source_degree, left in enumerate(source_chords, start=1):
        for target_degree, right in enumerate(target_chords, start=1):
            if left.pitch_classes == right.pitch_classes:
                pivots.append(
                    PivotChord(source_degree, target_degree, left, right, left.pitch_classes)
                )
    pivots.sort(key=lambda item: (item.source_degree, item.target_degree))
    common_notes = tuple(source_tones[pc] for pc in sorted(common_pcs))
    return KeyTransition(target, source.circle_distance(target), common_notes, tuple(pivots))


def nearby_keys(
    source: KeyContext, candidates: tuple[KeyContext, ...], *, limit: int = 12
) -> tuple[KeyTransition, ...]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 24:
        raise ValueError("limit deve estar entre 1 e 24.")
    unique = {candidate for candidate in candidates if candidate != source}
    transitions = [compare_keys(source, target) for target in unique]
    transitions.sort(
        key=lambda item: (
            item.circle_distance,
            -len(item.pivot_chords),
            item.target.tonic.name,
            item.target.mode_name,
        )
    )
    return tuple(transitions[:limit])


def modulation_from_pivot(source: KeyContext, target: KeyContext, pivot: PivotChord) -> Modulation:
    if pivot.source_chord.pitch_classes != pivot.target_chord.pitch_classes:
        raise ValueError("Acordes pivô devem compartilhar classes de altura.")
    return Modulation(
        source,
        target,
        pivot,
        (
            "acorde comum reinterpretado em graus diferentes",
            "mudança efetiva exige contexto musical adicional",
        ),
    )


def tonicization(
    target: KeyContext, applied_chord: ChordStructure, *, duration_beats: float | None = None
) -> Tonicization:
    if duration_beats is not None and (
        isinstance(duration_beats, bool)
        or not isinstance(duration_beats, (int, float))
        or not math.isfinite(duration_beats)
        or duration_beats <= 0
    ):
        raise ValueError("duration_beats deve ser positiva e finita quando informada.")
    return Tonicization(target, applied_chord, duration_beats)
