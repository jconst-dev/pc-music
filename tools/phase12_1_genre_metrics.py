"""Phase 12.1.5: structural metrics of the eight genres over several seeds.

Plans phrases with the real genre planner (no audio, no telemetry: a fixed,
explicit mid-level dimension set — a controlled test, not adaptation) and
measures, per genre:

- consecutive repetition (identical melody bars in a row; identical skeletons);
- pitch diversity (distinct pitch classes / pitches in the melody);
- melodic intervals (steps vs leaps, mean |interval|);
- duration and velocity spread;
- cadences used, chord devices, articulations realized;
- voice distribution (notes per role);
- MIDI safety (pitch/velocity ranges, notes inside the phrase).

These are evidence for differences between genres and for regressions; they
do not measure whether the music is good — that needs listening.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hardware_pulse.music.genres.planner import plan_genre_phrase  # noqa: E402
from hardware_pulse.music.genres.profiles import GENRES  # noqa: E402
from hardware_pulse.music.theory import KeyContext, Note  # noqa: E402

DIMS = {
    "energy": 0.55,
    "tension": 0.5,
    "texture_density": 0.55,
    "rhythmic_density": 0.5,
    "harmonic_complexity": 0.5,
    "dynamics": 0.5,
    "brightness": 0.5,
    "stability": 0.5,
    "novelty": 0.5,
}


LOW_TEXTURE = {
    **DIMS,
    "energy": 0.1,
    "texture_density": 0.08,
    "rhythmic_density": 0.15,
    "dynamics": 0.15,
    "tension": 0.15,
}


def _max_polyphony(notes) -> int:
    edges = sorted([(n.tick, 1) for n in notes] + [(n.tick + n.duration, -1) for n in notes])
    current = peak = 0
    for _, delta in edges:
        current += delta
        peak = max(peak, current)
    return peak


def _melody_bass_crossings(notes) -> tuple[int, int]:
    melody = [n for n in notes if n.role == "melody"]
    bass = [n for n in notes if n.role == "bass"]
    crossings = 0
    for m in melody:
        if any(
            b.tick < m.tick + m.duration and m.tick < b.tick + b.duration and b.pitch > m.pitch
            for b in bass
        ):
            crossings += 1
    return crossings, len(melody)


def measure(genre: str, seed: int, phrases: int, dims: dict | None = None) -> dict:
    dims = DIMS if dims is None else dims
    profile = GENRES[genre]
    rng = random.Random(seed)
    key = KeyContext(Note.parse("C"), profile.modes[0][0])
    meter = profile.meters[0][0]
    programs = {role.role: role.programs[0] for role in profile.roles}
    melody_bars: list[tuple] = []
    skeletons: list[tuple] = []
    cadences: Counter = Counter()
    devices: Counter = Counter()
    articulations: Counter = Counter()
    roles: Counter = Counter()
    intervals: list[int] = []
    durations: list[int] = []
    velocities: list[int] = []
    pitches: list[int] = []
    unsafe = 0
    crossings = melody_total = 0
    polyphony: list[int] = []
    solo_phrases = 0
    previous_degrees: tuple = ()
    previous_motif = None
    previous_melody = None
    previous_bass = None
    for index in range(phrases):
        phrase = plan_genre_phrase(
            genre=profile,
            key=key,
            meter=meter,
            quarter_bpm=100,
            measures=4,
            dims=dims,
            neutral=False,
            programs=programs,
            rng=rng,
            humanize_seed=seed * 1000 + index,
            phrase_index=index,
            previous_degrees=previous_degrees,
            previous_motif=previous_motif,
            previous_melody_pitch=previous_melody,
            previous_bass_pitch=previous_bass,
        )
        previous_degrees = tuple(phrase.harmony_info.get("skeleton", ()))
        previous_motif = phrase.motif
        previous_melody = phrase.last_melody_pitch
        previous_bass = phrase.last_bass_pitch
        skeletons.append(previous_degrees)
        cadences[phrase.harmony_info.get("cadence")] += 1
        for slot in phrase.slots:
            if slot.chord.device:
                devices[slot.chord.device] += 1
        for name, count in phrase.articulations.items():
            articulations[name] += count
        bar = phrase.meter.bar_ticks
        melody = sorted((n for n in phrase.notes if n.role == "melody"), key=lambda n: n.tick)
        for number in range(phrase.measures):
            cell = tuple(
                (n.tick - number * bar, n.pitch)
                for n in melody
                if number * bar <= n.tick < (number + 1) * bar
            )
            melody_bars.append(cell)
        for a, b in zip(melody, melody[1:]):
            intervals.append(b.pitch - a.pitch)
        crossed, total = _melody_bass_crossings(phrase.notes)
        crossings += crossed
        melody_total += total
        polyphony.append(_max_polyphony(phrase.notes))
        if len({n.role for n in phrase.notes if n.role not in {"percussion", "drums"}}) <= 1:
            solo_phrases += 1
        for note in phrase.notes:
            roles[note.role] += 1
            durations.append(note.duration)
            velocities.append(note.velocity)
            if note.role == "melody":
                pitches.append(note.pitch)
            if (
                not 0 <= note.pitch <= 127
                or not 1 <= note.velocity <= 127
                or note.tick < 0
                or note.tick + note.duration > phrase.total_ticks
            ):
                unsafe += 1
    repeated_bars = sum(1 for a, b in zip(melody_bars, melody_bars[1:]) if a and a == b)
    repeated_skeletons = sum(1 for a, b in zip(skeletons, skeletons[1:]) if a == b)
    steps = sum(1 for v in intervals if abs(v) <= 2)
    return {
        "genre": genre,
        "seed": seed,
        "phrases": phrases,
        "melody_bar_repetition_ratio": round(repeated_bars / max(1, len(melody_bars) - 1), 3),
        "skeleton_repetition_ratio": round(repeated_skeletons / max(1, len(skeletons) - 1), 3),
        "distinct_pitch_classes": len({p % 12 for p in pitches}),
        "distinct_pitches": len(set(pitches)),
        "step_ratio": round(steps / max(1, len(intervals)), 3),
        "mean_abs_interval": round(statistics.fmean(abs(v) for v in intervals), 3)
        if intervals
        else None,
        "duration_cv": round(statistics.pstdev(durations) / statistics.fmean(durations), 3)
        if durations
        else None,
        "velocity_range": [min(velocities), max(velocities)] if velocities else None,
        "cadences": dict(cadences),
        "devices": dict(devices.most_common(8)),
        "articulations": dict(articulations.most_common(10)),
        "notes_per_role": dict(roles),
        "unsafe_midi_notes": unsafe,
        "distinct_skeleton_ratio": round(len(set(skeletons)) / max(1, len(skeletons)), 3),
        "distinct_melody_bar_ratio": round(
            len({c for c in melody_bars if c}) / max(1, sum(1 for c in melody_bars if c)), 3
        ),
        "melody_bass_crossing_ratio": round(crossings / max(1, melody_total), 3),
        "max_polyphony": max(polyphony) if polyphony else 0,
        "mean_max_polyphony": round(statistics.fmean(polyphony), 2) if polyphony else 0,
        "single_line_phrases": solo_phrases,
        "velocity_span": (max(velocities) - min(velocities)) if velocities else 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4])
    parser.add_argument("--phrases", type=int, default=24)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--texture", choices=("mid", "low"), default="mid")
    args = parser.parse_args()
    dims = DIMS if args.texture == "mid" else LOW_TEXTURE
    rows = [measure(g, s, args.phrases, dims) for g in GENRES for s in args.seeds]
    summary = {}
    for genre in GENRES:
        mine = [r for r in rows if r["genre"] == genre]
        summary[genre] = {
            key: (
                round(statistics.fmean(values), 3)
                if (values := [r[key] for r in mine if r[key] is not None])
                else None
            )
            for key in (
                "melody_bar_repetition_ratio",
                "skeleton_repetition_ratio",
                "distinct_pitch_classes",
                "step_ratio",
                "mean_abs_interval",
                "duration_cv",
                "distinct_skeleton_ratio",
                "distinct_melody_bar_ratio",
                "melody_bass_crossing_ratio",
                "mean_max_polyphony",
                "velocity_span",
            )
        }
        summary[genre]["unsafe_midi_notes"] = sum(r["unsafe_midi_notes"] for r in mine)
        summary[genre]["runs_without_melody"] = sum(
            1 for r in mine if r["notes_per_role"].get("melody", 0) == 0
        )
        summary[genre]["max_polyphony"] = max(r["max_polyphony"] for r in mine)
        summary[genre]["single_line_phrases"] = sum(r["single_line_phrases"] for r in mine)
        cadences: Counter = Counter()
        for r in mine:
            cadences.update(r["cadences"])
        summary[genre]["cadences"] = dict(cadences.most_common())
    args.out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
