import json
import math
import statistics
import threading
from datetime import datetime, timedelta, timezone

import pytest

from hardware_pulse.config import MusicalMappingConfig
from hardware_pulse.music.composer_engine import ComposerEngine
from hardware_pulse.telemetry.models import (
    EnvironmentInfo,
    MeasurementScope,
    MetricKind,
    MetricSample,
    MetricStatus,
    TelemetryScope,
    TelemetrySnapshot,
)
from hardware_pulse.telemetry.musical_mapping import (
    DIMENSIONS,
    MappingSnapshot,
    MusicalTelemetryMapper,
)

UTC = timezone.utc
ENVIRONMENT = EnvironmentInfo("linux", "test", "x86_64", "3.12", TelemetryScope.WSL_GUEST)


def sample(
    name="cpu.utilization.total_percent",
    value=50.0,
    *,
    unit="percent",
    kind=MetricKind.GAUGE,
    status=MetricStatus.AVAILABLE,
    source="psutil",
    timestamp=10.0,
    scope=TelemetryScope.WSL_GUEST,
    measurement_scope=None,
    device_id=None,
    window=None,
    derivation=None,
):
    if status in {
        MetricStatus.UNSUPPORTED,
        MetricStatus.UNAVAILABLE,
        MetricStatus.PERMISSION_DENIED,
        MetricStatus.ERROR,
        MetricStatus.WARMING_UP,
    }:
        value = None
    return MetricSample(
        name=name,
        value=value,
        unit=unit,
        kind=kind,
        status=status,
        source=source,
        timestamp_monotonic=timestamp,
        timestamp_utc=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=timestamp),
        scope=scope,
        measurement_scope=measurement_scope,
        device_id=device_id,
        window_seconds=window,
        derivation=derivation,
        stale_after_seconds=5.0,
    )


def snapshot(*samples, snapshot_id=1, created=None, environment=ENVIRONMENT):
    instant = max((item.timestamp_monotonic for item in samples), default=10.0)
    instant = instant if created is None else created
    return TelemetrySnapshot(
        snapshot_id=snapshot_id,
        created_monotonic=instant,
        created_utc=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=instant),
        environment=environment,
        metrics=tuple(samples),
        capabilities=(),
    )


def dimension(mapping_snapshot: MappingSnapshot, name: str):
    return next(item for item in mapping_snapshot.dimensions if item.name == name)


def reference_horizon(points, window, now, deadzone):
    cutoff = points[-1][0] - window
    selected = [(instant, value) for instant, value in points if instant >= cutoff]
    times = [instant for instant, _ in selected]
    values = [value for _, value in selected]

    def percentile(items, fraction):
        ordered = sorted(items)
        position = (len(ordered) - 1) * fraction
        lower = math.floor(position)
        upper = math.ceil(position)
        return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)

    median = percentile(values, 0.5)
    mad = percentile([abs(value - median) for value in values], 0.5)
    if len(times) > 1 and times[-1] > times[0]:
        elapsed = times[-1] - times[0]
        mean = (
            sum(
                (values[index - 1] + values[index]) * 0.5 * (times[index] - times[index - 1])
                for index in range(1, len(times))
            )
            / elapsed
        )
        mean_square = (
            sum(
                (values[index - 1] ** 2 + values[index] ** 2)
                * 0.5
                * (times[index] - times[index - 1])
                for index in range(1, len(times))
            )
            / elapsed
        )
        variance = max(0.0, mean_square - mean**2)
        mean_time = statistics.fmean(times)
        mean_value = statistics.fmean(values)
        covariance = sum(
            (instant - mean_time) * (value - mean_value)
            for instant, value in zip(times, values, strict=True)
        )
        time_variance = sum((instant - mean_time) ** 2 for instant in times)
        trend = covariance / time_variance if time_variance else 0.0
    else:
        mean = values[-1]
        variance = 0.0
        trend = 0.0
    active = [value > deadzone for value in values]
    return {
        "sample_count": len(values),
        "minimum": min(values),
        "maximum": max(values),
        "mean": mean,
        "median": median,
        "percentile_05": percentile(values, 0.05),
        "percentile_95": percentile(values, 0.95),
        "median_absolute_deviation": mad,
        "trend_per_second": trend,
        "volatility": math.sqrt(variance),
        "peak_count": sum(
            value > median + 3.0 * max(mad, abs(median) * 0.01, 1e-9) for value in values
        ),
        "active_duration_seconds": sum(
            max(0.0, min(window, times[index] - times[index - 1]))
            for index in range(1, len(times))
            if active[index - 1] and active[index]
        ),
        "persistence": sum(active) / len(active),
        "relative_intensity": (
            0.0
            if max(values) - min(values) <= 1e-12
            else min(1.0, max(0.0, (values[-1] - min(values)) / (max(values) - min(values))))
        ),
        "confidence": min(
            1.0,
            max(
                min(1.0, len(values) / 4.0) * 0.5,
                min(1.0, (times[-1] - times[0]) / window) if len(times) > 1 else 0.0,
            )
            * min(1.0, max(0.0, 1.0 - (now - times[-1]) / 10.0)),
        ),
        "first_sample_monotonic": times[0],
        "last_sample_monotonic": times[-1],
    }


