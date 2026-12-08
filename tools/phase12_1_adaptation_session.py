"""Phase 12.1.7: record real telemetry → mapping → composition decisions over time.

Runs the real sampler, mapper and long-form composer (silent sink, no audio
device) and appends one JSON line every ``--interval`` seconds with:

- the current activity label, read from ``--label-file`` (written by whoever
  performs the real activity: e.g. ``echo compilacao > label``) — the tool
  never generates load itself;
- per dimension: value, status, confidence, quality, age, sources;
- per selected metric: current value and the four horizons (immediate, short,
  medium, long) with sample counts and means;
- composition: phrase/section/composition boundaries, genre, key, tempo,
  formation size, tension and the dimensions the composer consumed.

Lines are flushed one by one (the file survives interruption). The analysis
(``--analyze``) compares each labelled phase with the preceding rest phase and
reports what changed — or that nothing changed (not observed).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

METRICS = (
    "cpu.utilization.total_percent",
    "memory.used_percent",
    "network.receive_bytes_per_second",
    "storage.read_bytes_per_second",
    "storage.write_bytes_per_second",
)


def record(args) -> int:
    from phase10_benchmark import SilentSink

    from hardware_pulse.config import (
        CompositionConfig,
        GenreConfig,
        LongFormConfig,
        MusicalMappingConfig,
        MusicConfig,
    )
    from hardware_pulse.music.longform import LongFormComposerEngine
    from hardware_pulse.music.scheduler import MusicalScheduler
    from hardware_pulse.music.sequencer import CompositionSequencer
    from hardware_pulse.telemetry.musical_mapping import DIMENSIONS, MusicalTelemetryMapper
    from hardware_pulse.telemetry.sampler import TelemetrySampler

    composer = LongFormComposerEngine(
        MusicConfig(),
        CompositionConfig(mode="autonomous", seed=args.seed),
        GenreConfig(enabled=True, mode="auto", genre="lofi"),
        LongFormConfig(enabled=True, target_minutes=args.composition_minutes),
        seed=args.seed,
    )
    scheduler = MusicalScheduler(SilentSink(), composer.bpm)
    sequencer = CompositionSequencer(composer, scheduler, lookahead_seconds=0.06)
    sampler = TelemetrySampler()
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(), composer_dimensions=frozenset(DIMENSIONS)
    )
    stop = threading.Event()
    latest = {"mapping": None}

    def update_mapping() -> None:
        while not stop.wait(mapper.config.update_interval_seconds):
            snap = sampler.get_snapshot()
            mapping = mapper.process(
                snap, now_monotonic=max(time.monotonic(), snap.created_monotonic)
            )
            latest["mapping"] = mapping
            composer.apply_mapping_snapshot(mapping)

    sampler.start()
    composer.start()
    scheduler.start(threaded=True)
    threads = [
        threading.Thread(target=update_mapping, name="mapping"),
        threading.Thread(target=sequencer.run, args=(stop,), name="sequencer"),
    ]
    for thread in threads:
        thread.start()
    started = time.monotonic()
    with args.out.open("a", encoding="utf-8") as output:
        try:
            while not stop.wait(args.interval):
                now = time.monotonic()
                label = (
                    args.label_file.read_text(encoding="utf-8").strip()
                    if args.label_file and args.label_file.exists()
                    else "sem_rotulo"
                )
                mapping = latest["mapping"]
                row = {"t": round(now - started, 1), "label": label, "dimensions": {}}
                if mapping is not None:
                    for dim in mapping.dimensions:
                        row["dimensions"][dim.name] = {
                            "value": dim.value,
                            "status": dim.status,
                            "confidence": round(dim.confidence, 3),
                            "quality": round(dim.quality, 3),
                            "age_s": None
                            if dim.measured_at_monotonic is None
                            else round(now - dim.measured_at_monotonic, 2),
                            "sources": list(dim.sources)[:4],
                            "consumed": dim.consumed_by_composer,
                        }
                    row["metrics"] = {
                        feature.metric_name: {
                            "current": round(feature.current, 3),
                            "horizons": {
                                h.name: {"n": h.sample_count, "mean": round(h.mean, 3)}
                                for h in feature.horizons
                            },
                        }
                        for feature in mapping.features
                        if feature.metric_name in METRICS and feature.device_id is None
                    }
                snap = composer.get_longform_snapshot()
                playing = snap.get("playing") or {}
                row["composition"] = {
                    "composition_id": playing.get("composition_id"),
                    "phrase_index": playing.get("phrase_index"),
                    "section": playing.get("section"),
                    "genre": playing.get("genre"),
                    "key": playing.get("key"),
                    "quarter_bpm": playing.get("quarter_bpm"),
                    "roles": len(playing.get("active_roles") or ()),
                    "tension": playing.get("local_tension", {}).get("total")
                    if isinstance(playing.get("local_tension"), dict)
                    else None,
                }
                output.write(json.dumps(row) + "\n")
                output.flush()
                if now - started >= args.minutes * 60:
                    break
        finally:
            stop.set()
            for thread in threads:
                thread.join(timeout=10)
            scheduler.stop()
            composer.stop()
            sampler.shutdown()
    return 0


def analyze(path: Path) -> int:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    by_label: dict[str, list[dict]] = defaultdict(list)
    order: list[str] = []
    for row in rows:
        if row["label"] not in by_label:
            order.append(row["label"])
        by_label[row["label"]].append(row)
    report = {}
    for label in order:
        phase = by_label[label]
        dims = defaultdict(list)
        for row in phase:
            for name, item in row["dimensions"].items():
                if item["value"] is not None:
                    dims[name].append(item["value"])
        comp = [row["composition"] for row in phase]
        report[label] = {
            "samples": len(phase),
            "dimensions_mean": {k: round(statistics.fmean(v), 3) for k, v in dims.items()},
            "genres": sorted({c["genre"] for c in comp if c["genre"]}),
            "sections": sorted({c["section"] for c in comp if c["section"]}),
            "compositions": sorted({c["composition_id"] for c in comp if c["composition_id"]}),
            "bpm_mean": round(
                statistics.fmean(c["quarter_bpm"] for c in comp if c["quarter_bpm"]), 1
            )
            if any(c["quarter_bpm"] for c in comp)
            else None,
            "roles_mean": round(statistics.fmean(c["roles"] for c in comp), 2) if comp else None,
        }
    rest = report.get(order[0]) if order else None
    if rest:
        for label in order[1:]:
            deltas = {
                name: round(value - rest["dimensions_mean"].get(name, value), 3)
                for name, value in report[label]["dimensions_mean"].items()
            }
            report[label]["delta_vs_first_phase"] = deltas
            report[label]["observed_change"] = any(abs(v) >= 0.1 for v in deltas.values())
    print(json.dumps(report, indent=1))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=20.0)
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--composition-minutes", type=float, default=6.0)
    parser.add_argument("--label-file", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--analyze", action="store_true")
    args = parser.parse_args()
    if args.analyze:
        return analyze(args.out)
    return record(args)


if __name__ == "__main__":
    sys.exit(main())
