"""Phase 13: drive the recording API of a *running* native server (stdlib only).

Stages:
  live       record 3 short sessions (pcm16 / pcm24 / float32) with pause and
             resume, one cancelled session, exports (MIDI t1/t0, per-line,
             WAV dry/processed, stems), downloads and independent WAV checks
             of the live device capture; leaves one recording *active* and
             prints its id (for the crash stage).
  recovered  after the server was killed and restarted: the active recording
             must come back as ``interrupted`` with salvaged audio + exports.

Writes JSON to --out. Uses only urllib against 127.0.0.1.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hardware_pulse.recording.wavio import inspect_wav  # noqa: E402

BASE = "http://127.0.0.1:8321"


def call(method: str, path: str, body: dict | None = None, timeout: float = 30.0):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            kind = response.headers.get("Content-Type", "")
            return (
                response.status,
                (json.loads(raw) if "json" in kind else raw),
                dict(response.headers),
            )
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}"), {}


def wait_job(job_id: str, limit: float = 600.0) -> dict:
    deadline = time.time() + limit
    while time.time() < deadline:
        _, job, _ = call("GET", f"/api/recording-jobs/{job_id}")
        if job["state"] not in ("queued", "running"):
            return job
        time.sleep(0.5)
    return job


def download(rec_id: str, name: str, work: Path) -> Path:
    status, raw, headers = call(
        "GET", f"/api/recordings/{rec_id}/files/{name}?download=true", timeout=120
    )
    assert status == 200, (status, name)
    path = work / f"{rec_id}-{name}"
    path.write_bytes(raw)
    return path


def wav_summary(path: Path) -> dict:
    import numpy as np

    info = inspect_wav(path)
    raw = path.read_bytes()[info["data_offset"] : info["data_offset"] + info["data_bytes"]]
    if info["format_tag"] == 3:
        data = np.frombuffer(raw, dtype="<f4").astype(np.float64)
    elif info["bits"] == 16:
        data = np.frombuffer(raw, dtype="<i2") / 32768.0
    else:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        ints = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        data = np.where(ints & 0x800000, ints - 0x1000000, ints) / 8388608.0
    frames = data.reshape(-1, info["channels"])
    diff = np.abs(np.diff(frames, axis=0)).max(axis=1) if len(frames) > 1 else np.zeros(1)
    return {
        "consistent": info["consistent"],
        "format_tag": info["format_tag"],
        "bits": info["bits"],
        "sample_rate": info["sample_rate"],
        "seconds": round(info["seconds"], 3),
        "peak": round(float(np.abs(frames).max()), 4) if frames.size else 0.0,
        "rms_dbfs": round(20 * np.log10(max(float(np.sqrt((frames**2).mean())), 1e-12)), 1),
        "samples_at_or_over_full_scale": int((np.abs(frames) >= 0.999).sum()),
        "max_sample_step": round(float(diff.max()), 4),
        "steps_over_0.5": int((diff > 0.5).sum()),
    }


def record(fmt: str, seconds: float, *, pause: float = 0.0, scope: str = "session") -> dict:
    status, started, _ = call(
        "POST",
        "/api/recording/start",
        {"title": f"nativo {fmt}", "wav_format": fmt, "scope": scope},
    )
    assert status == 200, started
    time.sleep(seconds / 2)
    if pause:
        assert call("POST", "/api/recording/pause")[0] == 200
        time.sleep(pause)
        assert call("POST", "/api/recording/resume")[0] == 200
    time.sleep(seconds / 2)
    status, stopped, _ = call("POST", "/api/recording/stop")
    assert status == 200, stopped
    return stopped["recording"]


def stage_live(args) -> dict:
    work = args.out.parent / "downloads"
    work.mkdir(parents=True, exist_ok=True)
    out: dict = {"stage": "live", "sessions": {}}
    for fmt in ("pcm16", "pcm24", "float32"):
        manifest = record(fmt, args.seconds, pause=5.0)
        live = download(manifest["id"], "audio.wav", work)
        out["sessions"][fmt] = {
            "id": manifest["id"],
            "state": manifest["state"],
            "counters": manifest["counters"],
            "audio": manifest["audio"],
            "issues": manifest["issues"],
            "live_wav": wav_summary(live),
        }
    # cancel
    status, started, _ = call("POST", "/api/recording/start", {"title": "nativo cancelada"})
    time.sleep(5)
    status, cancelled, _ = call("POST", "/api/recording/cancel")
    out["cancel"] = {
        "state": cancelled["recording"]["state"],
        "audio": cancelled["recording"]["audio"],
    }
    # error paths
    out["errors"] = {
        "stop_without_active": call("POST", "/api/recording/stop")[0],
        "bad_scope": call("POST", "/api/recording/start", {"scope": "x"})[0],
        "traversal": call(
            "GET", f"/api/recordings/{out['sessions']['pcm24']['id']}/files/..%5Cmanifest.json"
        )[0],
    }
    # exports from the pcm24 session
    rec = out["sessions"]["pcm24"]["id"]
    exports = {}
    plans = [
        ("midi_t1", "midi", {"mode": "performance", "midi_type": 1}),
        ("midi_t0", "midi", {"mode": "performance", "midi_type": 0}),
        ("midi_planned", "midi", {"mode": "planned"}),
        ("midi_lines", "midi_lines", {}),
        ("wav_dry_pcm24", "wav", {"variant": "dry", "format": "pcm24"}),
        ("wav_processed_float", "wav", {"variant": "processed", "format": "float32"}),
        (
            "wav_dry_pcm16_44k_mono",
            "wav",
            {"variant": "dry", "format": "pcm16", "sample_rate": 44100, "channels": 1},
        ),
        ("stems_dry", "stems", {"variant": "dry"}),
    ]
    for label, kind, params in plans:
        status, job, _ = call("POST", f"/api/recordings/{rec}/exports", {"kind": kind, **params})
        assert status == 200, job
        job = wait_job(job["id"])
        entry = {"state": job["state"], "error": job["error"], "files": job["files"]}
        if job["state"] == "done" and kind in ("wav", "stems"):
            entry["wavs"] = {name: wav_summary(download(rec, name, work)) for name in job["files"]}
        if job["state"] == "done" and kind.startswith("midi"):
            entry["midi_heads"] = [
                download(rec, name, work).read_bytes()[:4].decode("latin-1")
                for name in job["files"]
            ]
        exports[label] = entry
    _, manifest, _ = call("GET", f"/api/recordings/{rec}")
    out["exports"] = exports
    out["export_reports"] = [
        {"file": e["file"], "report": e.get("report"), "note": e.get("stem_note")}
        for e in manifest["exports"]
    ]
    # job cancellation (long render)
    status, job, _ = call(
        "POST", f"/api/recordings/{rec}/exports", {"kind": "stems", "variant": "processed"}
    )
    time.sleep(0.5)
    call("POST", f"/api/recording-jobs/{job['id']}/cancel")
    out["job_cancel"] = wait_job(job["id"])["state"]
    # leave one recording running for the crash stage
    status, started, _ = call(
        "POST", "/api/recording/start", {"title": "nativo interrompida", "wav_format": "pcm24"}
    )
    time.sleep(args.seconds)
    out["crash_candidate"] = started["active"]["id"]
    return out


def stage_recovered(args) -> dict:
    work = args.out.parent / "downloads"
    _, status, _ = call("GET", "/api/recording")
    _, manifest, _ = call("GET", f"/api/recordings/{args.rec}")
    out = {
        "stage": "recovered",
        "recovered_list": status.get("recovered"),
        "state": manifest["state"],
        "audio": manifest["audio"],
        "issues": manifest["issues"],
    }
    if manifest.get("audio", {}) and manifest["audio"].get("file"):
        out["live_wav"] = wav_summary(download(args.rec, "audio.wav", work))
    status, job, _ = call("POST", f"/api/recordings/{args.rec}/exports", {"kind": "midi"})
    job = wait_job(job["id"])
    out["midi_after_crash"] = {"state": job["state"], "files": job["files"], "error": job["error"]}
    _, manifest, _ = call("GET", f"/api/recordings/{args.rec}")
    out["midi_warning"] = manifest["exports"][-1].get("warning") if manifest["exports"] else None
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("live", "recovered"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=40.0)
    parser.add_argument("--rec", default=None)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    result = stage_live(args) if args.stage == "live" else stage_recovered(args)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        json.dumps(
            {k: result[k] for k in result if k in ("crash_candidate", "state", "job_cancel")}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
