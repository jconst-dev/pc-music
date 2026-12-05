"""Optional GPU, temperature/fan, and battery collectors."""

from __future__ import annotations

import importlib
from datetime import datetime
from typing import Any, Callable

import psutil

from hardware_pulse.telemetry.collectors.base import BaseCollector, CollectorBatch
from hardware_pulse.telemetry.models import MetricKind, MetricStatus


class GPUCollector(BaseCollector):
    name = "gpu"
    source = "NVML"

    def __init__(self, module_loader: Callable[[str], Any] = importlib.import_module) -> None:
        super().__init__(interval_seconds=0.5)
        self._module_loader = module_loader
        self._nvml = None
        self._initialized = False
        self._devices: set[str] = set()
        self._init_status = MetricStatus.UNAVAILABLE
        self._init_message = "NVML ainda não foi inicializado."

    def start(self) -> None:
        try:
            nvml = self._module_loader("pynvml")
        except ImportError:
            self._init_status = MetricStatus.UNAVAILABLE
            self._init_message = "Pacote pynvml ausente; instale o extra telemetry-advanced."
            return
        try:
            nvml.nvmlInit()
        except Exception as exc:
            self._nvml = nvml
            self._init_status = self._status_from_nvml_error(exc)
            self._init_message = type(exc).__name__
            return
        self._nvml = nvml
        self._initialized = True
        self._init_status = MetricStatus.AVAILABLE
        self._init_message = None

    def shutdown(self) -> None:
        if self._initialized and self._nvml is not None:
            try:
                self._nvml.nvmlShutdown()
            finally:
                self._initialized = False

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        if not self._initialized or self._nvml is None:
            return self._unavailable_gpu(self._init_status, self._init_message, now, wall_time)
        nvml = self._nvml
        try:
            device_count = nvml.nvmlDeviceGetCount()
        except Exception as exc:
            status = self._status_from_nvml_error(exc)
            return self._unavailable_gpu(status, type(exc).__name__, now, wall_time)

        samples = [
            self.metric(
                "gpu.device_count",
                device_count,
                "devices",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            )
        ]
        current_devices = {f"nvidia-{index}" for index in range(device_count)}
        for removed_device in self._devices - current_devices:
            samples.extend(
                self._unavailable_device(
                    removed_device,
                    MetricStatus.UNAVAILABLE,
                    "Dispositivo NVIDIA removido ou não visível.",
                    now,
                    wall_time,
                )
            )
        self._devices = current_devices
        if device_count == 0:
            return CollectorBatch(
                tuple(samples),
                (
                    self.capability(
                        MetricStatus.UNAVAILABLE, "Nenhum dispositivo NVIDIA visível via NVML."
                    ),
                ),
            )

        for index in range(device_count):
            device_id = f"nvidia-{index}"
            try:
                handle = nvml.nvmlDeviceGetHandleByIndex(index)
            except Exception as exc:
                status = self._status_from_nvml_error(exc)
                samples.extend(
                    self._unavailable_device(device_id, status, type(exc).__name__, now, wall_time)
                )
                continue

            self._append_query(
                samples,
                "gpu.name",
                "text",
                MetricKind.INVENTORY,
                device_id,
                lambda: self._decode_name(nvml.nvmlDeviceGetName(handle)),
                now,
                wall_time,
            )
            self._append_query(
                samples,
                "gpu.utilization_percent",
                "percent",
                MetricKind.GAUGE,
                device_id,
                lambda: nvml.nvmlDeviceGetUtilizationRates(handle).gpu,
                now,
                wall_time,
            )
            self._append_query(
                samples,
                "gpu.memory_utilization_percent",
                "percent",
                MetricKind.GAUGE,
                device_id,
                lambda: nvml.nvmlDeviceGetUtilizationRates(handle).memory,
                now,
                wall_time,
            )
            self._append_query(
                samples,
                "gpu.vram.used_bytes",
                "bytes",
                MetricKind.GAUGE,
                device_id,
                lambda: nvml.nvmlDeviceGetMemoryInfo(handle).used,
                now,
                wall_time,
            )
            self._append_query(
                samples,
                "gpu.vram.total_bytes",
                "bytes",
                MetricKind.INVENTORY,
                device_id,
                lambda: nvml.nvmlDeviceGetMemoryInfo(handle).total,
                now,
                wall_time,
            )
            self._append_query(
                samples,
                "gpu.temperature_celsius",
                "celsius",
                MetricKind.GAUGE,
                device_id,
                lambda: nvml.nvmlDeviceGetTemperature(handle, nvml.NVML_TEMPERATURE_GPU),
                now,
                wall_time,
            )
            self._append_query(
                samples,
                "gpu.clock.graphics_mhz",
                "MHz",
                MetricKind.GAUGE,
                device_id,
                lambda: nvml.nvmlDeviceGetClockInfo(handle, nvml.NVML_CLOCK_GRAPHICS),
                now,
                wall_time,
            )
            self._append_query(
                samples,
                "gpu.clock.memory_mhz",
                "MHz",
                MetricKind.GAUGE,
                device_id,
                lambda: nvml.nvmlDeviceGetClockInfo(handle, nvml.NVML_CLOCK_MEM),
                now,
                wall_time,
            )
            self._append_query(
                samples,
                "gpu.power_watts",
                "watts",
                MetricKind.GAUGE,
                device_id,
                lambda: nvml.nvmlDeviceGetPowerUsage(handle) / 1000.0,
                now,
                wall_time,
            )
            self._append_query(
                samples,
                "gpu.power_limit_watts",
                "watts",
                MetricKind.INVENTORY,
                device_id,
                lambda: nvml.nvmlDeviceGetPowerManagementLimit(handle) / 1000.0,
                now,
                wall_time,
            )

        available = any(sample.status == MetricStatus.AVAILABLE for sample in samples)
        return CollectorBatch(
            tuple(samples),
            (self.capability(MetricStatus.AVAILABLE if available else MetricStatus.ERROR),),
        )

    def _append_query(self, samples, name, unit, kind, device_id, query, now, wall_time) -> None:
        try:
            value = query()
            status = MetricStatus.AVAILABLE
            message = None
        except Exception as exc:
            value = None
            status = self._status_from_nvml_error(exc)
            message = type(exc).__name__
        samples.append(
            self.metric(
                name,
                value,
                unit,
                kind,
                status,
                now,
                wall_time,
                device_id=device_id,
                message=message,
            )
        )

    def _unavailable_gpu(self, status, message, now, wall_time) -> CollectorBatch:
        names = (
            ("gpu.utilization_percent", "percent", MetricKind.GAUGE),
            ("gpu.memory_utilization_percent", "percent", MetricKind.GAUGE),
            ("gpu.vram.used_bytes", "bytes", MetricKind.GAUGE),
            ("gpu.vram.total_bytes", "bytes", MetricKind.INVENTORY),
            ("gpu.temperature_celsius", "celsius", MetricKind.GAUGE),
            ("gpu.clock.graphics_mhz", "MHz", MetricKind.GAUGE),
            ("gpu.clock.memory_mhz", "MHz", MetricKind.GAUGE),
            ("gpu.power_watts", "watts", MetricKind.GAUGE),
            ("gpu.power_limit_watts", "watts", MetricKind.INVENTORY),
        )
        samples = [
            self.metric(name, None, unit, kind, status, now, wall_time, message=message)
            for name, unit, kind in names
        ]
        return CollectorBatch(tuple(samples), (self.capability(status, message),))

    def _unavailable_device(self, device_id, status, message, now, wall_time):
        batch = self._unavailable_gpu(status, message, now, wall_time)
        samples = [
            self.metric(
                sample.name,
                None,
                sample.unit,
                sample.kind,
                status,
                now,
                wall_time,
                device_id=device_id,
                message=message,
            )
            for sample in batch.samples
        ]
        samples.append(
            self.metric(
                "gpu.name",
                None,
                "text",
                MetricKind.INVENTORY,
                status,
                now,
                wall_time,
                device_id=device_id,
                message=message,
            )
        )
        return tuple(samples)

    @staticmethod
    def _decode_name(value):
        return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)

    @staticmethod
    def _status_from_nvml_error(error: Exception) -> MetricStatus:
        name = type(error).__name__.lower()
        if "permission" in name or "nopermission" in name:
            return MetricStatus.PERMISSION_DENIED
        if "notsupported" in name or "notfound" in name:
            return MetricStatus.UNSUPPORTED
        if "drivernotloaded" in name or "librarynotfound" in name:
            return MetricStatus.UNAVAILABLE
        return MetricStatus.ERROR


