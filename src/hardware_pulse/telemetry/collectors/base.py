"""Shared metric factory and small contracts for independently scheduled collectors."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from hardware_pulse.telemetry.models import (
    CollectorCapability,
    EnvironmentInfo,
    MeasurementScope,
    MetricKind,
    MetricSample,
    MetricStatus,
    MetricValue,
)


@dataclass(frozen=True, slots=True)
class CollectorBatch:
    samples: tuple[MetricSample, ...]
    capabilities: tuple[CollectorCapability, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.samples, tuple) or not all(
            isinstance(sample, MetricSample) for sample in self.samples
        ):
            raise ValueError("samples precisa ser uma tupla de MetricSample.")
        if not isinstance(self.capabilities, tuple) or not all(
            isinstance(capability, CollectorCapability) for capability in self.capabilities
        ):
            raise ValueError("capabilities precisa ser uma tupla de CollectorCapability.")


class MetricCollector(Protocol):
    name: str

    def start(self) -> None: ...

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch: ...

    def shutdown(self) -> None: ...


class BaseCollector:
    name = "base"
    source = "psutil"
    stale_after_multiplier = 3.0

    def __init__(self, *, scope=None, interval_seconds: float = 1.0) -> None:
        from hardware_pulse.telemetry.collectors.system import detect_environment

        self.environment: EnvironmentInfo = detect_environment()
        self.scope = scope or self.environment.scope
        self.interval_seconds = interval_seconds

    @staticmethod
    def _error_status(error: Exception) -> MetricStatus:
        return failure_status(error)

    def start(self) -> None:
        pass

    def shutdown(self) -> None:
        pass

    def metric(
        self,
        name: str,
        value: MetricValue,
        unit: str,
        kind: MetricKind,
        status: MetricStatus,
        now: float,
        wall_time: datetime,
        *,
        device_id: str | None = None,
        message: str | None = None,
        source: str | None = None,
        measurement_scope: MeasurementScope | None = None,
        window_seconds: float | None = None,
        derivation: str | None = None,
    ) -> MetricSample:
        if isinstance(value, float) and not math.isfinite(value):
            status = MetricStatus.ERROR
            value = None
            message = "Fonte retornou valor numérico não finito."
        return MetricSample(
            name=name,
            value=value,
            unit=unit,
            kind=kind,
            status=status,
            source=source or self.source,
            timestamp_monotonic=now,
            timestamp_utc=wall_time,
            scope=self.scope,
            device_id=device_id,
            message=message,
            stale_after_seconds=self.interval_seconds * self.stale_after_multiplier,
            measurement_scope=measurement_scope,
            window_seconds=window_seconds,
            derivation=derivation,
        )

    def capability(
        self, status: MetricStatus, message: str | None = None, *, source: str | None = None
    ) -> CollectorCapability:
        return CollectorCapability(
            collector=self.name,
            status=status,
            source=source or self.source,
            scope=self.scope,
            message=message,
        )

    def unavailable(
        self,
        metric_names: tuple[tuple[str, str, MetricKind], ...],
        status: MetricStatus,
        message: str,
        now: float,
        wall_time: datetime,
    ) -> CollectorBatch:
        samples = tuple(
            self.metric(name, None, unit, kind, status, now, wall_time, message=message)
            for name, unit, kind in metric_names
        )
        return CollectorBatch(samples, (self.capability(status, message),))


def failure_status(error: Exception) -> MetricStatus:
    if isinstance(error, PermissionError):
        return MetricStatus.PERMISSION_DENIED
    if isinstance(error, NotImplementedError):
        return MetricStatus.UNSUPPORTED
    return MetricStatus.ERROR


def safe_error_message(error: Exception) -> str:
    """Avoid returning paths, command lines, or arbitrary exception payloads to the API."""
    return type(error).__name__
