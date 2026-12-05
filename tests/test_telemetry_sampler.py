import threading
import time
from datetime import datetime, timezone

from hardware_pulse.telemetry.collectors.base import CollectorBatch
from hardware_pulse.telemetry.models import (
    CollectorCapability,
    MetricKind,
    MetricSample,
    MetricStatus,
    TelemetryScope,
)
from hardware_pulse.telemetry.sampler import TelemetrySampler

WALL = datetime(2026, 1, 1, tzinfo=timezone.utc)


class CountingCollector:
    source = "test fixture"

    def __init__(self, name="counting", *, delay=0.0, fail=False, stale_after=1.0):
        self.name = name
        self.interval_seconds = 0.05
        self.delay = delay
        self.fail = fail
        self.stale_after = stale_after
        self.count = 0
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()
        self.done = threading.Event()

    def start(self):
        pass

    def collect(self, now, wall_time):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.count += 1
            count = self.count
        try:
            if self.delay:
                time.sleep(self.delay)
            if self.fail:
                raise PermissionError("private fixture error text")
            sample = MetricSample(
                name=f"test.{self.name}.count",
                value=count,
                unit="samples",
                kind=MetricKind.COUNTER,
                status=MetricStatus.AVAILABLE,
                source=self.source,
                timestamp_monotonic=now,
                timestamp_utc=wall_time,
                scope=TelemetryScope.UNKNOWN,
                stale_after_seconds=self.stale_after,
            )
            return CollectorBatch(
                (sample,),
                (
                    CollectorCapability(
                        self.name,
                        MetricStatus.AVAILABLE,
                        self.source,
                        TelemetryScope.UNKNOWN,
                    ),
                ),
            )
        finally:
            with self.lock:
                self.active -= 1
            self.done.set()

    def shutdown(self):
        pass


def wait_for(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


def test_sampler_has_bounded_history_and_snapshot_reads_do_not_collect() -> None:
    collector = CountingCollector()
    sampler = TelemetrySampler(collectors=[(collector, 0.05)], history_capacity=3)
    sampler.start()
    assert wait_for(lambda: collector.count >= 6)

    count_before_read = collector.count
    snapshot = sampler.get_snapshot()
    history = sampler.get_history()
    time.sleep(0.01)

    assert snapshot.snapshot_id > 0
    assert len(history) == 3
    assert collector.count == count_before_read
    sampler.shutdown()
    assert all(not thread.is_alive() for thread in sampler._threads.values())


def test_metric_index_and_published_snapshots_obey_hard_capacity() -> None:
    collector = CountingCollector()
    sampler = TelemetrySampler(
        collectors=[(collector, 0.05)],
        history_capacity=4,
        metric_capacity=3,
    )
    sampler.start()
    assert wait_for(lambda: collector.count >= 2)

    assert len(sampler.get_snapshot().metrics) <= 3
    assert all(len(snapshot.metrics) <= 3 for snapshot in sampler.get_history())
    sampler.shutdown()


def test_snapshot_publication_timestamp_covers_concurrent_completed_measurements() -> None:
    collector = CountingCollector("publication")
    now = [10.0]
    sampler = TelemetrySampler(
        collectors=[(collector, None)],
        clock=lambda: now[0],
        wall_clock=lambda: WALL,
    )
    future_sample = MetricSample(
        name="test.concurrent.measurement",
        value=1,
        unit="count",
        kind=MetricKind.COUNTER,
        status=MetricStatus.AVAILABLE,
        source="test fixture",
        timestamp_monotonic=11.0,
        timestamp_utc=WALL,
        scope=TelemetryScope.UNKNOWN,
    )
    batch = CollectorBatch(
        (future_sample,),
        (
            CollectorCapability(
                "publication", MetricStatus.AVAILABLE, "test fixture", TelemetryScope.UNKNOWN
            ),
        ),
    )

    sampler._commit_batch(batch, 10.5, WALL)
    now[0] = 12.0

    assert sampler.get_snapshot().created_monotonic >= 11.0
    sampler.shutdown()


def test_collector_failure_is_isolated_and_error_text_is_not_exposed() -> None:
    broken = CountingCollector("broken", fail=True)
    healthy = CountingCollector("healthy")
    sampler = TelemetrySampler(collectors=[(broken, 0.05), (healthy, 0.05)])
    sampler.start()
    assert wait_for(lambda: healthy.count >= 3)
    snapshot = sampler.get_snapshot()

    assert snapshot.get("test.healthy.count").status == MetricStatus.AVAILABLE
    error = snapshot.get("sampler.collector.broken.last_error")
    assert error.status == MetricStatus.PERMISSION_DENIED
    assert error.message == "PermissionError"
    assert snapshot.get("sampler.collector.broken.failure_count").value >= 1
    sampler.shutdown()


def test_slow_collector_does_not_block_others_or_catch_up_in_a_burst() -> None:
    slow = CountingCollector("slow", delay=0.12)
    fast = CountingCollector("fast")
    sampler = TelemetrySampler(collectors=[(slow, 0.05), (fast, 0.05)])
    sampler.start()
    assert wait_for(lambda: fast.count >= 6)
    time.sleep(0.02)

    assert slow.max_active == 1
    assert fast.count >= slow.count
    assert sampler.get_snapshot().get("sampler.collector.slow.missed_deadlines").value >= 1
    sampler.shutdown()


def test_sampler_marks_metric_stale_using_injected_monotonic_clock() -> None:
    now = [10.0]
    collector = CountingCollector("once", stale_after=0.1)
    sampler = TelemetrySampler(
        collectors=[(collector, None)],
        clock=lambda: now[0],
        wall_clock=lambda: WALL,
    )
    sampler.start()
    assert collector.done.wait(1.0)
    assert wait_for(lambda: sampler.get_snapshot().snapshot_id > 0)
    now[0] = 12.0
    stale = sampler.get_snapshot().get("test.once.count")

    assert stale.status == MetricStatus.STALE
    assert stale.value == 1
    sampler.shutdown()


def test_multiple_snapshot_readers_receive_consistent_immutable_views() -> None:
    collector = CountingCollector()
    sampler = TelemetrySampler(collectors=[(collector, 0.05)], history_capacity=5)
    sampler.start()
    assert wait_for(lambda: collector.count >= 2)
    errors = []

    def read_many():
        try:
            for _ in range(50):
                snapshot = sampler.get_snapshot()
                keys = [(sample.name, sample.device_id) for sample in snapshot.metrics]
                assert len(keys) == len(set(keys))
        except Exception as exc:  # captured for the test thread
            errors.append(exc)

    readers = [threading.Thread(target=read_many) for _ in range(4)]
    for reader in readers:
        reader.start()
    for reader in readers:
        reader.join(timeout=1.0)

    assert errors == []
    assert all(not reader.is_alive() for reader in readers)
    sampler.shutdown()