class SensorCollector(BaseCollector):
    name = "sensors"

    def __init__(self, provider: Any = psutil) -> None:
        super().__init__(interval_seconds=2.0)
        self.provider = provider

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        samples = []
        statuses = []
        for api, metric_name, field, unit in (
            ("sensors_temperatures", "sensor.temperature_celsius", "current", "celsius"),
            ("sensors_fans", "sensor.fan_rpm", "current", "rpm"),
        ):
            method = getattr(self.provider, api, None)
            if method is None:
                status, result, message = (
                    MetricStatus.UNSUPPORTED,
                    None,
                    "API de sensores ausente nesta plataforma.",
                )
            else:
                try:
                    result = method()
                    status, message = MetricStatus.AVAILABLE, None
                except Exception as exc:
                    result = None
                    status = self._error_status(exc)
                    message = type(exc).__name__
            if result is None:
                samples.append(
                    self.metric(
                        metric_name,
                        None,
                        unit,
                        MetricKind.GAUGE,
                        status,
                        now,
                        wall_time,
                        message=message,
                    )
                )
                statuses.append(status)
                continue
            entries = [
                (str(sensor_name), index, sensor)
                for sensor_name, sensors in result.items()
                for index, sensor in enumerate(sensors)
            ]
            if not entries:
                status = MetricStatus.UNAVAILABLE if status == MetricStatus.AVAILABLE else status
                message = "Nenhum sensor deste tipo foi exposto pelo ambiente."
                samples.append(
                    self.metric(
                        metric_name,
                        None,
                        unit,
                        MetricKind.GAUGE,
                        status,
                        now,
                        wall_time,
                        message=message,
                    )
                )
                statuses.append(status)
                continue
            for sensor_name, index, sensor in entries:
                value = getattr(sensor, field, None)
                device_id = f"{sensor_name}-{index}"
                value_status = (
                    MetricStatus.AVAILABLE if value is not None else MetricStatus.UNAVAILABLE
                )
                samples.append(
                    self.metric(
                        metric_name,
                        value,
                        unit,
                        MetricKind.GAUGE,
                        value_status,
                        now,
                        wall_time,
                        device_id=device_id,
                        message=None if value is not None else "Sensor não forneceu leitura atual.",
                    )
                )
                statuses.append(value_status)
                if metric_name == "sensor.temperature_celsius":
                    for limit_field in ("high", "critical"):
                        limit = getattr(sensor, limit_field, None)
                        limit_status = (
                            MetricStatus.AVAILABLE
                            if limit is not None
                            else MetricStatus.UNAVAILABLE
                        )
                        samples.append(
                            self.metric(
                                f"sensor.temperature_{limit_field}_celsius",
                                limit,
                                "celsius",
                                MetricKind.INVENTORY,
                                limit_status,
                                now,
                                wall_time,
                                device_id=device_id,
                                message=None
                                if limit is not None
                                else "Limite não reportado pelo sensor.",
                            )
                        )
        status = (
            MetricStatus.AVAILABLE
            if MetricStatus.AVAILABLE in statuses
            else statuses[0]
            if statuses
            else MetricStatus.UNAVAILABLE
        )
        return CollectorBatch(tuple(samples), (self.capability(status),))


