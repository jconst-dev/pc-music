#!/usr/bin/env python3
"""Phase 10 measurements: controlled genre comparison and real-telemetry sessions.

``compare`` plans phrases offline from *explicitly labelled fixture dimensions*
(controlled test conditions, never presented as telemetry) for every genre,
several seeds and three intensity levels, and reports structural metrics.

``session`` runs the real collectors, mapper, genre composer, sequencer and
scheduler against a silent counting sink (no synthesizer, no audio device) and
writes recoverable JSONL checkpoints (flushed and fsynced per line).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import statistics
import threading
import time
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from hardware_pulse.config import CompositionConfig, GenreConfig, MusicalMappingConfig, MusicConfig
from hardware_pulse.music.genres.engine import GenreComposerEngine
from hardware_pulse.music.genres.planner import GenrePhrase, plan_genre_phrase
from hardware_pulse.music.genres.profiles import GENRES
from hardware_pulse.music.scheduler import MusicalScheduler
from hardware_pulse.music.sequencer import CompositionSequencer
from hardware_pulse.music.theory import KeyContext, Note
from hardware_pulse.telemetry.musical_mapping import DIMENSIONS, MusicalTelemetryMapper
from hardware_pulse.telemetry.sampler import TelemetrySampler

_SPEC = importlib.util.spec_from_file_location(
    "phase9_benchmark", Path(__file__).with_name("phase9_benchmark.py")
)
_PHASE9 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_PHASE9)
SilentSink = _PHASE9.SilentSink
_LOCK = threading.Lock()


def write_record(file, record: dict[str, Any]) -> None:
    with _LOCK:
        file.write(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        file.flush()
        os.fsync(file.fileno())


def percentiles(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    ordered = sorted(values)

    def pick(fraction: float) -> float:
        return ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))]

    return {
        "p50": round(statistics.median(ordered), 4),
        "p95": round(pick(0.95), 4),
        "p99": round(pick(0.99), 4),
        "max": round(ordered[-1], 4),
        "n": len(ordered),
    }


def phrase_metrics(phrase: GenrePhrase) -> dict[str, Any]:
    meter = phrase.meter
    notes = phrase.notes
    melody = sorted((n for n in notes if n.role == "melody"), key=lambda n: n.tick)
    counter = [n for n in notes if n.role == "counter"]
    by_role = Counter(n.role for n in notes)
    scale = set(phrase.key.scale.pitch_classes)
    pitched = [n for n in notes if n.role != "drums"]
    # Approximate: humanized onsets are snapped to the nearest 32nd before weighting.
    weak = sum(
        meter.accent_weight((round(n.tick / 120) * 120) % meter.bar_ticks) < 0.3 for n in pitched
    )
    run = longest = 1
    for a, b in zip(melody, melody[1:]):
        run = run + 1 if a.pitch == b.pitch else 1
        longest = max(longest, run)
    crossings = 0
    for note in counter:
        sounding = [m for m in melody if m.tick <= note.tick < m.tick + m.duration]
        crossings += bool(sounding and note.pitch > sounding[-1].pitch)
    return {
        "meter": meter.label,
        "grouping": meter.grouping_label,
        "subdivision": meter.subdivision,
        "quarter_bpm": phrase.quarter_bpm,
        "pulse_bpm": float(meter.pulse_bpm(phrase.quarter_bpm)),
        "mode": phrase.key.mode_name,
        "chords": [slot.chord.symbol for slot in phrase.slots],
        "chord_specs": Counter(slot.chord.spec for slot in phrase.slots),
        "extended_chords": sum(bool(slot.chord.extensions) for slot in phrase.slots),
        "slots": len(phrase.slots),
        "devices": Counter(d["device"] for d in phrase.reharmonization),
        "cadence": phrase.harmony_info.get("cadence"),
        "pedal": phrase.harmony_info.get("pedal_pc") is not None,
        "active_roles": list(phrase.formation.active_roles),
        "solo": phrase.formation.solo,
        "sparse": phrase.formation.sparse,
        "notes_by_role": dict(by_role),
        "programs": phrase.programs,
        "melody_distinct_pitches": len({n.pitch for n in melody}),
        "melody_range": (max(n.pitch for n in melody) - min(n.pitch for n in melody))
        if melody
        else 0,
        "melody_longest_same_pitch_run": longest if melody else 0,
        "chromatic_pitch_ratio": round(
            sum(n.pitch % 12 not in scale for n in pitched) / max(1, len(pitched)), 4
        ),
        "mean_duration_beats": round(statistics.fmean(n.duration / 960 for n in pitched), 4)
        if pitched
        else 0,
        "velocity_mean": round(statistics.fmean(n.velocity for n in notes), 2) if notes else 0,
        "velocity_stdev": round(statistics.pstdev([n.velocity for n in notes]), 2)
        if len(notes) > 1
        else 0,
        "weak_onset_ratio": round(weak / max(1, len(pitched)), 4),
        "swing": phrase.swing,
        "polyrhythm": None if phrase.polyrhythm is None else "%d:%d" % phrase.polyrhythm,
        "articulations": phrase.articulations,
        "counter_crossings": crossings,
        "discards": phrase.discards,
        "adjustments": phrase.adjustments,
        "line_stats": phrase.line_stats,
        "motif_transformation": phrase.melody_info.get("motif_transformation"),
        "timings_ms": {k: round(v * 1000, 3) for k, v in phrase.timings.items()},
        "candidates": phrase.candidates,
        "operations": phrase.operations,
    }


def compare(seeds: int, phrases: int, output: Path) -> dict[str, Any]:
    """Controlled fixture conditions: identical dimension sets for every genre."""
    levels = {"low": 0.15, "mid": 0.5, "high": 0.85}
    result: dict[str, Any] = {
        "record": "controlled_genre_comparison",
        "fixture_notice": "Dimensões fixas de teste controlado; NÃO são telemetria medida.",
        "seeds": seeds,
        "phrases_per_seed": phrases,
        "genres": {},
    }
    for name, profile in GENRES.items():
        per_level: dict[str, Any] = {}
        for label, level in levels.items():
            metrics = []
            for seed in range(seeds):
                rng = random.Random(seed)
                key = KeyContext(Note.parse("C"), profile.modes[0][0])
                meter = profile.meters[seed % len(profile.meters)][0]
                pulse = round(sum(profile.tempo_range) / 2)
                quarter = max(1, min(300, round(meter.quarter_bpm(pulse))))
                programs = {r.role: r.programs[0] for r in profile.roles if not r.percussion}
                state: dict[str, Any] = {}
                for index in range(phrases):
                    phrase = plan_genre_phrase(
                        genre=profile,
                        key=key,
                        meter=meter,
                        quarter_bpm=quarter,
                        measures=profile.phrase_measures[0],
                        dims={dim: level for dim in DIMENSIONS},
                        neutral=False,
                        programs=programs,
                        rng=rng,
                        humanize_seed=seed * 1_000_003 + index,
                        phrase_index=index,
                        previous_degrees=state.get("degrees", ()),
                        previous_motif=state.get("motif"),
                        previous_melody_pitch=state.get("melody"),
                        previous_bass_pitch=state.get("bass"),
                        previous_role_count=state.get("roles"),
                    )
                    state = {
                        "degrees": tuple(phrase.harmony_info.get("skeleton", ())),
                        "motif": phrase.motif,
                        "melody": phrase.last_melody_pitch,
                        "bass": phrase.last_bass_pitch,
                        "roles": len(phrase.formation.active_roles),
                    }
                    metrics.append(phrase_metrics(phrase))
            per_level[label] = aggregate(metrics)
        result["genres"][name] = per_level
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return result


def aggregate(metrics: list[dict[str, Any]]) -> dict[str, Any]:
    def total(key: str) -> dict[str, int]:
        counter: Counter[str] = Counter()
        for item in metrics:
            counter.update(item[key])
        return dict(counter.most_common())

    notes = Counter()
    for item in metrics:
        notes.update(item["notes_by_role"])
    all_notes = sum(notes.values())
    return {
        "phrases": len(metrics),
        "meters": dict(Counter(f"{m['meter']} ({m['grouping']})" for m in metrics)),
        "quarter_bpm": sorted({m["quarter_bpm"] for m in metrics}),
        "pulse_bpm": sorted({m["pulse_bpm"] for m in metrics}),
        "subdivision": dict(Counter(m["subdivision"] for m in metrics)),
        "modes": dict(Counter(m["mode"] for m in metrics)),
        "chord_specs": total("chord_specs"),
        "extended_chord_ratio": round(
            sum(m["extended_chords"] for m in metrics) / max(1, sum(m["slots"] for m in metrics)),
            4,
        ),
        "devices": total("devices"),
        "cadences": dict(Counter(m["cadence"] for m in metrics)),
        "pedal_phrases": sum(m["pedal"] for m in metrics),
        "formation_sizes": dict(Counter(len(m["active_roles"]) for m in metrics)),
        "solo_phrases": sum(m["solo"] for m in metrics),
        "sparse_phrases": sum(m["sparse"] for m in metrics),
        "notes_by_role": dict(notes.most_common()),
        "role_share": {k: round(v / max(1, all_notes), 4) for k, v in notes.most_common()},
        "melody_distinct_pitches_mean": round(
            statistics.fmean(m["melody_distinct_pitches"] for m in metrics), 2
        ),
        "melody_longest_run_max": max(m["melody_longest_same_pitch_run"] for m in metrics),
        "chromatic_pitch_ratio_mean": round(
            statistics.fmean(m["chromatic_pitch_ratio"] for m in metrics), 4
        ),
        "mean_duration_beats": round(
            statistics.fmean(m["mean_duration_beats"] for m in metrics), 3
        ),
        "velocity_mean": round(statistics.fmean(m["velocity_mean"] for m in metrics), 2),
        "velocity_stdev_mean": round(statistics.fmean(m["velocity_stdev"] for m in metrics), 2),
        "weak_onset_ratio_mean": round(statistics.fmean(m["weak_onset_ratio"] for m in metrics), 4),
        "swing": dict(Counter(m["swing"] for m in metrics)),
        "polyrhythm": dict(Counter(str(m["polyrhythm"]) for m in metrics)),
        "articulations": total("articulations"),
        "counter_crossings": sum(m["counter_crossings"] for m in metrics),
        "discards": total("discards"),
        "adjustments": total("adjustments"),
        "line_stats": total("line_stats"),
        "motif_transformations": dict(Counter(str(m["motif_transformation"]) for m in metrics)),
        "planning_total_ms": percentiles([m["timings_ms"]["total_seconds"] for m in metrics]),
        "planning_harmony_ms": percentiles(
            [
                m["timings_ms"]["harmony_skeleton_seconds"]
                + m["timings_ms"]["reharmonization_seconds"]
                for m in metrics
            ]
        ),
        "planning_rhythm_ms": percentiles([m["timings_ms"]["rhythm_seconds"] for m in metrics]),
        "planning_melody_ms": percentiles([m["timings_ms"]["melody_seconds"] for m in metrics]),
        "planning_orchestration_ms": percentiles(
            [
                m["timings_ms"]["orchestration_seconds"] + m["timings_ms"]["articulation_seconds"]
                for m in metrics
            ]
        ),
        "candidates": percentiles([m["candidates"] for m in metrics]),
        "operations": percentiles([m["operations"] for m in metrics]),
    }


def run_session(
    *,
    duration_seconds: float,
    interval_seconds: float,
    output: Path,
    seed: int,
    mode: str,
    genre: str,
) -> int:
    sampler = TelemetrySampler()
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(), composer_dimensions=frozenset(DIMENSIONS)
    )
    composer = GenreComposerEngine(
        MusicConfig(),
        CompositionConfig(mode="autonomous", seed=seed),
        GenreConfig(enabled=True, mode=mode, genre=genre),
    )
    sink = SilentSink()
    scheduler = MusicalScheduler(sink, composer.bpm)
    sequencer = CompositionSequencer(composer, scheduler)
    stop = threading.Event()
    failures: list[str] = []
    process = psutil.Process()
    process.cpu_percent(None)
    started = time.monotonic()
    output.parent.mkdir(parents=True, exist_ok=True)
    cpu_samples: list[float] = []
    rss_samples: list[int] = []
    with output.open("w", encoding="utf-8") as report:
        write_record(
            report,
            {
                "record": "session_start",
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "duration_target_seconds": duration_seconds,
                "seed": seed,
                "genre_mode": mode,
                "initial_genre": genre,
                "environment_scope": sampler.environment.scope.value,
                "telemetry_source": "real TelemetrySampler collectors on this host",
                "audio_backend": "silent counting sink; no native synthesis or device",
            },
        )
        sampler.start()

        def update_mapping() -> None:
            while not stop.wait(mapper.config.update_interval_seconds):
                try:
                    telemetry = sampler.get_snapshot()
                    composer.apply_mapping_snapshot(
                        mapper.process(
                            telemetry,
                            now_monotonic=max(time.monotonic(), telemetry.created_monotonic),
                        )
                    )
                except Exception as exc:
                    write_record(report, {"record": "mapping_error", "error": repr(exc)})

        mapping_thread = threading.Thread(target=update_mapping, name="p10-mapping")
        mapping_thread.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            telemetry = sampler.get_snapshot()
            snapshot = mapper.process(
                telemetry, now_monotonic=max(time.monotonic(), telemetry.created_monotonic)
            )
            if composer.apply_mapping_snapshot(snapshot) == "UPDATED":
                break
            time.sleep(0.1)
        composer.start()
        scheduler.start(threaded=True)

        def run_sequencer() -> None:
            try:
                sequencer.run(stop)
            except Exception as exc:
                failures.append(repr(exc))
                stop.set()

        sequencer_thread = threading.Thread(target=run_sequencer, name="p10-sequencer")
        sequencer_thread.start()
        checkpoint = 0
        try:
            while not stop.is_set() and time.monotonic() - started < duration_seconds:
                stop.wait(interval_seconds)
                checkpoint += 1
                cpu = process.cpu_percent(None)
                rss = process.memory_info().rss
                cpu_samples.append(cpu)
                rss_samples.append(rss)
                genre_state = composer.get_genre_snapshot()
                phrase = genre_state.get("phrase") or {}
                write_record(
                    report,
                    {
                        "record": "checkpoint",
                        "checkpoint": checkpoint,
                        "elapsed_seconds": round(time.monotonic() - started, 3),
                        "process_cpu_percent_one_core": cpu,
                        "rss_bytes": rss,
                        "threads": process.num_threads(),
                        "scheduler": asdict(scheduler.snapshot()),
                        "sequencer": asdict(sequencer.snapshot()),
                        "sink": {
                            "note_ons": sink.note_ons,
                            "note_offs": sink.note_offs,
                            "max_active": sink.maximum_active_notes,
                        },
                        "genre": genre_state["selected_genre"],
                        "mode": genre_state["mode"],
                        "phrase": {
                            k: phrase.get(k)
                            for k in (
                                "index",
                                "genre",
                                "key",
                                "meter",
                                "grouping",
                                "quarter_bpm",
                                "pulse_bpm",
                                "tempo_unit",
                                "polyrhythm",
                                "swing",
                                "progression",
                            )
                        },
                        "formation": phrase.get("formation"),
                        "dimensions_used": genre_state["dimensions_used"],
                        "telemetry_neutral": genre_state["telemetry_neutral"],
                        "notes_by_role": genre_state["notes_by_role"],
                        "totals": genre_state["totals"],
                        "planning": genre_state["planning"],
                        "pending_events": genre_state["pending_events"],
                        "failures": genre_state["failures"],
                        "planning_gaps": genre_state["planning_gaps"],
                        "recent_decision": genre_state["recent_decisions"][-1:]
                        if genre_state["recent_decisions"]
                        else [],
                    },
                )
        finally:
            final_state = composer.get_genre_snapshot()
            stop.set()
            sequencer_thread.join(timeout=10)
            mapping_thread.join(timeout=10)
            composer.stop()
            scheduler.stop()
            sampler.shutdown()
            scheduler_final = asdict(scheduler.snapshot())
            notes = final_state["notes_by_role"]
            total_notes = sum(notes.values())
            write_record(
                report,
                {
                    "record": "session_end",
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                    "target_reached": time.monotonic() - started >= duration_seconds,
                    "checkpoints": checkpoint,
                    "sequencer_failures": failures,
                    "cpu_percent_one_core": percentiles(cpu_samples),
                    "cpu_mean": round(statistics.fmean(cpu_samples), 3) if cpu_samples else None,
                    "rss_bytes": percentiles([float(v) for v in rss_samples]),
                    "rss_growth_bytes": (rss_samples[-1] - rss_samples[0])
                    if len(rss_samples) > 1
                    else 0,
                    "scheduler": scheduler_final,
                    "sink": {
                        "note_ons": sink.note_ons,
                        "note_offs": sink.note_offs,
                        "max_active": sink.maximum_active_notes,
                    },
                    "notes_by_role": notes,
                    "role_share": {k: round(v / max(1, total_notes), 4) for k, v in notes.items()},
                    "totals": final_state["totals"],
                    "planning": final_state["planning"],
                    "composer_pending_events_before_stop": final_state["pending_events"],
                    "scheduler_active_notes_after_stop": scheduler_final["active_notes"],
                    "failures": final_state["failures"],
                    "planning_gaps": final_state["planning_gaps"],
                },
            )
    return 0 if not failures else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    cmp = sub.add_parser("compare")
    cmp.add_argument("--seeds", type=int, default=6)
    cmp.add_argument("--phrases", type=int, default=4)
    cmp.add_argument("--output", type=Path, required=True)
    ses = sub.add_parser("session")
    ses.add_argument("--duration-seconds", type=float, default=1800)
    ses.add_argument("--interval-seconds", type=float, default=10)
    ses.add_argument("--output", type=Path, required=True)
    ses.add_argument("--seed", type=int, default=0)
    ses.add_argument("--mode", choices=("manual", "auto"), default="auto")
    ses.add_argument("--genre", default="lofi")
    args = parser.parse_args()
    if args.command == "compare":
        compare(args.seeds, args.phrases, args.output)
        return 0
    return run_session(
        duration_seconds=args.duration_seconds,
        interval_seconds=args.interval_seconds,
        output=args.output,
        seed=args.seed,
        mode=args.mode,
        genre=args.genre,
    )


if __name__ == "__main__":
    raise SystemExit(main())
