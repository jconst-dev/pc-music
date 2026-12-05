import json
from dataclasses import FrozenInstanceError
from datetime import datetime, timezone

import pytest

from hardware_pulse.telemetry.collectors.base import CollectorBatch
from hardware_pulse.telemetry.models import (
    CollectorCapability,
    EnvironmentInfo,
    MetricKind,
    MetricSample,
    MetricStatus,
    TelemetryScope,
    TelemetrySnapshot,
)


def sample(*, value=0.0, status=MetricStatus.AVAILABLE, stale_after=1.0):
    return MetricSample(
        name="cpu.utilization.total_percent",
        value=value,
        unit="percent",
        kind=MetricKind.GAUGE,
        status=status,
        source="fixture",
        timestamp_monotonic=10.0,
        timestamp_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        scope=TelemetryScope.WSL_GUEST,
        stale_after_seconds=stale_after,
    )


def environment():
    return EnvironmentInfo("Linux", "test", "x86_64", "3.12", TelemetryScope.WSL_GUEST)


def test_zero_is_a_valid_measured_metric_and_snapshot_is_immutable_json() -> None:
    metric = sample(value=0)
    snapshot = TelemetrySnapshot(
        1,
        10.0,
        datetime(2026, 1, 1, tzinfo=timezone.utc),
        environment(),
        (metric,),
        (CollectorCapability("cpu", MetricStatus.AVAILABLE, "fixture", TelemetryScope.WSL_GUEST),),
    )

    assert snapshot.get("cpu.utilization.total_percent").value == 0
    with pytest.raises(FrozenInstanceError):
        metric.value = 1
    encoded = json.dumps(snapshot.to_dict(10.1), allow_nan=False)
    assert '"status": "AVAILABLE"' in encoded


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), [], {}])
def test_non_json_or_non_finite_metric_values_are_rejected(value) -> None:
    with pytest.raises(ValueError):
        sample(value=value)


@pytest.mark.parametrize(
    "status",
    [
        MetricStatus.UNSUPPORTED,
        MetricStatus.UNAVAILABLE,
        MetricStatus.PERMISSION_DENIED,
        MetricStatus.ERROR,
        MetricStatus.WARMING_UP,
    ],
)
def test_unavailable_metric_states_require_none(status) -> None:
    with pytest.raises(ValueError):
        sample(value=0, status=status)


def test_snapshot_rejects_mutable_collections_and_duplicate_metric_keys() -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="tupla"):
        TelemetrySnapshot(0, 1.0, now, environment(), [], ())
    with pytest.raises(ValueError, match="duplicadas"):
        TelemetrySnapshot(0, 10.0, now, environment(), (sample(), sample()), ())
    with pytest.raises(ValueError, match="tupla"):
        CollectorBatch([sample()], ())


def test_metric_age_and_stale_state_are_based_on_monotonic_time() -> None:
    metric = sample()

    assert metric.age_seconds(10.5) == pytest.approx(0.5)
    assert metric.status_at(10.5) == MetricStatus.AVAILABLE
    assert metric.status_at(11.1) == MetricStatus.STALE
    assert metric.with_status(MetricStatus.STALE).value == 0
    with pytest.raises(ValueError):
        metric.age_seconds(9.0)