class BatteryCollector(BaseCollector):
    name = "battery"

    def __init__(self, provider: Any = psutil) -> None:
        super().__init__(interval_seconds=5.0)
        self.provider = provider

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        method = getattr(self.provider, "sensors_battery", None)
        if method is None:
            status, battery, message = (
                MetricStatus.UNSUPPORTED,
                None,
                "API de bateria ausente nesta plataforma.",
            )
        else:
            try:
                battery = method()
            except Exception as exc:
                status, battery, message = self._error_status(exc), None, type(exc).__name__
            else:
                status, message = MetricStatus.AVAILABLE, None
        if battery is None:
            if status == MetricStatus.AVAILABLE:
                status, message = (
                    MetricStatus.UNAVAILABLE,
                    "Nenhuma bateria reportada pelo ambiente.",
                )
            return self.unavailable(
                (
                    ("battery.charge_percent", "percent", MetricKind.GAUGE),
                    ("battery.plugged_in", "boolean", MetricKind.GAUGE),
                    ("battery.time_remaining_seconds", "seconds", MetricKind.GAUGE),
                ),
                status,
                message,
                now,
                wall_time,
            )

        samples = [
            self.metric(
                "battery.charge_percent",
                battery.percent,
                "percent",
                MetricKind.GAUGE,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            ),
            self.metric(
                "battery.plugged_in",
                bool(battery.power_plugged),
                "boolean",
                MetricKind.GAUGE,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            ),
        ]
        seconds_left = battery.secsleft
        if seconds_left is None or seconds_left in {
            getattr(self.provider, "POWER_TIME_UNKNOWN", -2),
            getattr(self.provider, "POWER_TIME_UNLIMITED", -1),
        }:
            status, seconds_left, message = (
                MetricStatus.UNAVAILABLE,
                None,
                "Tempo restante não estimado pelo sistema.",
            )
        else:
            status, message = MetricStatus.AVAILABLE, None
        samples.append(
            self.metric(
                "battery.time_remaining_seconds",
                seconds_left,
                "seconds",
                MetricKind.GAUGE,
                status,
                now,
                wall_time,
                message=message,
            )
        )
        return CollectorBatch(tuple(samples), (self.capability(MetricStatus.AVAILABLE),))
