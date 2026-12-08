"""Bounded, explainable transformation of real telemetry into musical dimensions.

This module consumes immutable telemetry snapshots only. It does not collect data,
start audio, infer musical theory, or generate composition events.
"""

from __future__ import annotations

import math
import statistics
import threading
import time
from collections import deque
from dataclasses import dataclass, replace

from hardware_pulse.config import ConfigurationError, MusicalMappingConfig
from hardware_pulse.telemetry.models import (
    MeasurementScope,
    MetricKind,
    MetricSample,
    MetricStatus,
    TelemetrySnapshot,
)

DIMENSIONS = (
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
)


@dataclass(frozen=True, slots=True)
class MusicalRule:
    metric_name: str
    unit: str
    kind: MetricKind
    source: str
    measurement_scopes: tuple[MeasurementScope | None, ...]
    normalization: str
    dimensions: tuple[tuple[str, float], ...]
    horizon_seconds: float = 5.0
    scale: str | float = 100.0
    device_scoped: bool = False
    required_network_alias: bool = False


@dataclass(frozen=True, slots=True)
class SampleRejection:
    metric_name: str
    device_id: str | None
    status: str
    reason: str
    timestamp_monotonic: float

    def __post_init__(self) -> None:
        if not self.metric_name or not self.status or not self.reason:
            raise ValueError("Rejeição deve identificar métrica, estado e motivo.")
        if not math.isfinite(self.timestamp_monotonic) or self.timestamp_monotonic < 0:
            raise ValueError("Timestamp de rejeição inválido.")


@dataclass(frozen=True, slots=True)
class HorizonFeatures:
    name: str
    window_seconds: float
    sample_count: int
    minimum: float
    maximum: float
    mean: float
    median: float
    percentile_05: float
    percentile_95: float
    median_absolute_deviation: float
    trend_per_second: float
    volatility: float
    peak_count: int
    active_duration_seconds: float
    persistence: float
    relative_intensity: float
    confidence: float
    first_sample_monotonic: float = 0.0
    last_sample_monotonic: float = 0.0
    computed_at_monotonic: float = 0.0
    refresh_interval_seconds: float = 0.25
    source_window_quality: float = 1.0
    reused: bool = False

    def __post_init__(self) -> None:
        numeric = (
            self.window_seconds,
            self.minimum,
            self.maximum,
            self.mean,
            self.median,
            self.percentile_05,
            self.percentile_95,
            self.median_absolute_deviation,
            self.trend_per_second,
            self.volatility,
            self.active_duration_seconds,
            self.persistence,
            self.relative_intensity,
            self.confidence,
            self.first_sample_monotonic,
            self.last_sample_monotonic,
            self.computed_at_monotonic,
            self.refresh_interval_seconds,
            self.source_window_quality,
        )
        if (
            not self.name
            or self.sample_count < 1
            or any(not math.isfinite(value) for value in numeric)
        ):
            raise ValueError("Horizonte temporal contém valor ou metadado inválido.")
        if self.window_seconds <= 0 or self.volatility < 0 or self.median_absolute_deviation < 0:
            raise ValueError("Janela e dispersão devem ser positivas ou não negativas.")
        if (
            self.first_sample_monotonic < 0
            or self.last_sample_monotonic < self.first_sample_monotonic
            or self.computed_at_monotonic < self.last_sample_monotonic
            or self.refresh_interval_seconds <= 0
        ):
            raise ValueError("Proveniência ou frequência do horizonte inválida.")
        if any(
            not 0.0 <= value <= 1.0
            for value in (
                self.persistence,
                self.relative_intensity,
                self.confidence,
                self.source_window_quality,
            )
        ):
            raise ValueError("Qualidades do horizonte devem estar entre 0 e 1.")


@dataclass(frozen=True, slots=True)
class MetricFeature:
    metric_name: str
    device_id: str | None
    source: str
    unit: str
    signal_unit: str
    kind: str
    status: str
    current: float
    signal_value: float
    sample_count: int
    window_seconds: float
    minimum: float
    maximum: float
    median: float
    median_absolute_deviation: float
    percentile_05: float
    percentile_95: float
    trend_per_second: float
    volatility: float
    peak_count: int
    active_duration_seconds: float
    persistence: float
    relative_intensity: float
    confidence: float
    last_timestamp_monotonic: float
    last_timestamp_utc: str
    derivation: str | None
    horizons: tuple[HorizonFeatures, ...]
    computed_at_monotonic: float = 0.0
    statistics_last_sample_monotonic: float = 0.0
    reused: bool = False

    def __post_init__(self) -> None:
        numeric = (
            self.current,
            self.signal_value,
            self.window_seconds,
            self.minimum,
            self.maximum,
            self.median,
            self.median_absolute_deviation,
            self.percentile_05,
            self.percentile_95,
            self.trend_per_second,
            self.volatility,
            self.active_duration_seconds,
            self.persistence,
            self.relative_intensity,
            self.confidence,
            self.last_timestamp_monotonic,
            self.computed_at_monotonic,
            self.statistics_last_sample_monotonic,
        )
        if (
            not self.unit
            or not self.signal_unit
            or any(not math.isfinite(value) for value in numeric)
        ):
            raise ValueError("Features precisam conter apenas valores finitos.")
        if (
            self.sample_count < 1
            or self.window_seconds <= 0
            or self.statistics_last_sample_monotonic > self.computed_at_monotonic
        ):
            raise ValueError("Feature exige amostras e janela positivas.")
        if not 0.0 <= self.persistence <= 1.0 or not 0.0 <= self.relative_intensity <= 1.0:
            raise ValueError("Persistência e intensidade relativa devem estar entre 0 e 1.")
        if not 0.0 <= self.confidence <= 1.0 or self.volatility < 0:
            raise ValueError("Confiança deve estar entre 0 e 1 e volatilidade não negativa.")
        if self.median_absolute_deviation < 0 or not self.horizons:
            raise ValueError("Feature exige dispersão robusta e horizontes temporais.")


@dataclass(frozen=True, slots=True)
class NormalizedSignal:
    metric_name: str
    device_id: str | None
    source: str
    input_unit: str
    unit: str
    value: float
    status: str
    confidence: float
    transformation: str
    scale: float
    normalizer_ceiling: float
    window_seconds: float
    timestamp_monotonic: float
    derivation: str | None

    def __post_init__(self) -> None:
        if not self.metric_name or not self.source or not self.input_unit:
            raise ValueError(
                "Sinal normalizado deve identificar métrica, fonte e unidade de entrada."
            )
        if self.unit != "normalized_0_to_1":
            raise ValueError("Sinal normalizado deve usar unidade normalized_0_to_1.")
        if not math.isfinite(self.value) or not 0.0 <= self.value <= 1.0:
            raise ValueError("Sinal normalizado deve ser finito e estar entre 0 e 1.")
        if not math.isfinite(self.confidence) or not 0.0 <= self.confidence <= 1.0:
            raise ValueError("Confiança do sinal deve estar entre 0 e 1.")
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ValueError("Escala do sinal deve ser finita e positiva.")
        if not math.isfinite(self.normalizer_ceiling) or not 0.25 <= self.normalizer_ceiling <= 1.0:
            raise ValueError("Teto adaptativo deve estar entre 0.25 e 1.")
        if not math.isfinite(self.window_seconds) or self.window_seconds <= 0:
            raise ValueError("Janela do sinal deve ser finita e positiva.")


@dataclass(frozen=True, slots=True)
class MappingContribution:
    metric_name: str
    device_id: str | None
    source: str
    input_unit: str
    normalized_unit: str
    input_value: float
    normalized_value: float
    configured_weight: float
    effective_weight: float
    timestamp_monotonic: float
    window_seconds: float
    transformation: str
    derivation: str | None

    def __post_init__(self) -> None:
        numeric = (
            self.input_value,
            self.normalized_value,
            self.configured_weight,
            self.effective_weight,
            self.timestamp_monotonic,
            self.window_seconds,
        )
        if (
            not self.metric_name
            or not self.source
            or not self.input_unit
            or self.normalized_unit != "normalized_0_to_1"
            or any(not math.isfinite(value) for value in numeric)
        ):
            raise ValueError("Contribuição musical contém metadado ou número inválido.")
        if (
            not 0 <= self.normalized_value <= 1
            or min(self.configured_weight, self.effective_weight) < 0
        ):
            raise ValueError("Contribuição musical fora dos limites permitidos.")
        if self.timestamp_monotonic < 0 or self.window_seconds <= 0:
            raise ValueError("Timestamp ou janela de contribuição inválidos.")


