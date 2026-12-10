"""Aggregate interface counters and rates; payloads and connection tables are not collected."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import psutil

from hardware_pulse.telemetry.collectors.base import BaseCollector, CollectorBatch
from hardware_pulse.telemetry.collectors.counters import CounterBaselines
from hardware_pulse.telemetry.models import MeasurementScope, MetricKind, MetricStatus

COUNTERS = {
    "bytes_recv": ("bytes_received", "bytes/s"),
    "bytes_sent": ("bytes_sent", "bytes/s"),
    "packets_recv": ("packets_received", "packets/s"),
    "packets_sent": ("packets_sent", "packets/s"),
    "errin": ("errors_received", "errors/s"),
    "errout": ("errors_sent", "errors/s"),
    "dropin": ("drops_received", "packets/s"),
    "dropout": ("drops_sent", "packets/s"),
}


class NetworkCollector(BaseCollector):
    name = "network"

    def __init__(
        self,
        provider: Any = psutil,
        *,
        aggregate_interface: str | None = None,
        sys_net_root: Path = Path("/sys/class/net"),
    ) -> None:
        super().__init__(interval_seconds=0.25)
        self.provider = provider
        self.aggregate_interface = aggregate_interface
        self.sys_net_root = Path(sys_net_root)
        self._baselines = CounterBaselines()
        self._aggregate_baselines = CounterBaselines()
        self._aggregate_device_id: str | None = None
        self._devices: set[str] = set()

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        try:
            counters = self.provider.net_io_counters(pernic=True, nowrap=False)
        except Exception as exc:
            status = self._error_status(exc)
            samples = self._aggregate_samples(now, wall_time, None)
            samples.extend(
                self._unavailable_interface_samples(status, type(exc).__name__, now, wall_time)
            )
            return CollectorBatch(tuple(samples), (self.capability(status, type(exc).__name__),))

        if counters is None:
            message = "Contadores por interface indisponíveis."
            samples = self._aggregate_samples(now, wall_time, None)
            samples.extend(
                self._unavailable_interface_samples(
                    MetricStatus.UNAVAILABLE, message, now, wall_time
                )
            )
            return CollectorBatch(
                tuple(samples), (self.capability(MetricStatus.UNAVAILABLE, message),)
            )

        interface_names = {str(name) for name in counters}
        samples = self._aggregate_samples(now, wall_time, counters)
        removed = self._devices - interface_names
        samples.extend(self._unavailable_removed(removed, now, wall_time))
        self._baselines.retain_devices(interface_names)
        self._devices = interface_names

        try:
            interface_states = self.provider.net_if_stats()
            state_error_status = None
            state_error_message = None
        except Exception as exc:
            interface_states = {}
            state_error_status = self._error_status(exc)
            state_error_message = type(exc).__name__

        for interface, raw in counters.items():
            device_id = str(interface)
            raw_values = raw._asdict() if hasattr(raw, "_asdict") else dict(raw)
            valid_counters: dict[str, int] = {}
            for source_name, (counter_name, _) in COUNTERS.items():
                value = raw_values.get(source_name)
                valid = isinstance(value, int) and not isinstance(value, bool) and value >= 0
                status = (
                    MetricStatus.AVAILABLE
                    if valid
                    else (MetricStatus.UNAVAILABLE if value is None else MetricStatus.ERROR)
                )
                if valid:
                    valid_counters[source_name] = value
                samples.append(
                    self.metric(
                        f"network.interface.{counter_name}",
                        value if valid else None,
                        "bytes"
                        if source_name.startswith("bytes")
                        else "packets"
                        if "packets" in source_name or "drop" in source_name
                        else "errors",
                        MetricKind.COUNTER,
                        status,
                        now,
                        wall_time,
                        device_id=device_id,
                        message=None if valid else "Contador ausente ou inválido.",
                    )
                )

            rates = self._baselines.update(device_id, valid_counters, now)
            for source_name, (counter_name, unit) in COUNTERS.items():
                rate_name = f"network.interface.{counter_name}_rate"
                if source_name not in valid_counters:
                    status, value, message = (
                        MetricStatus.UNAVAILABLE,
                        None,
                        "Contador base indisponível.",
                    )
                else:
                    status = rates.status
                    value = rates.rates.get(source_name) if rates.rates is not None else None
                    message = rates.message
                samples.append(
                    self.metric(
                        rate_name,
                        value,
                        unit,
                        MetricKind.RATE,
                        status,
                        now,
                        wall_time,
                        device_id=device_id,
                        message=message,
                    )
                )

            state = interface_states.get(interface)
            if state is None:
                is_up_status = state_error_status or MetricStatus.UNAVAILABLE
                speed_status = is_up_status
                is_up = speed = None
                state_message = state_error_message or "Estado da interface não reportado."
            else:
                is_up = bool(state.isup)
                is_up_status = MetricStatus.AVAILABLE
                speed = state.speed if state.speed and state.speed > 0 else None
                speed_status = (
                    MetricStatus.AVAILABLE if speed is not None else MetricStatus.UNAVAILABLE
                )
                state_message = None if speed is not None else "Velocidade nominal não reportada."
            samples.extend(
                (
                    self.metric(
                        "network.interface.is_up",
                        is_up,
                        "boolean",
                        MetricKind.GAUGE,
                        is_up_status,
                        now,
                        wall_time,
                        device_id=device_id,
                        message=state_message if is_up is None else None,
                    ),
                    self.metric(
                        "network.interface.speed_mbps",
                        speed,
                        "Mbps",
                        MetricKind.INVENTORY,
                        speed_status,
                        now,
                        wall_time,
                        device_id=device_id,
                        message=state_message if speed is None else None,
                    ),
                )
            )
            kind, kind_status, kind_message = self._interface_kind(device_id)
            samples.append(
                self.metric(
                    "network.interface.kind",
                    kind,
                    "category",
                    MetricKind.INVENTORY,
                    kind_status,
                    now,
                    wall_time,
                    device_id=device_id,
                    source="linux.sysfs.net_class",
                    measurement_scope=MeasurementScope.DEVICE,
                    message=kind_message,
                )
            )

        capability_status = MetricStatus.AVAILABLE if counters else MetricStatus.UNAVAILABLE
        capability_message = None if counters else "Nenhuma interface visível neste namespace."
        return CollectorBatch(
            tuple(samples), (self.capability(capability_status, capability_message),)
        )

    def _aggregate_samples(self, now: float, wall_time: datetime, interfaces):
        """Expose a safe aggregate only when it aliases one visible interface.

        psutil's Linux ``pernic=False`` implementation sums every interface,
        including virtual and bridge interfaces, so the sum can double-count
        traffic. Deriving from exactly one visible interface avoids that case.
        """
        selected = None
        if interfaces is not None:
            if self.aggregate_interface is not None:
                selected = interfaces.get(self.aggregate_interface)
            else:
                # Loopback traffic never leaves the host, so excluding it cannot
                # double-count; every real system has one, which made the
                # "single interface" rule unsatisfiable in practice.
                external = [
                    (name, raw) for name, raw in interfaces.items() if not self._is_loopback(name)
                ]
                if len(external) == 1:
                    selected = external[0]
        if interfaces is None or selected is None:
            self._aggregate_baselines.retain_devices(set())
            self._aggregate_device_id = None
            if interfaces is None:
                message = "Agregado indisponível porque a leitura por interface falhou."
            elif self.aggregate_interface is not None:
                message = "A interface agregada configurada não está visível neste namespace."
            elif not interfaces:
                message = "Agregado indisponível: nenhuma interface visível."
            else:
                message = (
                    "Agregado indisponível com múltiplas interfaces visíveis; "
                    "não é possível evitar dupla contagem com segurança."
                )
            return [
                self.metric(
                    f"network.aggregate.{counter_name}{suffix}",
                    None,
                    unit,
                    kind,
                    MetricStatus.UNAVAILABLE,
                    now,
                    wall_time,
                    message=message,
                )
                for _, (counter_name, rate_unit) in COUNTERS.items()
                for suffix, unit, kind in (
                    (
                        "",
                        "bytes"
                        if counter_name.startswith("bytes")
                        else "packets"
                        if "packets" in counter_name or "drops" in counter_name
                        else "errors",
                        MetricKind.COUNTER,
                    ),
                    ("_rate", rate_unit, MetricKind.RATE),
                )
            ]

        if self.aggregate_interface is not None:
            interface, raw = self.aggregate_interface, selected
        else:
            interface, raw = selected
        device_id = str(interface)
        if device_id != self._aggregate_device_id:
            self._aggregate_baselines.retain_devices(set())
            self._aggregate_device_id = device_id
        self._aggregate_baselines.retain_devices({device_id})
        if hasattr(raw, "_asdict"):
            values = raw._asdict()
        elif isinstance(raw, dict):
            values = raw
        else:
            values = vars(raw)
        counters: dict[str, int] = {}
        samples = []
        for source_name, (counter_name, rate_unit) in COUNTERS.items():
            value = values.get(source_name)
            valid = isinstance(value, int) and not isinstance(value, bool) and value >= 0
            metric_status = (
                MetricStatus.AVAILABLE
                if valid
                else (MetricStatus.UNAVAILABLE if value is None else MetricStatus.ERROR)
            )
            if valid:
                counters[source_name] = value
            unit = (
                "bytes"
                if source_name.startswith("bytes")
                else "packets"
                if "packets" in source_name or "drop" in source_name
                else "errors"
            )
            samples.append(
                self.metric(
                    f"network.aggregate.{counter_name}",
                    value if valid else None,
                    unit,
                    MetricKind.COUNTER,
                    metric_status,
                    now,
                    wall_time,
                    measurement_scope=MeasurementScope.DEVICE,
                    derivation=self._aggregate_derivation(device_id),
                    message=None if valid else "Contador de interface ausente ou inválido.",
                )
            )

        rates = self._aggregate_baselines.update(device_id, counters, now) if counters else None
        for source_name, (counter_name, rate_unit) in COUNTERS.items():
            if source_name not in counters:
                rate_status = (
                    MetricStatus.UNAVAILABLE
                    if values.get(source_name) is None
                    else MetricStatus.ERROR
                )
                metric_status, rate_value, rate_message = (
                    rate_status,
                    None,
                    "Contador de interface ausente ou inválido.",
                )
            elif rates is None:
                metric_status, rate_value, rate_message = (
                    MetricStatus.WARMING_UP,
                    None,
                    "Aguardando segunda amostra.",
                )
            else:
                metric_status = rates.status
                rate_value = rates.rates.get(source_name) if rates.rates is not None else None
                rate_message = rates.message
            samples.append(
                self.metric(
                    f"network.aggregate.{counter_name}_rate",
                    rate_value,
                    rate_unit,
                    MetricKind.RATE,
                    metric_status,
                    now,
                    wall_time,
                    measurement_scope=MeasurementScope.DEVICE,
                    window_seconds=rates.window_seconds if rates is not None else None,
                    derivation=self._aggregate_derivation(device_id),
                    message=rate_message,
                )
            )
        return samples

    def _aggregate_derivation(self, device_id: str) -> str:
        selection = (
            "selected by configuration"
            if self.aggregate_interface
            else "only non-loopback interface visible"
        )
        return f"alias of {device_id} ({selection})"

    def _is_loopback(self, interface: str) -> bool:
        kind, status, _ = self._interface_kind(interface)
        if status == MetricStatus.AVAILABLE:
            return kind == "loopback"
        # No sysfs (Windows/macOS): psutil reports the loopback by these names.
        name = str(interface).lower()
        return name in {"lo", "lo0"} or name.startswith("loopback pseudo-interface")

    def _interface_kind(self, interface: str) -> tuple[str | None, MetricStatus, str | None]:
        try:
            interface_type = int(
                (self.sys_net_root / interface / "type").read_text(encoding="ascii").strip()
            )
        except FileNotFoundError:
            return None, MetricStatus.UNAVAILABLE, "Metadados sysfs da interface indisponíveis."
        except (OSError, ValueError):
            return None, MetricStatus.ERROR, "Metadados sysfs da interface inválidos."
        if interface_type == 772:  # ARPHRD_LOOPBACK
            return "loopback", MetricStatus.AVAILABLE, None
        try:
            device_backed = (self.sys_net_root / interface / "device").exists()
        except OSError:
            device_backed = False
        return (
            "device_backed" if device_backed else "virtual_or_unknown",
            MetricStatus.AVAILABLE,
            None,
        )

    def _unavailable_removed(self, removed: set[str], now: float, wall_time: datetime):
        samples = []
        for device_id in removed:
            for _, (counter_name, unit) in COUNTERS.items():
                samples.extend(
                    (
                        self.metric(
                            f"network.interface.{counter_name}",
                            None,
                            "bytes"
                            if unit == "bytes/s"
                            else "packets"
                            if "packet" in unit
                            else "errors",
                            MetricKind.COUNTER,
                            MetricStatus.UNAVAILABLE,
                            now,
                            wall_time,
                            device_id=device_id,
                            message="Interface removida ou não visível.",
                        ),
                        self.metric(
                            f"network.interface.{counter_name}_rate",
                            None,
                            unit,
                            MetricKind.RATE,
                            MetricStatus.UNAVAILABLE,
                            now,
                            wall_time,
                            device_id=device_id,
                            message="Interface removida ou não visível.",
                        ),
                    )
                )
            for name, unit in (
                ("is_up", "boolean"),
                ("speed_mbps", "Mbps"),
                ("kind", "category"),
            ):
                samples.append(
                    self.metric(
                        f"network.interface.{name}",
                        None,
                        unit,
                        MetricKind.INVENTORY if name != "is_up" else MetricKind.GAUGE,
                        MetricStatus.UNAVAILABLE,
                        now,
                        wall_time,
                        device_id=device_id,
                        message="Interface removida ou não visível.",
                        source="linux.sysfs.net_class" if name == "kind" else None,
                        measurement_scope=MeasurementScope.DEVICE if name == "kind" else None,
                    )
                )
        return samples

    def _unavailable_interface_samples(self, status, message, now, wall_time):
        samples = []
        for device_id in self._devices or {None}:
            for _, (counter_name, unit) in COUNTERS.items():
                for suffix, metric_unit, kind in (
                    (
                        "",
                        "bytes"
                        if unit == "bytes/s"
                        else "packets"
                        if "packet" in unit
                        else "errors",
                        MetricKind.COUNTER,
                    ),
                    ("_rate", unit, MetricKind.RATE),
                ):
                    samples.append(
                        self.metric(
                            f"network.interface.{counter_name}{suffix}",
                            None,
                            metric_unit,
                            kind,
                            status,
                            now,
                            wall_time,
                            device_id=device_id,
                            message=message,
                        )
                    )
        return samples
