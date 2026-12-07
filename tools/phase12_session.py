"""Phase 12 session: real server + real telemetry, with or without the dashboard.

Starts ``hardware-pulse`` as a subprocess and samples it every ``--interval``
seconds: process CPU and RSS read from /proc (outside the server, so the
measurement does not depend on the API), plus scheduler/planning counters from
``/api/performance`` (one small request per sample in both modes). With
``--dashboard`` a headless Chromium (playwright-core) keeps the dashboard open
and rotates through the eight areas, so every poller of the UI is exercised.

Writes one JSONL checkpoint per sample and a JSON summary. Nothing is simulated:
if a value cannot be read it is recorded as null.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLK_TCK = os.sysconf("SC_CLK_TCK")


def proc_sample(pid: int) -> tuple[float | None, int | None]:
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        ticks = int(fields[11]) + int(fields[12])
        rss_pages = int(Path(f"/proc/{pid}/statm").read_text().split()[1])
        return ticks / CLK_TCK, rss_pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, IndexError, ValueError):
        return None, None


def fetch(base: str, path: str, timeout: float = 5.0) -> tuple[dict | None, float | None]:
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(base + path, timeout=timeout) as response:
            payload = json.loads(response.read())
        return payload, (time.perf_counter() - started) * 1000
    except Exception:
        return None, None


def pct(values, q):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=30.0)
    parser.add_argument("--interval", type=float, default=10.0)
    parser.add_argument("--port", type=int, default=8411)
    parser.add_argument("--dashboard", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--node", default=str(Path.home() / ".cache/ms-playwright-go/1.57.0/node"))
    parser.add_argument(
        "--playwright", default=str(Path.home() / ".cache/ms-playwright-go/1.57.0/package")
    )
    parser.add_argument(
        "--chromium",
        default=str(
            Path.home() / ".cache/ms-playwright/chromium_headless_shell-1248/"
            "chrome-headless-shell-linux64/chrome-headless-shell"
        ),
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    label = "with_dashboard" if args.dashboard else "without_dashboard"
    base = f"http://127.0.0.1:{args.port}"
    env = {
        **os.environ,
        "PC_MUSIC_PORT": str(args.port),
        "PC_MUSIC_COMPOSER_MODE": "autonomous",
        "PC_MUSIC_GENRES_ENABLED": "true",
        "PC_MUSIC_GENRE_MODE": "auto",
        "PC_MUSIC_LONGFORM_ENABLED": "true",
        "PC_MUSIC_AUDIO_BACKEND": os.environ.get("PC_MUSIC_AUDIO_BACKEND", "disabled"),
    }
    server = subprocess.Popen(
        [str(ROOT / ".venv/bin/hardware-pulse")],
        env=env,
        cwd=ROOT,
        stdout=open(args.out / f"{label}-server.log", "w"),
        stderr=subprocess.STDOUT,
    )
    browser = None
    try:
        deadline = time.monotonic() + 30
        while fetch(base, "/api/state")[0] is None:
            if time.monotonic() > deadline or server.poll() is not None:
                raise RuntimeError("servidor não respondeu")
            time.sleep(0.5)
        if args.dashboard:
            browser = subprocess.Popen(
                [args.node, str(ROOT / "tools/phase12_dashboard_driver.cjs")],
                env={
                    **os.environ,
                    "PLAYWRIGHT_CORE": args.playwright,
                    "CHROMIUM": args.chromium,
                    "BASE_URL": base,
                    "MINUTES": str(args.minutes + 1),
                    "OUT": str(args.out / f"{label}-browser.json"),
                },
                stdout=open(args.out / f"{label}-browser.log", "w"),
                stderr=subprocess.STDOUT,
            )
        checkpoints = args.out / f"{label}.jsonl"
        started = time.monotonic()
        cpu0, _ = proc_sample(server.pid)
        last_cpu, last_t = cpu0, started
        samples = []
        with checkpoints.open("w") as sink:
            while time.monotonic() - started < args.minutes * 60:
                time.sleep(args.interval)
                now = time.monotonic()
                cpu, rss = proc_sample(server.pid)
                perf, latency = fetch(base, "/api/performance")
                cpu_pct = None
                if cpu is not None and last_cpu is not None:
                    cpu_pct = (cpu - last_cpu) / (now - last_t) * 100
                last_cpu, last_t = cpu, now
                sample = {
                    "elapsed_s": round(now - started, 1),
                    "cpu_percent_one_core": None if cpu_pct is None else round(cpu_pct, 2),
                    "rss_bytes": rss,
                    "performance_latency_ms": None if latency is None else round(latency, 2),
                    "scheduler": (perf or {}).get("scheduler"),
                    "sequencer": (perf or {}).get("sequencer"),
                    "planning": (perf or {}).get("planning"),
                    "threads": ((perf or {}).get("process") or {}).get("threads"),
                }
                samples.append(sample)
                sink.write(json.dumps(sample) + "\n")
                sink.flush()
                if server.poll() is not None:
                    break
        elapsed = time.monotonic() - started
        stats, _ = fetch(base, "/api/stats?telemetry=false&compact=true", timeout=10)
    finally:
        if browser is not None:
            browser.send_signal(signal.SIGINT)
            try:
                browser.wait(timeout=30)
            except subprocess.TimeoutExpired:
                browser.kill()
        server.send_signal(signal.SIGINT)
        try:
            server.wait(timeout=30)
        except subprocess.TimeoutExpired:
            server.kill()

    cpus = [s["cpu_percent_one_core"] for s in samples if s["cpu_percent_one_core"] is not None]
    rss = [s["rss_bytes"] for s in samples if s["rss_bytes"]]
    last = samples[-1] if samples else {}
    sched = last.get("scheduler") or {}
    half = len(rss) // 2
    phrase = ((last.get("planning") or {}).get("phrase") or {}).get("total_seconds") or {}
    longform = (stats or {}).get("longform") or {}
    summary = {
        "label": label,
        "duration_s": round(elapsed, 1),
        "samples": len(samples),
        "server_exit_code": server.returncode,
        "audio_backend": env["PC_MUSIC_AUDIO_BACKEND"],
        "cpu_percent_one_core": {
            "mean": round(statistics.fmean(cpus), 2) if cpus else None,
            "p95": pct(cpus, 0.95),
            "max": max(cpus) if cpus else None,
        },
        "rss_bytes": {
            "first": rss[0] if rss else None,
            "max": max(rss) if rss else None,
            "last": rss[-1] if rss else None,
            "growth_second_half": (rss[-1] - rss[half]) if len(rss) > 2 else None,
        },
        "performance_request_ms": {
            "p95": pct(
                [
                    s["performance_latency_ms"]
                    for s in samples
                    if s["performance_latency_ms"] is not None
                ],
                0.95,
            ),
        },
        "scheduler": {
            key: sched.get(key)
            for key in (
                "note_ons",
                "note_offs",
                "active_notes",
                "late_note_ons_dropped",
                "p95_dispatch_lateness_seconds",
                "max_dispatch_lateness_seconds",
                "dispatch_lateness_sample_count",
                "stale_note_offs",
            )
        },
        "sequencer": last.get("sequencer"),
        "planning_phrase_total_ms": phrase,
        "planning_gaps": (last.get("planning") or {}).get("planning_gaps"),
        "failures": (last.get("planning") or {}).get("failures"),
        "compositions": longform.get("compositions", {}).get("started"),
        "compositions_completed": longform.get("compositions", {}).get("completed"),
    }
    if args.dashboard:
        try:
            summary["browser"] = json.loads((args.out / f"{label}-browser.json").read_text())
        except (OSError, ValueError):
            summary["browser"] = None
    (args.out / f"{label}-summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
