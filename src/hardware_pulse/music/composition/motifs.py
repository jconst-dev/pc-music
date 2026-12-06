"""Bounded, explicit transformations for generated musical motifs."""

from __future__ import annotations

import random

from hardware_pulse.music.composition.models import MusicalMotif
from hardware_pulse.music.theory import KeyContext

TRANSFORMATIONS = (
    "repeat",
    "diatonic_transpose",
    "chromatic_transpose",
    "inversion",
    "retrograde",
    "augmentation",
    "diminution",
    "fragment",
    "extension",
    "rhythmic_variation",
)


def create_motif(key: KeyContext, rng: random.Random) -> MusicalMotif:
    """Create a short scale-derived identity from local seeded randomness."""
    scale_midis = [midi for midi in range(60, 79) if midi % 12 in key.scale.pitch_classes]
    pitches = [rng.choice(scale_midis)]
    for _ in range(3):
        current = pitches[-1]
        candidates = [pitch for pitch in scale_midis if 1 <= abs(pitch - current) <= 5]
        pitches.append(rng.choice(candidates or scale_midis))
    durations = tuple(rng.choice((2, 2, 4, 4, 6)) for _ in pitches)
    return MusicalMotif(tuple(pitches), durations, key)


def transform_motif(
    motif: MusicalMotif,
    operation: str,
    key: KeyContext,
    rng: random.Random,
) -> MusicalMotif:
    if operation not in TRANSFORMATIONS:
        raise ValueError(f"Transformação de motivo desconhecida: {operation}.")
    pitches = motif.pitches
    durations = motif.durations_steps
    if operation == "repeat":
        result_pitches = pitches
        result_durations = durations
    elif operation == "diatonic_transpose":
        scale = key.scale
        degree_delta = rng.choice((-2, -1, 1, 2))
        mapped = []
        for pitch in pitches:
            index = min(
                range(len(scale.pitch_classes)),
                key=lambda i: min(
                    abs(scale.pitch_classes[i] - pitch % 12),
                    12 - abs(scale.pitch_classes[i] - pitch % 12),
                ),
            )
            target_pc = scale.pitch_classes[(index + degree_delta) % len(scale.pitch_classes)]
            choices = [candidate for candidate in range(60, 85) if candidate % 12 == target_pc]
            mapped.append(min(choices, key=lambda candidate: (abs(candidate - pitch), candidate)))
        result_pitches, result_durations = tuple(mapped), durations
    elif operation == "chromatic_transpose":
        shift = rng.choice((-5, -2, 2, 5))
        result_pitches = tuple(min(84, max(60, pitch + shift)) for pitch in pitches)
        result_durations = durations
    elif operation == "inversion":
        pivot = pitches[0]
        result_pitches = tuple(min(84, max(60, pivot - (pitch - pivot))) for pitch in pitches)
        result_durations = durations
    elif operation == "retrograde":
        result_pitches = tuple(reversed(pitches))
        result_durations = tuple(reversed(durations))
    elif operation == "augmentation":
        result_pitches = pitches
        result_durations = tuple(min(16, value * 2) for value in durations)
    elif operation == "diminution":
        result_pitches = pitches
        result_durations = tuple(max(1, value // 2) for value in durations)
    elif operation == "fragment":
        size = max(2, (len(pitches) + 1) // 2)
        result_pitches, result_durations = pitches[:size], durations[:size]
    elif operation == "extension":
        interval = motif.intervals[-1] if motif.intervals else 2
        result_pitches = (*pitches, min(84, max(60, pitches[-1] + interval)))
        result_durations = (*durations, max(1, durations[-1]))
    else:
        result_pitches = pitches
        result_durations = tuple(
            max(1, min(16, value + rng.choice((-1, 1)))) for value in durations
        )
    return MusicalMotif(tuple(result_pitches), tuple(result_durations), key, operation)


def adapt_motif_to_scale(motif: MusicalMotif, key: KeyContext) -> MusicalMotif:
    """Project chromatically transformed pitches to the nearest scale pitch."""
    allowed = [midi for midi in range(60, 85) if midi % 12 in key.scale.pitch_classes]
    pitches = tuple(
        min(allowed, key=lambda candidate: (abs(candidate - pitch), candidate))
        for pitch in motif.pitches
    )
    return MusicalMotif(pitches, motif.durations_steps, key, motif.transformation)