def test_mapping_has_bounded_immutable_dimensions_and_serializes_finite_json():
    mapper = MusicalTelemetryMapper()
    mapped = mapper.process(snapshot(sample(value=0.0)), now_monotonic=10.0)

    assert tuple(item.name for item in mapped.dimensions) == DIMENSIONS
    assert dimension(mapped, "energy").status == MetricStatus.AVAILABLE.value
    assert dimension(mapped, "energy").value == 0.0
    assert len(dimension(mapped, "energy").contributions) == 1
    assert mapped.normalized_signals[0].unit == "normalized_0_to_1"
    assert mapped.normalized_signals[0].input_unit == "percent"
    assert dimension(mapped, "energy").contributions[0].input_unit == "percent"
    assert json.loads(json.dumps(mapped.to_dict(10.0), allow_nan=False))["degraded"] is False
    with pytest.raises((AttributeError, TypeError)):
        mapped.snapshot_id = 5


def test_weighted_dimensions_renormalize_available_sources_and_include_real_zero():
    mapper = MusicalTelemetryMapper()
    mapped = mapper.process(
        snapshot(
            sample(value=50.0),
            sample("memory.used_percent", 25.0),
            sample(
                "gpu.utilization_percent",
                None,
                status=MetricStatus.UNAVAILABLE,
                unit="percent",
                source="NVML",
                device_id="nvidia-0",
                measurement_scope=MeasurementScope.DEVICE,
            ),
        ),
        now_monotonic=10.0,
    )

    # (50 * .4 + 25 * .3) / (.4 + .3), with no synthetic GPU zero.
    assert dimension(mapped, "tension").value == pytest.approx(0.3928571429)
    assert {item.metric_name for item in dimension(mapped, "tension").contributions} == {
        "cpu.utilization.total_percent",
        "memory.used_percent",
    }


def test_duplicate_snapshots_are_not_reingested_and_warming_up_is_not_zero():
    mapper = MusicalTelemetryMapper()
    warming = sample(value=None, status=MetricStatus.WARMING_UP)
    first = mapper.process(snapshot(warming), now_monotonic=10.0)
    second = mapper.process(snapshot(warming, snapshot_id=2), now_monotonic=10.25)
    assert first.accepted_samples == 0
    assert dimension(first, "energy").value is None
    assert second.accepted_samples == 0

    measured = snapshot(sample(value=20.0), snapshot_id=3)
    mapper.process(measured, now_monotonic=10.0)
    repeated = mapper.process(measured, now_monotonic=10.25)
    assert repeated.accepted_samples == 0
    assert repeated.duplicate_samples == 1
    assert repeated.accepted_samples_total == 1
    assert repeated.duplicate_samples_total == 1
    assert len(mapper._histories[("cpu.utilization.total_percent", None)]) == 1


@pytest.mark.parametrize(
    "invalid,reason",
    [
        (sample(source="wrong provider"), "source_mismatch"),
        (sample(unit="bytes"), "unit_or_kind_mismatch"),
        (sample(measurement_scope=MeasurementScope.THREAD), "measurement_scope_mismatch"),
        (sample(scope=TelemetryScope.HOST_NATIVE), "environment_scope_mismatch"),
    ],
)
def test_metric_eligibility_requires_exact_semantics_and_scopes(invalid, reason):
    mapped = MusicalTelemetryMapper().process(snapshot(invalid), now_monotonic=10.0)
    assert any(rejection.reason == reason for rejection in mapped.rejections)
    assert dimension(mapped, "energy").value is None


