"""Headless telemetry diagnostic entry point; deliberately does not import audio code."""

from __future__ import annotations

import argparse
import json
import time

from hardware_pulse.config import TelemetryPlatformOptions
from hardware_pulse.telemetry.sampler import TelemetrySampler


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hardware-pulse-diagnostics",
        description="Coleta telemetria local e imprime um snapshot JSON, sem iniciar áudio.",
    )
    parser.add_argument(
        "--duration", type=float, default=3.0,
        help="duração da coleta em segundos (padrão: 3; faixa: 1 a 3600)",
    )
    parser.add_argument(
        "--advanced", action="store_true",
        help="habilita a tentativa opcional de perf_event_open no Linux; não eleva privilégios",
    )
    parser.add_argument("--compact", action="store_true", help="emite JSON sem indentação")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not 1.0 <= args.duration <= 3600.0:
        raise SystemExit("--duration deve estar entre 1 e 3600 segundos.")
    options = TelemetryPlatformOptions(linux_perf_enabled=args.advanced)
    sampler = TelemetrySampler(platform_options=options)
    started = time.monotonic()
    try:
        sampler.start()
        deadline = started + args.duration
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.1, remaining))
        snapshot = sampler.get_snapshot()
        result = {
            "diagnostic": {
                "duration_seconds": time.monotonic() - started,
                "mode": "system_providers_with_perf"
                if args.advanced
                else "system_providers_without_perf",
                "audio_initialized": False,
                "telemetry_sources": "real operating-system interfaces only",
            },
            "telemetry": snapshot.to_dict(time.monotonic()),
        }
        print(json.dumps(result, ensure_ascii=False, indent=None if args.compact else 2))
        return 0
    except KeyboardInterrupt:
        return 130
    finally:
        sampler.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
