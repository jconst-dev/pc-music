from datetime import datetime, timezone

import pytest

from hardware_pulse.music.composer_engine import ComposerEngine
from hardware_pulse.telemetry.models import (
    EnvironmentInfo,
    MetricKind,
    MetricSample,
    MetricStatus,
    TelemetryScope,
    TelemetrySnapshot,
)


def create_sample(name, value, status=MetricStatus.AVAILABLE, device_id=None):
    return MetricSample(
        name=name,
        value=value,
        unit="percent",
        kind=MetricKind.GAUGE,
        status=status,
        source="test fixture",
        timestamp_monotonic=10.0,
        timestamp_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        scope=TelemetryScope.UNKNOWN,
        device_id=device_id,
    )


def create_snapshot(metrics):
    return TelemetrySnapshot(
        1,
        10.0,
        datetime(2026, 1, 1, tzinfo=timezone.utc),
        EnvironmentInfo("test", "test", "test", "test", TelemetryScope.UNKNOWN),
        tuple(metrics),
        (),
    )


def test_composer_renormalizes_weights_over_only_available_metrics():
    composer = ComposerEngine(seed=1)
    snapshot = create_snapshot(
        [
            create_sample("cpu.utilization.total_percent", 50.0),
            create_sample("memory.used_percent", None, MetricStatus.WARMING_UP),
            create_sample("gpu.utilization_percent", None, MetricStatus.UNAVAILABLE),
        ]
    )

    assert composer.update_composition_state(snapshot) == "INTENSE"
    assert composer.tension == 50.0
    state = composer.get_state_snapshot()
    assert state.telemetry_available is True
    assert state.telemetry_metrics_used == ("cpu",)


def test_composer_preserves_state_when_no_telemetry_is_available():
    composer = ComposerEngine(seed=1)
    composer.update_composition_state(
        create_snapshot([create_sample("cpu.utilization.total_percent", 75.0)])
    )
    before = composer.get_state_snapshot()
    unavailable = create_snapshot(
        [create_sample("cpu.utilization.total_percent", None, MetricStatus.PERMISSION_DENIED)]
    )

    assert composer.update_composition_state(unavailable) == before.state
    after = composer.get_state_snapshot()
    assert after.tension == before.tension
    assert after.telemetry_available is False
    assert after.telemetry_metrics_used == ()


def test_multiple_gpu_values_are_averaged_and_invalid_metric_kinds_are_ignored():
    composer = ComposerEngine(seed=3)
    samples = [
        create_sample("cpu.utilization.total_percent", 50),
        create_sample("memory.used_percent", 25),
        create_sample("gpu.utilization_percent", 0, device_id="nvidia-0"),
        create_sample("gpu.utilization_percent", 100, device_id="nvidia-1"),
    ]
    assert composer.update_composition_state(create_snapshot(samples)) == "ACTIVE"
    assert composer.tension == pytest.approx(42.5)


def test_composer_rejects_legacy_dicts_instead_of_treating_missing_metrics_as_zero():
    composer = ComposerEngine(seed=3)
    with pytest.raises(TypeError, match="TelemetrySnapshot"):
        composer.update_composition_state({"cpu": {"total_percent": 50}})