def test_own_process_perf_thread_inventory_and_interface_components_are_excluded():
    excluded = (
        sample("process.cpu_percent_one_core", 40.0, source="psutil.Process(current_process)"),
        sample(
            "perf.thread.cycles",
            1234,
            unit="cycles",
            kind=MetricKind.COUNTER,
            source="linux.perf_event_open",
            measurement_scope=MeasurementScope.THREAD,
        ),
        sample("system.cpu.model", "guest model", unit="text", kind=MetricKind.INVENTORY),
        sample(
            "network.interface.bytes_sent_rate",
            100.0,
            unit="bytes/s",
            kind=MetricKind.RATE,
            device_id="eth0",
            measurement_scope=MeasurementScope.DEVICE,
        ),
    )
    mapped = MusicalTelemetryMapper().process(snapshot(*excluded), now_monotonic=10.0)
    reasons = {item.metric_name: item.reason for item in mapped.rejections}
    assert reasons["process.cpu_percent_one_core"] == "own_process_feedback_excluded"
    assert reasons["perf.thread.cycles"] == "own_perf_worker_thread_excluded"
    assert reasons["system.cpu.model"] == "inventory_not_musical"
    assert reasons["network.interface.bytes_sent_rate"] == "network_interface_not_aggregated"
    assert all(item.value is None for item in mapped.dimensions)


def network_samples(interface="lo", kind_value="loopback", derivation=None):
    return (
        sample(
            "network.aggregate.bytes_sent_rate",
            100_000.0,
            unit="bytes/s",
            kind=MetricKind.RATE,
            source="psutil",
            measurement_scope=MeasurementScope.DEVICE,
            derivation=derivation or f"alias of {interface} (only interface visible)",
        ),
        sample(
            "network.interface.kind",
            kind_value,
            unit="category",
            kind=MetricKind.INVENTORY,
            source="linux.sysfs.net_class",
            measurement_scope=MeasurementScope.DEVICE,
            device_id=interface,
        ),
    )


def test_loopback_network_is_rejected_without_explicit_selection_and_allowed_when_selected():
    loopback = network_samples()
    default_mapping = MusicalTelemetryMapper().process(snapshot(*loopback), now_monotonic=10.0)
    assert any(
        item.reason == "loopback_not_explicitly_selected" for item in default_mapping.rejections
    )
    assert dimension(default_mapping, "melodic_activity").value is None

    selected = MusicalTelemetryMapper(MusicalMappingConfig(network_interface="lo"))
    selected_mapping = selected.process(snapshot(*loopback), now_monotonic=10.0)
    assert dimension(selected_mapping, "melodic_activity").status == MetricStatus.AVAILABLE.value
    assert dimension(selected_mapping, "melodic_activity").value is not None


def test_unknown_network_type_is_rejected_and_does_not_turn_missing_data_into_zero():
    samples = (network_samples(interface="eth0", kind_value="virtual_or_unknown"))[0:1]
    mapped = MusicalTelemetryMapper().process(snapshot(*samples), now_monotonic=10.0)
    assert any(item.reason == "network_interface_kind_unknown" for item in mapped.rejections)
    assert dimension(mapped, "melodic_activity").value is None


def test_rate_is_not_re_rated_and_log_normalizer_keeps_zero_as_measured_zero():
    item = sample(
        "network.aggregate.bytes_received_rate",
        0.0,
        unit="bytes/s",
        kind=MetricKind.RATE,
        measurement_scope=MeasurementScope.DEVICE,
        derivation="alias of eth0 (only interface visible)",
    )
    kind = sample(
        "network.interface.kind",
        "device_backed",
        unit="category",
        kind=MetricKind.INVENTORY,
        source="linux.sysfs.net_class",
        measurement_scope=MeasurementScope.DEVICE,
        device_id="eth0",
    )
    mapped = MusicalTelemetryMapper().process(snapshot(item, kind), now_monotonic=10.0)
    feature = next(
        (
            candidate
            for candidate in mapped.features
            if candidate.metric_name == "network.aggregate.bytes_received_rate"
        ),
        None,
    )
    assert dimension(mapped, "melodic_activity").status == MetricStatus.AVAILABLE.value
    assert dimension(mapped, "melodic_activity").value == 0.0
    assert feature is not None and feature.signal_value == 0.0
    assert any(item.metric_name == "network.interface.kind" for item in mapped.rejections)


