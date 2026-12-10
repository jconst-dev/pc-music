"""Per-device block I/O counters and separately sampled volume capacity."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import psutil

from hardware_pulse.telemetry.collectors.base import BaseCollector, CollectorBatch
from hardware_pulse.telemetry.collectors.counters import CounterBaselines
from hardware_pulse.telemetry.models import MeasurementScope, MetricKind, MetricStatus

IO_FIELDS = {
    "read_bytes": ("read_bytes", "bytes", "bytes/s"),
    "write_bytes": ("write_bytes", "bytes", "bytes/s"),
    "read_count": ("read_operations", "operations", "operations/s"),
    "write_count": ("write_operations", "operations", "operations/s"),
    "read_time": ("read_time_ms", "milliseconds", "ms/s"),
    "write_time": ("write_time_ms", "milliseconds", "ms/s"),
    "busy_time": ("busy_time_ms", "milliseconds", "ms/s"),
}


class StorageIOCollector(BaseCollector):
    name = "storage_io"

    def __init__(self, provider: Any = psutil) -> None:
        super().__init__(interval_seconds=0.25)
        self.provider = provider
        self._baselines = CounterBaselines()
        self._devices: set[str] = set()

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        try:
            raw_disks = self.provider.disk_io_counters(perdisk=True, nowrap=False)
        except Exception as exc:
            status = self._error_status(exc)
            return CollectorBatch(
                self._failure_samples(status, type(exc).__name__, now, wall_time),
                (self.capability(status, type(exc).__name__),),
            )
        if raw_disks is None:
            message = "Contadores de I/O por dispositivo indisponíveis."
            return CollectorBatch(
                self._failure_samples(MetricStatus.UNAVAILABLE, message, now, wall_time),
                (self.capability(MetricStatus.UNAVAILABLE, message),),
            )

        disks = {
            str(name): counter
            for name, counter in raw_disks.items()
            if not (str(name).startswith("ram") and str(name)[3:].isdigit())
        }
        current_devices = set(disks)
        samples = self._removed_devices(self._devices - current_devices, now, wall_time)
        self._baselines.retain_devices(current_devices)
        self._devices = current_devices

        for device_id, raw in disks.items():
            values = raw._asdict() if hasattr(raw, "_asdict") else dict(raw)
            counters: dict[str, int] = {}
            for source_name, (metric_name, unit, _) in IO_FIELDS.items():
                value = values.get(source_name)
                if value is None:
                    status, sample_value, message = (
                        MetricStatus.UNSUPPORTED,
                        None,
                        "Campo de I/O não exposto por esta plataforma.",
                    )
                elif isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    status, sample_value, message = MetricStatus.AVAILABLE, value, None
                    counters[source_name] = value
                else:
                    status, sample_value, message = MetricStatus.ERROR, None, "Contador inválido."
                samples.append(
                    self.metric(
                        f"storage.device.{metric_name}",
                        sample_value,
                        unit,
                        MetricKind.COUNTER,
                        status,
                        now,
                        wall_time,
                        device_id=device_id,
                        message=message,
                    )
                )

            rates = self._baselines.update(device_id, counters, now)
            for source_name, (metric_name, _, rate_unit) in IO_FIELDS.items():
                if source_name not in counters:
                    status, rate_value, message = (
                        MetricStatus.UNSUPPORTED,
                        None,
                        "Contador base indisponível.",
                    )
                else:
                    status = rates.status
                    rate_value = rates.rates.get(source_name) if rates.rates is not None else None
                    message = rates.message
                samples.append(
                    self.metric(
                        f"storage.device.{metric_name}_rate",
                        rate_value,
                        rate_unit,
                        MetricKind.RATE,
                        status,
                        now,
                        wall_time,
                        device_id=device_id,
                        message=message,
                    )
                )
            for operation_name, time_name, latency_name in (
                ("read_count", "read_time", "read_average_latency_ms"),
                ("write_count", "write_time", "write_average_latency_ms"),
            ):
                if operation_name not in counters or time_name not in counters:
                    latency_status = MetricStatus.UNSUPPORTED
                    latency_value = None
                    latency_message = "Contadores base para latência não expostos."
                elif rates.rates is None:
                    latency_status = rates.status
                    latency_value = None
                    latency_message = rates.message
                elif rates.rates[operation_name] <= 0:
                    latency_status = MetricStatus.UNAVAILABLE
                    latency_value = None
                    latency_message = "Nenhuma operação completada no intervalo."
                else:
                    latency_status = MetricStatus.AVAILABLE
                    latency_value = rates.rates[time_name] / rates.rates[operation_name]
                    latency_message = None
                samples.append(
                    self.metric(
                        f"storage.device.{latency_name}",
                        latency_value,
                        "milliseconds/op",
                        MetricKind.GAUGE,
                        latency_status,
                        now,
                        wall_time,
                        device_id=device_id,
                        source="psutil.disk_io_counters",
                        measurement_scope=MeasurementScope.DEVICE,
                        window_seconds=rates.window_seconds,
                        derivation=f"delta({time_name}_ms) / delta({operation_name})",
                        message=latency_message,
                    )
                )

        capability_status = MetricStatus.AVAILABLE if disks else MetricStatus.UNAVAILABLE
        message = None if disks else "Nenhum dispositivo de bloco visível."
        return CollectorBatch(tuple(samples), (self.capability(capability_status, message),))

    def _removed_devices(self, removed: set[str], now: float, wall_time: datetime):
        samples = []
        for device_id in removed:
            for _, (metric_name, unit, rate_unit) in IO_FIELDS.items():
                samples.extend(
                    (
                        self.metric(
                            f"storage.device.{metric_name}",
                            None,
                            unit,
                            MetricKind.COUNTER,
                            MetricStatus.UNAVAILABLE,
                            now,
                            wall_time,
                            device_id=device_id,
                            message="Dispositivo removido ou não visível.",
                        ),
                        self.metric(
                            f"storage.device.{metric_name}_rate",
                            None,
                            rate_unit,
                            MetricKind.RATE,
                            MetricStatus.UNAVAILABLE,
                            now,
                            wall_time,
                            device_id=device_id,
                            message="Dispositivo removido ou não visível.",
                        ),
                    )
                )
        return samples

    def _failure_samples(self, status, message, now, wall_time):
        samples = []
        for device_id in self._devices or {None}:
            for _, (metric_name, unit, rate_unit) in IO_FIELDS.items():
                samples.extend(
                    (
                        self.metric(
                            f"storage.device.{metric_name}",
                            None,
                            unit,
                            MetricKind.COUNTER,
                            status,
                            now,
                            wall_time,
                            device_id=device_id,
                            message=message,
                        ),
                        self.metric(
                            f"storage.device.{metric_name}_rate",
                            None,
                            rate_unit,
                            MetricKind.RATE,
                            status,
                            now,
                            wall_time,
                            device_id=device_id,
                            message=message,
                        ),
                    )
                )
        return tuple(samples)


class StorageCapacityCollector(BaseCollector):
    name = "storage_capacity"

    def __init__(self, provider: Any = psutil) -> None:
        super().__init__(interval_seconds=30.0)
        self.provider = provider
        self._volume_ids: dict[tuple[str, str], str] = {}
        self._next_volume_id = 0

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        try:
            partitions = self.provider.disk_partitions(all=False)
        except Exception as exc:
            status = self._error_status(exc)
            return self.unavailable(
                (("storage.volume.capacity_bytes", "bytes", MetricKind.GAUGE),),
                status,
                type(exc).__name__,
                now,
                wall_time,
            )

        unique: dict[tuple[str, str], Any] = {}
        for partition in partitions:
            key = (str(partition.device), str(partition.fstype))
            unique.setdefault(key, partition)
        ordered = sorted(unique.items(), key=lambda item: (item[0][0], item[0][1]))
        new_ids: dict[tuple[str, str], str] = {}
        for key, _ in ordered:
            device_id = self._volume_ids.get(key)
            if device_id is None:
                device_id = f"volume-{self._next_volume_id}"
                self._next_volume_id += 1
            new_ids[key] = device_id
        samples = []
        for key in set(self._volume_ids) - set(new_ids):
            device_id = self._volume_ids[key]
            samples.extend(self._unavailable_volume(device_id, now, wall_time))

        for key, partition in ordered:
            device_id = new_ids[key]
            try:
                usage = self.provider.disk_usage(partition.mountpoint)
            except Exception as exc:
                status = self._error_status(exc)
                samples.extend(
                    self._unavailable_volume(device_id, now, wall_time, status, type(exc).__name__)
                )
                continue

            for metric_name, field, unit, kind in (
                ("capacity_bytes", "total", "bytes", MetricKind.INVENTORY),
                ("used_bytes", "used", "bytes", MetricKind.GAUGE),
                ("available_bytes", "free", "bytes", MetricKind.GAUGE),
                ("used_percent", "percent", "percent", MetricKind.GAUGE),
            ):
                value = getattr(usage, field, None)
                status = MetricStatus.AVAILABLE if value is not None else MetricStatus.UNAVAILABLE
                samples.append(
                    self.metric(
                        f"storage.volume.{metric_name}",
                        value,
                        unit,
                        kind,
                        status,
                        now,
                        wall_time,
                        device_id=device_id,
                        message=None if value is not None else "Capacidade não reportada.",
                    )
                )
            samples.append(
                self.metric(
                    "storage.volume.filesystem",
                    key[1],
                    "text",
                    MetricKind.INVENTORY,
                    MetricStatus.AVAILABLE,
                    now,
                    wall_time,
                    device_id=device_id,
                )
            )

        self._volume_ids = new_ids
        status = MetricStatus.AVAILABLE if ordered else MetricStatus.UNAVAILABLE
        message = None if ordered else "Nenhum volume visível para consulta de capacidade."
        return CollectorBatch(tuple(samples), (self.capability(status, message),))

    def _unavailable_volume(
        self,
        device_id: str,
        now: float,
        wall_time: datetime,
        status: MetricStatus = MetricStatus.UNAVAILABLE,
        message: str = "Volume removido ou não acessível.",
    ):
        return tuple(
            self.metric(
                f"storage.volume.{metric_name}",
                None,
                unit,
                kind,
                status,
                now,
                wall_time,
                device_id=device_id,
                message=message,
            )
            for metric_name, unit, kind in (
                ("capacity_bytes", "bytes", MetricKind.INVENTORY),
                ("used_bytes", "bytes", MetricKind.GAUGE),
                ("available_bytes", "bytes", MetricKind.GAUGE),
                ("used_percent", "percent", MetricKind.GAUGE),
                ("filesystem", "text", MetricKind.INVENTORY),
            )
        )
