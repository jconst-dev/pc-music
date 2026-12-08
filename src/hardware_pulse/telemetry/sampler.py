"""Independent, bounded-history telemetry sampler with one isolated worker per collector."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from dataclasses import replace
from datetime import datetime, timezone
from typing import Callable, Iterable, NamedTuple

from hardware_pulse.config import TelemetryIntervals, TelemetryPlatformOptions
from hardware_pulse.telemetry.collectors import default_collectors
from hardware_pulse.telemetry.collectors.base import (
    CollectorBatch,
    MetricCollector,
    failure_status,
    safe_error_message,
)
from hardware_pulse.telemetry.models import (
    CollectorCapability,
    EnvironmentInfo,
    MetricKind,
    MetricSample,
    MetricStatus,
    TelemetrySnapshot,
)

logger = logging.getLogger(__name__)


class TelemetrySampler:
    """Collect metrics independently; a slow collector cannot block its peers or API reads."""

    def __init__(
        self,
        intervals: TelemetryIntervals | None = None,
        *,
        platform_options: TelemetryPlatformOptions | None = None,
        collectors: Iterable[tuple[MetricCollector, float | None]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        history_capacity: int = 600,
        metric_capacity: int = 4096,
        join_timeout_seconds: float = 5.0,
        error_log_interval_seconds: float = 60.0,
    ) -> None:
        if (
            isinstance(history_capacity, bool)
            or not isinstance(history_capacity, int)
            or history_capacity < 1
        ):
            raise ValueError("history_capacity deve ser positivo.")
        if (
            isinstance(metric_capacity, bool)
            or not isinstance(metric_capacity, int)
            or metric_capacity < 1
        ):
            raise ValueError("metric_capacity deve ser positivo.")
        if not math.isfinite(join_timeout_seconds) or join_timeout_seconds <= 0:
            raise ValueError("join_timeout_seconds deve ser finito e positivo.")
        if not math.isfinite(error_log_interval_seconds) or error_log_interval_seconds < 0:
            raise ValueError("error_log_interval_seconds deve ser finito e não negativo.")

        self.intervals = intervals or TelemetryIntervals()
        self.platform_options = platform_options or TelemetryPlatformOptions()
        self.clock = clock
        self.wall_clock = wall_clock
        self.history_capacity = history_capacity
        self.metric_capacity = metric_capacity
        self.join_timeout_seconds = join_timeout_seconds
        self.error_log_interval_seconds = error_log_interval_seconds
        self.environment = self._detect_environment()
        tasks = (
            tuple(collectors)
            if collectors is not None
            else default_collectors(self.intervals, self.platform_options)
        )
        names = [collector.name for collector, _ in tasks]
        if len(names) != len(set(names)):
            raise ValueError("Cada coletor precisa ter nome único.")
        if any(
            interval is not None and (not math.isfinite(interval) or interval <= 0)
            for _, interval in tasks
        ):
            raise ValueError("Intervalo de coletor deve ser finito e positivo ou None.")
        self._tasks = tasks
        for collector, interval in tasks:
            if interval is not None and hasattr(collector, "interval_seconds"):
                collector.interval_seconds = interval

        now = self.clock()
        wall = self.wall_clock()
        self._snapshot_id = 0
        self._samples: dict[tuple[str, str | None], MetricSample] = {}
        # Compact history row per current sample, built once when the sample
        # changes and shared by every history entry while it stays current
        # (as the MetricSample objects were shared before).
        self._rows: dict[tuple[str, str | None], tuple] = {}
        self._capabilities = {
            collector.name: CollectorCapability(
                collector=collector.name,
                status=MetricStatus.WARMING_UP,
                source=getattr(collector, "source", type(collector).__name__),
                scope=self.environment.scope,
                message="Aguardando primeira coleta.",
            )
            for collector, _ in tasks
        }
        self._latest = TelemetrySnapshot(
            snapshot_id=0,
            created_monotonic=now,
            created_utc=wall,
            environment=self.environment,
            metrics=(),
            capabilities=tuple(self._capabilities.values()),
        )
        # Compact history (Phase 12.1.2): one exact tuple per snapshot holding
        # (snapshot_id, created_monotonic, rows), each row an exact tuple of
        # atomic values (name, device_id, unit, status, value). CPython stops
        # tracking such tuples after their first young collection, so the
        # 600-entry history no longer adds ~48k MetricSample objects to every
        # full (gen2) collection. Values are stored unchanged.
        self._history: deque[tuple] = deque(maxlen=history_capacity)
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._threads: dict[str, threading.Thread] = {}
        self._started = False
        self._stopped = False
        self._failure_counts = {name: 0 for name in names}
        self._sample_counts = {name: 0 for name in names}
        self._missed_deadlines = {name: 0 for name in names}
        self._last_logged_error: dict[str, tuple[str, float]] = {}

    @staticmethod
    def _detect_environment() -> EnvironmentInfo:
        from hardware_pulse.telemetry.collectors.system import detect_environment

        return detect_environment()

    @property
    def started(self) -> bool:
        with self._lock:
            return self._started and not self._stopped

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            if self._stopped:
                raise RuntimeError("TelemetrySampler encerrado não pode ser reiniciado.")
            self._started = True
            for collector, interval in self._tasks:
                thread = threading.Thread(
                    target=self._run_collector,
                    args=(collector, interval),
                    name=f"hardware-pulse-telemetry-{collector.name}",
                    daemon=False,
                )
                self._threads[collector.name] = thread
                thread.start()

    def get_snapshot(self) -> TelemetrySnapshot:
        """Return a consistent immutable view; this method never invokes a collector."""
        with self._lock:
            now = self.clock()
            samples = tuple(
                sample.with_status(
                    MetricStatus.STALE,
                    "Última medição ultrapassou seu prazo de atualização.",
                )
                if sample.status == MetricStatus.AVAILABLE
                and sample.stale_after_seconds is not None
                and sample.age_seconds(now) > sample.stale_after_seconds
                else sample
                for sample in self._samples.values()
            )
            return replace(
                self._latest,
                metrics=samples,
                capabilities=tuple(self._capabilities.values()),
            )

    def get_history(self) -> tuple[HistorySnapshot, ...]:
        """Bounded history as light read-only views built per call.

        Each view exposes ``snapshot_id``, ``created_monotonic`` and ``metrics``
        (``name``, ``device_id``, ``unit``, ``status``, ``value``) — the fields the
        history consumers use. The live snapshot keeps the full ``MetricSample``.
        """
        with self._lock:
            entries = tuple(self._history)
        return tuple(
            HistorySnapshot(snapshot_id, created, tuple(HistorySample(*row) for row in rows))
            for snapshot_id, created, rows in entries
        )

    def get_history_entries(self) -> tuple[tuple, ...]:
        """Raw history ``(snapshot_id, created_monotonic, rows)``; rows are immutable
        ``(name, device_id, unit, status, value)`` tuples shared with the sampler.

        Copies only the outer references (no per-metric objects), so readers that
        need a few series can subsample before touching any row (Phase 12.1:
        materialising every row per request held the GIL for hundreds of ms).
        """
        with self._lock:
            return tuple(self._history)

    def shutdown(self) -> None:
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            self._stop_event.set()
            threads = tuple(self._threads.items())

        deadline = time.monotonic() + self.join_timeout_seconds
        for _, thread in threads:
            if thread is threading.current_thread():
                continue
            thread.join(timeout=max(0.0, deadline - time.monotonic()))

        alive = {name for name, thread in threads if thread.is_alive()}
        for collector, _ in self._tasks:
            if collector.name in alive:
                logger.error("Coletor %s ainda executa no prazo de shutdown.", collector.name)
                continue
            try:
                collector.shutdown()
            except Exception as exc:
                self._log_failure(collector.name, exc)

    def _run_collector(self, collector: MetricCollector, interval: float | None) -> None:
        next_deadline = self.clock()
        try:
            collector.start()
        except Exception as exc:
            self._log_failure(collector.name, exc)
            self._record_failure(collector, exc)

        while not self._stop_event.is_set():
            started_at = self.clock()
            wall_time = self.wall_clock()
            failed = False
            try:
                batch = collector.collect(started_at, wall_time)
            except Exception as exc:
                failed = True
                batch = self._failure_batch(collector, exc, started_at, wall_time)
                self._log_failure(collector.name, exc)

            completed_at = self.clock()
            duration = max(0.0, completed_at - started_at)
            delay = max(0.0, started_at - next_deadline)
            with self._lock:
                self._sample_counts[collector.name] += 1
                sample_count = self._sample_counts[collector.name]

            if interval is not None and not self._stop_event.is_set():
                next_deadline += interval
                if next_deadline <= completed_at:
                    missed = int((completed_at - next_deadline) // interval) + 1
                    with self._lock:
                        self._missed_deadlines[collector.name] += missed
                    next_deadline += missed * interval

            diagnostic_samples = self._diagnostic_samples(
                collector.name,
                duration,
                delay,
                completed_at,
                self.wall_clock(),
                sample_count,
                clear_error=not failed,
            )
            self._commit_batch(
                CollectorBatch(
                    samples=batch.samples + diagnostic_samples,
                    capabilities=batch.capabilities,
                ),
                completed_at,
                self.wall_clock(),
            )

            if interval is None or self._stop_event.is_set():
                return
            self._stop_event.wait(max(0.0, next_deadline - self.clock()))

    def _failure_batch(
        self, collector: MetricCollector, error: Exception, now: float, wall_time: datetime
    ) -> CollectorBatch:
        status = failure_status(error)
        message = safe_error_message(error)
        with self._lock:
            self._failure_counts[collector.name] += 1
        return CollectorBatch(
            samples=(
                MetricSample(
                    name=f"sampler.collector.{collector.name}.last_error",
                    value=None,
                    unit="status",
                    kind=MetricKind.GAUGE,
                    status=status,
                    source="TelemetrySampler",
                    timestamp_monotonic=now,
                    timestamp_utc=wall_time,
                    scope=self.environment.scope,
                    message=message,
                    stale_after_seconds=max(
                        1.0, (getattr(collector, "interval_seconds", 1.0) or 1.0) * 3
                    ),
                ),
            ),
            capabilities=(
                CollectorCapability(
                    collector=collector.name,
                    status=status,
                    source=getattr(collector, "source", type(collector).__name__),
                    scope=self.environment.scope,
                    message=message,
                ),
            ),
        )

    def _record_failure(self, collector: MetricCollector, error: Exception) -> None:
        now = self.clock()
        wall = self.wall_clock()
        batch = self._failure_batch(collector, error, now, wall)
        self._commit_batch(batch, now, wall)

    def _diagnostic_samples(
        self,
        collector_name: str,
        duration: float,
        delay: float,
        now: float,
        wall_time: datetime,
        sample_count: int,
        *,
        clear_error: bool,
    ) -> tuple[MetricSample, ...]:
        with self._lock:
            failures = self._failure_counts[collector_name]
            missed = self._missed_deadlines[collector_name]

        def make(name, value, unit, kind, status=MetricStatus.AVAILABLE, message=None):
            return MetricSample(
                name=name,
                value=value,
                unit=unit,
                kind=kind,
                status=status,
                source="TelemetrySampler",
                timestamp_monotonic=now,
                timestamp_utc=wall_time,
                scope=self.environment.scope,
                message=message,
                stale_after_seconds=max(
                    1.0,
                    (getattr(self._collector(collector_name), "interval_seconds", 1.0) or 1.0) * 3,
                ),
            )

        samples = [
            make(
                f"sampler.collector.{collector_name}.duration_seconds",
                duration,
                "seconds",
                MetricKind.GAUGE,
            ),
            make(
                f"sampler.collector.{collector_name}.delay_seconds",
                delay,
                "seconds",
                MetricKind.GAUGE,
            ),
            make(
                f"sampler.collector.{collector_name}.failure_count",
                failures,
                "failures",
                MetricKind.COUNTER,
            ),
            make(
                f"sampler.collector.{collector_name}.missed_deadlines",
                missed,
                "deadlines",
                MetricKind.COUNTER,
            ),
            make(
                f"sampler.collector.{collector_name}.sample_count",
                sample_count,
                "samples",
                MetricKind.COUNTER,
            ),
        ]
        if clear_error:
            samples.append(
                make(
                    f"sampler.collector.{collector_name}.last_error",
                    None,
                    "status",
                    MetricKind.GAUGE,
                    MetricStatus.UNAVAILABLE,
                    "Nenhuma falha na última coleta.",
                )
            )
        return tuple(samples)

    def _collector(self, name: str) -> MetricCollector:
        return next(collector for collector, _ in self._tasks if collector.name == name)

    def _commit_batch(self, batch: CollectorBatch, now: float, wall_time: datetime) -> None:
        with self._lock:
            for sample in batch.samples:
                key = (sample.name, sample.device_id)
                self._samples[key] = sample
                self._rows[key] = (
                    sample.name,
                    sample.device_id,
                    sample.unit,
                    sample.status.value,
                    sample.value,
                )
            if len(self._samples) > self.metric_capacity:
                ordered = sorted(
                    self._samples,
                    key=lambda key: (
                        self._samples[key].status in {MetricStatus.AVAILABLE, MetricStatus.STALE},
                        self._samples[key].timestamp_monotonic,
                    ),
                )
                excess = len(self._samples) - self.metric_capacity
                for key in ordered[:excess]:
                    del self._samples[key]
                    del self._rows[key]
            for capability in batch.capabilities:
                self._capabilities[capability.collector] = capability
            self._snapshot_id += 1
            published_monotonic = max(
                now,
                self.clock(),
                max(
                    (sample.timestamp_monotonic for sample in self._samples.values()),
                    default=0.0,
                ),
            )
            snapshot = TelemetrySnapshot(
                snapshot_id=self._snapshot_id,
                created_monotonic=published_monotonic,
                created_utc=self.wall_clock(),
                environment=self.environment,
                metrics=tuple(self._samples.values()),
                capabilities=tuple(self._capabilities.values()),
            )
            self._latest = snapshot
            self._history.append(
                (
                    snapshot.snapshot_id,
                    snapshot.created_monotonic,
                    tuple(self._rows.values()),
                )
            )

    def _log_failure(self, collector_name: str, error: Exception) -> None:
        now = self.clock()
        kind = type(error).__name__
        with self._lock:
            last = self._last_logged_error.get(collector_name)
            should_log = (
                last is None or last[0] != kind or now - last[1] >= self.error_log_interval_seconds
            )
            if should_log:
                self._last_logged_error[collector_name] = (kind, now)
        if should_log:
            logger.warning("Coletor %s falhou (%s).", collector_name, kind)


class HistorySample(NamedTuple):
    name: str
    device_id: str | None
    unit: str
    status: str
    value: object


class HistorySnapshot(NamedTuple):
    snapshot_id: int
    created_monotonic: float
    metrics: tuple[HistorySample, ...]