def test_counter_baseline_and_reset_are_warming_up_until_a_valid_positive_delta():
    mapper = MusicalTelemetryMapper()
    first = sample("memory.swap.sin", 100, unit="bytes", kind=MetricKind.COUNTER, timestamp=10.0)
    first_snapshot = mapper.process(snapshot(first), now_monotonic=10.0)
    assert dimension(first_snapshot, "harmonic_complexity").value is None
    assert any(item.reason == "counter_baseline_or_reset" for item in first_snapshot.rejections)

    second = sample("memory.swap.sin", 200, unit="bytes", kind=MetricKind.COUNTER, timestamp=12.0)
    second_snapshot = mapper.process(snapshot(second, snapshot_id=2), now_monotonic=12.0)
    feature = next(
        item for item in second_snapshot.features if item.metric_name == "memory.swap.sin"
    )
    assert feature.signal_value == pytest.approx(50.0)
    assert feature.unit == "bytes"
    assert feature.signal_unit == "bytes/s"
    signal = next(
        item for item in second_snapshot.normalized_signals if item.metric_name == "memory.swap.sin"
    )
    assert signal.input_unit == "bytes/s"
    assert signal.unit == "normalized_0_to_1"
    contribution = next(
        item
        for item in dimension(second_snapshot, "harmonic_complexity").contributions
        if item.metric_name == "memory.swap.sin"
    )
    assert contribution.input_unit == "bytes/s"
    assert contribution.normalized_unit == "normalized_0_to_1"
    assert dimension(second_snapshot, "harmonic_complexity").status == MetricStatus.AVAILABLE.value

    reset = sample("memory.swap.sin", 5, unit="bytes", kind=MetricKind.COUNTER, timestamp=13.0)
    reset_snapshot = mapper.process(snapshot(reset, snapshot_id=3), now_monotonic=13.0)
    assert any(item.reason == "counter_baseline_or_reset" for item in reset_snapshot.rejections)
    assert all(item.signal_value >= 0 for item in reset_snapshot.features)
    assert ("memory.swap.sin", None) not in mapper._feature_cache

    after_reset = sample(
        "memory.swap.sin", 15, unit="bytes", kind=MetricKind.COUNTER, timestamp=14.0
    )
    final = mapper.process(snapshot(after_reset, snapshot_id=4), now_monotonic=14.0)
    feature = next(item for item in final.features if item.metric_name == "memory.swap.sin")
    assert feature.signal_value == pytest.approx(10.0)


def test_irregular_timestamps_extract_rolling_stats_trend_volatility_and_peaks():
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(
            immediate_feature_interval_seconds=0.05,
            short_feature_interval_seconds=0.05,
            medium_feature_interval_seconds=0.05,
            long_feature_interval_seconds=0.05,
        )
    )
    values = [(10.0, 10.0), (10.4, 10.5), (11.1, 12.0), (12.0, 90.0), (12.3, 13.0)]
    final = None
    for index, (instant, value) in enumerate(values, start=1):
        final = mapper.process(
            snapshot(sample(value=value, timestamp=instant), snapshot_id=index),
            now_monotonic=instant,
        )
    assert final is not None
    feature = next(
        item for item in final.features if item.metric_name == "cpu.utilization.total_percent"
    )
    assert feature.sample_count == 5
    assert feature.minimum == 10.0
    assert feature.maximum == 90.0
    assert feature.median == 12.0
    assert feature.percentile_95 > 13.0
    assert feature.trend_per_second > 0
    assert feature.volatility > 0
    assert feature.peak_count >= 1
    assert 0 <= feature.persistence <= 1
    assert 0 <= feature.relative_intensity <= 1
    assert {item.name for item in feature.horizons} == {"immediate", "short", "medium", "long"}
    assert feature.median_absolute_deviation > 0
    reference_points = [(instant, value) for instant, value in values]
    for horizon in feature.horizons:
        expected = reference_horizon(
            reference_points,
            horizon.window_seconds,
            now=12.3,
            deadzone=mapper.config.deadzone,
        )
        for field, expected_value in expected.items():
            actual_value = getattr(horizon, field)
            if field == "sample_count":
                assert actual_value == expected_value
            else:
                assert actual_value == pytest.approx(expected_value, abs=1e-12)


