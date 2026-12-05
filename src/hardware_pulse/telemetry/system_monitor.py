"""Deprecated compatibility facade over the independent telemetry sampler."""

from __future__ import annotations

import time
from typing import Any

from hardware_pulse.telemetry.sampler import TelemetrySampler


class SystemMonitor:
    """Keep former imports working without restoring request-driven collection.

    New application code should depend on ``TelemetrySampler`` and consume its
    immutable snapshots directly. ``get_detailed_stats`` is retained as a
    compatibility serializer; it never triggers a collection.
    """

    def __init__(self, sampler: TelemetrySampler | None = None) -> None:
        self.sampler = sampler or TelemetrySampler()

    @property
    def started(self) -> bool:
        return self.sampler.started

    def start(self) -> None:
        self.sampler.start()

    def get_snapshot(self):
        return self.sampler.get_snapshot()

    def get_detailed_stats(self) -> dict[str, Any]:
        snapshot = self.sampler.get_snapshot()
        return {
            "initialized": snapshot.snapshot_id > 0,
            "telemetry": snapshot.to_dict(self.sampler.clock()),
        }

    def shutdown(self) -> None:
        self.sampler.shutdown()


def get_detailed_stats() -> dict[str, Any]:
    """Compatibility one-shot reader; waits briefly for the sampler's first snapshot."""
    monitor = SystemMonitor()
    monitor.start()
    try:
        deadline = time.monotonic() + 2.0
        while monitor.get_snapshot().snapshot_id == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        return monitor.get_detailed_stats()
    finally:
        monitor.shutdown()
