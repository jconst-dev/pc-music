"""Phase 12.1 scheduler probe: isolate dispatch lateness and dropped note-ons.

Runs the real long-form (or genre-only) composer, the real sequencer and
scheduler against the silent counting sink (no synthesizer, no device) and
records, per event, how much *headroom* the sequencer gave the scheduler
(deadline minus the instant the event was scheduled), the dispatch lateness,
every drop with its reason and the garbage-collector pauses observed in the
process. Telemetry is either the real sampler (``--telemetry real``) or absent
(``--telemetry none`` → the composer's explicit neutral fallback). Nothing is
simulated as telemetry.

Use ``--lookahead-ms`` to compare the original zero-lookahead sequencing with
scheduling ahead of the deadline.
"""

from __future__ import annotations

import argparse
import gc
import json
import statistics
import sys
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from phase10_benchmark import SilentSink  # noqa: E402

from hardware_pulse.config import (  # noqa: E402
    CompositionConfig,
    GenreConfig,
    LongFormConfig,
    MusicalMappingConfig,
    MusicConfig,
)
from hardware_pulse.music.genres import GenreComposerEngine  # noqa: E402
from hardware_pulse.music.longform import LongFormComposerEngine  # noqa: E402
from hardware_pulse.music.scheduler import MusicalScheduler  # noqa: E402
from hardware_pulse.music.sequencer import CompositionSequencer  # noqa: E402


