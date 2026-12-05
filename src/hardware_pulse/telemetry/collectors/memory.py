"""RAM, swap, page-fault counters, and one-time physical DIMM inventory."""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil

from hardware_pulse.telemetry.collectors.base import BaseCollector, CollectorBatch
from hardware_pulse.telemetry.collectors.counters import CounterBaselines
from hardware_pulse.telemetry.models import MetricKind, MetricStatus


class MemoryCollector(BaseCollector):
    name = "memory"

    def __init__(self, provider: Any = psutil, *, proc_root: Path = Path("/proc")) -> None:
        super().__init__(interval_seconds=0.5)
        self.provider = provider
        self.proc_root = proc_root
        self._used_previous: tuple[float, int] | None = None
        self._page_faults = CounterBaselines()

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        samples = []
        try:
            memory = self.provider.virtual_memory()
            values = memory._asdict()
        except Exception as exc:
            status = self._error_status(exc)
            return self.unavailable(
                (
                    ("memory.total_bytes", "bytes", MetricKind.GAUGE),
                    ("memory.available_bytes", "bytes", MetricKind.GAUGE),
                    ("memory.used_bytes", "bytes", MetricKind.GAUGE),
                    ("memory.used_percent", "percent", MetricKind.GAUGE),
                ),
                status,
                type(exc).__name__,
                now,
                wall_time,
            )

        for field, metric_name, unit in (
            ("total", "memory.total_bytes", "bytes"),
            ("available", "memory.available_bytes", "bytes"),
            ("used", "memory.used_bytes", "bytes"),
            ("percent", "memory.used_percent", "percent"),
        ):
            value = values.get(field)
            status = MetricStatus.AVAILABLE if value is not None else MetricStatus.UNAVAILABLE
            samples.append(
                self.metric(
                    metric_name,
                    value,
                    unit,
                    MetricKind.GAUGE,
                    status,
                    now,
                    wall_time,
                    message=None if value is not None else "Valor não exposto pela plataforma.",
                )
            )

        for field in ("cached", "shared"):
            metric_name = f"memory.{field}_bytes"
            if field not in values:
                status, value = MetricStatus.UNSUPPORTED, None
                message = "Campo não suportado pelo provedor nesta plataforma."
            elif values[field] is None:
                status, value = MetricStatus.UNAVAILABLE, None
                message = "Campo não reportado pelo provedor."
            else:
                status, value, message = MetricStatus.AVAILABLE, values[field], None
            samples.append(
                self.metric(
                    metric_name,
                    value,
                    "bytes",
                    MetricKind.GAUGE,
                    status,
                    now,
                    wall_time,
                    message=message,
                )
            )

        used = values.get("used")
        if isinstance(used, int) and not isinstance(used, bool) and used >= 0:
            if self._used_previous is None:
                delta_status, delta, message = (
                    MetricStatus.WARMING_UP,
                    None,
                    "Aguardando segunda amostra de memória.",
                )
            else:
                previous_time, previous_used = self._used_previous
                elapsed = now - previous_time
                if elapsed <= 0:
                    delta_status, delta, message = (
                        MetricStatus.WARMING_UP,
                        None,
                        "Intervalo monotônico insuficiente.",
                    )
                else:
                    delta_status, delta, message = (
                        MetricStatus.AVAILABLE,
                        used - previous_used,
                        None,
                    )
            self._used_previous = (now, used)
        else:
            delta_status, delta, message = (
                MetricStatus.ERROR,
                None,
                "Contador de memória utilizada inválido.",
            )
        samples.append(
            self.metric(
                "memory.used_delta_bytes",
                delta,
                "bytes",
                MetricKind.DELTA,
                delta_status,
                now,
                wall_time,
                message=message,
            )
        )

        self._append_swap(samples, now, wall_time)
        self._append_page_faults(samples, now, wall_time)
        available = any(sample.status == MetricStatus.AVAILABLE for sample in samples)
        return CollectorBatch(
            tuple(samples),
            (self.capability(MetricStatus.AVAILABLE if available else MetricStatus.ERROR),),
        )

    def _append_swap(self, samples, now: float, wall_time: datetime) -> None:
        try:
            swap = self.provider.swap_memory()._asdict()
        except Exception as exc:
            status = self._error_status(exc)
            for field in ("total", "used", "free", "percent", "sin", "sout"):
                samples.append(
                    self.metric(
                        f"memory.swap.{field}",
                        None,
                        "bytes" if field in {"total", "used", "free", "sin", "sout"} else "percent",
                        MetricKind.COUNTER if field in {"sin", "sout"} else MetricKind.GAUGE,
                        status,
                        now,
                        wall_time,
                        message=type(exc).__name__,
                    )
                )
            return

        for field, unit, kind in (
            ("total", "bytes", MetricKind.GAUGE),
            ("used", "bytes", MetricKind.GAUGE),
            ("free", "bytes", MetricKind.GAUGE),
            ("percent", "percent", MetricKind.GAUGE),
            ("sin", "bytes", MetricKind.COUNTER),
            ("sout", "bytes", MetricKind.COUNTER),
        ):
            value = swap.get(field)
            status = MetricStatus.AVAILABLE if value is not None else MetricStatus.UNSUPPORTED
            samples.append(
                self.metric(
                    f"memory.swap.{field}",
                    value,
                    unit,
                    kind,
                    status,
                    now,
                    wall_time,
                    message=None if value is not None else "Métrica não exposta nesta plataforma.",
                )
            )

    def _append_page_faults(self, samples, now: float, wall_time: datetime) -> None:
        if os.name != "posix" or not (self.proc_root / "vmstat").is_file():
            for name in ("memory.page_faults.total", "memory.major_page_faults.total"):
                samples.append(
                    self.metric(
                        name,
                        None,
                        "faults",
                        MetricKind.COUNTER,
                        MetricStatus.UNSUPPORTED,
                        now,
                        wall_time,
                        message="Contador de paginação não suportado aqui.",
                    )
                )
            return

        try:
            values = {}
            for line in (self.proc_root / "vmstat").read_text(encoding="ascii").splitlines():
                key, _, raw = line.partition(" ")
                if key in {"pgfault", "pgmajfault"}:
                    values[key] = int(raw.strip())
        except PermissionError as exc:
            status, message = MetricStatus.PERMISSION_DENIED, type(exc).__name__
            values = {}
        except (OSError, ValueError) as exc:
            status, message = MetricStatus.ERROR, type(exc).__name__
            values = {}
        else:
            status, message = MetricStatus.AVAILABLE, None

        names = {"pgfault": "page_faults", "pgmajfault": "major_page_faults"}
        valid = {key: value for key, value in values.items() if value >= 0}
        rates = self._page_faults.update("host", valid, now) if valid else None
        for key, name in names.items():
            value = values.get(key)
            metric_status = status if value is not None else MetricStatus.UNAVAILABLE
            samples.append(
                self.metric(
                    f"memory.{name}.total",
                    value,
                    "faults",
                    MetricKind.COUNTER,
                    metric_status,
                    now,
                    wall_time,
                    message=message,
                )
            )
            rate_status = rates.status if rates and key in valid else metric_status
            rate_value = rates.rates.get(key) if rates and rates.rates is not None else None
            samples.append(
                self.metric(
                    f"memory.{name}.per_second",
                    rate_value,
                    "faults/s",
                    MetricKind.RATE,
                    rate_status,
                    now,
                    wall_time,
                    message=(rates.message if rates and rate_status == rates.status else message),
                )
            )