@dataclass(frozen=True, slots=True)
class MusicalDimension:
    name: str
    value: float | None
    unit: str
    status: str
    confidence: float
    quality: float
    sources: tuple[str, ...]
    contributions: tuple[MappingContribution, ...]
    measured_at_monotonic: float | None
    updated_at_monotonic: float
    window_seconds: float | None
    consumed_by_composer: bool
    degraded: bool
    message: str | None = None

    def __post_init__(self) -> None:
        if self.name not in DIMENSIONS or self.unit != "normalized_0_to_1":
            raise ValueError("Dimensão musical ou unidade desconhecida.")
        if self.value is not None and (
            not math.isfinite(self.value) or not 0.0 <= self.value <= 1.0
        ):
            raise ValueError("Dimensão musical deve ser finita e estar entre 0 e 1.")
        for name, value in (("confidence", self.confidence), ("quality", self.quality)):
            if not math.isfinite(value) or not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} deve estar entre 0 e 1.")
        if not math.isfinite(self.updated_at_monotonic) or self.updated_at_monotonic < 0:
            raise ValueError("Timestamp de atualização inválido.")
        if self.window_seconds is not None and (
            not math.isfinite(self.window_seconds) or self.window_seconds <= 0
        ):
            raise ValueError("Janela da dimensão inválida.")
        if self.value is None and self.status == MetricStatus.AVAILABLE.value:
            raise ValueError("Dimensão AVAILABLE deve conter valor medido.")


@dataclass(frozen=True, slots=True)
class MappingSnapshot:
    snapshot_id: int
    telemetry_snapshot_id: int
    created_monotonic: float
    environment_scope: str
    dimensions: tuple[MusicalDimension, ...]
    features: tuple[MetricFeature, ...]
    normalized_signals: tuple[NormalizedSignal, ...]
    rejections: tuple[SampleRejection, ...]
    accepted_samples: int
    duplicate_samples: int
    accepted_samples_total: int
    duplicate_samples_total: int
    rejected_samples_total: int
    degraded: bool
    features_recalculated: int = 0
    features_reused: int = 0
    horizons_recalculated: int = 0
    horizons_reused: int = 0
    dimensions_recalculated: int = 0
    dimensions_reused: int = 0
    features_recalculated_total: int = 0
    features_reused_total: int = 0
    horizons_recalculated_total: int = 0
    horizons_reused_total: int = 0
    dimensions_recalculated_total: int = 0
    dimensions_reused_total: int = 0
    processing_duration_seconds: float = 0.0

    def __post_init__(self) -> None:
        if self.snapshot_id < 0 or self.telemetry_snapshot_id < 0:
            raise ValueError("Identificadores de snapshot devem ser não negativos.")
        if (
            min(
                self.accepted_samples,
                self.duplicate_samples,
                self.accepted_samples_total,
                self.duplicate_samples_total,
                self.rejected_samples_total,
                self.features_recalculated,
                self.features_reused,
                self.horizons_recalculated,
                self.horizons_reused,
                self.dimensions_recalculated,
                self.dimensions_reused,
                self.features_recalculated_total,
                self.features_reused_total,
                self.horizons_recalculated_total,
                self.horizons_reused_total,
                self.dimensions_recalculated_total,
                self.dimensions_reused_total,
            )
            < 0
        ):
            raise ValueError("Contagens do mapeamento devem ser não negativas.")
        if not math.isfinite(self.created_monotonic) or self.created_monotonic < 0:
            raise ValueError("Timestamp do mapeamento inválido.")
        if (
            not math.isfinite(self.processing_duration_seconds)
            or self.processing_duration_seconds < 0
        ):
            raise ValueError("Duração do mapeamento inválida.")
        if len({item.name for item in self.dimensions}) != len(self.dimensions):
            raise ValueError("MappingSnapshot não pode duplicar dimensões.")
        if len(self.rejections) > 512:
            raise ValueError("O diagnóstico de rejeições excedeu o limite.")

    def to_dict(self, now_monotonic: float | None = None) -> dict[str, object]:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        if (
            isinstance(now, bool)
            or not isinstance(now, (int, float))
            or not math.isfinite(now)
            or now < self.created_monotonic
        ):
            raise ValueError("now_monotonic deve ser finito e não anterior ao snapshot.")

        def contribution_dict(item: MappingContribution) -> dict[str, object]:
            return {
                "metric_name": item.metric_name,
                "device_id": item.device_id,
                "source": item.source,
                "input_unit": item.input_unit,
                "normalized_unit": item.normalized_unit,
                "input_value": item.input_value,
                "normalized_value": item.normalized_value,
                "configured_weight": item.configured_weight,
                "effective_weight": item.effective_weight,
                "timestamp_monotonic": item.timestamp_monotonic,
                "age_seconds": max(0.0, now - item.timestamp_monotonic),
                "window_seconds": item.window_seconds,
                "transformation": item.transformation,
                "derivation": item.derivation,
            }

        return {
            "snapshot_id": self.snapshot_id,
            "telemetry_snapshot_id": self.telemetry_snapshot_id,
            "created_monotonic": self.created_monotonic,
            "age_seconds": now - self.created_monotonic,
            "environment_scope": self.environment_scope,
            "accepted_samples": self.accepted_samples,
            "duplicate_samples": self.duplicate_samples,
            "accepted_samples_total": self.accepted_samples_total,
            "duplicate_samples_total": self.duplicate_samples_total,
            "rejected_samples_total": self.rejected_samples_total,
            "degraded": self.degraded,
            "features_recalculated": self.features_recalculated,
            "features_reused": self.features_reused,
            "horizons_recalculated": self.horizons_recalculated,
            "horizons_reused": self.horizons_reused,
            "dimensions_recalculated": self.dimensions_recalculated,
            "dimensions_reused": self.dimensions_reused,
            "features_recalculated_total": self.features_recalculated_total,
            "features_reused_total": self.features_reused_total,
            "horizons_recalculated_total": self.horizons_recalculated_total,
            "horizons_reused_total": self.horizons_reused_total,
            "dimensions_recalculated_total": self.dimensions_recalculated_total,
            "dimensions_reused_total": self.dimensions_reused_total,
            "processing_duration_seconds": self.processing_duration_seconds,
            "dimensions": [
                {
                    "name": dimension.name,
                    "value": dimension.value,
                    "unit": dimension.unit,
                    "status": dimension.status,
                    "confidence": dimension.confidence,
                    "quality": dimension.quality,
                    "sources": list(dimension.sources),
                    "contributions": [contribution_dict(item) for item in dimension.contributions],
                    "measured_at_monotonic": dimension.measured_at_monotonic,
                    "age_seconds": (
                        None
                        if dimension.measured_at_monotonic is None
                        else max(0.0, now - dimension.measured_at_monotonic)
                    ),
                    "updated_at_monotonic": dimension.updated_at_monotonic,
                    "window_seconds": dimension.window_seconds,
                    "consumed_by_composer": dimension.consumed_by_composer,
                    "degraded": dimension.degraded,
                    "message": dimension.message,
                }
                for dimension in self.dimensions
            ],
            "features": [
                {
                    "metric_name": feature.metric_name,
                    "device_id": feature.device_id,
                    "source": feature.source,
                    "unit": feature.unit,
                    "signal_unit": feature.signal_unit,
                    "kind": feature.kind,
                    "status": feature.status,
                    "current": feature.current,
                    "signal_value": feature.signal_value,
                    "sample_count": feature.sample_count,
                    "window_seconds": feature.window_seconds,
                    "minimum": feature.minimum,
                    "maximum": feature.maximum,
                    "median": feature.median,
                    "median_absolute_deviation": feature.median_absolute_deviation,
                    "percentile_05": feature.percentile_05,
                    "percentile_95": feature.percentile_95,
                    "trend_per_second": feature.trend_per_second,
                    "volatility": feature.volatility,
                    "peak_count": feature.peak_count,
                    "active_duration_seconds": feature.active_duration_seconds,
                    "persistence": feature.persistence,
                    "relative_intensity": feature.relative_intensity,
                    "confidence": feature.confidence,
                    "last_timestamp_monotonic": feature.last_timestamp_monotonic,
                    "last_timestamp_utc": feature.last_timestamp_utc,
                    "derivation": feature.derivation,
                    "computed_at_monotonic": feature.computed_at_monotonic,
                    "statistics_last_sample_monotonic": feature.statistics_last_sample_monotonic,
                    "cache_age_seconds": max(0.0, now - feature.computed_at_monotonic),
                    "reused": feature.reused,
                    "horizons": [
                        {
                            "name": horizon.name,
                            "window_seconds": horizon.window_seconds,
                            "sample_count": horizon.sample_count,
                            "minimum": horizon.minimum,
                            "maximum": horizon.maximum,
                            "mean": horizon.mean,
                            "median": horizon.median,
                            "percentile_05": horizon.percentile_05,
                            "percentile_95": horizon.percentile_95,
                            "median_absolute_deviation": horizon.median_absolute_deviation,
                            "trend_per_second": horizon.trend_per_second,
                            "volatility": horizon.volatility,
                            "peak_count": horizon.peak_count,
                            "active_duration_seconds": horizon.active_duration_seconds,
                            "persistence": horizon.persistence,
                            "relative_intensity": horizon.relative_intensity,
                            "confidence": horizon.confidence,
                            "first_sample_monotonic": horizon.first_sample_monotonic,
                            "last_sample_monotonic": horizon.last_sample_monotonic,
                            "computed_at_monotonic": horizon.computed_at_monotonic,
                            "cache_age_seconds": max(0.0, now - horizon.computed_at_monotonic),
                            "refresh_interval_seconds": horizon.refresh_interval_seconds,
                            "reused": horizon.reused,
                        }
                        for horizon in feature.horizons
                    ],
                }
                for feature in self.features
            ],
            "normalized_signals": [
                {
                    "metric_name": signal.metric_name,
                    "device_id": signal.device_id,
                    "source": signal.source,
                    "input_unit": signal.input_unit,
                    "unit": signal.unit,
                    "value": signal.value,
                    "status": signal.status,
                    "confidence": signal.confidence,
                    "transformation": signal.transformation,
                    "scale": signal.scale,
                    "normalizer_ceiling": signal.normalizer_ceiling,
                    "window_seconds": signal.window_seconds,
                    "timestamp_monotonic": signal.timestamp_monotonic,
                    "derivation": signal.derivation,
                }
                for signal in self.normalized_signals
            ],
            "rejections": [
                {
                    "metric_name": rejection.metric_name,
                    "device_id": rejection.device_id,
                    "status": rejection.status,
                    "reason": rejection.reason,
                    "timestamp_monotonic": rejection.timestamp_monotonic,
                }
                for rejection in self.rejections
            ],
        }


