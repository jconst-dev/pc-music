"""CPU counters and utilization sampled through psutil."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import psutil

from hardware_pulse.telemetry.collectors.base import BaseCollector, CollectorBatch
from hardware_pulse.telemetry.collectors.counters import CounterBaselines
from hardware_pulse.telemetry.models import MetricKind, MetricStatus


class CPUCollector(BaseCollector):
    name = "cpu"

    def __init__(self, provider: Any = psutil) -> None:
        super().__init__(interval_seconds=0.25)
        self.provider = provider
        self._first_percent_sample = True
        self._time_baselines = CounterBaselines()
        self._stat_baselines = CounterBaselines()

    def start(self) -> None:
        # psutil documents the first non-blocking percentage result as meaningless.
        try:
            self.provider.cpu_percent(interval=None)
            self.provider.cpu_percent(interval=None, percpu=True)
        except Exception:
            pass

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        samples = []
        percent_status = (
            MetricStatus.WARMING_UP if self._first_percent_sample else MetricStatus.AVAILABLE
        )
        try:
            total_percent = self.provider.cpu_percent(interval=None)
            samples.append(
                self.metric(
                    "cpu.utilization.total_percent",
                    total_percent if percent_status == MetricStatus.AVAILABLE else None,
                    "percent",
                    MetricKind.GAUGE,
                    percent_status,
                    now,
                    wall_time,
                    message="Aguardando intervalo entre amostras."
                    if percent_status == MetricStatus.WARMING_UP
                    else None,
                )
            )
        except Exception as exc:
            samples.append(
                self.metric(
                    "cpu.utilization.total_percent",
                    None,
                    "percent",
                    MetricKind.GAUGE,
                    self._error_status(exc),
                    now,
                    wall_time,
                    message=type(exc).__name__,
                )
            )

        try:
            per_core = self.provider.cpu_percent(interval=None, percpu=True)
            for index, value in enumerate(per_core):
                samples.append(
                    self.metric(
                        "cpu.utilization.logical_core_percent",
                        value if percent_status == MetricStatus.AVAILABLE else None,
                        "percent",
                        MetricKind.GAUGE,
                        percent_status,
                        now,
                        wall_time,
                        device_id=f"cpu{index}",
                        message="Aguardando intervalo entre amostras."
                        if percent_status == MetricStatus.WARMING_UP
                        else None,
                    )
                )
        except Exception as exc:
            samples.append(
                self.metric(
                    "cpu.utilization.logical_core_percent",
                    None,
                    "percent",
                    MetricKind.GAUGE,
                    self._error_status(exc),
                    now,
                    wall_time,
                    message=type(exc).__name__,
                )
            )
        finally:
            self._first_percent_sample = False

        self._append_counts(samples, now, wall_time)
        self._append_frequency(samples, now, wall_time)
        self._append_times(samples, now, wall_time)
        self._append_cpu_stats(samples, now, wall_time)

        available = any(sample.status == MetricStatus.AVAILABLE for sample in samples)
        capability_status = MetricStatus.AVAILABLE if available else MetricStatus.ERROR
        message = None if available else "Nenhuma métrica de CPU pôde ser lida."
        return CollectorBatch(tuple(samples), (self.capability(capability_status, message),))

    def _append_counts(self, samples, now: float, wall_time: datetime) -> None:
        for metric_name, logical, missing_message in (
            ("cpu.logical_core_count", True, "Contagem lógica indisponível."),
            ("cpu.physical_core_count", False, "Contagem física indisponível."),
        ):
            try:
                value = self.provider.cpu_count(logical=logical)
            except Exception as exc:
                value = None
                status = self._error_status(exc)
                message = type(exc).__name__
            else:
                status = MetricStatus.AVAILABLE if value is not None else MetricStatus.UNAVAILABLE
                message = None if value is not None else missing_message
            samples.append(
                self.metric(
                    metric_name,
                    value,
                    "cores",
                    MetricKind.INVENTORY,
                    status,
                    now,
                    wall_time,
                    message=message,
                )
            )

    def _append_frequency(self, samples, now: float, wall_time: datetime) -> None:
        try:
            frequency = self.provider.cpu_freq()
        except Exception as exc:
            frequency = None
            failure = self._error_status(exc)
            message = type(exc).__name__
        else:
            failure = MetricStatus.UNAVAILABLE
            message = "Frequência não reportada por esta plataforma."

        for field, metric_name in (
            ("current", "cpu.frequency.current_mhz"),
            ("min", "cpu.frequency.minimum_mhz"),
            ("max", "cpu.frequency.maximum_mhz"),
        ):
            value = getattr(frequency, field, None) if frequency is not None else None
            # psutil uses 0 for unavailable min/max frequency on some platforms.
            status = MetricStatus.AVAILABLE if value is not None and value > 0 else failure
            samples.append(
                self.metric(
                    metric_name,
                    value if status == MetricStatus.AVAILABLE else None,
                    "MHz",
                    MetricKind.GAUGE,
                    status,
                    now,
                    wall_time,
                    message=None if status == MetricStatus.AVAILABLE else message,
                )
            )

    def _append_times(self, samples, now: float, wall_time: datetime) -> None:
        try:
            cpu_times = self.provider.cpu_times()._asdict()
        except Exception as exc:
            status = self._error_status(exc)
            for field in ("user", "system", "idle"):
                samples.append(
                    self.metric(
                        f"cpu.time.{field}_seconds",
                        None,
                        "seconds",
                        MetricKind.COUNTER,
                        status,
                        now,
                        wall_time,
                        message=type(exc).__name__,
                    )
                )
                samples.append(
                    self.metric(
                        f"cpu.time.{field}_seconds_per_second",
                        None,
                        "s/s",
                        MetricKind.RATE,
                        status,
                        now,
                        wall_time,
                        message=type(exc).__name__,
                    )
                )
            return

        selected = {
            "user": float(cpu_times["user"]),
            "system": float(cpu_times["system"]),
            "idle": float(cpu_times["idle"]),
        }
        for field, value in selected.items():
            samples.append(
                self.metric(
                    f"cpu.time.{field}_seconds",
                    value,
                    "seconds",
                    MetricKind.COUNTER,
                    MetricStatus.AVAILABLE,
                    now,
                    wall_time,
                )
            )
        rates = self._time_baselines.update("aggregate", selected, now)
        for field in selected:
            value = rates.rates[field] if rates.rates is not None else None
            samples.append(
                self.metric(
                    f"cpu.time.{field}_seconds_per_second",
                    value,
                    "s/s",
                    MetricKind.RATE,
                    rates.status,
                    now,
                    wall_time,
                    message=rates.message,
                )
            )

    def _append_cpu_stats(self, samples, now: float, wall_time: datetime) -> None:
        try:
            stats = self.provider.cpu_stats()._asdict()
        except Exception as exc:
            status = self._error_status(exc)
            for field in ("ctx_switches", "interrupts", "soft_interrupts"):
                samples.append(
                    self.metric(
                        f"cpu.{field}.total",
                        None,
                        "events",
                        MetricKind.COUNTER,
                        status,
                        now,
                        wall_time,
                        message=type(exc).__name__,
                    )
                )
                metric_name = {
                    "ctx_switches": "context_switches",
                    "interrupts": "interrupts",
                    "soft_interrupts": "soft_interrupts",
                }[field]
                samples.append(
                    self.metric(
                        f"cpu.{metric_name}.per_second",
                        None,
                        "events/s",
                        MetricKind.RATE,
                        status,
                        now,
                        wall_time,
                        message=type(exc).__name__,
                    )
                )
            return

        fields = {
            "ctx_switches": "context_switches",
            "interrupts": "interrupts",
            "soft_interrupts": "soft_interrupts",
        }
        counters: dict[str, int | float] = {}
        for source_name, name in fields.items():
            value = stats.get(source_name)
            if value is None:
                samples.append(
                    self.metric(
                        f"cpu.{name}.total",
                        None,
                        "events",
                        MetricKind.COUNTER,
                        MetricStatus.UNSUPPORTED,
                        now,
                        wall_time,
                        message="Contador não exposto por esta plataforma.",
                    )
                )
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                samples.append(
                    self.metric(
                        f"cpu.{name}.total",
                        None,
                        "events",
                        MetricKind.COUNTER,
                        MetricStatus.ERROR,
                        now,
                        wall_time,
                        message="Contador inválido.",
                    )
                )
                continue
            counters[name] = value
            samples.append(
                self.metric(
                    f"cpu.{name}.total",
                    value,
                    "events",
                    MetricKind.COUNTER,
                    MetricStatus.AVAILABLE,
                    now,
                    wall_time,
                )
            )

        rates = self._stat_baselines.update("aggregate", counters, now)
        for name in fields.values():
            value = rates.rates.get(name) if rates.rates is not None else None
            status = rates.status if name in counters else MetricStatus.UNSUPPORTED
            samples.append(
                self.metric(
                    f"cpu.{name}.per_second",
                    value,
                    "events/s",
                    MetricKind.RATE,
                    status,
                    now,
                    wall_time,
                    message=rates.message if status == rates.status else "Contador não suportado.",
                )
            )

    @staticmethod
    def _error_status(error: Exception) -> MetricStatus:
        if isinstance(error, PermissionError):
            return MetricStatus.PERMISSION_DENIED
        if isinstance(error, NotImplementedError):
            return MetricStatus.UNSUPPORTED
        return MetricStatus.ERROR
