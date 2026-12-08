"""Phase 12.1.2: long-lived telemetry history must not be traversed by every
full GC collection (gen2 pauses delayed note dispatch by up to ~210 ms)."""

import gc

from hardware_pulse.config import MusicalMappingConfig
from hardware_pulse.telemetry.musical_mapping import MusicalTelemetryMapper
from hardware_pulse.telemetry.sampler import TelemetrySampler
from test_telemetry_sampler import CountingCollector, wait_for


def test_sampler_history_is_untracked_and_keeps_values() -> None:
    collector = CountingCollector()
    sampler = TelemetrySampler(collectors=[(collector, 0.05)], history_capacity=5)
    sampler.start()
    try:
        assert wait_for(lambda: collector.count >= 6)
        sampler.shutdown()  # freeze the history: a new entry is tracked until collected
        latest = sampler.get_snapshot()
        # Nesting is row → rows → entry; each level is untracked on the
        # collection after its children (young collections run many times a second).
        for _ in range(3):
            gc.collect()
        with sampler._lock:
            entries = tuple(sampler._history)
        assert entries and all(type(entry) is tuple for entry in entries)
        assert not any(gc.is_tracked(entry) for entry in entries)
        views = sampler.get_history()
        assert len(views) == len(entries)
        last = views[-1]
        assert last.snapshot_id == latest.snapshot_id
        for view, sample in zip(last.metrics, latest.metrics):
            assert (view.name, view.device_id, view.unit, view.value) == (
                sample.name,
                sample.device_id,
                sample.unit,
                sample.value,
            )
            assert view.status == sample.status.value
    finally:
        sampler.shutdown()


def test_mapper_history_points_are_exact_untracked_tuples() -> None:
    from test_musical_mapping import sample, snapshot

    mapper = MusicalTelemetryMapper(MusicalMappingConfig())
    for index in range(20):
        instant = 10.0 + index
        mapper.process(
            snapshot(sample(value=20.0 + index, timestamp=instant), snapshot_id=index + 1),
            now_monotonic=instant,
        )
    gc.collect()
    points = [point for history in mapper._histories.values() for point in history]
    assert len(points) == 20
    assert all(type(point) is tuple and len(point) == 3 for point in points)
    assert not any(gc.is_tracked(point) for point in points)
    assert [point[1] for point in points] == [20.0 + index for index in range(20)]
