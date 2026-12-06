"""Functional chord candidates built from the Phase 6 theory engine."""

from __future__ import annotations

import random

from hardware_pulse.music.composition.evaluator import evaluate_candidate
from hardware_pulse.music.composition.models import CompositionContext, HarmonyDecision
from hardware_pulse.music.composition.selection import select_ranked
from hardware_pulse.music.theory import (
    HarmonicFunction,
    analyze_chord,
    build_diatonic_chord,
    functional_possibilities,
    harmonize_scale,
)

_TONIC = {HarmonicFunction.TONIC}
_PREDOMINANT = {HarmonicFunction.PREDOMINANT}
_DOMINANT = {HarmonicFunction.DOMINANT}


def choose_harmony(
    context: CompositionContext,
    measures: int,
    previous_function: HarmonicFunction | None,
    previous_degree: int | None,
    previous_pitch_classes: frozenset[int],
    rng: random.Random,
    *,
    maximum_candidates: int,
    evaluation_weights: tuple[tuple[str, float], ...] = (),
) -> tuple[HarmonyDecision, tuple[tuple[int, float, tuple[tuple[str, float], ...]], ...]]:
    """Choose one functional candidate for a bar; no full progression is stored."""
    scale = context.key.scale
    # Validate that this mode is heptatonic and reuse its generated chord structures.
    triads = harmonize_scale(scale, voices=3)
    functions = tuple(analyze_chord(chord, context.key).function for chord in triads)
    if previous_function is None:
        allowed = {index + 1 for index, function in enumerate(functions) if function in _TONIC}
    elif measures > 1 and context.current_step >= 0:
        bar_in_phrase = (context.current_step // 16) % measures
        if bar_in_phrase == measures - 1:
            allowed = {1, 6}
        else:
            allowed = set(functional_possibilities(previous_function).destination_degrees)
            if not allowed:
                allowed = set(range(1, 8))
    else:
        allowed = set(range(1, 8))
    if previous_degree is not None and len(allowed) > 1:
        # Keep same-degree prolongation possible but discourage an immediate repeat.
        candidates = sorted(allowed)[:maximum_candidates]
    else:
        candidates = sorted(allowed)[:maximum_candidates]
    if not candidates:
        candidates = [1]

    bar = (context.current_step // 16) % measures
    desired_function = (
        HarmonicFunction.TONIC
        if bar == measures - 1
        else HarmonicFunction.DOMINANT
        if bar == measures - 2
        and max(context.tension, context.intent.value("transition_pressure")) >= 0.35
        else HarmonicFunction.PREDOMINANT
        if bar > 0
        else HarmonicFunction.TONIC
    )
    complexity = context.intent.value("harmonic_complexity")
    voice_count = 4 if complexity >= 0.55 else 3
    harmonic_structures = harmonize_scale(scale, voices=voice_count)
    results: list[tuple[int, float, tuple[tuple[str, float], ...]]] = []
    for degree in candidates:
        chord = harmonic_structures[degree - 1]
        analysis = analyze_chord(chord, context.key)
        likely_followers = {
            HarmonicFunction.TONIC: {HarmonicFunction.PREDOMINANT, HarmonicFunction.TONIC},
            HarmonicFunction.PREDOMINANT: {HarmonicFunction.DOMINANT},
            HarmonicFunction.DOMINANT: {HarmonicFunction.TONIC},
        }
        function_fit = (
            1.0
            if analysis.function == desired_function
            else 0.65
            if analysis.function in likely_followers.get(desired_function, set())
            else 0.35
        )
        common_tones = len(chord.pitch_classes & previous_pitch_classes)
        voice_continuity = common_tones / max(
            1, min(len(chord.pitch_classes), len(previous_pitch_classes))
        )
        repeat_penalty = 0.0 if degree != previous_degree else 0.35
        complexity_fit = 1.0 - min(1.0, abs((voice_count - 3) - complexity) / 1.0)
        transition_fit = (
            1.0
            if analysis.function == HarmonicFunction.DOMINANT
            and context.intent.value("transition_pressure") >= 0.6
            else 0.7
            if analysis.function == desired_function
            else 0.4
        )
        components = (
            ("coerência_harmônica", function_fit),
            ("continuidade_musical", voice_continuity),
            ("adequação_telemetria", complexity_fit),
            ("identidade_motívica", transition_fit),
            ("variedade", 1.0 - repeat_penalty),
        )
        score = evaluate_candidate(f"degree-{degree}", components, weights=evaluation_weights).score
        results.append((degree, score, components))
    results.sort(key=lambda item: (-item[1], item[0]))
    ranking = tuple(
        evaluate_candidate(
            f"degree-{degree}",
            components,
            weights=evaluation_weights,
            explanation=("Pontuação heurística de função, continuidade, telemetria e variedade.",),
        )
        for degree, _, components in results
    )
    selected_candidate = select_ranked(ranking, rng)
    selected = next(item for item in results if f"degree-{item[0]}" == selected_candidate.candidate)
    degree = selected[0]
    final_chord = harmonic_structures[degree - 1]
    analysis = analyze_chord(final_chord, context.key)
    explanation = (
        analysis.explanation,
        "Candidato gerado a partir do campo harmônico do modo atual.",
        f"Função desejada nesta posição: {desired_function.value}.",
    )
    return (
        HarmonyDecision(
            degree,
            analysis.roman_numeral,
            analysis.function.value,
            selected[1],
            selected[2],
            explanation,
        ),
        tuple(results),
    )


def chord_for_degree(context: CompositionContext, degree: int, *, voices: int = 3):
    return build_diatonic_chord(context.key.scale, degree, voices=voices)
