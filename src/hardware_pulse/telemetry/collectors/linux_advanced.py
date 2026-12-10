"""Optional, read-only Linux pressure, block queue, and perf_event collectors."""

from __future__ import annotations

import ctypes
import errno
import math
import os
import platform
import struct
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from hardware_pulse.telemetry.collectors.base import BaseCollector, CollectorBatch
from hardware_pulse.telemetry.collectors.counters import CounterBaselines
from hardware_pulse.telemetry.models import (
    MeasurementScope,
    MetricKind,
    MetricStatus,
)

PSI_RESOURCES = ("cpu", "memory", "io")
PSI_AVERAGES = ("avg10", "avg60", "avg300")
PERF_READ_FORMAT = (1 << 3) | (1 << 0) | (1 << 1) | (1 << 2)  # GROUP, times, ID
PERF_FLAG_FD_CLOEXEC = 1 << 3
PERF_EVENT_IOC_ENABLE_GROUP = 0x2400
PERF_EVENT_IOC_DISABLE_GROUP = 0x2401
PERF_EVENT_IOC_RESET_GROUP = 0x2403
PERF_EVENT_IOC_ID = 0x80082407
PERF_ATTR_SIZE = 136

HARDWARE_GROUPS: dict[str, tuple[tuple[str, int, int], ...]] = {
    "cycles_instructions": (("cycles", 0, 0), ("instructions", 0, 1)),
    "cache": (("cache_references", 0, 2), ("cache_misses", 0, 3)),
    "branches": (("branch_instructions", 0, 4), ("branch_misses", 0, 5)),
}
SOFTWARE_GROUPS: dict[str, tuple[tuple[str, int, int], ...]] = {
    "software": (
        ("task_clock_ns", 1, 1),
        ("page_faults", 1, 2),
        ("minor_page_faults", 1, 7),
        ("major_page_faults", 1, 6),
        ("context_switches", 1, 3),
    ),
}
ALL_GROUPS = HARDWARE_GROUPS | SOFTWARE_GROUPS
PERF_EVENT_UNITS = {
    "cycles": "cycles",
    "instructions": "instructions",
    "cache_references": "events",
    "cache_misses": "events",
    "branch_instructions": "instructions",
    "branch_misses": "events",
    "task_clock_ns": "nanoseconds",
    "page_faults": "faults",
    "minor_page_faults": "faults",
    "major_page_faults": "faults",
    "context_switches": "switches",
}


def parse_psi_text(text: str) -> dict[tuple[str, str], dict[str, float | int]]:
    """Parse Linux PSI lines while rejecting incomplete or non-finite records."""
    parsed: dict[tuple[str, str], dict[str, float | int]] = {}
    for line in text.splitlines():
        fields = line.split()
        if not fields or fields[0] not in {"some", "full"}:
            continue
        values: dict[str, float | int] = {}
        for field in fields[1:]:
            key, separator, raw = field.partition("=")
            if not separator:
                continue
            if key == "total":
                number = int(raw)
                if number < 0:
                    raise ValueError("PSI total cannot be negative")
                values[key] = number
            elif key in PSI_AVERAGES:
                number = float(raw)
                if not math.isfinite(number) or number < 0:
                    raise ValueError("PSI average must be finite and non-negative")
                values[key] = number
        if all(key in values for key in (*PSI_AVERAGES, "total")):
            parsed[(fields[0], "record")] = values
    return parsed


def parse_meminfo_text(text: str) -> dict[str, int]:
    """Read only the committed-memory values needed from /proc/meminfo."""
    values: dict[str, int] = {}
    for line in text.splitlines():
        name, separator, remainder = line.partition(":")
        if not separator or name not in {"CommitLimit", "Committed_AS"}:
            continue
        fields = remainder.split()
        if len(fields) < 2 or fields[1] != "kB":
            raise ValueError("Unexpected /proc/meminfo unit")
        value = int(fields[0])
        if value < 0:
            raise ValueError("Negative /proc/meminfo value")
        values[name] = value * 1024
    return values


