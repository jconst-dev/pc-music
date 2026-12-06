"""Bounded candidate rhythm generation on the existing 4/4 sixteenth grid."""

from __future__ import annotations

import random
from fractions import Fraction

from hardware_pulse.music.composition.evaluator import evaluate_candidate
from hardware_pulse.music.composition.models import (
    CandidateEvaluation,
    CompositionContext,
    RhythmDecision,
)
from hardware_pulse.music.composition.selection import select_ranked
from hardware_pulse.music.theory import (
    Beat,
    Duration,
    MetricAccent,
    RhythmicEvent,
    RhythmicPattern,
    TimeSignature,
    place_rhythmic_event,
)


def generate_rhythm(
    context: CompositionContext,
    rng: random.Random,
    *,
    maximum_candidates: int,
    evaluation_weights: tuple[tuple[str, float], ...] = (),
) -> tuple[RhythmDecision, int, int]:
    meter = TimeSignature(context.meter_numerator, context.meter_denominator)
    target_density = 0.75 * context.intent.value("rhythmic_density") + 0.25 * context.intent.value(
        "melodic_activity"
    )
    target_syncopation = context.intent.value("syncopation")
    target_count = max(1, min(9, 2 + round(target_density * 6)))
    evaluated: list[
        tuple[float, RhythmicPattern, tuple[tuple[str, float], ...], CandidateEvaluation]
    ] = []
    rejected = 0
    for _ in range(maximum_candidates):
        count = min(10, max(1, target_count + rng.choice((-1, 0, 0, 1))))
        strong = [0, 4, 8, 12]
        weak = [slot for slot in range(16) if slot not in strong]
        selected = set(rng.sample(strong, k=min(len(strong), max(1, count // 3))))
        pool = weak[:]
        rng.shuffle(pool)
        selected.update(pool[: max(0, count - len(selected))])
        slots = sorted(selected)
        rhythm_events: list[RhythmicEvent] = []
        for index, slot in enumerate(slots):
            next_slot = slots[index + 1] if index + 1 < len(slots) else 16
            length_steps = max(1, min(4, next_slot - slot))
            onset = Fraction(slot, 4)
            rhythm_events.append(
                place_rhythmic_event(
                    meter,
                    Beat(onset),
                    Duration(Fraction(length_steps, 4)),
                )
            )
        pattern = RhythmicPattern(meter, tuple(rhythm_events))
        sync_ratio = len(pattern.syncopated_events) / max(1, len(pattern.events))
        density_fit = 1.0 - min(1.0, abs(len(slots) - target_count) / 8)
        sync_fit = 1.0 - min(1.0, abs(sync_ratio - target_syncopation) / 0.75)
        accent_ratio = sum(event.accent == MetricAccent.STRONG for event in pattern.events) / max(
            1, len(pattern.events)
        )
        accent_fit = 1.0 - abs(accent_ratio - (0.5 - target_syncopation * 0.2))
        components = (
            ("coerência_harmônica", accent_fit),
            ("adequação_telemetria", 0.5 * (density_fit + sync_fit)),
            ("desenvolvimento", sync_fit),
            ("variedade", len(set(slots)) / 16),
        )
        evaluation = evaluate_candidate(
            f"rhythm-{len(evaluated)}",
            components,
            weights=evaluation_weights,
            explanation=("Acentos, densidade e síncope foram avaliados separadamente.",),
        )
        score = evaluation.score
        if not slots or any(slot < 0 or slot > 15 for slot in slots):
            rejected += 1
            continue
        evaluated.append((score, pattern, components, evaluation))
    if not evaluated:
        # A valid two-event pulse is a musical fallback, not fabricated telemetry.
        events = (
            place_rhythmic_event(meter, Beat(0), Duration(Fraction(1, 2))),
            place_rhythmic_event(meter, Beat(2), Duration(Fraction(1, 2))),
        )
        pattern = RhythmicPattern(meter, events)
        fallback_evaluation = CandidateEvaluation(
            "rhythm-fallback",
            0.0,
            (("fallback", 0.0),),
            ("Pulso mínimo usado porque não restou candidato rítmico válido.",),
            selected=True,
        )
        return (
            RhythmDecision(
                (0, 8),
                events,
                0.0,
                (("fallback", 0.0),),
                (fallback_evaluation,),
                "rhythm-fallback",
            ),
            maximum_candidates,
            rejected,
        )
    selected = select_ranked(tuple(item[3] for item in evaluated), rng)
    chosen = next(item for item in evaluated if item[3].candidate == selected.candidate)
    slots = tuple(int(event.onset.position * 4) for event in chosen[1].events)
    return (
        RhythmDecision(
            slots,
            chosen[1].events,
            chosen[0],
            chosen[2],
            tuple(item[3] for item in evaluated),
            selected.candidate,
        ),
        len(evaluated) + rejected,
        rejected,
    )
