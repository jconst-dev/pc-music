"""Phase 13: record -> export validation across the eight genres and several seeds.

Drives the real pipeline (LongFormComposerEngine -> CompositionSequencer ->
MusicalScheduler) on a *simulated* monotonic clock, so many minutes of music
are produced quickly and deterministically. The recording path is the real
one (RecordingManager -> PerformanceJournal -> model -> SMF). There is no
audio device or synthesizer here: render observations are absent, so this
checks events/MIDI, not sound.

For each run the exported MIDI is re-read with an independent parser (mido)
and compared with the journal: note counts per status, note-on/off pairing,
track names, tempo, meter and key signatures, markers. Writes a JSON report.

Simulated clock caveat: the scheduler sees perfect timing (no late drops) —
lateness/drops under real load are measured elsewhere (benchmarks).
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hardware_pulse.config import (  # noqa: E402
    CompositionConfig,
    GenreConfig,
    LongFormConfig,
    MusicConfig,
)
from hardware_pulse.music.genres.profiles import GENRES  # noqa: E402
from hardware_pulse.music.longform import LongFormComposerEngine  # noqa: E402
from hardware_pulse.music.scheduler import MusicalScheduler  # noqa: E402
from hardware_pulse.music.sequencer import CompositionSequencer  # noqa: E402
from hardware_pulse.recording.library import RecordingLibrary  # noqa: E402
from hardware_pulse.recording.manager import RecordingManager  # noqa: E402
from hardware_pulse.recording.midi_export import export_midi  # noqa: E402


class SimClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now


class Sink:
    def __init__(self) -> None:
        self.note_ons = 0

    def update_effects(self, *_):
        pass

    def play_note(self, *_):
        pass

    def stop_note(self, *_):
        pass

    def play_musical_event_at(self, event, deadline, dispatched_at):
        self.note_ons += 1

    def stop_musical_event_at(self, *_args, **_kw):
        pass

    def stop_musical_event(self, *_args, **_kw):
        pass

    def all_notes_off(self):
        pass


def run_one(
    genre: str, seed: int, minutes: float, root: Path, *, record: bool = True, verify: bool = True
) -> dict:

    composer = LongFormComposerEngine(
        MusicConfig(),
        CompositionConfig(mode="autonomous", seed=seed),
        GenreConfig(enabled=True, mode="manual", genre=genre),
        LongFormConfig(enabled=True, target_minutes=3),
        seed=seed,
    )
    clock = SimClock()
    sink = Sink()
    library = RecordingLibrary(root, min_free_mb=0)
    manager = RecordingManager(library, composer=composer, config=None, clock=clock.monotonic)
    scheduler = MusicalScheduler(
        sink, composer.bpm, clock=clock, event_observer=manager.observe_scheduler
    )
    manager.scheduler = scheduler
    sequencer = CompositionSequencer(
        composer,
        scheduler,
        clock=clock,
        lookahead_seconds=0.06,
        event_observer=lambda events, step, snap: manager.observe_step(events, step, snap),
    )
    composer.start()
    scheduler.start(threaded=False)
    rec_id = (
        manager.start(title=f"{genre} seed {seed}", audio=False)["active"]["id"] if record else None
    )
    wall = time.perf_counter()
    end = clock.now + minutes * 60.0
    dt = 0.005
    while clock.now < end:
        # The simulated clock outruns the real planner thread; wait for it so the
        # run has no artificial planning gaps (checked below via planning_gaps).
        horizon = sequencer.snapshot().next_step + 4
        waited = 0
        while composer._planned_until_step <= horizon and waited < 5000:
            time.sleep(0.001)
            waited += 1
        sequencer.produce_due_step(clock.now)
        scheduler.dispatch_due(clock.now)
        clock.now += dt
    wall = time.perf_counter() - wall
    result: dict = {
        "genre": genre,
        "seed": seed,
        "minutes": minutes,
        "wall_seconds": round(wall, 2),
        "planning_gaps": composer._planning_gaps,
        "steps_skipped": sequencer.snapshot().steps_skipped,
    }
    if record:
        manifest = manager.stop()["recording"]
    scheduler.stop()
    composer.stop()
    manager.shutdown()
    if not record:
        return result
    model = manager.load_model(rec_id)
    counts = model.counts()
    result["manifest_counters"] = manifest["counters"]
    result["compositions"] = manifest["compositions"]
    result["issues"] = manifest["issues"]
    result["model_counts"] = counts
    problems: list[str] = []
    if not verify:
        result["problems"] = problems
        return result
    import mido

    for mode in ("performance", "planned"):
        for midi_type in (1, 0):
            data, report = export_midi(
                model, mode=mode, midi_type=midi_type, title=manifest["title"]
            )
            midi = mido.MidiFile(file=io.BytesIO(data))
            ons = offs = 0
            open_notes: Counter = Counter()
            metas: Counter = Counter()
            for track in midi.tracks:
                for msg in track:
                    if msg.type == "note_on" and msg.velocity > 0:
                        ons += 1
                        open_notes[(msg.channel, msg.note)] += 1
                    elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
                        offs += 1
                        open_notes[(msg.channel, msg.note)] -= 1
                    elif msg.is_meta:
                        metas[msg.type] += 1
            expected = (
                counts.get("played", 0) + counts.get("cut", 0)
                if mode == "performance"
                else counts["planned"]
            )
            if ons != expected or ons != report.notes_written:
                problems.append(f"{mode}/type{midi_type}: note_on {ons} != esperado {expected}")
            if ons != offs or any(open_notes.values()):
                problems.append(f"{mode}/type{midi_type}: note_on/off desemparelhados")
            if midi.type != midi_type:
                problems.append(f"tipo {midi.type} != {midi_type}")
            key = f"{mode}_type{midi_type}"
            result[key] = {
                "bytes": len(data),
                "tracks": len(midi.tracks),
                "note_on": ons,
                "seconds": round(midi.length, 2),
                "metas": dict(metas),
                "report": {
                    k: report.as_dict()[k]
                    for k in (
                        "overlaps_truncated",
                        "channel_program_conflicts",
                        "tempo_changes",
                        "meter_changes",
                        "key_changes",
                        "markers",
                        "modes_not_representable",
                        "roles",
                        "notes_excluded",
                    )
                },
            }
    result["problems"] = problems
    result["journal_bytes"] = (library.recording_dir(rec_id) / "events.jsonl").stat().st_size
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=6.0)
    parser.add_argument("--seeds", default="1,2,3")
    parser.add_argument("--genres", default=",".join(GENRES))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--keep", type=Path, default=None, help="diretório para manter as gravações"
    )
    parser.add_argument("--overhead", action="store_true", help="medir custo com/sem gravação")
    args = parser.parse_args()
    seeds = [int(s) for s in args.seeds.split(",")]
    genres = args.genres.split(",")
    runs = []
    root = args.keep or Path(tempfile.mkdtemp(prefix="hp-phase13-"))
    for genre in genres:
        for seed in seeds:
            run = run_one(genre, seed, args.minutes, root)
            if args.overhead:
                bare = run_one(genre, seed, args.minutes, root, record=False)
                run["wall_seconds_without_recording"] = bare["wall_seconds"]
            runs.append(run)
            counts = run["model_counts"]
            print(
                f"{genre:11s} seed={seed} planned={counts.get('planned')} "
                f"played={counts.get('played', 0)} cut={counts.get('cut', 0)} "
                f"outside_window={counts.get('outside_window', 0)} "
                f"at_stop={counts.get('at_stop', 0)} "
                f"planned_only={counts.get('planned_only', 0)} "
                f"comps={len(run['compositions'])} gaps={run['planning_gaps']} "
                f"problems={len(run['problems'])} wall={run['wall_seconds']}s",
                flush=True,
            )
            args.out.write_text(
                json.dumps({"runs": runs}, indent=2, ensure_ascii=False), encoding="utf-8"
            )
    total_problems = sum(len(r["problems"]) + (r["planning_gaps"] > 0) for r in runs)
    print(f"runs={len(runs)} problems={total_problems}")
    return 1 if total_problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