class LinuxPressureCollector(BaseCollector):
    """Read PSI averages/totals and Linux committed-memory accounting."""

    name = "linux_pressure"
    source = "linux.proc_pressure"

    def __init__(
        self,
        proc_root: Path = Path("/proc"),
        interval_seconds: float = 2.0,
        *,
        enabled: bool = True,
    ) -> None:
        super().__init__(interval_seconds=interval_seconds)
        self.proc_root = Path(proc_root)
        self.enabled = enabled

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        if not self.enabled:
            return self.unavailable(
                self._metric_specs(),
                MetricStatus.UNAVAILABLE,
                "Coleta PSI está desabilitada pela configuração.",
                now,
                wall_time,
            )
        if platform.system() != "Linux":
            return self.unavailable(
                self._metric_specs(),
                MetricStatus.UNSUPPORTED,
                "PSI e /proc/meminfo são interfaces específicas do Linux.",
                now,
                wall_time,
            )

        samples = []
        statuses: list[MetricStatus] = []
        messages: list[str] = []
        for resource in PSI_RESOURCES:
            try:
                records = parse_psi_text(
                    (self.proc_root / "pressure" / resource).read_text(encoding="ascii")
                )
            except FileNotFoundError:
                records = None
                status, message = MetricStatus.UNSUPPORTED, "Arquivo PSI não exposto pelo kernel."
            except PermissionError:
                records = None
                status, message = MetricStatus.PERMISSION_DENIED, "Leitura PSI negada."
            except (OSError, ValueError):
                records = None
                status, message = MetricStatus.ERROR, "Leitura PSI inválida."
            else:
                status, message = MetricStatus.AVAILABLE, None

            if status != MetricStatus.AVAILABLE:
                statuses.append(status)
                messages.append(message or status.value)
            for pressure_class in ("some", "full"):
                record = records.get((pressure_class, "record")) if records is not None else None
                unsupported_cpu_full = resource == "cpu" and pressure_class == "full"
                current_status = (
                    MetricStatus.UNSUPPORTED
                    if unsupported_cpu_full
                    else status
                    if records is None
                    else MetricStatus.AVAILABLE
                    if record is not None
                    else MetricStatus.UNSUPPORTED
                )
                current_message = (
                    "CPU full não é definido como pressão de sistema pela interface PSI."
                    if unsupported_cpu_full
                    else message
                    if records is None
                    else "Campo PSI não exposto por este kernel."
                    if record is None
                    else None
                )
                for field in PSI_AVERAGES:
                    samples.append(
                        self.metric(
                            f"linux.pressure.{resource}.{pressure_class}.{field}_percent",
                            record.get(field)
                            if record is not None and current_status == MetricStatus.AVAILABLE
                            else None,
                            "percent",
                            MetricKind.GAUGE,
                            current_status,
                            now,
                            wall_time,
                            source="linux.proc_pressure",
                            measurement_scope=MeasurementScope.SYSTEM,
                            window_seconds={"avg10": 10.0, "avg60": 60.0, "avg300": 300.0}[field],
                            derivation=f"PSI {field}, janela definida pelo kernel",
                            message=current_message,
                        )
                    )
                samples.append(
                    self.metric(
                        f"linux.pressure.{resource}.{pressure_class}.total_microseconds",
                        record.get("total")
                        if record is not None and current_status == MetricStatus.AVAILABLE
                        else None,
                        "microseconds",
                        MetricKind.COUNTER,
                        current_status,
                        now,
                        wall_time,
                        source="linux.proc_pressure",
                        measurement_scope=MeasurementScope.SYSTEM,
                        message=current_message,
                    )
                )

        try:
            committed = parse_meminfo_text((self.proc_root / "meminfo").read_text(encoding="ascii"))
        except FileNotFoundError:
            committed = None
            memory_status, memory_message = MetricStatus.UNSUPPORTED, "/proc/meminfo indisponível."
        except PermissionError:
            committed = None
            memory_status, memory_message = (
                MetricStatus.PERMISSION_DENIED,
                "Leitura de memória negada.",
            )
        except (OSError, ValueError):
            committed = None
            memory_status, memory_message = MetricStatus.ERROR, "Contabilidade de memória inválida."
        else:
            missing = {"CommitLimit", "Committed_AS"} - set(committed)
            memory_status = MetricStatus.AVAILABLE if not missing else MetricStatus.UNSUPPORTED
            memory_message = None if not missing else "Campo de memória comprometida não exposto."
        for field, name in (
            ("Committed_AS", "memory.commit.committed_bytes"),
            ("CommitLimit", "memory.commit.limit_bytes"),
        ):
            value = committed.get(field) if committed is not None else None
            field_status = MetricStatus.AVAILABLE if value is not None else memory_status
            samples.append(
                self.metric(
                    name,
                    value,
                    "bytes",
                    MetricKind.GAUGE,
                    field_status,
                    now,
                    wall_time,
                    source="linux.proc_meminfo",
                    measurement_scope=MeasurementScope.SYSTEM,
                    message=None if value is not None else memory_message,
                )
            )
        committed_value = committed.get("Committed_AS") if committed is not None else None
        limit = committed.get("CommitLimit") if committed is not None else None
        ratio_status = (
            MetricStatus.AVAILABLE
            if committed_value is not None and limit is not None and limit > 0
            else memory_status
            if committed is None or not {"CommitLimit", "Committed_AS"} <= set(committed)
            else MetricStatus.UNAVAILABLE
        )
        samples.append(
            self.metric(
                "memory.commit.percent_of_limit",
                100.0 * committed_value / limit if ratio_status == MetricStatus.AVAILABLE else None,
                "percent",
                MetricKind.GAUGE,
                ratio_status,
                now,
                wall_time,
                source="linux.proc_meminfo",
                measurement_scope=MeasurementScope.SYSTEM,
                derivation="Committed_AS / CommitLimit * 100",
                message=None if ratio_status == MetricStatus.AVAILABLE else memory_message,
            )
        )
        statuses.extend((memory_status,))
        if memory_message:
            messages.append(memory_message)
        available = any(sample.status == MetricStatus.AVAILABLE for sample in samples)
        capability_status = (
            MetricStatus.AVAILABLE
            if available
            else (statuses[0] if statuses else MetricStatus.UNAVAILABLE)
        )
        return CollectorBatch(
            tuple(samples),
            (self.capability(capability_status, "; ".join(dict.fromkeys(messages)) or None),),
        )

    @staticmethod
    def _metric_specs() -> tuple[tuple[str, str, MetricKind], ...]:
        specs = []
        for resource in PSI_RESOURCES:
            for pressure_class in ("some", "full"):
                for field in PSI_AVERAGES:
                    specs.append(
                        (
                            f"linux.pressure.{resource}.{pressure_class}.{field}_percent",
                            "percent",
                            MetricKind.GAUGE,
                        )
                    )
                specs.append(
                    (
                        f"linux.pressure.{resource}.{pressure_class}.total_microseconds",
                        "microseconds",
                        MetricKind.COUNTER,
                    )
                )
        specs.extend(
            (
                ("memory.commit.committed_bytes", "bytes", MetricKind.GAUGE),
                ("memory.commit.limit_bytes", "bytes", MetricKind.GAUGE),
                ("memory.commit.percent_of_limit", "percent", MetricKind.GAUGE),
            )
        )
        return tuple(specs)


