#!/usr/bin/env python3
"""Phase 11 measurements: objective long-form evaluation and real-telemetry sessions.

``evaluate`` plans complete compositions offline for several seeds and every
genre. Dimensions are either *absent* (explicit neutral fallback) or an
*explicitly labelled fixture schedule* (controlled test condition, never
presented as telemetry). It reports structural metrics: forms, sections,
themes, transformations, return similarity, modulations, meters, tempo,
instrumentation, counterpoint, tension, transitions, discards and timings.

``session`` runs the real collectors, mapper, long-form composer, sequencer
and scheduler against the Phase 9 silent counting sink (no synthesizer, no
audio device) and writes recoverable JSONL checkpoints (fsynced per line).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import threading
import time
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from hardware_pulse.config import (
    CompositionConfig,
    GenreConfig,
    LongFormConfig,
    MusicalMappingConfig,
    MusicConfig,
)
from hardware_pulse.music.genres.profiles import GENRES
from hardware_pulse.music.longform.engine import LongFormComposerEngine
from hardware_pulse.music.scheduler import MusicalScheduler
from hardware_pulse.music.sequencer import CompositionSequencer
from hardware_pulse.telemetry.musical_mapping import DIMENSIONS, MusicalTelemetryMapper
from hardware_pulse.telemetry.sampler import TelemetrySampler

_SPEC = importlib.util.spec_from_file_location(
    "phase10_benchmark", Path(__file__).with_name("phase10_benchmark.py")
)
_PHASE10 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_PHASE10)
SilentSink = _PHASE10.SilentSink
write_record = _PHASE10.write_record
percentiles = _PHASE10.percentiles

# Labelled fixture schedule (test condition only): calm → busy → calm.
FIXTURE_SCHEDULE = (
    {
        "energy": 0.25,
        "tension": 0.25,
        "texture_density": 0.3,
        "dynamics": 0.3,
        "melodic_activity": 0.4,
        "harmonic_complexity": 0.4,
    },
    {
        "energy": 0.85,
        "tension": 0.8,
        "texture_density": 0.85,
        "dynamics": 0.85,
        "melodic_activity": 0.75,
        "harmonic_complexity": 0.7,
    },
)


def _engine(genre: str, seed: int, minutes: float) -> LongFormComposerEngine:
    return LongFormComposerEngine(
        MusicConfig(),
        CompositionConfig(mode="autonomous", seed=seed),
        GenreConfig(enabled=True, genre=genre),
        LongFormConfig(enabled=True, target_minutes=minutes),
        seed=seed,
    )


def _melody_bar_repeats(phrase) -> float:
    bars: dict[int, tuple] = {}
    for note in sorted((n for n in phrase.notes if n.role == "melody"), key=lambda n: n.tick):
        bar, inside = divmod(note.tick, phrase.meter.bar_ticks)
        bars.setdefault(bar, ())
        bars[bar] += ((inside, note.pitch),)
    cells = [cell for cell in bars.values() if cell]
    if len(cells) < 2:
        return 0.0
    return sum(a == b for a, b in zip(cells, cells[1:])) / (len(cells) - 1)


def evaluate_run(
    genre: str, seed: int, phrases: int, minutes: float, condition: str, change_to: str | None
) -> dict[str, Any]:
    engine = _engine(genre, seed, minutes)
    bar_seconds: list[float] = []
    role_notes: Counter[str] = Counter()
    chords_per_phrase: list[int] = []
    repeats: list[float] = []
    motions: Counter[str] = Counter()
    keys: Counter[str] = Counter()
    meters: Counter[str] = Counter()
    bpms: list[int] = []
    started = time.perf_counter()
    for index in range(phrases):
        if condition == "fixture":
            dims = dict(FIXTURE_SCHEDULE[(index // 8) % 2])
            # Labelled fixture injection for this controlled run only.
            engine._dims_locked = lambda dims=dims: (dict(dims), False)
        if change_to and index == phrases // 2:
            engine.set_genre_mode("manual", genre=change_to)
        engine._plan_one()
        planned = engine._phrases[-1]
        phrase = planned.phrase
        role_notes.update(n.role for n in phrase.notes)
        chords_per_phrase.append(len({s.chord.symbol for s in phrase.slots}))
        repeats.append(_melody_bar_repeats(phrase))
        for name, value in phrase.line_stats.items():
            if name.startswith("counter_motion_"):
                motions[name.removeprefix("counter_motion_")] += value
        keys[f"{phrase.key.tonic.name} {phrase.key.mode_name}"] += 1
        meters[phrase.meter.label] += 1
        bpms.extend(phrase.tempo_curve)
        for bpm in phrase.tempo_curve or (phrase.quarter_bpm,):
            bar_seconds.append(phrase.meter.bar_ticks / 960 * 60 / bpm)
    elapsed = time.perf_counter() - started
    director = engine.director
    sims = list(director.similarity_log)
    returns = [
        s["realized_vs_theme"] for s in sims if s["section"] in {"recapitulation", "resolution"}
    ]
    developed = [
        s["realized_vs_theme"]
        for s in sims
        if s["section"] in {"development", "variation", "climax"}
    ]
    tension = list(director.tension_log)
    structural = [t["structural"] for t in tension]
    local = [t["local"] for t in tension]
    correlation = None
    if len(tension) > 3 and statistics.pstdev(structural) > 0 and statistics.pstdev(local) > 0:
        correlation = round(statistics.correlation(structural, local), 3)
    total_notes = sum(role_notes.values())
    timings = {
        name: percentiles([v * 1000 for v in values]) for name, values in engine._timings.items()
    }
    timings.update(
        {
            f"director:{name}": percentiles([v * 1000 for v in values])
            for name, values in director.timings.items()
        }
    )
    metrics = director.metrics
    return {
        "genre": genre,
        "seed": seed,
        "condition": condition,
        "genre_change": change_to,
        "phrases": phrases,
        "music_seconds": round(sum(bar_seconds), 1),
        "wall_seconds": round(elapsed, 3),
        "compositions_started": director.compositions_started,
        "compositions_completed": director.compositions_completed,
        "forms": [c["form"] for c in director.compositions_log]
        + ([director.identity.form.kind.value] if director.state != "CONCLUDED" else []),
        "sections": [(s["kind"], s["phrases"]) for s in director.sections_log],
        "main_theme": list(director.identity.main_theme.intervals),
        "theme_uses": {e.label: e.uses for e in director.memory.entries.values()},
        "transformations": {
            k.removeprefix("transform_"): v
            for k, v in metrics.items()
            if k.startswith("transform_")
        },
        "return_similarity": percentiles(returns),
        "development_similarity": percentiles(developed),
        "returns_recognizable": f"{metrics['returns_recognizable']}/{metrics['returns_checked']}",
        "distinct_chords_per_phrase": round(statistics.fmean(chords_per_phrase), 2),
        "modulations": {k: v for k, v in metrics.items() if k.startswith("modulation")},
        "key_regions": dict(keys),
        "cadences": {
            k.removeprefix("cadence_"): v for k, v in metrics.items() if k.startswith("cadence_")
        },
        "meters": dict(meters),
        "meter_changes": metrics["meter_changes"],
        "tempo": {
            "min": min(bpms) if bpms else None,
            "max": max(bpms) if bpms else None,
            "changes": metrics["tempo_changes"],
        },
        "role_share": {k: round(v / max(1, total_notes), 4) for k, v in role_notes.items()},
        "counter_motion": dict(motions),
        "imitation_notes": sum(
            p.phrase.line_stats.get("imitation_notes", 0) for p in engine._phrases
        ),
        "melody_literal_bar_repeat_mean": round(statistics.fmean(repeats), 3),
        "tension_structural_vs_local_correlation": correlation,
        "tension_local_range": [round(min(local), 3), round(max(local), 3)] if local else None,
        "adaptations": {
            "persistent": metrics["persistent_adaptations"],
            "structural": metrics["structural_adaptations"],
        },
        "transitions": list(director.transitions)
        + ([director.transition.summary()] if director.transition else []),
        "discards": {k: v for k, v in engine._totals.items() if k.startswith("discard_")},
        "failures": engine._failures,
        "limits_hit": dict(director.limits_hit),
        "theme_memory_size": len(director.memory),
        "timings_ms": timings,
    }


def evaluate(seeds: int, phrases: int, minutes: float, output: Path) -> dict[str, Any]:
    output.parent.mkdir(parents=True, exist_ok=True)
    runs = []
    with output.open("w", encoding="utf-8") as report:
        write_record(
            report,
            {
                "record": "evaluate_start",
                "seeds": seeds,
                "phrases": phrases,
                "target_minutes": minutes,
                "note": "condições controladas: sem telemetria (neutro) ou "
                "fixture rotulada; não é sessão operacional",
            },
        )
        for genre in GENRES:
            for seed in range(seeds):
                condition = "fixture" if seed % 2 else "neutral"
                change = None
                if seed == seeds - 1:
                    change = "metal" if genre != "metal" else "ambient"
                run = evaluate_run(genre, seed, phrases, minutes, condition, change)
                runs.append(run)
                write_record(report, {"record": "run", **run})
        summary = summarize(runs)
        write_record(report, {"record": "summary", **summary})
    return summary


def summarize(runs: list[dict[str, Any]]) -> dict[str, Any]:
    forms = Counter(form for run in runs for form in run["forms"])
    sections = Counter(kind for run in runs for kind, _ in run["sections"])
    returns = [run["return_similarity"].get("p50") for run in runs if run["return_similarity"]]
    stage_p95 = {}
    for name in (
        "total_seconds",
        "director:director_seconds",
        "director:structural_planning_seconds",
        "director:section_planning_seconds",
        "director:thematic_development_seconds",
        "orchestration_seconds",
    ):
        values = [run["timings_ms"][name]["p95"] for run in runs if name in run["timings_ms"]]
        maxima = [run["timings_ms"][name]["max"] for run in runs if name in run["timings_ms"]]
        if values:
            stage_p95[name] = {
                "p95_of_runs_max": round(max(values), 3),
                "max": round(max(maxima), 3),
            }
    return {
        "runs": len(runs),
        "forms": dict(forms),
        "section_kinds": dict(sections),
        "compositions_completed": sum(run["compositions_completed"] for run in runs),
        "compositions_started": sum(run["compositions_started"] for run in runs),
        "return_similarity_median_of_runs": round(statistics.median(returns), 3)
        if returns
        else None,
        "modulation_runs": sum(bool(run["modulations"]) for run in runs),
        "meter_change_runs": sum(run["meter_changes"] > 0 for run in runs),
        "melody_share_max": max(run["role_share"].get("melody", 0) for run in runs),
        "failures": sum(run["failures"] for run in runs),
        "stage_timings_ms": stage_p95,
    }


def run_session(
    *,
    duration_seconds: float,
    interval_seconds: float,
    output: Path,
    seed: int,
    mode: str,
    genre: str,
    minutes: float,
) -> int:
    sampler = TelemetrySampler()
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(), composer_dimensions=frozenset(DIMENSIONS)
    )
    composer = LongFormComposerEngine(
        MusicConfig(),
        CompositionConfig(mode="autonomous", seed=seed),
        GenreConfig(enabled=True, mode=mode, genre=genre),
        LongFormConfig(enabled=True, target_minutes=minutes),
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
    queue_samples: list[int] = []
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
                "target_minutes_per_composition": minutes,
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

        mapping_thread = threading.Thread(target=update_mapping, name="p11-mapping")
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

        sequencer_thread = threading.Thread(target=run_sequencer, name="p11-sequencer")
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
                state = composer.get_longform_snapshot()
                queue_samples.append(state["engine"]["pending_events"])
                identity = state["identity"] or {}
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
                        "composition": identity.get("composition_id"),
                        "genre": identity.get("genre"),
                        "form": identity.get("form"),
                        "section": state["section"],
                        "progress": state["progress"],
                        "playing": state["playing"],
                        "in_rest": state["in_rest"],
                        "tension": {k: state["tension"][k] for k in ("local", "structural")},
                        "modulation": state["modulation"],
                        "compositions": {
                            k: state["compositions"][k] for k in ("started", "completed")
                        },
                        "metrics": state["metrics"],
                        "telemetry_level": (state["last_phrase"] or {}).get("telemetry_level"),
                        "telemetry_neutral": (state["last_phrase"] or {}).get("telemetry_neutral"),
                        "fallbacks": state["fallbacks"],
                        "limits_hit": state["limits_hit"],
                        "engine": state["engine"],
                        "theme_memory_size": state["themes"]["size"],
                    },
                )
        finally:
            final = composer.get_longform_snapshot()
            genre_final = composer.get_genre_snapshot()
            stop.set()
            sequencer_thread.join(timeout=10)
            mapping_thread.join(timeout=10)
            composer.stop()
            scheduler.stop()
            sampler.shutdown()
            scheduler_final = asdict(scheduler.snapshot())
            notes = genre_final["notes_by_role"]
            total = sum(notes.values())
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
                    "rss_growth_second_half_bytes": (
                        rss_samples[-1] - rss_samples[len(rss_samples) // 2]
                    )
                    if len(rss_samples) > 3
                    else 0,
                    "pending_events": percentiles([float(v) for v in queue_samples]),
                    "scheduler": scheduler_final,
                    "sink": {
                        "note_ons": sink.note_ons,
                        "note_offs": sink.note_offs,
                        "max_active": sink.maximum_active_notes,
                    },
                    "notes_by_role": notes,
                    "role_share": {k: round(v / max(1, total), 4) for k, v in notes.items()},
                    "totals": genre_final["totals"],
                    "planning": final["engine"]["planning"],
                    "director_planning": final["engine"]["director_planning"],
                    "compositions": final["compositions"],
                    "sections_log": final["sections_log"],
                    "metrics": final["metrics"],
                    "fallbacks": final["fallbacks"],
                    "limits_hit": final["limits_hit"],
                    "adaptive_decisions": final["adaptive_decisions"],
                    "thematic_similarity": final["thematic_similarity"],
                    "failures": final["engine"]["failures"],
                    "planning_gaps": final["engine"]["planning_gaps"],
                    "scheduler_active_notes_after_stop": scheduler_final["active_notes"],
                },
            )
    return 0 if not failures else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    ev = sub.add_parser("evaluate")
    ev.add_argument("--seeds", type=int, default=4)
    ev.add_argument("--phrases", type=int, default=48)
    ev.add_argument("--minutes", type=float, default=3.0)
    ev.add_argument("--output", type=Path, required=True)
    ses = sub.add_parser("session")
    ses.add_argument("--duration-seconds", type=float, default=1800)
    ses.add_argument("--interval-seconds", type=float, default=10)
    ses.add_argument("--output", type=Path, required=True)
    ses.add_argument("--seed", type=int, default=0)
    ses.add_argument("--mode", choices=("manual", "auto"), default="auto")
    ses.add_argument("--genre", default="lofi")
    ses.add_argument("--minutes", type=float, default=6.0)
    args = parser.parse_args()
    if args.command == "evaluate":
        summary = evaluate(args.seeds, args.phrases, args.minutes, args.output)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    return run_session(
        duration_seconds=args.duration_seconds,
        interval_seconds=args.interval_seconds,
        output=args.output,
        seed=args.seed,
        mode=args.mode,
        genre=args.genre,
        minutes=args.minutes,
    )


if __name__ == "__main__":
    raise SystemExit(main())
