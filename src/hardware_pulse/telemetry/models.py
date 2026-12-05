"""Immutable, JSON-safe telemetry values and snapshots."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import StrEnum
from typing import TypeAlias

MetricValue: TypeAlias = int | float | str | bool | None


class MetricStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    UNSUPPORTED = "UNSUPPORTED"
    UNAVAILABLE = "UNAVAILABLE"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    ERROR = "ERROR"
    STALE = "STALE"
    WARMING_UP = "WARMING_UP"


class MetricKind(StrEnum):
    GAUGE = "gauge"
    COUNTER = "counter"
    RATE = "rate"
    DELTA = "delta"
    INVENTORY = "inventory"


class TelemetryScope(StrEnum):
    HOST_NATIVE = "host_native"
    WSL_GUEST = "wsl_guest"
    CONTAINER = "container"
    OTHER_ENVIRONMENT = "other_environment"
    UNKNOWN = "unknown"


class MeasurementScope(StrEnum):
    SYSTEM = "system"
    PROCESS = "process"
    THREAD = "thread"
    DEVICE = "device"
    CPU = "cpu"


@dataclass(frozen=True, slots=True)
class EnvironmentInfo:
    os_name: str
    os_release: str
    architecture: str
    python_version: str
    scope: TelemetryScope
    containerized: bool = False

    def __post_init__(self) -> None:
        for name in ("os_name", "os_release", "architecture", "python_version"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} precisa ser texto não vazio.")
        if not isinstance(self.scope, TelemetryScope):
            raise ValueError("scope precisa ser TelemetryScope.")
        if not isinstance(self.containerized, bool):
            raise ValueError("containerized precisa ser booleano.")


@dataclass(frozen=True, slots=True)
class MetricSample:
    name: str
    value: MetricValue
    unit: str
    kind: MetricKind
    status: MetricStatus
    source: str
    timestamp_monotonic: float
    timestamp_utc: datetime
    scope: TelemetryScope
    device_id: str | None = None
    message: str | None = None
    stale_after_seconds: float | None = None
    measurement_scope: MeasurementScope | None = None
    window_seconds: float | None = None
    derivation: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Métrica precisa ser identificada.")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("Métrica e fonte precisam ser identificadas.")
        if not isinstance(self.unit, str) or not self.unit.strip():
            raise ValueError("Unidade precisa ser identificada.")
        if not isinstance(self.kind, MetricKind) or not isinstance(self.status, MetricStatus):
            raise ValueError("kind e status precisam usar os enums definidos.")
        if not isinstance(self.scope, TelemetryScope):
            raise ValueError("scope precisa ser TelemetryScope.")
        if self.measurement_scope is not None and not isinstance(
            self.measurement_scope, MeasurementScope
        ):
            raise ValueError("measurement_scope precisa ser MeasurementScope ou None.")
        if (
            isinstance(self.timestamp_monotonic, bool)
            or not isinstance(self.timestamp_monotonic, (int, float))
            or not math.isfinite(self.timestamp_monotonic)
            or self.timestamp_monotonic < 0
        ):
            raise ValueError("timestamp_monotonic deve ser finito e não negativo.")
        if not isinstance(self.timestamp_utc, datetime) or self.timestamp_utc.utcoffset() is None:
            raise ValueError("timestamp_utc deve incluir fuso horário.")
        if self.value is not None and not isinstance(self.value, (int, float, str, bool)):
            raise ValueError("Valor de métrica precisa ser escalar JSON ou None.")
        if isinstance(self.value, float) and not math.isfinite(self.value):
            raise ValueError("Valores de métrica não podem ser NaN ou Infinity.")
        if self.device_id is not None and (
            not isinstance(self.device_id, str) or not self.device_id.strip()
        ):
            raise ValueError("device_id precisa ser texto não vazio ou None.")
        if self.message is not None and not isinstance(self.message, str):
            raise ValueError("message precisa ser texto ou None.")
        if self.window_seconds is not None and (
            isinstance(self.window_seconds, bool)
            or not isinstance(self.window_seconds, (int, float))
            or not math.isfinite(self.window_seconds)
            or self.window_seconds <= 0
        ):
            raise ValueError("window_seconds deve ser finito e positivo ou None.")
        if self.derivation is not None and not isinstance(self.derivation, str):
            raise ValueError("derivation precisa ser texto ou None.")
        if (
            self.status
            in {
                MetricStatus.UNSUPPORTED,
                MetricStatus.UNAVAILABLE,
                MetricStatus.PERMISSION_DENIED,
                MetricStatus.ERROR,
                MetricStatus.WARMING_UP,
            }
            and self.value is not None
        ):
            raise ValueError(f"Métrica {self.status} deve usar value=None.")
        if self.status == MetricStatus.AVAILABLE and self.value is None:
            raise ValueError("Métrica disponível deve conter valor, inclusive zero medido.")
        if self.stale_after_seconds is not None and (
            not math.isfinite(self.stale_after_seconds) or self.stale_after_seconds <= 0
        ):
            raise ValueError("stale_after_seconds deve ser finito e positivo.")

    def age_seconds(self, now_monotonic: float) -> float:
        if (
            isinstance(now_monotonic, bool)
            or not isinstance(now_monotonic, (int, float))
            or not math.isfinite(now_monotonic)
            or now_monotonic < self.timestamp_monotonic
        ):
            raise ValueError("now_monotonic deve ser finito e não negativo.")
        return now_monotonic - self.timestamp_monotonic

    def status_at(self, now_monotonic: float) -> MetricStatus:
        if (
            self.status == MetricStatus.AVAILABLE
            and self.stale_after_seconds is not None
            and self.age_seconds(now_monotonic) > self.stale_after_seconds
        ):
            return MetricStatus.STALE
        return self.status

    def to_dict(self, now_monotonic: float) -> dict[str, object]:
        return {
            "name": self.name,
            "value": self.value,
            "unit": self.unit,
            "kind": self.kind.value,
            "status": self.status_at(now_monotonic).value,
            "source": self.source,
            "timestamp_monotonic": self.timestamp_monotonic,
            "timestamp_utc": self.timestamp_utc.astimezone(timezone.utc).isoformat(),
            "scope": self.scope.value,
            "measurement_scope": (
                self.measurement_scope.value if self.measurement_scope is not None else None
            ),
            "window_seconds": self.window_seconds,
            "derivation": self.derivation,
            "device_id": self.device_id,
            "age_seconds": self.age_seconds(now_monotonic),
            "message": self.message,
        }

    def with_status(self, status: MetricStatus, message: str | None = None) -> MetricSample:
        value = self.value if status == MetricStatus.STALE else None
        return replace(self, value=value, status=status, message=message or self.message)


@dataclass(frozen=True, slots=True)
class CollectorCapability:
    collector: str
    status: MetricStatus
    source: str
    scope: TelemetryScope
    message: str | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.collector, str)
            or not self.collector.strip()
            or not isinstance(self.source, str)
            or not self.source.strip()
        ):
            raise ValueError("Capability precisa identificar coletor e fonte.")
        if not isinstance(self.status, MetricStatus) or not isinstance(self.scope, TelemetryScope):
            raise ValueError("Capability usa status ou scope inválido.")
        if self.message is not None and not isinstance(self.message, str):
            raise ValueError("message precisa ser texto ou None.")


@dataclass(frozen=True, slots=True)
class TelemetrySnapshot:
    snapshot_id: int
    created_monotonic: float
    created_utc: datetime
    environment: EnvironmentInfo
    metrics: tuple[MetricSample, ...]
    capabilities: tuple[CollectorCapability, ...]

    def __post_init__(self) -> None:
        if (
            isinstance(self.snapshot_id, bool)
            or not isinstance(self.snapshot_id, int)
            or self.snapshot_id < 0
        ):
            raise ValueError("snapshot_id deve ser não negativo.")
        if (
            isinstance(self.created_monotonic, bool)
            or not isinstance(self.created_monotonic, (int, float))
            or not math.isfinite(self.created_monotonic)
            or self.created_monotonic < 0
        ):
            raise ValueError("created_monotonic deve ser finito e não negativo.")
        if not isinstance(self.created_utc, datetime) or self.created_utc.utcoffset() is None:
            raise ValueError("created_utc deve incluir fuso horário.")
        if not isinstance(self.environment, EnvironmentInfo):
            raise ValueError("environment precisa ser EnvironmentInfo.")
        if not isinstance(self.metrics, tuple) or not all(
            isinstance(metric, MetricSample) for metric in self.metrics
        ):
            raise ValueError("metrics precisa ser uma tupla de MetricSample.")
        if not isinstance(self.capabilities, tuple) or not all(
            isinstance(capability, CollectorCapability) for capability in self.capabilities
        ):
            raise ValueError("capabilities precisa ser uma tupla de CollectorCapability.")
        keys = [(metric.name, metric.device_id) for metric in self.metrics]
        if len(keys) != len(set(keys)):
            raise ValueError("Snapshot não pode conter métricas duplicadas.")
        if any(metric.timestamp_monotonic > self.created_monotonic for metric in self.metrics):
            raise ValueError("Snapshot não pode conter métrica posterior à publicação.")
        capability_names = [capability.collector for capability in self.capabilities]
        if len(capability_names) != len(set(capability_names)):
            raise ValueError("Snapshot não pode conter capabilities duplicadas.")

    def get(self, name: str, device_id: str | None = None) -> MetricSample | None:
        for metric in self.metrics:
            if metric.name == name and metric.device_id == device_id:
                return metric
        return None

    def to_dict(self, now_monotonic: float) -> dict[str, object]:
        if (
            isinstance(now_monotonic, bool)
            or not isinstance(now_monotonic, (int, float))
            or not math.isfinite(now_monotonic)
            or now_monotonic < self.created_monotonic
        ):
            raise ValueError("now_monotonic deve ser finito e não anterior ao snapshot.")
        age = now_monotonic - self.created_monotonic
        return {
            "snapshot_id": self.snapshot_id,
            "created_monotonic": self.created_monotonic,
            "created_utc": self.created_utc.astimezone(timezone.utc).isoformat(),
            "age_seconds": age,
            "environment": {
                "os_name": self.environment.os_name,
                "os_release": self.environment.os_release,
                "architecture": self.environment.architecture,
                "python_version": self.environment.python_version,
                "scope": self.environment.scope.value,
                "containerized": self.environment.containerized,
            },
            "metrics": [metric.to_dict(now_monotonic) for metric in self.metrics],
            "capabilities": [
                {
                    "collector": capability.collector,
                    "status": capability.status.value,
                    "source": capability.source,
                    "scope": capability.scope.value,
                    "message": capability.message,
                }
                for capability in self.capabilities
            ],
        }