def test_independent_horizon_refresh_and_duplicate_feature_cache_provenance():
    mapper = MusicalTelemetryMapper()
    first = mapper.process(snapshot(sample(value=10.0, timestamp=10.0)), now_monotonic=10.0)
    assert first.horizons_recalculated == 4
    assert first.horizons_reused == 0

    second = mapper.process(
        snapshot(sample(value=20.0, timestamp=10.25), snapshot_id=2), now_monotonic=10.25
    )
    feature = next(
        item for item in second.features if item.metric_name == "cpu.utilization.total_percent"
    )
    assert second.features_recalculated == 1
    assert second.horizons_recalculated == 1
    assert second.horizons_reused == 3
    assert feature.last_timestamp_monotonic == 10.25
    assert feature.statistics_last_sample_monotonic == 10.0
    assert feature.computed_at_monotonic == 10.0
    assert feature.reused is True
    serialized = second.to_dict(now_monotonic=10.25)
    serialized_feature = serialized["features"][0]
    assert serialized_feature["cache_age_seconds"] == pytest.approx(0.25)
    assert serialized_feature["statistics_last_sample_monotonic"] == 10.0
    assert serialized_feature["last_timestamp_monotonic"] == 10.25

    duplicate = mapper.process(
        snapshot(sample(value=20.0, timestamp=10.25), snapshot_id=3, created=10.5),
        now_monotonic=10.5,
    )
    assert duplicate.accepted_samples == 0
    assert duplicate.duplicate_samples == 1
    assert duplicate.features_recalculated == 0
    assert duplicate.features_reused == 1
    assert duplicate.horizons_recalculated == 0
    assert duplicate.horizons_reused == 4
    assert duplicate.dimensions_reused == len(DIMENSIONS)

    refreshed = mapper.process(
        snapshot(sample(value=30.0, timestamp=10.51), snapshot_id=4), now_monotonic=10.51
    )
    assert refreshed.horizons_recalculated == 2
    assert refreshed.horizons_reused == 2
    assert refreshed.dimensions_recalculated == 5
    assert refreshed.dimensions_reused == len(DIMENSIONS) - 5
    feature = next(
        item for item in refreshed.features if item.metric_name == "cpu.utilization.total_percent"
    )
    horizons = {item.name: item for item in feature.horizons}
    assert horizons["immediate"].computed_at_monotonic == 10.51
    assert horizons["short"].computed_at_monotonic == 10.51
    assert horizons["medium"].computed_at_monotonic == 10.0
    assert horizons["long"].computed_at_monotonic == 10.0


def test_equal_effective_windows_share_one_exact_horizon_calculation():
    mapper = MusicalTelemetryMapper()
    first = sample(value=10.0, timestamp=10.0, window=60.0)
    mapper.process(snapshot(first), now_monotonic=10.0)
    second = sample(value=20.0, timestamp=11.0, window=60.0)
    mapped = mapper.process(snapshot(second, snapshot_id=2), now_monotonic=11.0)
    feature = next(item for item in mapped.features if item.metric_name == second.name)
    horizons = {item.name: item for item in feature.horizons}
    assert {horizons[name].window_seconds for name in ("immediate", "short", "medium")} == {60.0}
    assert {horizons[name].computed_at_monotonic for name in ("immediate", "short", "medium")} == {
        11.0
    }
    assert horizons["immediate"].sample_count == 2
    assert horizons["short"].median == horizons["medium"].median
    assert mapped.horizons_recalculated == 1
    assert mapped.horizons_reused == 1


def test_constant_signal_has_zero_trend_volatility_and_relative_intensity():
    mapper = MusicalTelemetryMapper()
    mapped = None
    for index in range(5):
        instant = 10.0 + index * 0.5
        mapped = mapper.process(
            snapshot(
                sample(value=25.0, timestamp=instant),
                snapshot_id=index + 1,
            ),
            now_monotonic=instant,
        )
    feature = next(
        item for item in mapped.features if item.metric_name == "cpu.utilization.total_percent"
    )
    assert feature.trend_per_second == pytest.approx(0.0)
    assert feature.volatility == pytest.approx(0.0)
    assert feature.relative_intensity == pytest.approx(0.0)


def test_cpu_trend_contributes_to_energy_rhythm_dynamics_and_transition_pressure():
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(
            smoothing_seconds=0.0,
            recovery_seconds=0.0,
            dwell_seconds=0.0,
            hysteresis=0.0,
            slew_per_second=0.0,
            cpu_trend_scale_percent_per_second=100.0,
        )
    )
    mapper.process(snapshot(sample(value=20.0, timestamp=10.0)), now_monotonic=10.0)
    mapped = mapper.process(
        snapshot(sample(value=40.0, timestamp=11.0), snapshot_id=2), now_monotonic=11.0
    )

    assert dimension(mapped, "energy").value == pytest.approx(0.6)
    assert dimension(mapped, "rhythmic_density").value == pytest.approx(0.6)
    assert dimension(mapped, "dynamics").value == pytest.approx(0.6)
    assert dimension(mapped, "transition_pressure").value == pytest.approx(1.0)
    assert any(
        item.transformation == "percent+cpu_trend/100;direction=+1"
        for item in dimension(mapped, "energy").contributions
    )


