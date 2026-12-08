"""Phase 12.1 GC investigation: who keeps objects alive, who allocates, and
whether collector pauses line up with scheduler lateness.

Diagnostic tool (profiling on purpose; NOT for final benchmarks). Runs the same
pipeline as ``phase12_1_scheduler_probe.py`` (real long-form composer, real
sequencer/scheduler, silent sink, real telemetry sampler + mapper) and records:

- every collection (generation, start, duration, collected, uncollectable);
- every note-on (deadline, dispatch, lateness) to correlate with pauses;
- periodic gc counts, tracked-object totals, gc.get_stats, RSS and CPU;
- at the end: tracked objects by type and by defining module, and (with
  ``--tracemalloc``) the top allocation sites still alive plus the sites that
  grew the most between the first and last snapshot.
"""

from __future__ import annotations

import argparse
import gc
import json
import sys
import threading
import time
import tracemalloc
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import psutil  # noqa: E402
from phase10_benchmark import SilentSink  # noqa: E402

from hardware_pulse.config import (  # noqa: E402
    CompositionConfig,
    GenreConfig,
    LongFormConfig,
    MusicalMappingConfig,
    MusicConfig,
)
from hardware_pulse.music.longform import LongFormComposerEngine  # noqa: E402
from hardware_pulse.music.scheduler import MusicalScheduler  # noqa: E402
from hardware_pulse.music.sequencer import CompositionSequencer  # noqa: E402
from hardware_pulse.telemetry.musical_mapping import (  # noqa: E402
    DIMENSIONS,
    MusicalTelemetryMapper,
)
from hardware_pulse.telemetry.sampler import TelemetrySampler  # noqa: E402


def pct(values, q):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def summary_ms(values):
    return {
        "n": len(values),
        **{
            k: (None if pct(values, q) is None else round(pct(values, q) * 1000, 3))
            for k, q in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99), ("max", 1.0))
        },
    }


