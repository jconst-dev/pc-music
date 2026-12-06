"""Bounded phrase composer; all candidate search happens before scheduler dispatch."""

from __future__ import annotations

import random
import time
from dataclasses import replace

from hardware_pulse.config import CompositionConfig
from hardware_pulse.music.composition.bass import bass_line
from hardware_pulse.music.composition.context import build_context
from hardware_pulse.music.composition.harmony import choose_harmony, chord_for_degree
from hardware_pulse.music.composition.melody import generate_melody
from hardware_pulse.music.composition.models import (
    CandidateEvaluation,
    CompositionContext,
    HarmonyDecision,
    MusicalIntent,
    MusicalMotif,
    PhraseGoal,
    PlannedPhrase,
)
from hardware_pulse.music.composition.motifs import (
    TRANSFORMATIONS,
    adapt_motif_to_scale,
    create_motif,
    transform_motif,
)
from hardware_pulse.music.composition.rhythm import generate_rhythm
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.theory import (
    HarmonicFunction,
    VoiceRange,
    generate_voicings,
)


def _new_phrase_motif(
    context: CompositionContext,
    previous: MusicalMotif | None,
    rng: random.Random,
) -> MusicalMotif:
    if previous is None:
        return create_motif(context.key, rng)
    stability = context.intent.value("stability")
    novelty = context.intent.value("novelty")
    if rng.random() < max(0.1, min(0.95, stability * 0.8 + (1 - novelty) * 0.2)):
        operation = "repeat"
    else:
        available = tuple(name for name in TRANSFORMATIONS if name != "repeat")
        operation = rng.choice(available)
    return transform_motif(previous, operation, context.key, rng)


def _motif_for_measure(
    motif: MusicalMotif,
    measure: int,
    context: CompositionContext,
    rng: random.Random,
) -> MusicalMotif:
    if measure == 0:
        return motif
    stability = context.intent.value("stability")
    novelty = context.intent.value("novelty")
    if rng.random() < max(0.1, stability * 0.7):
        operation = "repeat"
    else:
        choices = (
            "diatonic_transpose",
            "inversion",
            "retrograde",
            "augmentation",
            "diminution",
            "fragment",
            "extension",
            "rhythmic_variation",
        )
        operation = rng.choice(choices if novelty > 0.25 else choices[:4])
    transformed = transform_motif(motif, operation, context.key, rng)
    # Chromatic transposition deliberately remains chromatic; the two operations
    # have different meanings and only other variants are adapted to the scale.
    return (
        transformed
        if operation == "chromatic_transpose"
        else adapt_motif_to_scale(transformed, context.key)
    )


def _voicing(
    chord,
    previous: tuple[int, ...],
    config: CompositionConfig,
    *,
    maximum_search_nodes: int,
) -> tuple[int, ...]:
    voices = len(chord.tones)
    ranges = (
        VoiceRange(48, 60),
        VoiceRange(55, 67),
        VoiceRange(60, 72),
        VoiceRange(65, 79),
    )[:voices]
    prior = previous if len(previous) == voices else None
    candidates = generate_voicings(
        chord,
        ranges,
        previous=prior,
        max_candidates=config.maximum_voicings,
        max_search_nodes=maximum_search_nodes,
    )
    if candidates:
        return candidates[0].pitches
    # Theory candidate generation can return no voicing for an unusual register;
    # choose chord tones directly within the stated register bounds.
    result = []
    for voice_range in ranges:
        choices = [
            pitch
            for pitch in range(voice_range.low_midi, voice_range.high_midi + 1)
            if pitch % 12 in chord.pitch_classes
        ]
        if choices:
            result.append(
                min(
                    choices,
                    key=lambda pitch: (
                        abs(pitch - (previous[len(result)] if len(previous) > len(result) else 60)),
                        pitch,
                    ),
                )
            )
    return tuple(sorted(result))