def test_stale_source_fades_as_stale_and_composer_does_not_apply_it_as_new_input():
    mapper = MusicalTelemetryMapper(MusicalMappingConfig(stale_hold_seconds=5.0))
    composer = ComposerEngine(seed=1)
    current = mapper.process(snapshot(sample(value=80.0)), now_monotonic=10.0)
    composer.apply_mapping_snapshot(current)
    previous_tension = composer.tension
    old_energy = dimension(current, "energy").value

    stale = sample(value=80.0, status=MetricStatus.STALE, timestamp=10.0)
    degraded = mapper.process(snapshot(stale, snapshot_id=2), now_monotonic=11.0)
    composer.apply_mapping_snapshot(degraded)
    energy = dimension(degraded, "energy")
    assert energy.status == MetricStatus.STALE.value
    assert energy.value == pytest.approx(old_energy * 0.8)
    assert "energia" in (energy.message or "") or "Fontes ausentes" in (energy.message or "")
    assert composer.tension == previous_tension
    assert composer.telemetry_available is False
    assert degraded.degraded is True

    recovered = mapper.process(
        snapshot(sample(value=60.0, timestamp=12.0), snapshot_id=3), now_monotonic=12.0
    )
    composer.apply_mapping_snapshot(recovered)
    assert dimension(recovered, "energy").status == MetricStatus.AVAILABLE.value
    assert composer.telemetry_available is True


def test_slew_limit_prevents_single_sample_from_causing_full_dimension_change():
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(
            smoothing_seconds=0,
            recovery_seconds=0,
            dwell_seconds=0,
            slew_per_second=0.1,
            hysteresis=0.0,
        )
    )
    first = mapper.process(snapshot(sample(value=0.0)), now_monotonic=10.0)
    second = mapper.process(
        snapshot(sample(value=100.0, timestamp=11.0), snapshot_id=2), now_monotonic=11.0
    )
    assert dimension(first, "energy").value == 0.0
    assert dimension(second, "energy").value == pytest.approx(0.1)


def test_hysteresis_ignores_small_changes_but_accepts_a_persistent_larger_target():
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(
            smoothing_seconds=0.0,
            recovery_seconds=0.0,
            dwell_seconds=0.0,
            slew_per_second=0.0,
            hysteresis=0.05,
            cpu_trend_scale_percent_per_second=1000.0,
        )
    )
    first = mapper.process(snapshot(sample(value=50.0)), now_monotonic=10.0)
    small_change = mapper.process(
        snapshot(sample(value=53.0, timestamp=11.0), snapshot_id=2), now_monotonic=11.0
    )
    larger_change = mapper.process(
        snapshot(sample(value=60.0, timestamp=12.0), snapshot_id=3), now_monotonic=12.0
    )

    assert dimension(first, "energy").value == pytest.approx(0.5)
    assert dimension(small_change, "energy").value == pytest.approx(0.5)
    assert dimension(larger_change, "energy").value == pytest.approx(0.605)


def test_source_scope_must_match_guest_and_stale_does_not_enter_feature_history():
    mapper = MusicalTelemetryMapper()
    good = sample(value=30.0, timestamp=10.0)
    mapper.process(snapshot(good), now_monotonic=10.0)
    stale = sample(value=30.0, status=MetricStatus.STALE, timestamp=11.0)
    result = mapper.process(snapshot(stale, snapshot_id=2), now_monotonic=11.0)
    assert len(mapper._histories[(good.name, None)]) == 1
    assert result.accepted_samples == 0
    assert result.duplicate_samples == 0


def test_history_and_series_capacity_are_bounded_and_mapping_is_thread_safe():
    config = MusicalMappingConfig(
        history_capacity_per_metric=3,
        maximum_metric_series=1,
        long_horizon_seconds=60.0,
        history_seconds=60,
    )
    mapper = MusicalTelemetryMapper(config)
    snapshots = [
        snapshot(sample(value=float(index), timestamp=10.0 + index), snapshot_id=index + 1)
        for index in range(5)
    ]
    for item in snapshots:
        mapper.process(item, now_monotonic=item.created_monotonic)
    assert len(mapper._histories[("cpu.utilization.total_percent", None)]) <= 3
    assert len(mapper._histories) <= 1

    failures = []

    def process_same_snapshot():
        try:
            mapper.process(snapshots[-1], now_monotonic=14.0)
        except Exception as exc:  # capture thread failures for an assertion on this thread
            failures.append(exc)

    workers = [threading.Thread(target=process_same_snapshot) for _ in range(8)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=2)
    assert failures == []
    assert all(not worker.is_alive() for worker in workers)