def percentiles(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"n": 0, "p50": None, "p95": None, "p99": None, "max": None, "min": None}
    ordered = sorted(values)

    def pick(q: float) -> float:
        return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]

    return {
        "n": len(ordered),
        "min": round(ordered[0] * 1000, 3),
        "p50": round(pick(0.5) * 1000, 3),
        "p95": round(pick(0.95) * 1000, 3),
        "p99": round(pick(0.99) * 1000, 3),
        "max": round(ordered[-1] * 1000, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=5.0)
    parser.add_argument("--lookahead-ms", type=float, default=0.0)
    parser.add_argument("--telemetry", choices=("none", "real"), default="none")
    parser.add_argument("--engine", choices=("longform", "genre"), default="longform")
    parser.add_argument("--genre", default="lofi")
    parser.add_argument("--mode", default="manual")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--windows",
        type=float,
        default=0.0,
        help="investigação: amostras por janela (s) com CPU por thread, calibração, steal e GC",
    )
    parser.add_argument(
        "--memory-study",
        type=float,
        default=0.0,
        help="estudo de memória: amostra (s) com tracemalloc(1), mallinfo2 e estruturas",
    )
    parser.add_argument(
        "--container-scan-every",
        type=int,
        default=5,
        help="com --windows: varrer os maiores contêineres a cada N janelas (0 = nunca)",
    )
    args = parser.parse_args()

    if args.memory_study:
        import tracemalloc

        tracemalloc.start(1)
    gc_pauses: list[tuple[int, float]] = []
    lateness_marks: list[tuple[float, float]] = []
    gc_start = {"t": 0.0}

    def gc_callback(phase: str, info: dict) -> None:
        if phase == "start":
            gc_start["t"] = time.perf_counter()
        else:
            gc_pauses.append((info["generation"], time.perf_counter() - gc_start["t"]))

    gc.callbacks.append(gc_callback)

    if args.engine == "longform":
        composer = LongFormComposerEngine(
            MusicConfig(),
            CompositionConfig(mode="autonomous", seed=args.seed),
            GenreConfig(enabled=True, mode=args.mode, genre=args.genre),
            LongFormConfig(enabled=True, target_minutes=3),
            seed=args.seed,
        )
    else:
        composer = GenreComposerEngine(
            MusicConfig(),
            CompositionConfig(mode="autonomous", seed=args.seed),
            GenreConfig(enabled=True, mode=args.mode, genre=args.genre),
        )

    headroom: list[float] = []
    lateness: list[float] = []
    drops: Counter[str] = Counter()
    drop_samples: list[dict] = []

    def observe(kind, event, deadline, observed_at, _end, reason):
        if kind == "scheduled":
            headroom.append(deadline - observed_at)
        elif kind == "note_on":
            lateness.append(max(0.0, observed_at - deadline))
            if args.windows:
                lateness_marks.append((observed_at, max(0.0, observed_at - deadline)))
        elif kind == "dropped_note_on":
            drops[reason or "?"] += 1
            if len(drop_samples) < 50:
                drop_samples.append(
                    {
                        "reason": reason,
                        "role": event.role,
                        "duration_beats": event.duration_beats,
                        "lateness_ms": round((observed_at - deadline) * 1000, 3),
                    }
                )

    sink = SilentSink()
    scheduler = MusicalScheduler(sink, composer.bpm, event_observer=observe)
    options = {}
    if args.lookahead_ms:
        options["lookahead_seconds"] = args.lookahead_ms / 1000
    sequencer = CompositionSequencer(composer, scheduler, **options)

    stop = threading.Event()
    threads = []
    sampler = None
    if args.telemetry == "real":
        from hardware_pulse.telemetry.musical_mapping import (
            DIMENSIONS,
            MusicalTelemetryMapper,
        )
        from hardware_pulse.telemetry.sampler import TelemetrySampler

        sampler = TelemetrySampler()
        mapper = MusicalTelemetryMapper(
            MusicalMappingConfig(), composer_dimensions=frozenset(DIMENSIONS)
        )
        sampler.start()

        def update_mapping() -> None:
            while not stop.wait(mapper.config.update_interval_seconds):
                telemetry = sampler.get_snapshot()
                composer.apply_mapping_snapshot(
                    mapper.process(
                        telemetry, now_monotonic=max(time.monotonic(), telemetry.created_monotonic)
                    )
                )

        threads.append(threading.Thread(target=update_mapping, name="probe-mapping"))

    composer.start()
    scheduler.start(threaded=True)
    failures: list[str] = []

    def run_sequencer() -> None:
        try:
            sequencer.run(stop)
        except Exception as exc:  # pragma: no cover - reported
            failures.append(repr(exc))
            stop.set()

    threads.append(threading.Thread(target=run_sequencer, name="probe-sequencer"))
    for thread in threads:
        thread.start()
    import psutil

    process = psutil.Process()
    cpu_start = process.cpu_times()
    rss_series: list[tuple[float, float]] = []
    started = time.monotonic()
    windows: list[dict] = []
    memory_recorder = None
    memory_path = args.out.with_suffix(".memory.jsonl")
    if args.memory_study:
        from probe_windows import MemoryRecorder

        structures = {
            "scheduler_lateness_samples": lambda: len(scheduler._dispatch_lateness_samples),
            "scheduler_queue": lambda: scheduler.snapshot().pending_items,
        }
        if sampler is not None:
            structures["sampler_history"] = lambda: len(sampler._history)
            structures["mapper_series"] = lambda: len(mapper._histories)
            structures["mapper_points"] = lambda: sum(
                len(h) for h in list(mapper._histories.values())
            )
        memory_recorder = MemoryRecorder(process, structures, diff_every=6)
        memory_path.write_text("")
        next_memory = args.memory_study
    if args.windows:
        from probe_windows import WindowRecorder

        recorder = WindowRecorder(process, gc_pauses, lateness_marks, args.container_scan_every)
        interval = args.windows
    else:
        recorder = None
        interval = 10
    # Light sampling only (no gc.get_objects / tracemalloc during benchmarks).
    while not stop.wait(interval):
        rss_series.append((round(time.monotonic() - started, 1), process.memory_info().rss / 2**20))
        if recorder is not None:
            windows.append(recorder.sample(time.monotonic() - started))
            args.out.with_suffix(".windows.jsonl").write_text(
                "\n".join(json.dumps(w) for w in windows) + "\n"
            )
        if memory_recorder is not None and time.monotonic() - started >= next_memory:
            next_memory += args.memory_study
            with memory_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(memory_recorder.sample(time.monotonic() - started)) + "\n")
        if time.monotonic() - started >= args.minutes * 60:
            break
    cpu_end = process.cpu_times()
    stop.set()
    for thread in threads:
        thread.join(timeout=10)
    elapsed = time.monotonic() - started
    snap = scheduler.snapshot()
    scheduler.stop()
    composer.stop()
    if sampler is not None:
        sampler.shutdown()
    gc.callbacks.remove(gc_callback)

    planning = None
    if hasattr(composer, "get_longform_snapshot"):
        planning = composer.get_longform_snapshot()["engine"]["planning"].get("total_seconds")
    else:
        planning = composer.get_genre_snapshot()["planning"].get("total_seconds")
    result = {
        "args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()},
        "elapsed_s": round(elapsed, 1),
        "failures": failures,
        "note_ons": snap.note_ons,
        "note_offs": snap.note_offs,
        "late_note_ons_dropped": snap.late_note_ons_dropped,
        "drops_by_reason": dict(drops),
        "drop_samples": drop_samples[:20],
        "headroom_ms": percentiles(headroom),
        "headroom_negative": sum(1 for h in headroom if h < 0),
        "lateness_ms": percentiles(lateness),
        "gc_pauses_ms": {
            str(gen): percentiles([p for g, p in gc_pauses if g == gen]) for gen in (0, 1, 2)
        },
        "planning_total": planning,
        "cpu_percent_mean": round(
            100
            * ((cpu_end.user - cpu_start.user) + (cpu_end.system - cpu_start.system))
            / max(elapsed, 1e-9),
            2,
        ),
        "rss_mb": {
            "first": round(rss_series[0][1], 2) if rss_series else None,
            "last": round(rss_series[-1][1], 2) if rss_series else None,
            "max": round(max(v for _, v in rss_series), 2) if rss_series else None,
            "growth_after_2min": (
                round(rss_series[-1][1] - next(v for t, v in rss_series if t >= 120), 2)
                if rss_series and rss_series[-1][0] >= 120
                else None
            ),
        },
        "gc_collections": {str(g): sum(1 for gen, _ in gc_pauses if gen == g) for g in (0, 1, 2)},
        "gc_tracked_at_end": len(gc.get_objects()),
        "gc_thresholds": gc.get_threshold(),
        "headroom_mean_ms": round(statistics.fmean(headroom) * 1000, 3) if headroom else None,
        "windows": len(windows),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k != "drop_samples"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
