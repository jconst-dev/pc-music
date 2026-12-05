"""Isolated, synthetic-music-input benchmarks for the pure theory package.

This script does not start the application, read telemetry, or initialize audio.
"""

from __future__ import annotations

import argparse
import json
import time
import tracemalloc
from collections.abc import Callable

from hardware_pulse.music.theory import (
    KeyContext,
    Note,
    VoiceRange,
    analyze_chord,
    build_chord,
    compare_keys,
    evaluate_transition,
    generate_voicings,
    harmonize_scale,
    identify_cadence,
    major,
    score_voice_leading,
)

TONICS = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


def _measure(operation: Callable[[], object], iterations: int) -> dict[str, float | int]:
    operation()
    tracemalloc.start()
    started = time.perf_counter()
    for _ in range(iterations):
        operation()
    elapsed = time.perf_counter() - started
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "iterations": iterations,
        "elapsed_seconds": elapsed,
        "mean_microseconds": elapsed * 1_000_000 / iterations,
        "tracemalloc_peak_bytes": peak_bytes,
    }


def run(iterations: int) -> dict[str, object]:
    scale_roots = tuple(Note.parse(name) for name in TONICS)
    progression = build_chord("G", "dominant7", extensions=(13,))
    previous = (43, 59, 62, 67)
    key = KeyContext(Note.parse("C"), "major")
    tonic_analysis = analyze_chord(build_chord("C", "maj7"), key)
    dominant_analysis = analyze_chord(build_chord("G", "dominant7"), key)

    cases = {
        "major_scales_all_pitch_classes": lambda: tuple(major(root) for root in scale_roots),
        "maj9_chord_construction_all_roots": lambda: tuple(
            build_chord(root, "maj7", extensions=(9,)) for root in scale_roots
        ),
        "harmonize_major_all_pitch_classes": lambda: tuple(
            harmonize_scale(major(root), voices=4) for root in scale_roots
        ),
        "bounded_voicing_search_8_candidates": lambda: generate_voicings(
            progression,
            (VoiceRange(40, 55), VoiceRange(55, 67), VoiceRange(60, 74), VoiceRange(67, 84)),
            previous=previous,
            max_candidates=8,
            max_search_nodes=2_000,
        ),
        "voice_leading_score": lambda: score_voice_leading(previous, (43, 60, 62, 65)),
        "transition_analysis": lambda: evaluate_transition(tonic_analysis, dominant_analysis),
        "cadence_analysis": lambda: identify_cadence(
            (tonic_analysis, dominant_analysis, tonic_analysis), phrase_end=True
        ),
        "key_comparison_and_pivots": lambda: compare_keys(
            key, KeyContext(Note.parse("G"), "major")
        ),
    }
    return {name: _measure(operation, iterations) for name, operation in cases.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=1000)
    args = parser.parse_args()
    if not 1 <= args.iterations <= 100_000:
        parser.error("--iterations deve estar entre 1 e 100000")
    print(json.dumps(run(args.iterations), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