# History point: an exact ``(timestamp, value, signal_value)`` tuple of floats/None.
# Exact tuples of atomic values are untracked by CPython's cyclic GC after their
# first young collection, so ~2048 points × every metric series stop being
# traversed by each full collection (Phase 12.1.2). A dataclass instance would
# stay tracked forever.
_Point = tuple
P_TIME, P_VALUE, P_SIGNAL = 0, 1, 2


@dataclass(slots=True)
class _FeatureCache:
    signature: tuple[object, ...]
    feature: MetricFeature
    signal: NormalizedSignal
    selected_horizon: HorizonFeatures
    horizons: dict[str, HorizonFeatures]


@dataclass(slots=True)
class _DimensionAggregate:
    fingerprint: tuple[object, ...]
    target: float | None
    contributions: tuple[MappingContribution, ...]
    measured_at: float | None
    window_seconds: float | None
    total_weight: float


@dataclass(slots=True)
class _DimensionState:
    value: float | None = None
    status: MetricStatus = MetricStatus.WARMING_UP
    confidence: float = 0.0
    quality: float = 0.0
    contributions: tuple[MappingContribution, ...] = ()
    measured_at: float | None = None
    changed_at: float = 0.0
    lost_at: float | None = None
    value_at_loss: float | None = None
    pending_target: float | None = None
    target_since: float = 0.0
    message: str | None = "Aguardando amostras elegíveis."


def _horizon_cache_counts(
    horizons: tuple[HorizonFeatures, ...], selected: HorizonFeatures
) -> tuple[int, int]:
    unique = {(item.window_seconds, item.reused) for item in (*horizons, selected)}
    recalculated = sum(not reused for _, reused in unique)
    reused = len(unique) - recalculated
    return recalculated, reused


def _rule(
    name: str,
    unit: str,
    kind: MetricKind,
    source: str,
    scopes: tuple[MeasurementScope | None, ...],
    normalization: str,
    dimensions: tuple[tuple[str, float], ...],
    *,
    horizon: float = 5.0,
    scale: str | float = 100.0,
    device_scoped: bool = False,
    network_alias: bool = False,
) -> MusicalRule:
    return MusicalRule(
        name,
        unit,
        kind,
        source,
        scopes,
        normalization,
        dimensions,
        horizon,
        scale,
        device_scoped,
        network_alias,
    )


_SYSTEM_SCOPES = (None, MeasurementScope.SYSTEM)
_DEVICE_SCOPES = (MeasurementScope.DEVICE,)
DEFAULT_RULES: tuple[MusicalRule, ...] = (
    _rule(
        "cpu.utilization.total_percent",
        "percent",
        MetricKind.GAUGE,
        "psutil",
        _SYSTEM_SCOPES,
        "percent",
        (
            ("energy", 0.65),
            ("tension", 0.0),
            ("rhythmic_density", 0.35),
            ("dynamics", 0.55),
            ("transition_pressure", 0.35),
        ),
    ),
    _rule(
        "memory.used_percent",
        "percent",
        MetricKind.GAUGE,
        "psutil",
        _SYSTEM_SCOPES,
        "percent",
        (
            ("tension", 0.0),
            ("texture_density", 0.70),
        ),
    ),
    _rule(
        "gpu.utilization_percent",
        "percent",
        MetricKind.GAUGE,
        "NVML",
        _DEVICE_SCOPES,
        "percent",
        (("energy", 0.35), ("tension", 0.0), ("texture_density", 0.30), ("brightness", 0.30)),
        device_scoped=True,
    ),
    _rule(
        "linux.pressure.cpu.some.avg10_percent",
        "percent",
        MetricKind.GAUGE,
        "linux.proc_pressure",
        (MeasurementScope.SYSTEM,),
        "percent",
        (("tension", 0.0), ("stability", 0.55)),
        horizon=10.0,
    ),
    _rule(
        "linux.pressure.memory.some.avg10_percent",
        "percent",
        MetricKind.GAUGE,
        "linux.proc_pressure",
        (MeasurementScope.SYSTEM,),
        "percent",
        (("tension", 0.0), ("harmonic_complexity", 0.45), ("stability", 0.55)),
        horizon=10.0,
    ),
    _rule(
        "memory.swap.sin",
        "bytes",
        MetricKind.COUNTER,
        "psutil",
        _SYSTEM_SCOPES,
        "counter_rate_log",
        (("tension", 0.15), ("harmonic_complexity", 0.45)),
        scale="storage_rate_scale_bytes_per_second",
    ),
    _rule(
        "memory.swap.sout",
        "bytes",
        MetricKind.COUNTER,
        "psutil",
        _SYSTEM_SCOPES,
        "counter_rate_log",
        (("tension", 0.15), ("harmonic_complexity", 0.45)),
        scale="storage_rate_scale_bytes_per_second",
    ),
    _rule(
        "network.aggregate.bytes_sent_rate",
        "bytes/s",
        MetricKind.RATE,
        "psutil",
        _DEVICE_SCOPES,
        "log_rate",
        (("melodic_activity", 0.5), ("novelty", 0.35)),
        scale="network_rate_scale_bytes_per_second",
        device_scoped=False,
        network_alias=True,
    ),
    _rule(
        "network.aggregate.bytes_received_rate",
        "bytes/s",
        MetricKind.RATE,
        "psutil",
        _DEVICE_SCOPES,
        "log_rate",
        (("melodic_activity", 0.5), ("novelty", 0.35)),
        scale="network_rate_scale_bytes_per_second",
        device_scoped=False,
        network_alias=True,
    ),
    _rule(
        "storage.device.read_bytes_rate",
        "bytes/s",
        MetricKind.RATE,
        "psutil",
        (None, MeasurementScope.DEVICE),
        "log_rate",
        (("rhythmic_density", 0.30),),
        scale="storage_rate_scale_bytes_per_second",
        device_scoped=True,
    ),
    _rule(
        "storage.device.write_bytes_rate",
        "bytes/s",
        MetricKind.RATE,
        "psutil",
        (None, MeasurementScope.DEVICE),
        "log_rate",
        (("rhythmic_density", 0.30), ("syncopation", 0.45)),
        scale="storage_rate_scale_bytes_per_second",
        device_scoped=True,
    ),
    _rule(
        "storage.linux.average_queue_depth",
        "requests",
        MetricKind.GAUGE,
        "linux.proc_diskstats",
        _DEVICE_SCOPES,
        "linear",
        (("syncopation", 0.55),),
        scale="storage_queue_scale",
        horizon=5.0,
        device_scoped=True,
    ),
    _rule(
        "sensor.temperature_celsius",
        "celsius",
        MetricKind.GAUGE,
        "psutil",
        (None, MeasurementScope.DEVICE),
        "temperature",
        (("brightness", 0.20), ("dynamics", 0.20)),
        horizon=30.0,
        scale=(20.0, 90.0),
        device_scoped=True,
    ),
)