def parse_diskstats_text(text: str) -> dict[str, tuple[int | None, int | None]]:
    """Return in-progress requests and weighted I/O milliseconds by block device."""
    devices = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 3:
            continue
        name = fields[2]
        try:
            # stats[8] is in-flight; stats[10] is weighted I/O ms.
            in_progress = int(fields[11]) if len(fields) >= 12 else None
            weighted_ms = int(fields[13]) if len(fields) >= 14 else None
        except ValueError:
            continue
        if (in_progress is not None and in_progress < 0) or (
            weighted_ms is not None and weighted_ms < 0
        ):
            continue
        devices[name] = (in_progress, weighted_ms)
    return devices


class LinuxDiskstatsCollector(BaseCollector):
    """Read the documented aggregate fields from /proc/diskstats."""

    name = "linux_diskstats"
    source = "linux.proc_diskstats"

    def __init__(
        self,
        proc_root: Path = Path("/proc"),
        interval_seconds: float = 1.0,
        *,
        enabled: bool = True,
    ) -> None:
        super().__init__(interval_seconds=interval_seconds)
        self.proc_root = Path(proc_root)
        self.enabled = enabled
        self._baselines = CounterBaselines()
        self._devices: set[str] = set()

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        if not self.enabled:
            return self.unavailable(
                self._specs(),
                MetricStatus.UNAVAILABLE,
                "Coleta de /proc/diskstats está desabilitada pela configuração.",
                now,
                wall_time,
            )
        if platform.system() != "Linux":
            return self.unavailable(
                self._specs(),
                MetricStatus.UNSUPPORTED,
                "/proc/diskstats é específico do Linux.",
                now,
                wall_time,
            )
        try:
            devices = parse_diskstats_text(
                (self.proc_root / "diskstats").read_text(encoding="ascii")
            )
        except FileNotFoundError:
            return self.unavailable(
                self._specs(),
                MetricStatus.UNSUPPORTED,
                "/proc/diskstats não está exposto.",
                now,
                wall_time,
            )
        except PermissionError:
            return self.unavailable(
                self._specs(),
                MetricStatus.PERMISSION_DENIED,
                "Leitura de /proc/diskstats negada.",
                now,
                wall_time,
            )
        except OSError:
            return self.unavailable(
                self._specs(),
                MetricStatus.ERROR,
                "Falha ao ler /proc/diskstats.",
                now,
                wall_time,
            )

        current = set(devices)
        removed = self._devices - current
        self._baselines.retain_devices(current)
        self._devices = current
        samples = []
        for device_id in removed:
            samples.extend(self._device_unavailable(device_id, now, wall_time))
        for device_id, (in_progress, weighted_ms) in devices.items():
            if weighted_ms is None:
                self._baselines.discard_device(device_id)
                queue_status = MetricStatus.UNSUPPORTED
                queue_depth = window = None
                queue_message = "Contador ponderado não exposto por este kernel."
            else:
                rates = self._baselines.update(device_id, {"weighted_ms": weighted_ms}, now)
                queue_status = rates.status
                queue_depth = (
                    rates.rates["weighted_ms"] / 1000.0 if rates.rates is not None else None
                )
                window = rates.window_seconds
                queue_message = rates.message
            in_progress_status = (
                MetricStatus.AVAILABLE if in_progress is not None else MetricStatus.UNSUPPORTED
            )
            samples.extend(
                (
                    self.metric(
                        "storage.linux.in_progress",
                        in_progress,
                        "requests",
                        MetricKind.GAUGE,
                        in_progress_status,
                        now,
                        wall_time,
                        device_id=device_id,
                        source="linux.proc_diskstats",
                        measurement_scope=MeasurementScope.DEVICE,
                        message=None
                        if in_progress is not None
                        else "Campo não exposto por este kernel.",
                    ),
                    self.metric(
                        "storage.linux.weighted_io_time_ms",
                        weighted_ms,
                        "milliseconds",
                        MetricKind.COUNTER,
                        MetricStatus.AVAILABLE
                        if weighted_ms is not None
                        else MetricStatus.UNSUPPORTED,
                        now,
                        wall_time,
                        device_id=device_id,
                        source="linux.proc_diskstats",
                        measurement_scope=MeasurementScope.DEVICE,
                        message=None
                        if weighted_ms is not None
                        else "Campo não exposto por este kernel.",
                    ),
                    self.metric(
                        "storage.linux.average_queue_depth",
                        queue_depth,
                        "requests",
                        MetricKind.GAUGE,
                        queue_status,
                        now,
                        wall_time,
                        device_id=device_id,
                        source="linux.proc_diskstats",
                        measurement_scope=MeasurementScope.DEVICE,
                        window_seconds=window,
                        derivation="delta(weighted_io_time_ms) / elapsed_ms; weighted_ms/s / 1000",
                        message=queue_message,
                    ),
                )
            )
        capability_status = MetricStatus.AVAILABLE if devices else MetricStatus.UNAVAILABLE
        return CollectorBatch(
            tuple(samples),
            (
                self.capability(
                    capability_status,
                    None if devices else "Nenhum dispositivo de bloco visível no namespace guest.",
                ),
            ),
        )

    @staticmethod
    def _specs() -> tuple[tuple[str, str, MetricKind], ...]:
        return (
            ("storage.linux.in_progress", "requests", MetricKind.GAUGE),
            ("storage.linux.weighted_io_time_ms", "milliseconds", MetricKind.COUNTER),
            ("storage.linux.average_queue_depth", "requests", MetricKind.GAUGE),
        )

    def _device_unavailable(self, device_id: str, now: float, wall_time: datetime):
        return tuple(
            self.metric(
                name,
                None,
                unit,
                kind,
                MetricStatus.UNAVAILABLE,
                now,
                wall_time,
                device_id=device_id,
                source="linux.proc_diskstats",
                measurement_scope=MeasurementScope.DEVICE,
                message="Dispositivo removido ou não visível no guest.",
            )
            for name, unit, kind in self._specs()
        )


