"""Per-device cumulative counter baselines with reset and irregular-interval handling."""

from __future__ import annotations

import math
from dataclasses import dataclass

from hardware_pulse.telemetry.models import MetricStatus


@dataclass(frozen=True, slots=True)
class RateResult:
    rates: dict[str, float] | None
    status: MetricStatus
    message: str | None = None
    window_seconds: float | None = None


class CounterBaselines:
    def __init__(self) -> None:
        self._previous: dict[str, tuple[float, dict[str, int | float]]] = {}

    def update(self, device_id: str, counters: dict[str, int | float], now: float) -> RateResult:
        if not math.isfinite(now) or now < 0:
            return RateResult(None, MetricStatus.ERROR, "Relógio monotônico inválido.")
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
            for value in counters.values()
        ):
            return RateResult(None, MetricStatus.ERROR, "Contador cumulativo inválido.")

        previous = self._previous.get(device_id)
        self._previous[device_id] = (now, counters.copy())
        if previous is None:
            return RateResult(None, MetricStatus.WARMING_UP, "Aguardando segunda amostra.")

        previous_time, previous_counters = previous
        elapsed = now - previous_time
        if elapsed <= 0 or not math.isfinite(elapsed):
            return RateResult(None, MetricStatus.WARMING_UP, "Intervalo monotônico insuficiente.")
        if set(counters) != set(previous_counters) or any(
            counters[key] < previous_counters[key] for key in counters
        ):
            return RateResult(None, MetricStatus.WARMING_UP, "Contador reiniciado ou redefinido.")

        return RateResult(
            {name: (value - previous_counters[name]) / elapsed for name, value in counters.items()},
            MetricStatus.AVAILABLE,
            window_seconds=elapsed,
        )

    def retain_devices(self, current_devices: set[str]) -> set[str]:
        removed = set(self._previous) - current_devices
        for device_id in removed:
            self._previous.pop(device_id, None)
        return removed

    def discard_device(self, device_id: str) -> None:
        self._previous.pop(device_id, None)
