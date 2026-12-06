"""Isolated neutral-policy benchmark for autonomous composition building blocks."""

from __future__ import annotations

import argparse
import random
import statistics
import time

from hardware_pulse.config import CompositionConfig
from hardware_pulse.music.composition.context import build_context, intent_from_snapshot
from hardware_pulse.music.composition.evaluator import evaluate_candidate
from hardware_pulse.music.composition.harmony import choose_harmony, chord_for_degree
from hardware_pulse.music.composition.melody import generate_melody
from hardware_pulse.music.composition.models import CandidateEvaluation
from hardware_pulse.music.composition.motifs import create_motif, transform_motif
from hardware_pulse.music.composition.planner import plan_phrase
from hardware_pulse.music.composition.rhythm import generate_rhythm
from hardware_pulse.music.composition.selection import select_ranked
from hardware_pulse.music.theory import VoiceRange, generate_voicings


def measure(label: str, operation, iterations: int) -> None:
    samples = []
    for index in range(iterations):
        started = time.perf_counter_ns()
        operation(index)
        samples.append((time.perf_counter_ns() - started) / 1_000.0)
    ordered = sorted(samples)
    p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
    print(
        f"{label}: n={iterations} mean_us={statistics.fmean(samples):.2f} "
        f"p50_us={statistics.median(samples):.2f} p95_us={p95:.2f} max_us={max(samples):.2f}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.iterations <= 100_000:
        parser.error("--iterations deve estar entre 1 e 100000")
    config = CompositionConfig(mode="autonomous")
    intent = intent_from_snapshot(None, config)
    context = build_context(intent, config, bpm=80, current_step=0)
    motif = create_motif(context.key, random.Random(12))
    chord = chord_for_degree(context, 1)
    neutral_slots = (0, 4, 8, 12)
    selection_set = tuple(
        CandidateEvaluation(f"candidate-{index}", 1.0 - index / 10, (("variedade", 0.5),), ())
        for index in range(5)
    )

    print("input=explicit-neutral-policy; telemetry_source=none; audio_backend=none")
    measure(
        "harmony_candidate_generation_and_selection",
        lambda index: choose_harmony(
            context,
            4,
            None,
            None,
            frozenset(),
            random.Random(index),
            maximum_candidates=config.candidates_per_decision,
            evaluation_weights=config.evaluation_weights,
        ),
        args.iterations,
    )
    measure(
        "rhythm_generation_evaluation_selection",
        lambda index: generate_rhythm(
            context,
            random.Random(index),
            maximum_candidates=config.candidates_per_decision,
            evaluation_weights=config.evaluation_weights,
        ),
        args.iterations,
    )
    measure(
        "melody_generation_evaluation_selection",
        lambda index: generate_melody(
            context,
            chord.pitch_classes,
            neutral_slots,
            motif,
            random.Random(index),
            maximum_candidates=config.candidates_per_decision,
            evaluation_weights=config.evaluation_weights,
        ),
        args.iterations,
    )
    measure(
        "voicing_search",
        lambda _: generate_voicings(
            chord,
            (VoiceRange(48, 60), VoiceRange(55, 67), VoiceRange(60, 72)),
            max_candidates=config.maximum_voicings,
            max_search_nodes=64,
        ),
        args.iterations,
    )
    measure(
        "candidate_evaluation",
        lambda _: evaluate_candidate("bench", (("variedade", 0.7),)),
        args.iterations,
    )
    measure(
        "candidate_selection",
        lambda index: select_ranked(selection_set, random.Random(index)),
        args.iterations,
    )
    measure(
        "motif_transformation",
        lambda index: transform_motif(motif, "inversion", context.key, random.Random(index)),
        args.iterations,
    )
    measure(
        "four_measure_phrase_planning",
        lambda index: plan_phrase(
            start_step=0,
            measures=config.phrase_measures,
            config=config,
            intent=intent,
            bpm=80,
            rng=random.Random(index),
        ),
        args.iterations,
    )


if __name__ == "__main__":
    main()