def test_environment_scope_change_clears_temporal_history_and_dimension_state():
    mapper = MusicalTelemetryMapper()
    first = mapper.process(snapshot(sample(value=80.0)), now_monotonic=10.0)
    assert dimension(first, "energy").value == pytest.approx(0.8)

    host_scope = EnvironmentInfo("linux", "test", "x86_64", "3.12", TelemetryScope.HOST_NATIVE)
    second = mapper.process(
        snapshot(
            sample(value=20.0, timestamp=10.25, scope=TelemetryScope.HOST_NATIVE),
            snapshot_id=2,
            environment=host_scope,
        ),
        now_monotonic=10.25,
    )

    assert second.environment_scope == TelemetryScope.HOST_NATIVE.value
    assert second.accepted_samples == 1
    assert second.features_recalculated == 1
    assert second.dimensions_recalculated == len(DIMENSIONS)
    assert (
        next(
            item for item in second.features if item.metric_name == "cpu.utilization.total_percent"
        ).sample_count
        == 1
    )


def test_evicted_series_also_release_adaptive_normalizer_state():
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(
            network_interface="eth0",
            maximum_metric_series=1,
            short_feature_interval_seconds=0.05,
        )
    )
    for index in range(8):
        instant = 10.0 + index * 0.25
        rate = sample(
            "network.aggregate.bytes_sent_rate",
            1000.0,
            unit="bytes/s",
            kind=MetricKind.RATE,
            timestamp=instant,
            measurement_scope=MeasurementScope.DEVICE,
            derivation="alias of eth0 (selected by configuration)",
        )
        kind_at_time = sample(
            "network.interface.kind",
            "device_backed",
            unit="category",
            kind=MetricKind.INVENTORY,
            source="linux.sysfs.net_class",
            measurement_scope=MeasurementScope.DEVICE,
            device_id="eth0",
            timestamp=instant,
        )
        mapper.process(snapshot(rate, kind_at_time, snapshot_id=index + 1), now_monotonic=instant)

    network_key = ("network.aggregate.bytes_sent_rate", None)
    assert network_key in mapper._normalizer_ceilings
    next_snapshot = snapshot(sample(value=30.0, timestamp=12.25), snapshot_id=9, created=12.25)
    mapper.process(next_snapshot, now_monotonic=12.25)
    assert set(mapper._histories) == {("cpu.utilization.total_percent", None)}
    assert network_key not in mapper._feature_cache
    assert network_key not in mapper._normalizer_ceilings
    assert network_key not in mapper._normalizer_timestamps


def test_device_replacement_evicts_old_series_and_its_feature_cache():
    mapper = MusicalTelemetryMapper(MusicalMappingConfig(maximum_metric_series=1))
    old_device = sample(
        "gpu.utilization_percent",
        30.0,
        unit="percent",
        source="NVML",
        timestamp=10.0,
        measurement_scope=MeasurementScope.DEVICE,
        device_id="gpu-0",
    )
    mapper.process(snapshot(old_device), now_monotonic=10.0)
    old_key = (old_device.name, old_device.device_id)
    assert old_key in mapper._feature_cache

    replacement = sample(
        "gpu.utilization_percent",
        40.0,
        unit="percent",
        source="NVML",
        timestamp=10.25,
        measurement_scope=MeasurementScope.DEVICE,
        device_id="gpu-1",
    )
    mapper.process(snapshot(replacement, snapshot_id=2), now_monotonic=10.25)
    new_key = (replacement.name, replacement.device_id)
    assert new_key in mapper._feature_cache
    assert old_key not in mapper._histories
    assert old_key not in mapper._last_signatures
    assert old_key not in mapper._feature_cache