_RULES_BY_NAME = {rule.metric_name: rule for rule in DEFAULT_RULES}


def _finite(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("Métricas mapeadas devem permanecer finitas.")
    return value


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return min(upper, max(lower, value))


def _percentile_sorted(ordered: list[float], fraction: float) -> float:
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    low = int(position)
    high = min(len(ordered) - 1, low + 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


class MusicalTelemetryMapper:
    """Turn eligible samples into bounded, explainable dimensions without owning hardware."""

    composer_dimensions = frozenset({"energy", "tension"})

    def __init__(
        self,
        config: MusicalMappingConfig | None = None,
        *,
        clock=time.monotonic,
        composer_dimensions: frozenset[str] | None = None,
    ) -> None:
        self.config = config or MusicalMappingConfig()
        selected_dimensions = (
            type(self).composer_dimensions if composer_dimensions is None else composer_dimensions
        )
        if not isinstance(selected_dimensions, frozenset) or not selected_dimensions <= frozenset(
            DIMENSIONS
        ):
            raise ValueError("composer_dimensions deve conter dimensões musicais conhecidas.")
        self.composer_dimensions = selected_dimensions
        valid_overrides = {
            f"{dimension}:{rule.metric_name}"
            for rule in DEFAULT_RULES
            for dimension, _ in rule.dimensions
        }
        configured_overrides = {
            key for key, _ in (*self.config.dimension_weights, *self.config.dimension_directions)
        }
        unknown_overrides = configured_overrides - valid_overrides
        if unknown_overrides:
            raise ConfigurationError(
                "Regra de mapeamento não declarada: " + ", ".join(sorted(unknown_overrides))
            )
        self.clock = clock
        self._dimension_rules = {
            name: tuple(
                (
                    rule,
                    weight,
                    self._dimension_direction(rule, name),
                    self._weight_group(rule, name),
                )
                for rule in DEFAULT_RULES
                if (weight := self._dimension_weight(rule, name)) > 0
            )
            for name in DIMENSIONS
        }
        self._expected_dimensions = {
            name: any(
                any(dimension == name for dimension, _ in rule.dimensions) for rule in DEFAULT_RULES
            )
            for name in DIMENSIONS
        }
        self._lock = threading.RLock()
        self._histories: dict[tuple[str, str | None], deque[_Point]] = {}
        self._last_signatures: dict[tuple[str, str | None], tuple[object, ...]] = {}
        self._last_counters: dict[tuple[str, str | None], tuple[float, float]] = {}
        self._normalizer_ceilings: dict[tuple[str, str | None], float] = {}
        self._normalizer_timestamps: dict[tuple[str, str | None], float] = {}
        self._feature_cache: dict[tuple[str, str | None], _FeatureCache] = {}
        self._dimension_aggregates: dict[str, _DimensionAggregate] = {}
        self._states = {name: _DimensionState() for name in DIMENSIONS}
        self._snapshot_id = 0
        self._environment_scope: str | None = None
        self._accepted_samples_total = 0
        self._duplicate_samples_total = 0
        self._rejected_samples_total = 0
        self._features_recalculated_total = 0
        self._features_reused_total = 0
        self._horizons_recalculated_total = 0
        self._horizons_reused_total = 0
        self._dimensions_recalculated_total = 0
        self._dimensions_reused_total = 0
        self._latest: MappingSnapshot | None = None
        self._ever_had_dimension: set[str] = set()

    def configure_composer_dimensions(self, dimensions: frozenset[str]) -> None:
        """Identify which dimensions the selected composer is configured to consume."""
        if not isinstance(dimensions, frozenset) or not dimensions <= frozenset(DIMENSIONS):
            raise ValueError("composer_dimensions deve conter dimensões musicais conhecidas.")
        with self._lock:
            self.composer_dimensions = dimensions

    def get_snapshot(self) -> MappingSnapshot | None:
        with self._lock:
            return self._latest

    def process(
        self, snapshot: TelemetrySnapshot, *, now_monotonic: float | None = None
    ) -> MappingSnapshot:
        process_started_ns = time.perf_counter_ns()
        if not isinstance(snapshot, TelemetrySnapshot):
            raise TypeError("O mapeador requer TelemetrySnapshot do sampler.")
        now = self.clock() if now_monotonic is None else now_monotonic
        if (
            isinstance(now, bool)
            or not isinstance(now, (int, float))
            or not math.isfinite(now)
            or now < snapshot.created_monotonic
        ):
            raise ValueError("now_monotonic deve ser finito e não anterior ao snapshot.")

        with self._lock:
            environment_scope = snapshot.environment.scope.value
            if self._environment_scope is not None and environment_scope != self._environment_scope:
                self._histories.clear()
                self._last_signatures.clear()
                self._last_counters.clear()
                self._normalizer_ceilings.clear()
                self._normalizer_timestamps.clear()
                self._feature_cache.clear()
                self._dimension_aggregates.clear()
                self._states = {name: _DimensionState() for name in DIMENSIONS}
                self._ever_had_dimension.clear()
            self._environment_scope = environment_scope

            for expired_key, expired_history in tuple(self._histories.items()):
                if (
                    expired_history
                    and now - expired_history[-1][P_TIME] > self.config.history_seconds
                ):
                    self._drop_series(expired_key)

            rejections: list[SampleRejection] = []
            accepted_samples = 0
            duplicate_samples = 0
            newly_ingested_keys: set[tuple[str, str | None]] = set()
            by_key = {(sample.name, sample.device_id): sample for sample in snapshot.metrics}
            for sample in snapshot.metrics:
                rule = _RULES_BY_NAME.get(sample.name)
                if rule is None:
                    if sample.name.startswith(("perf.thread.", "process.")):
                        reason = (
                            "own_perf_worker_thread_excluded"
                            if sample.name.startswith("perf.thread.")
                            else "own_process_feedback_excluded"
                        )
                    elif sample.kind == MetricKind.INVENTORY:
                        reason = "inventory_not_musical"
                    elif sample.name.startswith("network.interface."):
                        reason = "network_interface_not_aggregated"
                    else:
                        continue
                    rejections.append(
                        SampleRejection(
                            sample.name,
                            sample.device_id,
                            sample.status.value,
                            reason,
                            sample.timestamp_monotonic,
                        )
                    )
                    continue
                reason = self._eligibility_reason(sample, rule, snapshot, now, by_key)
                if reason is not None:
                    rejections.append(
                        SampleRejection(
                            sample.name,
                            sample.device_id,
                            sample.status.value,
                            reason,
                            sample.timestamp_monotonic,
                        )
                    )
                    continue
                key = (sample.name, sample.device_id)
                signature = (
                    sample.source,
                    sample.timestamp_monotonic,
                    sample.timestamp_utc.isoformat(),
                )
                if self._last_signatures.get(key) == signature:
                    duplicate_samples += 1
                    continue
                previous_signature = self._last_signatures.get(key)
                if previous_signature is not None and sample.timestamp_monotonic <= float(
                    previous_signature[1]
                ):
                    rejections.append(
                        SampleRejection(
                            sample.name,
                            sample.device_id,
                            sample.status.value,
                            "timestamp_non_increasing",
                            sample.timestamp_monotonic,
                        )
                    )
                    continue

                history = self._histories.setdefault(
                    key, deque(maxlen=self.config.history_capacity_per_metric)
                )
                if len(self._histories) > self.config.maximum_metric_series:
                    oldest_key = min(
                        (candidate for candidate in self._histories if candidate != key),
                        key=lambda candidate: self._histories[candidate][-1][P_TIME],
                        default=None,
                    )
                    if oldest_key is not None:
                        self._drop_series(oldest_key)
                history = self._histories[key]
                while (
                    history
                    and sample.timestamp_monotonic - history[0][P_TIME]
                    > self.config.history_seconds
                ):
                    history.popleft()

                raw = float(sample.value)
                signal_value: float | None = raw
                if sample.kind == MetricKind.COUNTER:
                    previous = self._last_counters.get(key)
                    self._last_counters[key] = (sample.timestamp_monotonic, raw)
                    if (
                        previous is None
                        or sample.timestamp_monotonic <= previous[0]
                        or raw < previous[1]
                    ):
                        signal_value = None
                        rejections.append(
                            SampleRejection(
                                sample.name,
                                sample.device_id,
                                MetricStatus.WARMING_UP.value,
                                "counter_baseline_or_reset",
                                sample.timestamp_monotonic,
                            )
                        )
                    else:
                        signal_value = (raw - previous[1]) / (
                            sample.timestamp_monotonic - previous[0]
                        )
                history.append((sample.timestamp_monotonic, raw, signal_value))
                self._last_signatures[key] = signature
                newly_ingested_keys.add(key)
                accepted_samples += 1
                if signal_value is None:
                    self._feature_cache.pop(key, None)

            # A current snapshot can repeat all prior samples; still calculate freshness and fade.
            features: list[MetricFeature] = []
            signals_by_rule: dict[
                MusicalRule, list[tuple[MetricSample, NormalizedSignal, MetricFeature]]
            ] = {}
            features_recalculated = 0
            features_reused = 0
            horizons_recalculated = 0
            horizons_reused = 0
            for key, history in tuple(self._histories.items()):
                rule = _RULES_BY_NAME.get(key[0])
                if rule is None or not history:
                    continue
                sample = by_key.get(key)
                if sample is None or sample.status != MetricStatus.AVAILABLE:
                    continue
                reason = self._eligibility_reason(sample, rule, snapshot, now, by_key)
                if reason is not None:
                    continue
                point = history[-1]
                if point[P_SIGNAL] is None:
                    self._feature_cache.pop(key, None)
                    continue
                signature = self._last_signatures[key]
                cached = self._feature_cache.get(key)
                if (
                    cached is not None
                    and key not in newly_ingested_keys
                    and cached.signature == signature
                ):
                    feature, selected_horizon = self._reuse_feature_cache(cached, now)
                    signal = replace(cached.signal, confidence=feature.confidence)
                    cached.feature = feature
                    cached.signal = signal
                    features_reused += 1
                    recalculated_count, reused_count = _horizon_cache_counts(
                        feature.horizons, selected_horizon
                    )
                    horizons_recalculated += recalculated_count
                    horizons_reused += reused_count
                else:
                    previous_horizons = None if cached is None else cached.horizons
                    calculated = self._feature(sample, history, rule, now, previous_horizons)
                    if calculated is None:
                        continue
                    feature, selected_horizon, reusable_horizons = calculated
                    normalized = self._normalize(sample, point[P_SIGNAL], feature, rule)
                    if normalized is None:
                        self._feature_cache.pop(key, None)
                        rejections.append(
                            SampleRejection(
                                sample.name,
                                sample.device_id,
                                sample.status.value,
                                "normalization_unavailable",
                                sample.timestamp_monotonic,
                            )
                        )
                        continue
                    signal_value, scale, normalizer_ceiling = normalized
                    if signal_value <= self.config.deadzone:
                        signal_value = 0.0
                    signal = NormalizedSignal(
                        metric_name=sample.name,
                        device_id=sample.device_id,
                        source=sample.source,
                        input_unit=feature.signal_unit,
                        unit="normalized_0_to_1",
                        value=_finite(_clamp(signal_value)),
                        status=MetricStatus.AVAILABLE.value,
                        confidence=feature.confidence,
                        transformation=rule.normalization,
                        scale=scale,
                        normalizer_ceiling=normalizer_ceiling,
                        window_seconds=feature.window_seconds,
                        timestamp_monotonic=sample.timestamp_monotonic,
                        derivation=sample.derivation,
                    )
                    self._feature_cache[key] = _FeatureCache(
                        signature=signature,
                        feature=feature,
                        signal=signal,
                        selected_horizon=selected_horizon,
                        horizons=reusable_horizons,
                    )
                    features_recalculated += 1
                    recalculated_count, reused_count = _horizon_cache_counts(
                        feature.horizons, selected_horizon
                    )
                    horizons_recalculated += recalculated_count
                    horizons_reused += reused_count
                features.append(feature)
                signals_by_rule.setdefault(rule, []).append((sample, signal, feature))

            dimensions: list[MusicalDimension] = []
            dimensions_recalculated = 0
            dimensions_reused = 0
            missing_source_degradation = any(
                (rejection.metric_name, rejection.device_id) in self._last_signatures
                and rejection.reason
                in {
                    "stale",
                    "unavailable",
                    "permission_denied",
                    "error",
                    "unsupported",
                    "sample_too_old",
                    "measurement_scope_mismatch",
                    "source_mismatch",
                    "unit_or_kind_mismatch",
                    "device_scope_mismatch",
                    "device_not_selected",
                    "network_alias_not_selected",
                    "network_interface_not_selected",
                    "network_interface_kind_unknown",
                    "loopback_not_explicitly_selected",
                }
                for rejection in rejections
            )
            current_signals = {
                (sample.name, sample.device_id): signal
                for sources in signals_by_rule.values()
                for sample, signal, _ in sources
            }
            for name in DIMENSIONS:
                (
                    target,
                    confidence,
                    contributions,
                    measured_at,
                    window_seconds,
                    total_weight,
                    reused,
                ) = self._aggregate_dimension(name, signals_by_rule, current_signals)
                if reused:
                    dimensions_reused += 1
                else:
                    dimensions_recalculated += 1
                state = self._states[name]
                if total_weight > 0:
                    smoothed = self._smooth(state, target, now)
                    state.value = smoothed
                    state.status = MetricStatus.AVAILABLE
                    state.confidence = confidence
                    state.quality = confidence
                    state.contributions = tuple(contributions)
                    state.measured_at = measured_at
                    state.lost_at = None
                    state.value_at_loss = None
                    state.message = None
                    self._ever_had_dimension.add(name)
                else:
                    if state.lost_at is None and state.value is not None:
                        state.lost_at = state.measured_at or now
                        state.value_at_loss = state.value
                    elapsed_missing = (
                        0.0 if state.lost_at is None else max(0.0, now - state.lost_at)
                    )
                    if state.value is not None:
                        fade = (
                            0.0
                            if self.config.stale_hold_seconds <= 0
                            else _clamp(1.0 - elapsed_missing / self.config.stale_hold_seconds)
                        )
                        state.value = _finite((state.value_at_loss or 0.0) * fade)
                    state.status = (
                        MetricStatus.STALE
                        if state.value is not None and name in self._ever_had_dimension
                        else MetricStatus.WARMING_UP
                    )
                    state.confidence = _clamp(state.confidence * 0.9)
                    state.quality = _clamp(state.quality * 0.9)
                    state.message = (
                        "Fontes ausentes; valor preservado/atenuado e não tratado "
                        "como nova medição."
                        if state.value is not None
                        else "Aguardando fonte elegível."
                    )
                is_degraded = missing_source_degradation or (
                    self._expected_dimensions[name]
                    and total_weight == 0
                    and name in self._ever_had_dimension
                )
                dimensions.append(
                    MusicalDimension(
                        name=name,
                        value=None if state.value is None else _finite(_clamp(state.value)),
                        unit="normalized_0_to_1",
                        status=state.status.value,
                        confidence=_finite(_clamp(state.confidence)),
                        quality=_finite(_clamp(state.quality)),
                        sources=tuple(dict.fromkeys(item.source for item in contributions)),
                        contributions=tuple(contributions),
                        measured_at_monotonic=state.measured_at,
                        updated_at_monotonic=now,
                        window_seconds=window_seconds,
                        consumed_by_composer=name in self.composer_dimensions,
                        degraded=is_degraded,
                        message=state.message,
                    )
                )

            self._snapshot_id += 1
            self._accepted_samples_total += accepted_samples
            self._duplicate_samples_total += duplicate_samples
            self._rejected_samples_total += len(rejections)
            self._features_recalculated_total += features_recalculated
            self._features_reused_total += features_reused
            self._horizons_recalculated_total += horizons_recalculated
            self._horizons_reused_total += horizons_reused
            self._dimensions_recalculated_total += dimensions_recalculated
            self._dimensions_reused_total += dimensions_reused
            result = MappingSnapshot(
                snapshot_id=self._snapshot_id,
                telemetry_snapshot_id=snapshot.snapshot_id,
                created_monotonic=now,
                environment_scope=environment_scope,
                dimensions=tuple(dimensions),
                features=tuple(features),
                normalized_signals=tuple(
                    NormalizedSignal(
                        metric_name=item.metric_name,
                        device_id=item.device_id,
                        source=item.source,
                        input_unit=item.input_unit,
                        unit=item.unit,
                        value=_finite(_clamp(item.value)),
                        status=item.status,
                        confidence=_finite(_clamp(item.confidence)),
                        transformation=item.transformation,
                        scale=item.scale,
                        normalizer_ceiling=item.normalizer_ceiling,
                        window_seconds=item.window_seconds,
                        timestamp_monotonic=item.timestamp_monotonic,
                        derivation=item.derivation,
                    )
                    for rule_sources in signals_by_rule.values()
                    for _, item, _ in rule_sources
                ),
                rejections=tuple(rejections[-512:]),
                accepted_samples=accepted_samples,
                duplicate_samples=duplicate_samples,
                accepted_samples_total=self._accepted_samples_total,
                duplicate_samples_total=self._duplicate_samples_total,
                rejected_samples_total=self._rejected_samples_total,
                degraded=missing_source_degradation or any(item.degraded for item in dimensions),
                features_recalculated=features_recalculated,
                features_reused=features_reused,
                horizons_recalculated=horizons_recalculated,
                horizons_reused=horizons_reused,
                dimensions_recalculated=dimensions_recalculated,
                dimensions_reused=dimensions_reused,
                features_recalculated_total=self._features_recalculated_total,
                features_reused_total=self._features_reused_total,
                horizons_recalculated_total=self._horizons_recalculated_total,
                horizons_reused_total=self._horizons_reused_total,
                dimensions_recalculated_total=self._dimensions_recalculated_total,
                dimensions_reused_total=self._dimensions_reused_total,
                processing_duration_seconds=(time.perf_counter_ns() - process_started_ns) / 1e9,
            )
            self._latest = result
            return result

    def _drop_series(self, key: tuple[str, str | None]) -> None:
        self._histories.pop(key, None)
        self._last_signatures.pop(key, None)
        self._last_counters.pop(key, None)
        self._normalizer_ceilings.pop(key, None)
        self._normalizer_timestamps.pop(key, None)
        self._feature_cache.pop(key, None)

    def _aggregate_dimension(
        self,
        name: str,
        signals_by_rule: dict[
            MusicalRule, list[tuple[MetricSample, NormalizedSignal, MetricFeature]]
        ],
        current_signals: dict[tuple[str, str | None], NormalizedSignal],
    ) -> tuple[
        float | None,
        float,
        bool,
        tuple[MappingContribution, ...],
        float | None,
        float | None,
        float,
    ]:
        rules = self._dimension_rules[name]
        fingerprint = tuple(
            (
                rule.metric_name,
                sample.device_id,
                sample.source,
                sample.timestamp_monotonic,
                sample.derivation,
                feature.signal_unit,
                feature.signal_value,
                signal.value,
                feature.trend_per_second,
                feature.window_seconds,
            )
            for rule, _, _, _ in rules
            for sample, signal, feature in signals_by_rule.get(rule, ())
        )
        cached = self._dimension_aggregates.get(name)
        if cached is not None and cached.fingerprint == fingerprint:
            weighted_confidence = sum(
                current_signals[(item.metric_name, item.device_id)].confidence
                * item.effective_weight
                for item in cached.contributions
            )
            confidence = (
                _clamp(weighted_confidence / cached.total_weight)
                if cached.total_weight > 0
                else 0.0
            )
            return (
                cached.target,
                confidence,
                cached.contributions,
                cached.measured_at,
                cached.window_seconds,
                cached.total_weight,
                True,
            )

        weighted_groups: dict[
            str,
            list[
                tuple[
                    MusicalRule,
                    list[tuple[MetricSample, NormalizedSignal, MetricFeature]],
                    float,
                    int,
                ]
            ],
        ] = {}
        for rule, weight, direction, group in rules:
            sources = signals_by_rule.get(rule, ())
            if sources:
                weighted_groups.setdefault(group, []).append((rule, sources, weight, direction))

        contributions: list[MappingContribution] = []
        weighted_value = 0.0
        total_weight = 0.0
        weighted_confidence = 0.0
        measured_at: float | None = None
        window_seconds: float | None = None
        for entries in weighted_groups.values():
            group_weight = max(weight for _, _, weight, _ in entries)
            group_sources = [item for _, sources, _, _ in entries for item in sources]
            effective_source_weight = group_weight / len(group_sources)
            for rule, sources, dimension_weight, direction in entries:
                for sample, signal, feature in sources:
                    value = signal.value
                    if name == "transition_pressure":
                        value = _clamp(abs(feature.trend_per_second) / 20.0)
                    elif rule.metric_name == "cpu.utilization.total_percent" and name in {
                        "energy",
                        "rhythmic_density",
                        "dynamics",
                    }:
                        value = _clamp(
                            value
                            + feature.trend_per_second
                            / self.config.cpu_trend_scale_percent_per_second
                        )
                    if direction < 0:
                        value = 1.0 - value
                    weighted_value += value * effective_source_weight
                    total_weight += effective_source_weight
                    weighted_confidence += signal.confidence * effective_source_weight
                    measured_at = max(measured_at or 0.0, sample.timestamp_monotonic)
                    window_seconds = max(window_seconds or 0.0, feature.window_seconds)
                    contributions.append(
                        MappingContribution(
                            metric_name=sample.name,
                            device_id=sample.device_id,
                            source=sample.source,
                            input_unit=feature.signal_unit,
                            normalized_unit="normalized_0_to_1",
                            input_value=feature.signal_value,
                            normalized_value=value,
                            configured_weight=dimension_weight,
                            effective_weight=effective_source_weight,
                            timestamp_monotonic=sample.timestamp_monotonic,
                            window_seconds=feature.window_seconds,
                            transformation=(
                                (
                                    f"{rule.normalization}+cpu_trend/"
                                    f"{self.config.cpu_trend_scale_percent_per_second:g}"
                                    if rule.metric_name == "cpu.utilization.total_percent"
                                    and name in {"energy", "rhythmic_density", "dynamics"}
                                    else rule.normalization
                                )
                                + f";direction={direction:+d}"
                            ),
                            derivation=sample.derivation,
                        )
                    )

        aggregate = _DimensionAggregate(
            fingerprint=fingerprint,
            target=(_clamp(weighted_value / total_weight) if total_weight > 0 else None),
            contributions=tuple(contributions),
            measured_at=measured_at,
            window_seconds=window_seconds,
            total_weight=total_weight,
        )
        self._dimension_aggregates[name] = aggregate
        confidence = _clamp(weighted_confidence / total_weight) if total_weight > 0 else 0.0
        return (
            aggregate.target,
            confidence,
            aggregate.contributions,
            measured_at,
            window_seconds,
            total_weight,
            False,
        )

    def _dimension_weight(self, rule: MusicalRule, name: str) -> float:
        base = dict(rule.dimensions).get(name, 0.0)
        override = dict(self.config.dimension_weights).get(f"{name}:{rule.metric_name}")
        if override is not None:
            return override
        if name != "tension":
            return base
        if rule.metric_name == "cpu.utilization.total_percent":
            return self.config.cpu_weight
        if rule.metric_name == "memory.used_percent":
            return self.config.memory_weight
        if rule.metric_name == "gpu.utilization_percent":
            return self.config.gpu_weight
        if rule.metric_name.startswith("linux.pressure.") or rule.metric_name.startswith(
            "memory.swap."
        ):
            return self.config.pressure_weight
        return base

    def _dimension_direction(self, rule: MusicalRule, name: str) -> int:
        override = dict(self.config.dimension_directions).get(f"{name}:{rule.metric_name}")
        if override is not None:
            return override
        return -1 if name == "stability" else 1

    @staticmethod
    def _weight_group(rule: MusicalRule, dimension: str) -> str:
        if dimension in {"tension", "harmonic_complexity", "stability"}:
            if rule.metric_name == "cpu.utilization.total_percent":
                return "cpu" if dimension == "tension" else rule.metric_name
            if rule.metric_name == "memory.used_percent":
                return "memory" if dimension == "tension" else rule.metric_name
            if rule.metric_name == "gpu.utilization_percent":
                return "gpu" if dimension == "tension" else rule.metric_name
            if rule.metric_name.startswith(("linux.pressure.", "memory.swap.")):
                return "system_pressure_and_paging"
        return rule.metric_name

    def _eligibility_reason(
        self,
        sample: MetricSample,
        rule: MusicalRule,
        snapshot: TelemetrySnapshot,
        now: float,
        by_key: dict[tuple[str, str | None], MetricSample],
    ) -> str | None:
        if sample.status != MetricStatus.AVAILABLE:
            return sample.status.value.lower()
        if sample.source != rule.source:
            return "source_mismatch"
        if sample.unit != rule.unit or sample.kind != rule.kind:
            return "unit_or_kind_mismatch"
        if sample.scope != snapshot.environment.scope:
            return "environment_scope_mismatch"
        if sample.measurement_scope not in rule.measurement_scopes:
            return "measurement_scope_mismatch"
        if rule.device_scoped != (sample.device_id is not None):
            return "device_scope_mismatch"
        if sample.device_id is not None and self.config.storage_device is not None:
            if (
                sample.name.startswith("storage.")
                and sample.device_id != self.config.storage_device
            ):
                return "device_not_selected"
        if (
            sample.timestamp_monotonic > now
            or sample.timestamp_monotonic > snapshot.created_monotonic
        ):
            return "future_timestamp"
        age = now - sample.timestamp_monotonic
        if age > self.config.maximum_sample_age_seconds:
            return "sample_too_old"
        if sample.stale_after_seconds is not None and age > sample.stale_after_seconds:
            return "sample_too_old"
        if isinstance(sample.value, bool) or not isinstance(sample.value, (int, float)):
            return "non_numeric_value"
        value = float(sample.value)
        if not math.isfinite(value):
            return "non_finite_value"
        if sample.kind != MetricKind.DELTA and value < 0:
            return "negative_value"
        if (
            sample.kind == MetricKind.RATE
            and sample.window_seconds is not None
            and not math.isfinite(sample.window_seconds)
        ):
            return "invalid_window"
        if rule.required_network_alias:
            derivation = sample.derivation or ""
            prefix = "alias of "
            if not derivation.startswith(prefix):
                return "network_alias_not_selected"
            interface = derivation[len(prefix) :].split(" ", 1)[0]
            explicit = self.config.network_interface
            if explicit is not None and interface != explicit:
                return "network_interface_not_selected"
            kind = by_key.get(("network.interface.kind", interface))
            if kind is None or kind.status != MetricStatus.AVAILABLE:
                return "network_interface_kind_unknown"
            if kind.value == "loopback" and explicit != interface:
                return "loopback_not_explicitly_selected"
        return None

    def _feature(
        self,
        sample: MetricSample,
        history: deque[_Point],
        rule: MusicalRule,
        now: float,
        previous_horizons: dict[str, HorizonFeatures] | None = None,
    ) -> tuple[MetricFeature, HorizonFeatures, dict[str, HorizonFeatures]] | None:
        horizons = (
            (
                "immediate",
                self.config.immediate_horizon_seconds,
                self.config.immediate_feature_interval_seconds,
            ),
            (
                "short",
                self.config.short_horizon_seconds,
                self.config.short_feature_interval_seconds,
            ),
            (
                "medium",
                self.config.medium_horizon_seconds,
                self.config.medium_feature_interval_seconds,
            ),
            ("long", self.config.long_horizon_seconds, self.config.long_feature_interval_seconds),
        )
        selected_window = max(
            rule.horizon_seconds,
            self.config.short_horizon_seconds,
            sample.window_seconds or 0.0,
        )
        selected: HorizonFeatures | None = None
        reusable_horizons: dict[str, HorizonFeatures] = {}
        horizon_features: list[HorizonFeatures] = []
        horizon_groups: dict[float, list[tuple[str, float]]] = {}
        for name, requested, refresh_interval in horizons:
            effective_window = max(requested, sample.window_seconds or 0.0)
            horizon_groups.setdefault(effective_window, []).append((name, refresh_interval))
        for effective_window, members in horizon_groups.items():
            # When source and configured windows resolve to one duration, the old
            # mapper shared one exact summary. Keep that behavior and refresh the
            # shared summary at the fastest cadence requested by its aliases.
            refresh_interval = min(interval for _, interval in members)
            previous = None
            if previous_horizons is not None:
                previous = next(
                    (
                        previous_horizons[name]
                        for name, _ in members
                        if name in previous_horizons
                        and previous_horizons[name].window_seconds == effective_window
                    ),
                    None,
                )
            reused = (
                previous is not None and now - previous.computed_at_monotonic < refresh_interval
            )
            if reused:
                assert previous is not None
                shared = previous
            else:
                shared = self._calculate_horizon(
                    sample, history, members[0][0], effective_window, now, refresh_interval
                )
                if shared is None:
                    continue
            for name, member_interval in members:
                base = replace(
                    shared,
                    name=name,
                    refresh_interval_seconds=member_interval,
                    reused=False,
                )
                feature = self._refresh_horizon(base, now, reused=reused)
                reusable_horizons[name] = base
                horizon_features.append(feature)
                if selected is None and effective_window == selected_window:
                    selected = feature

        if selected is None:
            name = "mapping"
            refresh_interval = self.config.short_feature_interval_seconds
            previous = None if previous_horizons is None else previous_horizons.get(name)
            if (
                previous is not None
                and previous.window_seconds == selected_window
                and now - previous.computed_at_monotonic < refresh_interval
            ):
                selected_base = previous
                selected = self._refresh_horizon(previous, now, reused=True)
            else:
                selected_base = self._calculate_horizon(
                    sample, history, name, selected_window, now, refresh_interval
                )
                if selected_base is None:
                    return None
                selected = selected_base
            reusable_horizons[name] = selected_base
        latest = history[-1]
        feature = MetricFeature(
            metric_name=sample.name,
            device_id=sample.device_id,
            source=sample.source,
            unit=sample.unit,
            signal_unit=(f"{sample.unit}/s" if sample.kind == MetricKind.COUNTER else sample.unit),
            kind=sample.kind.value,
            status=sample.status.value,
            current=float(sample.value),
            signal_value=latest[P_SIGNAL] if latest[P_SIGNAL] is not None else 0.0,
            sample_count=selected.sample_count,
            window_seconds=selected.window_seconds,
            minimum=selected.minimum,
            maximum=selected.maximum,
            median=selected.median,
            median_absolute_deviation=selected.median_absolute_deviation,
            percentile_05=selected.percentile_05,
            percentile_95=selected.percentile_95,
            trend_per_second=_finite(selected.trend_per_second),
            volatility=_finite(selected.volatility),
            peak_count=selected.peak_count,
            active_duration_seconds=_finite(selected.active_duration_seconds),
            persistence=_finite(selected.persistence),
            relative_intensity=_finite(selected.relative_intensity),
            confidence=_finite(selected.confidence),
            last_timestamp_monotonic=sample.timestamp_monotonic,
            last_timestamp_utc=sample.timestamp_utc.isoformat(),
            derivation=sample.derivation,
            horizons=tuple(horizon_features),
            computed_at_monotonic=selected.computed_at_monotonic,
            statistics_last_sample_monotonic=selected.last_sample_monotonic,
            reused=selected.reused,
        )
        return feature, selected, reusable_horizons

    def _reuse_feature_cache(
        self, cached: _FeatureCache, now: float
    ) -> tuple[MetricFeature, HorizonFeatures]:
        refreshed = {
            name: self._refresh_horizon(horizon, now, reused=True)
            for name, horizon in cached.horizons.items()
        }
        feature_horizons = tuple(
            refreshed[name]
            for name in ("immediate", "short", "medium", "long")
            if name in refreshed
        )
        selected = self._refresh_horizon(cached.selected_horizon, now, reused=True)
        feature = replace(
            cached.feature,
            sample_count=selected.sample_count,
            window_seconds=selected.window_seconds,
            minimum=selected.minimum,
            maximum=selected.maximum,
            median=selected.median,
            median_absolute_deviation=selected.median_absolute_deviation,
            percentile_05=selected.percentile_05,
            percentile_95=selected.percentile_95,
            trend_per_second=selected.trend_per_second,
            volatility=selected.volatility,
            peak_count=selected.peak_count,
            active_duration_seconds=selected.active_duration_seconds,
            persistence=selected.persistence,
            relative_intensity=selected.relative_intensity,
            confidence=selected.confidence,
            horizons=feature_horizons,
            computed_at_monotonic=selected.computed_at_monotonic,
            statistics_last_sample_monotonic=selected.last_sample_monotonic,
            reused=selected.reused,
        )
        return feature, selected

    def _refresh_horizon(
        self, feature: HorizonFeatures, now: float, *, reused: bool
    ) -> HorizonFeatures:
        coverage = _clamp(
            (feature.last_sample_monotonic - feature.first_sample_monotonic)
            / feature.window_seconds
        )
        sample_confidence = _clamp(feature.sample_count / 4.0)
        freshness = _clamp(
            1.0
            - max(0.0, now - feature.last_sample_monotonic)
            / max(self.config.maximum_sample_age_seconds, 1e-9)
        )
        confidence = _clamp(
            max(sample_confidence * 0.5, coverage) * freshness * feature.source_window_quality
        )
        return replace(feature, confidence=confidence, reused=reused)

    def _calculate_horizon(
        self,
        sample: MetricSample,
        history: deque[_Point],
        name: str,
        requested_window: float,
        now: float,
        refresh_interval_seconds: float,
    ) -> HorizonFeatures | None:
        effective_window = max(requested_window, sample.window_seconds or 0.0)
        cutoff = sample.timestamp_monotonic - effective_window
        points: list[_Point] = []
        for point in reversed(history):
            if point[P_TIME] < cutoff:
                break
            if point[P_SIGNAL] is not None:
                points.append(point)
        points.reverse()
        if not points:
            return None
        values = [float(point[P_SIGNAL]) for point in points]
        times = [point[P_TIME] for point in points]
        ordered_values = sorted(values)
        median = _percentile_sorted(ordered_values, 0.5)
        mad = _percentile_sorted(sorted(abs(value - median) for value in values), 0.5)
        low = _percentile_sorted(ordered_values, 0.05)
        high = _percentile_sorted(ordered_values, 0.95)
        if len(points) > 1 and times[-1] > times[0]:
            elapsed = times[-1] - times[0]
            mean = (
                sum(
                    (values[index - 1] + values[index]) * 0.5 * (times[index] - times[index - 1])
                    for index in range(1, len(points))
                )
                / elapsed
            )
            mean_square = (
                sum(
                    (values[index - 1] ** 2 + values[index] ** 2)
                    * 0.5
                    * (times[index] - times[index - 1])
                    for index in range(1, len(points))
                )
                / elapsed
            )
            variance = max(0.0, mean_square - mean**2)
            mean_t = statistics.fmean(times)
            mean_value = statistics.fmean(values)
            covariance = sum(
                (instant - mean_t) * (value - mean_value)
                for instant, value in zip(times, values, strict=True)
            )
            variance_t = sum((instant - mean_t) ** 2 for instant in times)
            trend = covariance / variance_t if variance_t else 0.0
        else:
            mean = values[-1]
            variance = 0.0
            trend = 0.0
        volatility = math.sqrt(variance)
        peak_threshold = median + 3.0 * max(mad, abs(median) * 0.01, 1e-9)
        peak_count = sum(value > peak_threshold for value in values)
        active = [value > self.config.deadzone for value in values]
        active_duration = sum(
            max(0.0, min(effective_window, times[index] - times[index - 1]))
            for index in range(1, len(points))
            if active[index - 1] and active[index]
        )
        persistence = sum(active) / len(active)
        span = max(values) - min(values)
        relative_intensity = 0.0 if span <= 1e-12 else _clamp((values[-1] - min(values)) / span)
        coverage = _clamp((times[-1] - times[0]) / effective_window) if len(times) > 1 else 0.0
        sample_confidence = _clamp(len(points) / 4.0)
        freshness = _clamp(
            1.0
            - max(0.0, now - sample.timestamp_monotonic)
            / max(self.config.maximum_sample_age_seconds, 1e-9)
        )
        source_window_quality = (
            1.0
            if sample.window_seconds is None
            else _clamp(sample.window_seconds / max(effective_window, 1e-9))
        )
        confidence = _clamp(
            max(sample_confidence * 0.5, coverage) * freshness * source_window_quality
        )
        return HorizonFeatures(
            name=name,
            window_seconds=effective_window,
            sample_count=len(values),
            minimum=min(values),
            maximum=max(values),
            mean=_finite(mean),
            median=median,
            percentile_05=low,
            percentile_95=high,
            median_absolute_deviation=mad,
            trend_per_second=_finite(trend),
            volatility=_finite(volatility),
            peak_count=peak_count,
            active_duration_seconds=_finite(active_duration),
            persistence=_finite(persistence),
            relative_intensity=_finite(relative_intensity),
            confidence=_finite(confidence),
            first_sample_monotonic=times[0],
            last_sample_monotonic=times[-1],
            computed_at_monotonic=now,
            refresh_interval_seconds=refresh_interval_seconds,
            source_window_quality=source_window_quality,
            reused=False,
        )

    def _normalize(
        self,
        sample: MetricSample,
        value: float,
        feature: MetricFeature,
        rule: MusicalRule,
    ) -> tuple[float, float, float] | None:
        normalization = rule.normalization
        normalizer_ceiling = 1.0
        if normalization == "percent":
            normalized = _clamp(value / 100.0)
            scale = 100.0
        elif normalization in {"log_rate", "counter_rate_log"}:
            scale = (
                float(getattr(self.config, str(rule.scale)))
                if isinstance(rule.scale, str)
                else float(rule.scale)
            )
            if normalization == "counter_rate_log":
                value = feature.signal_value
            if value < 0 or not math.isfinite(value) or scale <= 0:
                return None

            def transform(raw: float) -> float:
                return _clamp(math.log1p(max(0.0, raw)) / math.log1p(scale))

            static_value = transform(value)
            normalized = static_value
            is_robust_outlier = False
            if feature.sample_count >= 8:
                median_norm = transform(feature.median)
                percentile_norm = transform(feature.percentile_95)
                robust_spread = max(
                    0.0,
                    transform(feature.median + feature.median_absolute_deviation) - median_norm,
                )
                outlier_limit = median_norm + 6.0 * max(robust_spread, 0.005)
                is_robust_outlier = static_value > outlier_limit
                target_ceiling = _clamp(
                    max(0.25, percentile_norm, median_norm + 3.0 * robust_spread)
                )
                key = (sample.name, sample.device_id)
                previous_ceiling = self._normalizer_ceilings.get(key, 1.0)
                previous_time = self._normalizer_timestamps.get(key, sample.timestamp_monotonic)
                elapsed = max(0.0, sample.timestamp_monotonic - previous_time)
                if elapsed > 0:
                    alpha = 1.0 - math.exp(-elapsed / self.config.normalizer_adaptation_seconds)
                    previous_ceiling += (target_ceiling - previous_ceiling) * alpha
                    self._normalizer_ceilings[key] = _clamp(previous_ceiling, 0.25, 1.0)
                    self._normalizer_timestamps[key] = sample.timestamp_monotonic
                elif key not in self._normalizer_ceilings:
                    self._normalizer_ceilings[key] = previous_ceiling
                    self._normalizer_timestamps[key] = sample.timestamp_monotonic
                normalizer_ceiling = self._normalizer_ceilings.get(key, 1.0)
                normalized /= max(normalizer_ceiling, 0.25)
                if is_robust_outlier:
                    normalized = min(normalized, self.config.outlier_cap)
        elif normalization == "linear":
            scale = (
                float(getattr(self.config, str(rule.scale)))
                if isinstance(rule.scale, str)
                else float(rule.scale)
            )
            if scale <= 0:
                return None
            normalized = value / scale
        elif normalization == "temperature":
            low, high = rule.scale  # type: ignore[misc]
            scale = high - low
            normalized = (value - low) / scale if scale > 0 else 0.0
        else:
            return None
        if not math.isfinite(normalized):
            return None
        return _finite(_clamp(normalized)), scale, normalizer_ceiling

    def _smooth(self, state: _DimensionState, target: float, now: float) -> float:
        previous = state.value
        if previous is None:
            state.changed_at = now
            state.pending_target = target
            state.target_since = now
            return target
        if (
            state.pending_target is None
            or abs(target - state.pending_target) > self.config.hysteresis
        ):
            state.pending_target = target
            state.target_since = now
            if self.config.dwell_seconds > 0:
                return previous
        if now - state.target_since < self.config.dwell_seconds:
            return previous
        elapsed = max(0.0, now - state.changed_at)
        difference = target - previous
        if abs(difference) <= self.config.hysteresis:
            return previous
        tau = self.config.smoothing_seconds if difference > 0 else self.config.recovery_seconds
        alpha = 1.0 if tau <= 0 else 1.0 - math.exp(-elapsed / tau)
        candidate = previous + difference * alpha
        maximum_change = self.config.slew_per_second * elapsed
        if self.config.slew_per_second > 0:
            candidate = previous + max(-maximum_change, min(maximum_change, candidate - previous))
        if abs(candidate - previous) > self.config.hysteresis:
            state.changed_at = now
        return _finite(_clamp(candidate))
