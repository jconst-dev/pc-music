"""Headless telemetry diagnostic entry point; deliberately does not import audio code."""

from __future__ import annotations

import argparse
import json
import time

from hardware_pulse.config import MusicalMappingConfig, TelemetryPlatformOptions
from hardware_pulse.telemetry.musical_mapping import DEFAULT_RULES, MusicalTelemetryMapper
from hardware_pulse.telemetry.sampler import TelemetrySampler


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hardware-pulse-diagnostics",
        description="Coleta telemetria local e imprime um snapshot JSON, sem iniciar áudio.",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=3.0,
        help="duração da coleta em segundos (padrão: 3; faixa: 1 a 3600)",
    )
    parser.add_argument(
        "--advanced",
        action="store_true",
        help="habilita a tentativa opcional de perf_event_open no Linux; não eleva privilégios",
    )
    parser.add_argument("--compact", action="store_true", help="emite JSON sem indentação")
    parser.add_argument(
        "--network-interface",
        help="seleciona explicitamente uma interface para o agregado e o mapeamento musical",
    )
    parser.add_argument(
        "--storage-device",
        help="limita o mapeamento musical a um dispositivo de armazenamento visível",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not 1.0 <= args.duration <= 3600.0:
        raise SystemExit("--duration deve estar entre 1 e 3600 segundos.")
    options = TelemetryPlatformOptions(
        linux_perf_enabled=args.advanced,
        network_aggregate_interface=args.network_interface,
    )
    sampler = TelemetrySampler(platform_options=options)
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(
            network_interface=options.network_aggregate_interface,
            storage_device=args.storage_device,
        )
    )
    started = time.monotonic()
    next_mapping_update = started
    try:
        sampler.start()
        deadline = started + args.duration
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            now = time.monotonic()
            if now >= next_mapping_update:
                telemetry = sampler.get_snapshot()
                mapper.process(telemetry, now_monotonic=max(now, telemetry.created_monotonic))
                next_mapping_update = now + mapper.config.update_interval_seconds
            time.sleep(min(0.05, remaining))
        snapshot = sampler.get_snapshot()
        mapping = mapper.process(
            snapshot, now_monotonic=max(time.monotonic(), snapshot.created_monotonic)
        )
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
            "musical_mapping": mapping.to_dict(max(time.monotonic(), mapping.created_monotonic)),
            "mapping_contract": {
                "dimensions": [
                    "energy",
                    "tension",
                    "rhythmic_density",
                    "melodic_activity",
                    "harmonic_complexity",
                    "texture_density",
                    "brightness",
                    "dynamics",
                    "syncopation",
                    "stability",
                    "novelty",
                    "transition_pressure",
                ],
                "declared_metric_rules": [
                    {
                        "metric_name": rule.metric_name,
                        "unit": rule.unit,
                        "kind": rule.kind.value,
                        "source": rule.source,
                        "measurement_scopes": [
                            scope.value if scope is not None else "legacy_unspecified"
                            for scope in rule.measurement_scopes
                        ],
                        "transformation": rule.normalization,
                        "dimensions": dict(rule.dimensions),
                        "horizon_seconds": rule.horizon_seconds,
                    }
                    for rule in DEFAULT_RULES
                ],
                "feedback_exclusions": [
                    "perf.thread.*: counters belong to the telemetry collector thread",
                    "process.*: own-process CPU/RAM/thread metrics excluded from musical input",
                    "network.interface.*: per-interface components excluded; only one "
                    "selected aggregate is considered",
                    "inventory metrics: static descriptions and counts are not musical activity",
                    "loopback: network input rejected unless that interface was "
                    "explicitly selected",
                ],
            },
        }
        print(json.dumps(result, ensure_ascii=False, indent=None if args.compact else 2))
        return 0
    except KeyboardInterrupt:
        return 130
    finally:
        sampler.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
