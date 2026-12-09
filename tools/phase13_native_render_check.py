"""Phase 13: offline render with the real FluidSynth (run natively where it exists).

1. Timing probe: a journal with one piano note per beat at 120 BPM (real
   MusicalEvents through the real journal/model) is rendered dry; onsets are
   detected from the signal envelope and compared with the expected frames.
2. Genre renders: short real-pipeline recordings (simulated clock, see
   phase13_genre_exports) rendered dry and processed, plus dry stems and a
   44.1 kHz mono PCM16 variant; each WAV is checked independently.

Prints/writes JSON. Requires PC_MUSIC_SOUNDFONT (and the FluidSynth library).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import numpy as np  # noqa: E402

from hardware_pulse.music.events import MusicalEvent  # noqa: E402
from hardware_pulse.recording.journal import event_record  # noqa: E402
from hardware_pulse.recording.model import build_model  # noqa: E402
from hardware_pulse.recording.renderer import render_session  # noqa: E402
from hardware_pulse.recording.wavio import inspect_wav  # noqa: E402


def read_wav(path: Path) -> tuple[np.ndarray, dict]:
    info = inspect_wav(path)
    raw = path.read_bytes()[info["data_offset"] : info["data_offset"] + info["data_bytes"]]
    if info["format_tag"] == 3:
        data = np.frombuffer(raw, dtype="<f4").astype(np.float64)
    elif info["bits"] == 16:
        data = np.frombuffer(raw, dtype="<i2") / 32768.0
    else:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        ints = (
            b[:, 0].astype(np.int32)
            | (b[:, 1].astype(np.int32) << 8)
            | (b[:, 2].astype(np.int32) << 16)
        )
        ints = np.where(ints & 0x800000, ints - 0x1000000, ints)
        data = ints / 8388608.0
    return data.reshape(-1, info["channels"]), info


def describe(path: Path) -> dict:
    data, info = read_wav(path)
    mono = np.abs(data).mean(axis=1)
    win = int(info["sample_rate"] * 0.1)
    blocks = mono[: len(mono) // win * win].reshape(-1, win)
    rms = np.sqrt((blocks**2).mean(axis=1))
    return {
        "consistent": info["consistent"],
        "seconds": round(info["seconds"], 3),
        "sample_rate": info["sample_rate"],
        "channels": info["channels"],
        "bits": info["bits"],
        "peak": round(float(np.max(np.abs(data))), 4),
        "rms_dbfs": round(20 * np.log10(max(float(np.sqrt((data**2).mean())), 1e-12)), 1),
        "non_silent_ratio": round(float((rms > 1e-3).mean()), 3),
        "nan": bool(np.isnan(data).any()),
    }


def timing_probe(out: Path, soundfont: Path) -> dict:
    records = [
        {"t": "header", "version": 1},
        {"t": "anchor", "step": 0, "beat": 0.0, "mono": 0.0, "bpm": 120.0},
    ]
    for i in range(16):
        event = MusicalEvent(
            event_id=f"p{i}",
            instrument="lead",
            pitch=72,
            velocity=110,
            start_beat=float(i),
            duration_beats=0.25,
            channel=0,
            role="probe",
            program_index_0_based=0,
        )
        records.append(event_record(event, i * 4))
        records.append({"t": "on", "id": event.event_id, "deadline": 0, "mono": 0})
    records.append({"t": "footer", "complete": True})
    model = build_model(records)
    path = out / "timing.wav"
    report = render_session(
        model,
        path,
        soundfont=soundfont,
        sample_rate=48000,
        fmt="float32",
        master_volume=1.0,
        native_library_path=_native(),
    )
    data, info = read_wav(path)
    env = np.abs(data).mean(axis=1)
    sr = info["sample_rate"]
    expected = [int(i * 0.5 * sr) for i in range(16)]
    errors_ms = []
    for frame in expected:
        window = env[max(0, frame - sr // 50) : frame + sr // 20]
        threshold = 0.1 * float(window.max())
        first = int(np.argmax(window > threshold)) + max(0, frame - sr // 50)
        errors_ms.append(round((first - frame) / sr * 1000, 2))
    return {
        "report": report.as_dict(),
        "wav": describe(path),
        "onset_error_ms": errors_ms,
        "onset_error_abs_max_ms": max(abs(e) for e in errors_ms),
    }


def _native():
    value = os.environ.get("PC_MUSIC_NATIVE_LIBRARY_DIR")
    return Path(value) if value else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--minutes", type=float, default=2.0)
    parser.add_argument("--genres", default="lofi,orchestral,metal")
    args = parser.parse_args()
    soundfont = Path(os.environ["PC_MUSIC_SOUNDFONT"])
    work = Path(tempfile.mkdtemp(prefix="hp13-render-"))
    result: dict = {
        "soundfont": soundfont.name,
        "timing": timing_probe(work, soundfont),
        "genres": [],
    }
    from phase13_genre_exports import run_one

    from hardware_pulse.recording.library import RecordingLibrary

    library_root = work / "recs"
    for genre in args.genres.split(","):
        run = run_one(genre, 1, args.minutes, library_root, verify=False)
        library = RecordingLibrary(library_root, min_free_mb=0)
        rec_id = next(m["id"] for m in library.list() if m["title"] == f"{genre} seed 1")
        from hardware_pulse.recording.journal import read_journal

        model = build_model(read_journal(library.recording_dir(rec_id) / "events.jsonl"))
        entry = {"genre": genre, "notes": run["model_counts"], "renders": {}}
        variants = [
            ("dry_48k_pcm24", dict(variant="dry", fmt="pcm24", sample_rate=48000, channels=2)),
            (
                "processed_48k_pcm24",
                dict(variant="processed", fmt="pcm24", sample_rate=48000, channels=2),
            ),
            ("dry_44k_pcm16_mono", dict(variant="dry", fmt="pcm16", sample_rate=44100, channels=1)),
        ]
        for name, options in variants:
            path = work / f"{genre}-{name}.wav"
            report = render_session(
                model, path, soundfont=soundfont, native_library_path=_native(), **options
            )
            entry["renders"][name] = {"report": report.as_dict(), "wav": describe(path)}
        stems = {}
        for role in model.roles():
            path = work / f"{genre}-stem-{role}.wav"
            report = render_session(
                model,
                path,
                soundfont=soundfont,
                roles=[role],
                native_library_path=_native(),
                variant="dry",
                fmt="pcm24",
            )
            stems[role] = {
                "notes": report.notes_rendered,
                "wav": describe(path),
                "speed_factor": report.speed_factor,
            }
        entry["stems"] = stems
        result["genres"].append(entry)
        args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(genre, "ok", flush=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print("timing max |erro| ms:", result["timing"]["onset_error_abs_max_ms"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
