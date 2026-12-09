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
import sys
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from bounded_stats import LogHistogram, TopK  # noqa: E402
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


class PcmCallbackSim:
    """Phase 13 benchmark: a 48 kHz / 1024-frame device callback stand-in.

    Offers float32 stereo blocks to attached recorders at the real block rate
    and times ``offer`` (the only recording work done on the audio callback).
    """

    def __init__(self, sample_rate: int = 48_000, frames: int = 1024) -> None:
        import numpy as np

        self.sample_rate = sample_rate
        self.frames = frames
        self.recorders: list = []
        t = np.arange(frames) / sample_rate
        tone = (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        self.block = np.stack([tone, tone], axis=1).tobytes()
        self.offer_hist = LogHistogram()

    def pcm_stream_format(self):
        return {"sample_rate": self.sample_rate, "channels": 2}

    def attach_recorder(self, recorder) -> bool:
        self.recorders = [*self.recorders, recorder]
        return True

    def detach_recorder(self, recorder) -> None:
        self.recorders = [r for r in self.recorders if r is not recorder]

    def run(self, stop: threading.Event) -> None:
        period = self.frames / self.sample_rate
        deadline = time.monotonic()
        while not stop.is_set():
            deadline += period
            for recorder in self.recorders:
                t0 = time.perf_counter_ns()
                recorder.offer(self.block, self.frames)
                self.offer_hist.add((time.perf_counter_ns() - t0) / 1e9)
            delay = deadline - time.monotonic()
            if delay > 0:
                time.sleep(delay)

    def offer_stats(self) -> dict:
        """Microseconds; bounded histogram (0.5 % relative resolution)."""
        return self.offer_hist.summary(scale=1e6, digits=2)


def correlate(worst_lateness, gc_pauses, origin: float) -> list[dict]:
    """For each of the worst dispatch delays, the GC pauses overlapping
    [deadline, observed_at] (the window in which the dispatch was held up)."""
    rows = []
    for late, (deadline, observed, role) in worst_lateness[:20]:
        overlapping = [
            {
                "gen": c[2],
                "ms": round(d * 1000, 3),
                "start_offset_ms": round((c[0] - deadline) * 1000, 3),
            }
            for d, c in gc_pauses
            if c[0] <= observed and c[1] >= deadline
        ]
        rows.append(
            {
                "late_ms": round(late * 1000, 3),
                "t_s": round(deadline - origin, 3),
                "role": role,
                "gc_overlap": overlapping,
            }
        )
    return rows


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
    parser.add_argument(
        "--record",
        type=Path,
        default=None,
        help="Fase 13: gravar a sessão inteira (diário de eventos) nesta biblioteca",
    )
    parser.add_argument(
        "--pcm-record",
        action="store_true",
        help="Fase 13: com --record, alimentar o gravador WAV por um callback simulado 48k/1024",
    )
    parser.add_argument(
        "--gc-census",
        action="store_true",
        help="diagnóstico: contar objetos rastreados por tipo no início das coletas gen2 "
        "(distorce o desempenho; não usar como referência)",
    )
    args = parser.parse_args()

    if args.memory_study:
        import tracemalloc

        tracemalloc.start(1)
    # Lists only for --windows (WindowRecorder consumes them); otherwise bounded.
    gc_pauses: list[tuple[int, float]] = []
    lateness_marks: list[tuple[float, float]] = []
    gc_start = {"t": 0.0, "mono": 0.0}
    gc_hist = {gen: LogHistogram() for gen in (0, 1, 2)}
    gc_top = TopK(256)  # longest pauses with (start, end) monotonic and generation
    gc_census: list[dict] = []

    def gc_callback(phase: str, info: dict) -> None:
        if phase == "start":
            gc_start["t"] = time.perf_counter()
            gc_start["mono"] = time.monotonic()
            if args.gc_census and info["generation"] == 2 and len(gc_census) < 20:
                # Diagnostic mode only: what a full collection has to traverse.
                types = Counter(type(o).__name__ for o in gc.get_objects())
                gc_census.append(
                    {
                        "at": round(time.monotonic(), 3),
                        "tracked": sum(types.values()),
                        "top": types.most_common(12),
                    }
                )
                gc_start["t"] = time.perf_counter()
                gc_start["mono"] = time.monotonic()
        else:
            duration = time.perf_counter() - gc_start["t"]
            generation = info["generation"]
            gc_hist[generation].add(duration)
            gc_top.add(
                duration,
                (gc_start["mono"], gc_start["mono"] + duration, generation, info.get("collected")),
            )
            if args.windows:
                gc_pauses.append((generation, duration))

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

    headroom = LogHistogram()
    lateness = LogHistogram()
    lateness_top = TopK(64)
    drops: Counter[str] = Counter()
    drop_samples: list[dict] = []

    def observe(kind, event, deadline, observed_at, _end, reason):
        if kind == "scheduled":
            headroom.add(deadline - observed_at)
        elif kind == "note_on":
            late = max(0.0, observed_at - deadline)
            lateness.add(late)
            lateness_top.add(late, (deadline, observed_at, event.role))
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
    manager = None
    scheduler_observer = observe
    if args.record is not None:
        from hardware_pulse.recording.library import RecordingLibrary
        from hardware_pulse.recording.manager import RecordingManager

        pcm_audio = PcmCallbackSim() if args.pcm_record else None
        manager = RecordingManager(
            RecordingLibrary(args.record, min_free_mb=256), audio=pcm_audio, composer=composer
        )

        def scheduler_observer(*a, **k):
            observe(*a, **k)
            manager.observe_scheduler(*a, **k)

    scheduler = MusicalScheduler(sink, composer.bpm, event_observer=scheduler_observer)
    options = {}
    if args.lookahead_ms:
        options["lookahead_seconds"] = args.lookahead_ms / 1000
    if manager is not None:
        manager.scheduler = scheduler
        options["event_observer"] = manager.observe_step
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

    failures: list[str] = []
    if manager is not None:
        # Before the scheduler clock starts: starting the recording between
        # scheduler.start() and the sequencer thread delayed the first step by
        # the start() duration (~20 ms of file creation/fsync), a probe-ordering
        # artifact, not a scheduler stall (start() holds the GIL < 2 ms).
        manager.start(title=f"probe {args.engine} {args.genre} {args.seed}", audio=args.pcm_record)
    composer.start()
    scheduler.start(threaded=True)
    if manager is not None:
        if args.pcm_record:
            threads.append(
                threading.Thread(target=pcm_audio.run, args=(stop,), name="probe-pcm-callback")
            )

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
    started_mono = started
    windows: list[dict] = []
    memory_recorder = None
    memory_path = args.out.with_suffix(".memory.jsonl")
    if args.memory_study:
        from probe_windows import MemoryRecorder

        structures = {
            "scheduler_lateness_samples": lambda: len(scheduler._dispatch_lateness_samples),
            "scheduler_queue": lambda: scheduler.snapshot().pending_items,
            "probe_gc_top": lambda: len(gc_top._heap),
            "probe_histogram_bins": lambda: len(lateness.bins) + len(headroom.bins),
        }
        if manager is not None:
            structures["journal_pending"] = lambda: (
                len(manager._journal._pending) if manager._journal else 0
            )
            structures["journal_live_ids"] = lambda: (
                len(manager._journal._ids) if manager._journal else 0
            )
            if args.pcm_record:
                structures["pcm_queue_blocks"] = lambda: sum(
                    len(r._queue) for r in pcm_audio.recorders
                )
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
    recording = None
    if manager is not None:
        stop_started = time.perf_counter()
        manifest = manager.stop()["recording"]
        stop_ms = (time.perf_counter() - stop_started) * 1000
        rec_dir = manager.library.recording_dir(manifest["id"])
        export_started = time.perf_counter()
        from hardware_pulse.recording.midi_export import export_midi

        model = manager.load_model(manifest["id"])
        midi_bytes, midi_report = export_midi(model)
        export_s = time.perf_counter() - export_started
        recording = {
            "id": manifest["id"],
            "state": manifest["state"],
            "counters": manifest["counters"],
            "issues": manifest["issues"],
            "audio": manifest["audio"],
            "journal_bytes": (rec_dir / "events.jsonl").stat().st_size,
            "stop_ms": round(stop_ms, 1),
            "model_counts": model.counts(),
            "midi_bytes": len(midi_bytes),
            "midi_export_seconds": round(export_s, 2),
            "midi_notes": midi_report.notes_written,
            "pcm_offer_us": pcm_audio.offer_stats() if args.pcm_record else None,
        }
        if args.pcm_record and manifest["audio"]:
            from hardware_pulse.recording.wavio import inspect_wav

            info = inspect_wav(rec_dir / "audio.wav")
            keys = ("consistent", "frames", "seconds", "bits")
            recording["wav_check"] = {k: info[k] for k in keys}
        manager.shutdown()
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
        "headroom_ms": headroom.summary(),
        "headroom_negative": headroom.negative,
        "lateness_ms": lateness.summary(),
        "lateness_worst": correlate(lateness_top.items(), gc_top.items(), started_mono),
        "gc_pauses_ms": {str(gen): gc_hist[gen].summary() for gen in (0, 1, 2)},
        "gc_longest": [
            {
                "ms": round(d * 1000, 3),
                "gen": c[2],
                "collected": c[3],
                "t_s": round(c[0] - started_mono, 3),
            }
            for d, c in gc_top.items()[:15]
        ],
        "gc_census": gc_census,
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
        "gc_collections": {str(g): gc_hist[g].n for g in (0, 1, 2)},
        "gc_tracked_at_end": len(gc.get_objects()),
        "gc_thresholds": gc.get_threshold(),
        "headroom_mean_ms": headroom.summary()["mean"],
        "windows": len(windows),
        "recording": recording,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k != "drop_samples"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