def census(limit=30):
    objects = gc.get_objects()
    by_type = Counter(type(o).__qualname__ for o in objects)
    by_module = Counter(getattr(type(o), "__module__", "?") for o in objects)
    project = Counter(
        f"{type(o).__module__}.{type(o).__qualname__}"
        for o in objects
        if getattr(type(o), "__module__", "").startswith("hardware_pulse")
    )
    total = len(objects)
    del objects
    return {
        "tracked_total": total,
        "by_type": by_type.most_common(limit),
        "by_module": by_module.most_common(limit),
        "project_types": project.most_common(limit),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=5.0)
    parser.add_argument("--lookahead-ms", type=float, default=60.0)
    parser.add_argument("--tracemalloc", action="store_true")
    parser.add_argument(
        "--baseline-after",
        type=float,
        default=0.0,
        help="minutos: tirar o snapshot base do tracemalloc depois do aquecimento",
    )
    parser.add_argument("--no-telemetry", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if args.tracemalloc:
        tracemalloc.start(8)

    collections: list[dict] = []
    gc_state = {"t": 0.0}

    def gc_cb(phase, info):
        if phase == "start":
            gc_state["t"] = time.perf_counter()
        else:
            end = time.perf_counter()
            collections.append(
                {
                    "gen": info["generation"],
                    "start": gc_state["t"],
                    "end": end,
                    "collected": info["collected"],
                    "uncollectable": info["uncollectable"],
                }
            )

    gc.callbacks.append(gc_cb)

    composer = LongFormComposerEngine(
        MusicConfig(),
        CompositionConfig(mode="autonomous", seed=0),
        GenreConfig(enabled=True, mode="auto", genre="lofi"),
        LongFormConfig(enabled=True, target_minutes=3),
        seed=0,
    )
    notes: list[tuple[float, float]] = []  # (dispatch perf_counter, lateness s)
    mono_to_perf = time.perf_counter() - time.monotonic()

    def observe(kind, event, deadline, observed_at, _end, reason):
        if kind == "note_on":
            notes.append((observed_at + mono_to_perf, max(0.0, observed_at - deadline)))

    scheduler = MusicalScheduler(SilentSink(), composer.bpm, event_observer=observe)
    sequencer = CompositionSequencer(
        composer, scheduler, lookahead_seconds=args.lookahead_ms / 1000
    )
    stop = threading.Event()
    threads = []
    sampler = None
    if not args.no_telemetry:
        sampler = TelemetrySampler()
        mapper = MusicalTelemetryMapper(
            MusicalMappingConfig(), composer_dimensions=frozenset(DIMENSIONS)
        )
        sampler.start()

        def update_mapping():
            while not stop.wait(mapper.config.update_interval_seconds):
                snap = sampler.get_snapshot()
                composer.apply_mapping_snapshot(
                    mapper.process(
                        snap, now_monotonic=max(time.monotonic(), snap.created_monotonic)
                    )
                )

        threads.append(threading.Thread(target=update_mapping))
    composer.start()
    scheduler.start(threaded=True)
    threads.append(threading.Thread(target=sequencer.run, args=(stop,)))
    for thread in threads:
        thread.start()

    process = psutil.Process()
    process.cpu_percent(None)
    first_trace = tracemalloc.take_snapshot() if args.tracemalloc else None
    timeline = []
    started = time.monotonic()
    first_census = None
    baseline_taken = False
    while not stop.wait(30):
        elapsed = time.monotonic() - started
        # Census pauses the process; it is excluded from the lateness stats below
        # by recording its window.
        c0 = time.perf_counter()
        entry = {
            "t": round(elapsed, 1),
            "gc_count": gc.get_count(),
            "tracked": len(gc.get_objects()),
            "tracked_gen2": len(gc.get_objects(2)),
            "rss_mb": round(process.memory_info().rss / 2**20, 2),
            "cpu_percent": process.cpu_percent(None),
            "stats": gc.get_stats(),
        }
        entry["census_window"] = (c0, time.perf_counter())
        timeline.append(entry)
        if (
            args.tracemalloc
            and args.baseline_after
            and not baseline_taken
            and elapsed >= args.baseline_after * 60
        ):
            first_trace = tracemalloc.take_snapshot()
            baseline_taken = True
        if first_census is None and elapsed > 50:
            first_census = census()
        if elapsed >= args.minutes * 60:
            break
    final_census = census(40)
    trace = None
    if args.tracemalloc:
        last = tracemalloc.take_snapshot()
        trace = {
            "alive_top": [str(s) for s in last.statistics("lineno")[:25]],
            "growth_top": [str(s) for s in last.compare_to(first_trace, "lineno")[:25]],
            "traced_current_peak_mb": [
                round(v / 2**20, 2) for v in tracemalloc.get_traced_memory()
            ],
        }
    stop.set()
    for thread in threads:
        thread.join(timeout=10)
    scheduler.stop()
    composer.stop()
    if sampler is not None:
        sampler.shutdown()
    gc.callbacks.remove(gc_cb)

    census_windows = [e.pop("census_window") for e in timeline]

    def in_windows(t, windows, pad=0.0):
        return any(a - pad <= t <= b + pad for a, b in windows)

    pause_windows = {
        g: [(c["start"], c["end"]) for c in collections if c["gen"] == g] for g in (0, 1, 2)
    }
    usable = [(t, late) for t, late in notes if not in_windows(t, census_windows, 0.5)]
    late = [(t, x) for t, x in usable if x > 0.010]
    correlation = {}
    for g in (0, 1, 2):
        # A note dispatched within 5 ms after a pause ended was delayed by it.
        hits = [x for t, x in late if in_windows(t, [(a, b + 0.005) for a, b in pause_windows[g]])]
        correlation[f"gen{g}"] = {"late_notes_overlapping": len(hits)}
    correlation["late_over_10ms"] = len(late)
    correlation["late_unexplained_by_gc"] = sum(
        1
        for t, _ in late
        if not any(in_windows(t, [(a, b + 0.005) for a, b in pause_windows[g]]) for g in (0, 1, 2))
    )
    result = {
        "args": {k: str(v) for k, v in vars(args).items()},
        "collections_by_gen": {
            str(g): {
                **summary_ms([c["end"] - c["start"] for c in collections if c["gen"] == g]),
                "collected_total": sum(c["collected"] for c in collections if c["gen"] == g),
            }
            for g in (0, 1, 2)
        },
        "gen2_events": [
            {"dur_ms": round((c["end"] - c["start"]) * 1000, 2), "collected": c["collected"]}
            for c in collections
            if c["gen"] == 2
        ],
        "note_lateness": summary_ms([x for _, x in usable]),
        "correlation": correlation,
        "timeline": timeline,
        "first_census": first_census,
        "final_census": final_census,
        "tracemalloc": trace,
        "thresholds": gc.get_threshold(),
    }
    args.out.write_text(json.dumps(result, indent=1, default=str))
    print(
        json.dumps(
            {k: result[k] for k in ("collections_by_gen", "note_lateness", "correlation")}, indent=1
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
