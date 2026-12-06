"""Scale-aware melodic candidate generation and explainable evaluation."""

from __future__ import annotations

import random
from dataclasses import replace

from hardware_pulse.music.composition.evaluator import evaluate_candidate
from hardware_pulse.music.composition.models import (
    CandidateEvaluation,
    CompositionContext,
    MusicalMotif,
)
from hardware_pulse.music.composition.selection import select_ranked


def _scale_register(context: CompositionContext) -> tuple[int, ...]:
    brightness = context.intent.value("brightness")
    low = 60 + round(brightness * 5)
    high = min(88, low + 18)
    return tuple(
        midi for midi in range(low, high + 1) if midi % 12 in context.key.scale.pitch_classes
    )


def generate_melody(
    context: CompositionContext,
    chord_pitch_classes: frozenset[int],
    slots: tuple[int, ...],
    motif: MusicalMotif,
    rng: random.Random,
    *,
    maximum_candidates: int,
    evaluation_weights: tuple[tuple[str, float], ...] = (),
    previous_pitch: int | None = None,
) -> tuple[tuple[int, ...], tuple[CandidateEvaluation, ...]]:
    if not slots:
        return (), ()
    register = _scale_register(context)
    if not register:
        return (), ()
    candidates: list[CandidateEvaluation] = []
    melodies: list[tuple[int, ...]] = []
    movement = context.intent.value("melodic_activity")
    for candidate_index in range(maximum_candidates):
        pitches: list[int] = []
        for note_index, slot in enumerate(slots):
            target = motif.pitches[note_index % len(motif.pitches)]
            strong = slot % 4 == 0
            options = [
                pitch for pitch in register if (not strong or pitch % 12 in chord_pitch_classes)
            ]
            if not options:
                options = list(register)
            reference_pitch = pitches[-1] if pitches else previous_pitch
            if reference_pitch is not None:
                bounded = [pitch for pitch in options if abs(pitch - reference_pitch) <= 12]
                options = bounded or options
                options.sort(
                    key=lambda pitch: (
                        abs(pitch - reference_pitch) * (1.0 - movement * 0.25)
                        + abs(pitch - target) * 0.55,
                        pitch,
                    )
                )
                top = options[: min(5, len(options))]
                chosen = rng.choice(top)
            else:
                options.sort(key=lambda pitch: (abs(pitch - target), pitch))
                chosen = rng.choice(options[: min(5, len(options))])
            pitches.append(chosen)
        if any(not 0 <= pitch <= 127 for pitch in pitches):
            continue
        strong_indices = [index for index, slot in enumerate(slots) if slot % 4 == 0]
        chord_fit = sum(
            pitches[index] % 12 in chord_pitch_classes for index in strong_indices
        ) / max(1, len(strong_indices))
        leaps = [abs(after - before) for before, after in zip(pitches, pitches[1:])]
        if previous_pitch is not None:
            leaps.insert(0, abs(pitches[0] - previous_pitch))
        continuity = 1.0 - min(
            1.0, sum(max(0, leap - 2) for leap in leaps) / max(1, 10 * len(leaps))
        )
        motif_fit = 1.0 - min(
            1.0,
            sum(
                abs(pitch - motif.pitches[index % len(motif.pitches)])
                for index, pitch in enumerate(pitches)
            )
            / max(1, 12 * len(pitches)),
        )
        range_fit = 1.0 - min(1.0, max(0, max(pitches) - min(pitches) - 18) / 24)
        components = (
            ("coerência_harmônica", chord_fit),
            ("continuidade_musical", continuity),
            ("identidade_motívica", motif_fit),
            ("desenvolvimento", 1.0 - range_fit * 0.5),
            ("variedade", range_fit),
        )
        evaluation = evaluate_candidate(
            f"melody-{candidate_index}",
            components,
            weights=evaluation_weights,
            explanation=(
                "Notas fortes favorecem o acorde; notas fracas podem usar a escala.",
                "Saltos acima de oitava são limitados na geração.",
            ),
        )
        melodies.append(tuple(pitches))
        candidates.append(evaluation)
    if not candidates:
        return (register[0],) * len(slots), ()
    selected = select_ranked(tuple(candidates), rng)
    chosen_index = int(selected.candidate.rsplit("-", 1)[1])
    return melodies[chosen_index], tuple(
        replace(candidate, selected=candidate.candidate == selected.candidate)
        for candidate in candidates
    )
