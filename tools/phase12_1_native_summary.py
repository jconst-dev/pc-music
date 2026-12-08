# ruff: noqa: E501  (markdown table rows)
"""Phase 12.1: consolidate a native Windows validation folder into objective verdicts.

Usage: python tools/phase12_1_native_summary.py <OutDir>

Reads what tools/windows/phase12_1_native.ps1 wrote (session_*.json, after_stop_*.json,
pcm_*.json, probe_*.json, environment.json) and writes summary.json and summary.md.
Criteria follow HARDWARE_PULSE_DEVELOPMENT_PLAN.md 12.1.1/12.1.2/12.1.9. A verdict of
"PASS" here is objective evidence only; listening is required to close audio items.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

COUNTERS = (
    "underruns",
    "device_underflows",
    "callback_errors",
    "dropped_blocks",
    "buffer_overruns",
    "command_queue_overflows",
    "clipped_samples",
)
LATENCY_TARGET_MS = 50.0
SCHEDULER_P95_TARGET_MS = 1.0


def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return {"_error": f"{type(exc).__name__}: {exc}"}


def _engine(sample: dict) -> dict:
    engine = sample.get("api/audio/engine")
    return engine.get("snapshot", {}) if isinstance(engine, dict) else {}


def _scheduler(sample: dict) -> dict:
    perf = sample.get("api/performance")
    return (perf.get("scheduler") or {}) if isinstance(perf, dict) else {}


def summarize_session(tag: str, samples: list[dict], after_stop: dict | None) -> dict[str, Any]:
    usable = [s for s in samples if _engine(s)]
    if not usable:
        return {"tag": tag, "verdict": "NO_DATA", "samples": len(samples)}
    first, last = _engine(usable[0]), _engine(usable[-1])
    deltas = {name: (last.get(name, 0) or 0) - (first.get(name, 0) or 0) for name in COUNTERS}
    sched_first, sched_last = _scheduler(usable[0]), _scheduler(usable[-1])
    drops = (sched_last.get("late_note_ons_dropped") or 0) - (
        sched_first.get("late_note_ons_dropped") or 0
    )
    block_ms = last.get("theoretical_block_latency_ms") or 0.0
    queued_ms = last.get("nominal_queued_audio_ms") or 0.0
    device_s = last.get("device_reported_latency_seconds")
    reported_ms = block_ms + queued_ms + (device_s or 0.0) * 1000.0
    p95_ms = (sched_last.get("p95_dispatch_lateness_seconds") or 0.0) * 1000.0
    stuck = None
    if after_stop:
        stuck = _scheduler(after_stop).get("active_notes")
    checks = {
        "no_underruns": deltas["underruns"] == 0,
        "no_device_underflows": deltas["device_underflows"] == 0,
        "no_callback_errors": deltas["callback_errors"] == 0,
        "no_dropped_blocks": deltas["dropped_blocks"] == 0,
        "no_final_clipping": deltas["clipped_samples"] == 0,
        "no_dropped_notes": drops == 0,
        "no_stuck_notes_after_stop": None if stuck is None else stuck == 0,
        "producer_alive": bool(last.get("producer_alive")),
        "reported_latency_le_50ms": reported_ms <= LATENCY_TARGET_MS,
        "scheduler_p95_le_1ms": p95_ms <= SCHEDULER_P95_TARGET_MS,
    }
    failed = [k for k, v in checks.items() if v is False]
    return {
        "tag": tag,
        "samples": len(usable),
        "minutes": round(len(usable) * 10 / 60, 1),
        "sample_rate": last.get("sample_rate"),
        "block_frames": last.get("block_frames"),
        "device": last.get("device"),
        "counter_deltas": deltas,
        "dropped_notes": drops,
        "reported_latency_ms": round(reported_ms, 2),
        "device_reported_latency_ms": None if device_s is None else round(device_s * 1000, 2),
        "scheduler_p95_ms": round(p95_ms, 3),
        "scheduler_max_ms": round((sched_last.get("max_dispatch_lateness_seconds") or 0) * 1000, 3),
        "synthesis_p95_ms": last.get("synthesis_p95_ms"),
        "dsp_p95_ms": last.get("dsp_p95_ms"),
        "callback_p95_ms": last.get("callback_p95_ms"),
        "callback_max_ms": last.get("callback_max_ms"),
        "stuck_notes_after_stop": stuck,
        "checks": checks,
        "verdict": "PASS" if not failed else "FAIL",
        "failed": failed,
    }


def summarize_pcm(path: Path) -> list[dict[str, Any]]:
    data = _load(path)
    if not isinstance(data, dict) or "_error" in data:
        return [{"file": path.name, "verdict": "NO_DATA", "error": data.get("_error")}]
    rows = []
    for name, result in data.items():
        verdict = result.get("verdict", {})
        rows.append(
            {
                "file": Path(name).name,
                "duration_s": round(result.get("duration_s", 0.0), 1),
                "clipped_samples": result.get("clipped_samples"),
                "dropouts": result.get("dropouts"),
                "discontinuity_candidates": result.get("discontinuity_candidates"),
                "block_aligned": (result.get("block_alignment") or {}).get("aligned"),
                "verdict": "PASS" if verdict.get("pass") else "FAIL",
            }
        )
    return rows


def summarize_probe(path: Path) -> dict[str, Any]:
    data = _load(path)
    lateness = data.get("lateness_ms", {}) if isinstance(data, dict) else {}
    return {
        "file": path.name,
        "note_ons": data.get("note_ons"),
        "dropped": data.get("late_note_ons_dropped"),
        "lateness_p95_ms": lateness.get("p95"),
        "lateness_max_ms": lateness.get("max"),
        "gen2_max_ms": ((data.get("gc_pauses_ms") or {}).get("2") or {}).get("max"),
        "cpu_percent_mean": data.get("cpu_percent_mean"),
    }


GENRE_NAMES = ("lofi", "jazz", "ambient", "rock", "metal", "electronic", "classical", "orchestral")


def summarize_genres(out: Path) -> dict[str, Any]:
    """Each of the 8 genres must have been selected (PUT /api/genre answered with it)."""
    selected = []
    for name in GENRE_NAMES:
        path = out / f"genre_select_{name}.json"
        if not path.exists():
            continue
        data = _load(path)
        text = json.dumps(data)
        if isinstance(data, dict) and f'"{name}"' in text and "_error" not in data:
            selected.append(name)
    missing = [name for name in GENRE_NAMES if name not in selected]
    if not selected:
        verdict = "NO_DATA"
    else:
        verdict = "PASS" if not missing else "FAIL"
    return {"selected": selected, "missing": missing, "verdict": verdict}


def main() -> int:
    out = Path(sys.argv[1])
    sessions = []
    for path in sorted(out.glob("session_*.json")):
        tag = path.stem.removeprefix("session_")
        samples = _load(path)
        if isinstance(samples, dict):
            samples = [samples]
        after = out / f"after_stop_{tag}.json"
        sessions.append(summarize_session(tag, samples, _load(after) if after.exists() else None))
    pcm = [row for path in sorted(out.glob("pcm_*.json")) for row in summarize_pcm(path)]
    probes = [summarize_probe(path) for path in sorted(out.glob("probe_*.json"))]
    genres = summarize_genres(out)
    summary = {
        "environment": _load(out / "environment.json")
        if (out / "environment.json").exists()
        else None,
        "sessions": sessions,
        "pcm": pcm,
        "probes": probes,
        "genres": genres,
        "note": "PASS é evidência objetiva; itens de áudio só fecham com a folha de escuta.",
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    lines = ["# Resumo da validação nativa (Fase 12.1)", ""]
    lines += [
        "## Sessões",
        "",
        "| sessão | min | taxa/bloco | underruns | underflows | clip | drops | latência rep. (ms) | p95 sched (ms) | notas presas | veredito |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in sessions:
        if s["verdict"] == "NO_DATA":
            lines.append(f"| {s['tag']} | — | — | — | — | — | — | — | — | — | SEM DADOS |")
            continue
        d = s["counter_deltas"]
        lines.append(
            f"| {s['tag']} | {s['minutes']} | {s['sample_rate']}/{s['block_frames']} | {d['underruns']} | "
            f"{d['device_underflows']} | {d['clipped_samples']} | {s['dropped_notes']} | {s['reported_latency_ms']} | "
            f"{s['scheduler_p95_ms']} | {s['stuck_notes_after_stop']} | {s['verdict']} {','.join(s['failed'])} |"
        )
    lines += [
        "",
        "## PCM",
        "",
        "| arquivo | s | clip | dropouts | candidatos | alinhados ao bloco | veredito |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in pcm:
        lines.append(
            f"| {p['file']} | {p.get('duration_s')} | {p.get('clipped_samples')} | {p.get('dropouts')} | "
            f"{p.get('discontinuity_candidates')} | {p.get('block_aligned')} | {p['verdict']} |"
        )
    lines += [
        "",
        "## Scheduler sem dispositivo",
        "",
        "| arquivo | note-ons | drops | p95 ms | máx ms | gen2 máx ms | CPU % |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in probes:
        lines.append(
            f"| {p['file']} | {p['note_ons']} | {p['dropped']} | {p['lateness_p95_ms']} | "
            f"{p['lateness_max_ms']} | {p['gen2_max_ms']} | {p['cpu_percent_mean']} |"
        )
    lines += [
        "",
        "## Gêneros (etapa genres)",
        "",
        f"selecionados: {', '.join(genres['selected']) or '—'}; "
        f"faltando: {', '.join(genres['missing']) or 'nenhum'}; veredito: {genres['verdict']}",
    ]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
