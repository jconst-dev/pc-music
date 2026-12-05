"""Resource use of the current Hardware Pulse process only."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import psutil

from hardware_pulse.telemetry.collectors.base import BaseCollector, CollectorBatch
from hardware_pulse.telemetry.models import MetricKind, MetricStatus


class ProcessCollector(BaseCollector):
    name = "process"
    source = "psutil.Process(current_process)"

    def __init__(self, provider: Any = psutil) -> None:
        super().__init__(interval_seconds=1.0)
        self.provider = provider
        self._process = None
        self._started_at: float | None = None
        self._first_cpu_sample = True

    def start(self) -> None:
        self._process = self.provider.Process()

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        if self._process is None:
            self.start()
        if self._started_at is None:
            self._started_at = now
        process = self._process
        samples = []
        try:
            cpu_percent = process.cpu_percent(interval=None)
            status = MetricStatus.WARMING_UP if self._first_cpu_sample else MetricStatus.AVAILABLE
            samples.append(
                self.metric(
                    "process.cpu_percent_one_core",
                    cpu_percent if status == MetricStatus.AVAILABLE else None,
                    "percent_of_one_logical_cpu",
                    MetricKind.GAUGE,
                    status,
                    now,
                    wall_time,
                    message="Aguardando intervalo entre amostras."
                    if status == MetricStatus.WARMING_UP
                    else None,
                )
            )
        except Exception as exc:
            status = self._error_status(exc)
            samples.append(
                self.metric(
                    "process.cpu_percent_one_core",
                    None,
                    "percent_of_one_logical_cpu",
                    MetricKind.GAUGE,
                    status,
                    now,
                    wall_time,
                    message=type(exc).__name__,
                )
            )
        finally:
            self._first_cpu_sample = False

        try:
            memory = process.memory_info()
        except Exception as exc:
            status = self._error_status(exc)
            for name in ("rss_bytes", "vms_bytes"):
                samples.append(
                    self.metric(
                        f"process.memory.{name}",
                        None,
                        "bytes",
                        MetricKind.GAUGE,
                        status,
                        now,
                        wall_time,
                        message=type(exc).__name__,
                    )
                )
        else:
            samples.extend(
                (
                    self.metric(
                        "process.memory.rss_bytes",
                        memory.rss,
                        "bytes",
                        MetricKind.GAUGE,
                        MetricStatus.AVAILABLE,
                        now,
                        wall_time,
                    ),
                    self.metric(
                        "process.memory.vms_bytes",
                        memory.vms,
                        "bytes",
                        MetricKind.GAUGE,
                        MetricStatus.AVAILABLE,
                        now,
                        wall_time,
                    ),
                )
            )

        try:
            thread_count = process.num_threads()
            status = MetricStatus.AVAILABLE
            message = None
        except Exception as exc:
            thread_count = None
            status = self._error_status(exc)
            message = type(exc).__name__
        samples.append(
            self.metric(
                "process.thread_count",
                thread_count,
                "threads",
                MetricKind.GAUGE,
                status,
                now,
                wall_time,
                message=message,
            )
        )

        uptime = max(0.0, now - (self._started_at if self._started_at is not None else now))
        samples.append(
            self.metric(
                "process.uptime_seconds",
                uptime,
                "seconds",
                MetricKind.GAUGE,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            )
        )
        available = any(sample.status == MetricStatus.AVAILABLE for sample in samples)
        return CollectorBatch(
            tuple(samples),
            (self.capability(MetricStatus.AVAILABLE if available else MetricStatus.ERROR),),
        )