def plan_phrase(
    *,
    start_step: int,
    measures: int,
    config: CompositionConfig,
    intent: MusicalIntent,
    bpm: int,
    rng: random.Random,
    previous_motif: MusicalMotif | None = None,
    previous_chord_degree: int | None = None,
    previous_voicing: tuple[int, ...] = (),
    previous_melody_pitch: int | None = None,
) -> PlannedPhrase:
    """Build one finite phrase from current key, intent, and bounded candidate sets."""
    if measures < 2 or measures > 8:
        raise ValueError("Horizonte de frase deve conter de 2 a 8 compassos.")
    started = time.perf_counter()
    context = build_context(
        intent,
        config,
        bpm=bpm,
        current_step=start_step,
        previous_chord_degree=previous_chord_degree,
        previous_voicing=previous_voicing,
    )
    density = intent.value("rhythmic_density")
    syncopation = intent.value("syncopation")
    desired_tension = context.tension
    fallback = "neutral_policy_no_eligible_mapper_dimensions" if intent.neutral else None
    goal = PhraseGoal(
        function_arc=(),
        desired_tension=desired_tension,
        cadence_degree=1,
        target_density=density,
        target_syncopation=syncopation,
        intent_dimensions=intent.used_dimensions,
        fallback=fallback,
    )
    phrase_motif = _new_phrase_motif(context, previous_motif, rng)
    decisions: list[HarmonyDecision] = []
    chords = []
    previous_function: HarmonicFunction | None = None
    prior_degree = previous_chord_degree
    prior_pitch_classes = frozenset()
    evaluations: list[CandidateEvaluation] = []
    candidates_visited = 0
    candidates_rejected = 0
    candidates_evaluated = 0
    operations = 0
    per_bar_budget = max(4, config.operation_budget // measures)
    candidate_limit = max(1, min(config.candidates_per_decision, per_bar_budget // 8))
    voicing_node_limit = max(1, per_bar_budget - candidate_limit * 3)
    for bar in range(measures):
        bar_context = replace(context, current_step=start_step + bar * 16)
        decision, alternatives = choose_harmony(
            bar_context,
            measures,
            previous_function,
            prior_degree,
            prior_pitch_classes,
            rng,
            maximum_candidates=candidate_limit,
            evaluation_weights=config.evaluation_weights,
        )
        chord = chord_for_degree(
            bar_context,
            decision.degree,
            voices=4 if intent.value("harmonic_complexity") >= 0.55 else 3,
        )
        decisions.append(decision)
        chords.append(chord)
        candidates_visited += len(alternatives)
        candidates_evaluated += len(alternatives)
        operations += len(alternatives)
        evaluations.extend(
            CandidateEvaluation(
                f"harmony-{bar}-degree-{degree}",
                score,
                components,
                decision.explanation
                if degree == decision.degree
                else ("Alternativa harmônica válida.",),
                selected=degree == decision.degree,
            )
            for degree, score, components in alternatives
        )
        previous_function = HarmonicFunction(decision.function)
        prior_degree = decision.degree
        prior_pitch_classes = chord.pitch_classes

    events: list[MusicalEvent] = []
    event_index = 0
    motif_transformations: list[str] = []
    last_voicing = previous_voicing
    last_melody_pitch = previous_melody_pitch
    energy = intent.value("energy")
    dynamics = intent.value("dynamics")
    base_velocity = max(30, min(110, round(38 + 38 * energy + 34 * dynamics)))
    for bar, (decision, chord) in enumerate(zip(decisions, chords, strict=True)):
        bar_start_step = start_step + bar * 16
        bar_context = replace(context, current_step=bar_start_step)
        voicing = _voicing(
            chord,
            last_voicing,
            config,
            maximum_search_nodes=min(64, voicing_node_limit),
        )
        operations += min(64, voicing_node_limit)
        last_voicing = voicing
        chord_start = bar_start_step / 4
        key_velocity = max(25, min(112, base_velocity - 15))
        texture = intent.value("texture_density")
        visible_voicing = voicing
        if texture < 0.25:
            visible_voicing = voicing[-1:]
        elif texture < 0.45:
            visible_voicing = voicing[: min(2, len(voicing))]
        for voice, pitch in enumerate(visible_voicing):
            events.append(
                MusicalEvent(
                    f"auto-{start_step}-keys-{event_index}",
                    "keys",
                    pitch,
                    max(1, key_velocity - voice * 3),
                    chord_start,
                    3.75,
                )
            )
            event_index += 1
        if voicing and texture >= 0.35:
            events.append(
                MusicalEvent(
                    f"auto-{start_step}-pad-{event_index}",
                    "pad",
                    voicing[-1] + 12,
                    max(1, base_velocity - 30),
                    chord_start,
                    4.0,
                )
            )
            event_index += 1

        rhythm, rhythm_visits, rhythm_rejections = generate_rhythm(
            bar_context,
            rng,
            maximum_candidates=candidate_limit,
            evaluation_weights=config.evaluation_weights,
        )
        operations += rhythm_visits
        candidates_visited += rhythm_visits
        candidates_rejected += rhythm_rejections
        candidates_evaluated += rhythm_visits - rhythm_rejections
        evaluations.extend(
            replace(
                candidate,
                candidate=f"rhythm-bar-{bar}-{candidate.candidate}",
                selected=candidate.candidate == rhythm.selected_candidate,
            )
            for candidate in rhythm.candidate_evaluations
        )
        melody_motif = _motif_for_measure(phrase_motif, bar, bar_context, rng)
        motif_transformations.append(melody_motif.transformation)
        melody, melody_candidates = generate_melody(
            bar_context,
            chord.pitch_classes,
            rhythm.slots,
            melody_motif,
            rng,
            maximum_candidates=candidate_limit,
            evaluation_weights=config.evaluation_weights,
            previous_pitch=last_melody_pitch,
        )
        operations += len(melody_candidates)
        candidates_visited += len(melody_candidates)
        candidates_evaluated += len(melody_candidates)
        candidates_rejected += sum(not candidate.accepted for candidate in melody_candidates)
        evaluations.extend(
            replace(candidate, candidate=f"melody-bar-{bar}-{candidate.candidate}")
            for candidate in melody_candidates
        )
        for index, (slot, pitch) in enumerate(zip(rhythm.slots, melody, strict=True)):
            rhythmic_event = rhythm.events[index]
            duration = float(rhythmic_event.duration.beats) * 0.9
            if bar == measures - 1 and index == len(melody) - 1:
                cadence_pcs = chord.pitch_classes
                pitch = min(
                    (candidate for candidate in range(60, 85) if candidate % 12 in cadence_pcs),
                    key=lambda candidate: (abs(candidate - pitch), candidate),
                )
            start_beat = (bar_start_step + slot) / 4
            events.append(
                MusicalEvent(
                    f"auto-{start_step}-lead-{event_index}",
                    "lead",
                    pitch,
                    max(1, min(127, base_velocity)),
                    start_beat,
                    max(0.08, duration),
                )
            )
            event_index += 1
        if melody:
            last_melody_pitch = pitch

        next_chord = chords[bar + 1] if bar + 1 < len(chords) else None
        for slot, pitch in bass_line(chord, next_chord, bar_context):
            events.append(
                MusicalEvent(
                    f"auto-{start_step}-bass-{event_index}",
                    "bass",
                    pitch,
                    max(1, min(112, base_velocity + 4)),
                    (bar_start_step + slot) / 4,
                    0.6 if slot == 14 else 0.85,
                )
            )
            event_index += 1

        # The rhythm section follows phrase-level dimensions; telemetry is not
        # interpreted as individual sensor events or hardware commands.
        drum_hits = [(0, 36, 94), (4, 38, 78), (12, 38, 78)]
        if density >= 0.45:
            drum_hits.append((8, 36, 86))
        if syncopation >= 0.65:
            drum_hits.append((3, 42, 44))
        for slot, pitch, velocity in drum_hits:
            events.append(
                MusicalEvent(
                    f"auto-{start_step}-drums-{event_index}",
                    "drums",
                    pitch,
                    max(1, min(127, round(velocity * (0.65 + energy * 0.35)))),
                    (bar_start_step + slot) / 4,
                    0.12,
                )
            )
            event_index += 1

    if operations > config.operation_budget:
        raise RuntimeError("O orçamento determinístico de composição foi excedido.")
    events.sort(key=lambda event: (event.start_beat, event.instrument, event.pitch, event.event_id))
    function_arc = tuple(decision.function for decision in decisions)
    goal = replace(
        goal,
        function_arc=function_arc,
        cadence_degree=decisions[-1].degree if decisions else goal.cadence_degree,
    )
    return PlannedPhrase(
        start_step,
        measures,
        tuple(decision.degree for decision in decisions),
        tuple(decision.chord_name for decision in decisions),
        goal,
        phrase_motif,
        tuple(motif_transformations),
        tuple(events),
        tuple(evaluations[: config.operation_budget]),
        candidates_visited,
        candidates_rejected,
        candidates_evaluated,
        operations,
        time.perf_counter() - started,
        intent,
    )