def test_expired_series_removes_its_feature_cache_and_history():
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(long_horizon_seconds=60.0, history_seconds=60.0)
    )
    key = ("cpu.utilization.total_percent", None)
    mapper.process(snapshot(sample(value=30.0, timestamp=10.0)), now_monotonic=10.0)
    assert key in mapper._feature_cache

    unavailable = sample(value=None, status=MetricStatus.UNAVAILABLE, timestamp=70.1)
    mapped = mapper.process(snapshot(unavailable, snapshot_id=2), now_monotonic=70.1)
    assert key not in mapper._histories
    assert key not in mapper._feature_cache
    assert mapped.features_reused == 0


def test_invalid_future_now_is_rejected_and_diagnostic_payload_has_finite_values():
    mapper = MusicalTelemetryMapper()
    data = snapshot(sample(value=30.0))
    with pytest.raises(ValueError, match="now_monotonic"):
        mapper.process(data, now_monotonic=9.0)
    result = mapper.process(data, now_monotonic=10.0)
    encoded = json.dumps(result.to_dict(10.0), allow_nan=False)
    assert "normalized_0_to_1" in encoded
    assert all(math.isfinite(item.value) for item in result.normalized_signals)


def test_sample_timestamp_after_its_snapshot_is_rejected():
    future = sample(value=40.0, timestamp=11.0)
    with pytest.raises(ValueError, match="posterior à publicação"):
        snapshot(future, created=10.0)


def test_weight_config_is_validated_and_uses_selected_horizons():
    config = MusicalMappingConfig(
        short_horizon_seconds=8.0,
        medium_horizon_seconds=30.0,
        long_horizon_seconds=180.0,
        history_seconds=240.0,
        cpu_weight=0.8,
        network_interface="  eth0  ",
    )
    assert config.network_interface == "eth0"
    mapped = MusicalTelemetryMapper(config).process(
        snapshot(sample(value=50.0)), now_monotonic=10.0
    )
    assert dimension(mapped, "tension").value == pytest.approx(0.5)


def test_declared_dimension_weight_and_direction_overrides_are_applied():
    config = MusicalMappingConfig(
        dimension_weights=(
            ("energy:cpu.utilization.total_percent", 0.7),
            ("energy:gpu.utilization_percent", 0.3),
        ),
        dimension_directions=(("energy:cpu.utilization.total_percent", -1),),
    )
    mapped = MusicalTelemetryMapper(config).process(
        snapshot(
            sample(value=20.0),
            sample(
                "gpu.utilization_percent",
                0.0,
                unit="percent",
                source="NVML",
                measurement_scope=MeasurementScope.DEVICE,
                device_id="nvidia-0",
            ),
        ),
        now_monotonic=10.0,
    )
    assert dimension(mapped, "energy").value == pytest.approx(0.7 * 0.8)
    assert any(
        item.transformation == "percent+cpu_trend/100;direction=-1"
        for item in dimension(mapped, "energy").contributions
    )


def test_configuration_cannot_override_undeclared_metric_rules():
    config = MusicalMappingConfig(dimension_weights=(("energy:process.cpu_percent_one_core", 0.5),))
    with pytest.raises(ValueError, match="Regra de mapeamento não declarada"):
        MusicalTelemetryMapper(config)


def test_log_rate_normalizer_uses_robust_outlier_cap_and_exposes_adaptation_state():
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(network_interface="eth0", dwell_seconds=0.0)
    )
    mapped = None
    for index in range(12):
        instant = 10.0 + index * 0.25
        rate = 0.0 if index < 11 else 10_000_000.0
        mapped = mapper.process(
            snapshot(
                sample(
                    "network.aggregate.bytes_sent_rate",
                    rate,
                    unit="bytes/s",
                    kind=MetricKind.RATE,
                    timestamp=instant,
                    measurement_scope=MeasurementScope.DEVICE,
                    derivation="alias of eth0 (selected by configuration)",
                ),
                sample(
                    "network.interface.kind",
                    "device_backed",
                    unit="category",
                    kind=MetricKind.INVENTORY,
                    source="linux.sysfs.net_class",
                    timestamp=instant,
                    measurement_scope=MeasurementScope.DEVICE,
                    device_id="eth0",
                ),
                snapshot_id=index + 1,
            ),
            now_monotonic=instant,
        )
    assert mapped is not None
    signal = next(
        item
        for item in mapped.normalized_signals
        if item.metric_name == "network.aggregate.bytes_sent_rate"
    )
    assert signal.value == pytest.approx(0.2)
    assert 0.25 <= signal.normalizer_ceiling <= 1.0
    assert (
        len(
            next(
                item
                for item in mapped.features
                if item.metric_name == "network.aggregate.bytes_sent_rate"
            ).horizons
        )
        == 4
    )