class RamInventoryCollector(BaseCollector):
    """One-shot Windows DIMM inventory; never runs in the high-frequency memory loop."""

    name = "ram_inventory"
    source = "Windows CIM"

    def __init__(self) -> None:
        super().__init__(interval_seconds=3600)
        self._done = False

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        if self._done:
            return CollectorBatch((), (self.capability(MetricStatus.AVAILABLE),))
        self._done = True
        if os.name != "nt":
            return self.unavailable(
                (("memory.dimm_count", "modules", MetricKind.INVENTORY),),
                MetricStatus.UNAVAILABLE,
                "Inventário de DIMMs do Windows não é exposto no ambiente Linux/WSL.",
                now,
                wall_time,
            )

        system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR")
        executable = (
            Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            if system_root
            else None
        )
        if executable is None or not executable.is_file():
            return self.unavailable(
                (("memory.dimm_count", "modules", MetricKind.INVENTORY),),
                MetricStatus.UNAVAILABLE,
                "PowerShell não encontrado para consultar o inventário CIM.",
                now,
                wall_time,
            )
        command = (
            "Get-CimInstance Win32_PhysicalMemory | "
            "Select-Object Capacity, DeviceLocator, Manufacturer, Speed | ConvertTo-Json"
        )
        try:
            completed = subprocess.run(
                [str(executable), "-NoProfile", "-Command", command],
                capture_output=True,
                check=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            raw = json.loads(completed.stdout)
        except PermissionError as exc:
            status, message = MetricStatus.PERMISSION_DENIED, type(exc).__name__
            raw = None
        except subprocess.TimeoutExpired:
            status, message = MetricStatus.ERROR, "TimeoutExpired"
            raw = None
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            status, message = MetricStatus.ERROR, "Consulta CIM falhou."
            raw = None
        else:
            status, message = MetricStatus.AVAILABLE, None

        if raw is None:
            return self.unavailable(
                (("memory.dimm_count", "modules", MetricKind.INVENTORY),),
                status,
                message,
                now,
                wall_time,
            )
        slots = raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []
        samples = [
            self.metric(
                "memory.dimm_count",
                len(slots),
                "modules",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            )
        ]
        for index, slot in enumerate(slots):
            device_id = f"dimm-{index}"
            for field, name, unit in (
                ("Capacity", "capacity_bytes", "bytes"),
                ("Speed", "speed_mhz", "MHz"),
                ("DeviceLocator", "locator", "text"),
                ("Manufacturer", "manufacturer", "text"),
            ):
                value = slot.get(field) if isinstance(slot, dict) else None
                metric_status = (
                    MetricStatus.AVAILABLE if value is not None else MetricStatus.UNAVAILABLE
                )
                samples.append(
                    self.metric(
                        f"memory.dimm.{name}",
                        value,
                        unit,
                        MetricKind.INVENTORY,
                        metric_status,
                        now,
                        wall_time,
                        device_id=device_id,
                        message=None if value is not None else "Campo não reportado pelo CIM.",
                    )
                )
        return CollectorBatch(tuple(samples), (self.capability(MetricStatus.AVAILABLE),))