@dataclass(slots=True)
class _PerfGroup:
    name: str
    events: tuple[tuple[str, int, int], ...]
    fds: list[int]
    ids: dict[str, int]
    status: MetricStatus
    message: str | None = None
    previous_values: dict[str, int] | None = None
    previous_time: float | None = None


def parse_perf_group_read(
    payload: bytes, expected_ids: dict[str, int]
) -> tuple[int, int, dict[str, int]]:
    """Parse PERF_FORMAT_GROUP|TOTAL_TIME_*|ID output without scaling values."""
    if len(payload) < 24:
        raise ValueError("perf group header is truncated")
    count, enabled, running = struct.unpack_from("=QQQ", payload)
    expected_size = 24 + count * 16
    if len(payload) != expected_size or count != len(expected_ids):
        raise ValueError("perf group payload size/count mismatch")
    reverse = {event_id: name for name, event_id in expected_ids.items()}
    values = {}
    for index in range(count):
        value, event_id = struct.unpack_from("=QQ", payload, 24 + index * 16)
        name = reverse.get(event_id)
        if name is None or name in values:
            raise ValueError("perf group returned an unexpected event id")
        values[name] = value
    if set(values) != set(expected_ids):
        raise ValueError("perf group omitted an event")
    return enabled, running, values


class LinuxPerfCollector(BaseCollector):
    """Optional generic PMU/software counters limited to its own sampler thread."""

    name = "linux_perf"
    source = "linux.perf_event_open"

    def __init__(self, *, enabled: bool = False, interval_seconds: float = 1.0) -> None:
        super().__init__(interval_seconds=interval_seconds)
        self.enabled = enabled
        self._groups: dict[str, _PerfGroup] = {}
        self._tid: int | None = None
        self._started = False
        self._start_status = MetricStatus.AVAILABLE
        self._start_message: str | None = None

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        if not self.enabled:
            self._start_status = MetricStatus.UNAVAILABLE
            self._start_message = "Coleta PMU opcional desabilitada pela configuração."
            return
        if platform.system() != "Linux":
            self._start_status = MetricStatus.UNSUPPORTED
            self._start_message = "perf_event_open está disponível somente no Linux."
            return
        if platform.machine().lower() not in {"x86_64", "amd64"}:
            self._start_status = MetricStatus.UNSUPPORTED
            self._start_message = (
                "Syscall e eventos genéricos não configurados para esta arquitetura."
            )
            return
        self._tid = threading.get_native_id()
        for name, events in ALL_GROUPS.items():
            try:
                fds, ids = self._open_group(events, self._tid)
            except OSError as exc:
                status = (
                    MetricStatus.PERMISSION_DENIED
                    if exc.errno in {errno.EACCES, errno.EPERM}
                    else MetricStatus.UNSUPPORTED
                    if exc.errno in {errno.EINVAL, errno.ENOENT, errno.EOPNOTSUPP, errno.ENOSYS}
                    else MetricStatus.ERROR
                )
                self._groups[name] = _PerfGroup(
                    name,
                    events,
                    [],
                    {},
                    status,
                    "Evento PMU negado ou indisponível."
                    if status != MetricStatus.ERROR
                    else "Falha ao abrir eventos PMU.",
                )
            except (ImportError, RuntimeError):
                self._groups[name] = _PerfGroup(
                    name,
                    events,
                    [],
                    {},
                    MetricStatus.UNSUPPORTED,
                    "API perf_event_open indisponível neste runtime.",
                )
            except Exception:
                self._groups[name] = _PerfGroup(
                    name,
                    events,
                    [],
                    {},
                    MetricStatus.ERROR,
                    "Falha ao inicializar o grupo perf.",
                )
            else:
                self._groups[name] = _PerfGroup(name, events, fds, ids, MetricStatus.AVAILABLE)
        if any(group.status == MetricStatus.AVAILABLE for group in self._groups.values()):
            self._start_status = MetricStatus.AVAILABLE
            self._start_message = None
        else:
            self._start_status = next(
                (
                    group.status
                    for group in self._groups.values()
                    if group.status == MetricStatus.PERMISSION_DENIED
                ),
                MetricStatus.UNAVAILABLE,
            )
            self._start_message = "Nenhum grupo de evento perf ficou acessível à thread do sampler."

    @staticmethod
    def _open_group(
        events: tuple[tuple[str, int, int], ...], tid: int
    ) -> tuple[list[int], dict[str, int]]:
        import fcntl

        libc = ctypes.CDLL(None, use_errno=True)
        syscall = libc.syscall
        syscall.restype = ctypes.c_long
        fds: list[int] = []
        ids: dict[str, int] = {}
        leader = -1
        try:
            for name, event_type, config in events:
                attr = ctypes.create_string_buffer(PERF_ATTR_SIZE)
                struct.pack_into("=IIQ", attr, 0, event_type, PERF_ATTR_SIZE, config)
                struct.pack_into("=Q", attr, 32, PERF_READ_FORMAT)
                struct.pack_into("=Q", attr, 40, (1 << 5) | (1 << 6))
                ctypes.set_errno(0)
                fd = int(syscall(298, ctypes.byref(attr), tid, -1, leader, PERF_FLAG_FD_CLOEXEC))
                if fd < 0:
                    error_number = ctypes.get_errno()
                    raise OSError(error_number, os.strerror(error_number))
                fds.append(fd)
                if leader < 0:
                    leader = fd
                event_id = bytearray(8)
                fcntl.ioctl(fd, PERF_EVENT_IOC_ID, event_id, True)
                ids[name] = struct.unpack("=Q", event_id)[0]
            fcntl.ioctl(leader, PERF_EVENT_IOC_RESET_GROUP, 1)
            fcntl.ioctl(leader, PERF_EVENT_IOC_ENABLE_GROUP, 1)
        except Exception:
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise
        return fds, ids

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        samples = []
        available_groups = 0
        for name, events in ALL_GROUPS.items():
            group = self._groups.get(name)
            if group is None:
                status = self._start_status
                message = self._start_message or "Grupo de evento ainda não inicializado."
                samples.extend(self._unavailable_group(events, status, message, now, wall_time))
                continue
            if group.status != MetricStatus.AVAILABLE:
                samples.extend(
                    self._unavailable_group(
                        events, group.status, group.message or group.status.value, now, wall_time
                    )
                )
                continue
            try:
                payload = os.read(group.fds[0], 24 + len(events) * 16)
                enabled_ns, running_ns, values = parse_perf_group_read(payload, group.ids)
            except OSError as exc:
                status = (
                    MetricStatus.PERMISSION_DENIED
                    if exc.errno in {errno.EACCES, errno.EPERM}
                    else MetricStatus.ERROR
                )
                group.status = status
                group.message = "Falha ao ler o grupo perf."
                self._close_group(group)
                samples.extend(
                    self._unavailable_group(events, status, group.message, now, wall_time)
                )
                continue
            except ValueError:
                group.status = MetricStatus.ERROR
                group.message = "Formato de leitura perf inválido."
                self._close_group(group)
                samples.extend(
                    self._unavailable_group(
                        events, MetricStatus.ERROR, group.message, now, wall_time
                    )
                )
                continue

            available_groups += 1
            for event_name, _, _ in events:
                samples.append(
                    self.metric(
                        f"perf.thread.{event_name}",
                        values[event_name],
                        PERF_EVENT_UNITS[event_name],
                        MetricKind.COUNTER,
                        MetricStatus.AVAILABLE,
                        now,
                        wall_time,
                        source="linux.perf_event_open",
                        measurement_scope=MeasurementScope.THREAD,
                        device_id="linux-perf-collector-thread",
                    )
                )
            elapsed_enabled = enabled_ns / 1_000_000_000
            elapsed_running = running_ns / 1_000_000_000
            coverage = 100.0 * running_ns / enabled_ns if enabled_ns > 0 else None
            for suffix, value, unit in (
                ("time_enabled_seconds", elapsed_enabled, "seconds"),
                ("time_running_seconds", elapsed_running, "seconds"),
                ("coverage_percent", coverage, "percent"),
            ):
                status = MetricStatus.AVAILABLE if value is not None else MetricStatus.UNAVAILABLE
                samples.append(
                    self.metric(
                        f"perf.thread.group.{name}.{suffix}",
                        value,
                        unit,
                        MetricKind.GAUGE,
                        status,
                        now,
                        wall_time,
                        source="linux.perf_event_open",
                        measurement_scope=MeasurementScope.THREAD,
                        device_id="linux-perf-collector-thread",
                        derivation=(
                            "time_running / time_enabled * 100"
                            if suffix == "coverage_percent"
                            else None
                        ),
                        message=None
                        if value is not None
                        else "Grupo ainda sem tempo de habilitação.",
                    )
                )

            if name not in HARDWARE_GROUPS:
                derived = None
                derived_status = MetricStatus.UNSUPPORTED
                window = None
                derived_message = None
            elif group.previous_values is None or group.previous_time is None:
                derived = None
                derived_status = MetricStatus.WARMING_UP
                window = None
                derived_message = "Aguardando segunda amostra do grupo."
            else:
                window = now - group.previous_time
                deltas = {key: value - group.previous_values[key] for key, value in values.items()}
                if window <= 0 or any(delta < 0 for delta in deltas.values()):
                    derived = None
                    derived_status = MetricStatus.WARMING_UP
                    derived_message = (
                        "Janela inválida ou contador redefinido; novo baseline criado."
                    )
                else:
                    derived, derived_status, derived_message = self._derived_value(name, deltas)
            if name in {"cycles_instructions", "cache", "branches"}:
                metric_name, unit, derivation = {
                    "cycles_instructions": (
                        "perf.thread.ipc",
                        "instructions/cycle",
                        "delta(instructions) / delta(cycles), mesmo grupo e janela",
                    ),
                    "cache": (
                        "perf.thread.cache_miss_ratio_percent",
                        "percent",
                        "delta(cache_misses) / delta(cache_references) * 100",
                    ),
                    "branches": (
                        "perf.thread.branch_miss_ratio_percent",
                        "percent",
                        "delta(branch_misses) / delta(branch_instructions) * 100",
                    ),
                }[name]
                samples.append(
                    self.metric(
                        metric_name,
                        derived,
                        unit,
                        MetricKind.GAUGE,
                        derived_status,
                        now,
                        wall_time,
                        source="linux.perf_event_open",
                        measurement_scope=MeasurementScope.THREAD,
                        window_seconds=window,
                        device_id="linux-perf-collector-thread",
                        derivation=derivation,
                        message=derived_message,
                    )
                )
            group.previous_values = values
            group.previous_time = now

        capability_status = MetricStatus.AVAILABLE if available_groups else self._start_status
        return CollectorBatch(
            tuple(samples),
            (
                self.capability(
                    capability_status,
                    self._start_message if not available_groups else None,
                ),
            ),
        )

    @staticmethod
    def _derived_value(group_name: str, deltas: dict[str, int]):
        numerator, denominator = {
            "cycles_instructions": ("instructions", "cycles"),
            "cache": ("cache_misses", "cache_references"),
            "branches": ("branch_misses", "branch_instructions"),
        }[group_name]
        if deltas[denominator] <= 0:
            return None, MetricStatus.UNAVAILABLE, "Denominador sem eventos no intervalo."
        ratio = deltas[numerator] / deltas[denominator]
        if group_name != "cycles_instructions":
            ratio *= 100.0
        return ratio, MetricStatus.AVAILABLE, None

    def _unavailable_group(self, events, status, message, now, wall_time):
        samples = []
        for event_name, _, _ in events:
            samples.append(
                self.metric(
                    f"perf.thread.{event_name}",
                    None,
                    PERF_EVENT_UNITS[event_name],
                    MetricKind.COUNTER,
                    status,
                    now,
                    wall_time,
                    source="linux.perf_event_open",
                    measurement_scope=MeasurementScope.THREAD,
                    device_id="linux-perf-collector-thread",
                    message=message,
                )
            )
        if events is HARDWARE_GROUPS["cycles_instructions"]:
            derived_specs = (("perf.thread.ipc", "instructions/cycle"),)
        elif events is HARDWARE_GROUPS["cache"]:
            derived_specs = (("perf.thread.cache_miss_ratio_percent", "percent"),)
        elif events is HARDWARE_GROUPS["branches"]:
            derived_specs = (("perf.thread.branch_miss_ratio_percent", "percent"),)
        else:
            derived_specs = ()
        for name, unit in derived_specs:
            samples.append(
                self.metric(
                    name,
                    None,
                    unit,
                    MetricKind.GAUGE,
                    status,
                    now,
                    wall_time,
                    source="linux.perf_event_open",
                    measurement_scope=MeasurementScope.THREAD,
                    device_id="linux-perf-collector-thread",
                    message=message,
                )
            )
        return samples

    @staticmethod
    def _close_group(group: _PerfGroup) -> None:
        for fd in group.fds:
            try:
                os.close(fd)
            except OSError:
                pass
        group.fds.clear()

    def shutdown(self) -> None:
        if not any(group.fds for group in self._groups.values()):
            return
        import fcntl

        for group in self._groups.values():
            if group.fds:
                try:
                    fcntl.ioctl(group.fds[0], PERF_EVENT_IOC_DISABLE_GROUP, 1)
                except OSError:
                    pass
                self._close_group(group)
