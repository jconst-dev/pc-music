from __future__ import annotations

import errno
import struct
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from hardware_pulse.config import TelemetryPlatformOptions
from hardware_pulse.diagnostics import build_parser
from hardware_pulse.telemetry.collectors.linux_advanced import (
    LinuxDiskstatsCollector,
    LinuxPerfCollector,
    LinuxPressureCollector,
    parse_diskstats_text,
    parse_perf_group_read,
    parse_psi_text,
)
from hardware_pulse.telemetry.collectors.network import NetworkCollector
from hardware_pulse.telemetry.collectors.system import SystemInfoCollector
from hardware_pulse.telemetry.models import MeasurementScope, MetricStatus

WALL = datetime(2026, 12, 5, tzinfo=timezone.utc)


def find(batch, name: str, device_id: str | None = None):
    return next(
        sample for sample in batch.samples if sample.name == name and sample.device_id == device_id
    )


def test_psi_parser_and_linux_pressure_collector_preserve_status_and_units(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "hardware_pulse.telemetry.collectors.linux_advanced.platform.system",
        lambda: "Linux",
    )
    (tmp_path / "pressure").mkdir()
    for resource in ("cpu", "memory", "io"):
        (tmp_path / "pressure" / resource).write_text(
            "some avg10=0.00 avg60=0.10 avg300=0.20 total=500\n"
            "full avg10=0.00 avg60=0.00 avg300=0.00 total=25\n",
            encoding="ascii",
        )
    (tmp_path / "meminfo").write_text(
        "CommitLimit: 100 kB\nCommitted_AS: 50 kB\n", encoding="ascii"
    )

    parsed = parse_psi_text("some avg10=0 avg60=1.5 avg300=2 total=3\n")
    assert parsed[("some", "record")] == {"avg10": 0.0, "avg60": 1.5, "avg300": 2.0, "total": 3}

    batch = LinuxPressureCollector(tmp_path).collect(1.0, WALL)
    cpu_some = find(batch, "linux.pressure.cpu.some.avg10_percent")
    assert cpu_some.status == MetricStatus.AVAILABLE
    assert cpu_some.value == 0.0
    assert cpu_some.unit == "percent"
    assert cpu_some.measurement_scope == MeasurementScope.SYSTEM
    assert find(batch, "linux.pressure.cpu.full.avg10_percent").status == MetricStatus.UNSUPPORTED
    assert find(batch, "memory.commit.committed_bytes").value == 50 * 1024
    assert find(batch, "memory.commit.percent_of_limit").value == 50.0


def test_pressure_disabled_and_missing_interfaces_do_not_publish_zero(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "hardware_pulse.telemetry.collectors.linux_advanced.platform.system",
        lambda: "Linux",
    )
    batch = LinuxPressureCollector(tmp_path, enabled=False).collect(1.0, WALL)
    sample = find(batch, "linux.pressure.memory.some.avg10_percent")
    assert sample.status == MetricStatus.UNAVAILABLE
    assert sample.value is None


def _diskstats_line(in_progress: int, weighted_ms: int, name: str = "sda") -> str:
    stats = [0, 0, 0, 0, 0, 0, 0, 0, in_progress, 0, weighted_ms, 0, 0, 0, 0, 0, 0]
    return f"8 0 {name} " + " ".join(str(value) for value in stats) + "\n"


def test_diskstats_parser_queue_depth_window_and_reset(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "hardware_pulse.telemetry.collectors.linux_advanced.platform.system",
        lambda: "Linux",
    )
    diskstats = tmp_path / "diskstats"
    diskstats.write_text(_diskstats_line(1, 100), encoding="ascii")
    assert parse_diskstats_text(diskstats.read_text(encoding="ascii"))["sda"] == (1, 100)

    collector = LinuxDiskstatsCollector(tmp_path)
    first = collector.collect(1.0, WALL)
    diskstats.write_text(_diskstats_line(2, 600), encoding="ascii")
    second = collector.collect(3.0, WALL)
    queue = find(second, "storage.linux.average_queue_depth", "sda")
    assert find(first, "storage.linux.average_queue_depth", "sda").status == MetricStatus.WARMING_UP
    assert queue.status == MetricStatus.AVAILABLE
    assert queue.value == 0.25
    assert queue.window_seconds == 2.0
    assert queue.measurement_scope == MeasurementScope.DEVICE
    diskstats.write_text(_diskstats_line(0, 10), encoding="ascii")
    reset = collector.collect(4.0, WALL)
    assert find(reset, "storage.linux.average_queue_depth", "sda").status == MetricStatus.WARMING_UP


def test_perf_group_parser_keeps_ids_and_times_and_checks_missing_events() -> None:
    payload = struct.pack("=QQQ", 2, 100, 80)
    payload += struct.pack("=QQ", 200, 77) + struct.pack("=QQ", 100, 12)
    enabled, running, values = parse_perf_group_read(payload, {"cycles": 12, "instructions": 77})
    assert (enabled, running) == (100, 80)
    assert values == {"instructions": 200, "cycles": 100}

    try:
        parse_perf_group_read(payload, {"cycles": 12})
    except ValueError:
        pass
    else:
        raise AssertionError("must reject a group with an unexpected event count")


def test_perf_ratios_are_limited_to_same_group_and_zero_denominator_is_unavailable() -> None:
    value, status, _ = LinuxPerfCollector._derived_value(
        "cycles_instructions", {"instructions": 10, "cycles": 5}
    )
    assert value == 2.0
    assert status == MetricStatus.AVAILABLE
    value, status, message = LinuxPerfCollector._derived_value(
        "cache", {"cache_misses": 1, "cache_references": 0}
    )
    assert value is None
    assert status == MetricStatus.UNAVAILABLE
    assert message == "Denominador sem eventos no intervalo."


def test_perf_disabled_by_default_does_not_open_native_handles() -> None:
    collector = LinuxPerfCollector(enabled=False)
    collector.start()
    batch = collector.collect(1.0, WALL)
    assert batch.capabilities[0].status == MetricStatus.UNAVAILABLE
    assert (
        find(batch, "perf.thread.cycles", "linux-perf-collector-thread").status
        == MetricStatus.UNAVAILABLE
    )
    assert not collector._groups
    collector.shutdown()


def test_perf_permission_error_is_reported_without_elevation(monkeypatch) -> None:
    monkeypatch.setattr(
        "hardware_pulse.telemetry.collectors.linux_advanced.platform.system", lambda: "Linux"
    )
    monkeypatch.setattr(
        "hardware_pulse.telemetry.collectors.linux_advanced.platform.machine",
        lambda: "x86_64",
    )

    def denied(events, tid):
        raise OSError(errno.EACCES, "restricted in test fixture")

    monkeypatch.setattr(LinuxPerfCollector, "_open_group", staticmethod(denied))
    collector = LinuxPerfCollector(enabled=True)
    collector.start()
    batch = collector.collect(1.0, WALL)
    assert batch.capabilities[0].status == MetricStatus.PERMISSION_DENIED
    assert (
        find(batch, "perf.thread.cycles", "linux-perf-collector-thread").status
        == MetricStatus.PERMISSION_DENIED
    )
    collector.shutdown()


def test_network_explicit_interface_aliases_only_selected_device(tmp_path: Path) -> None:
    class Provider:
        samples = [
            {
                "eth0": {
                    "bytes_recv": 1,
                    "bytes_sent": 2,
                    "packets_recv": 1,
                    "packets_sent": 1,
                    "errin": 0,
                    "errout": 0,
                    "dropin": 0,
                    "dropout": 0,
                }
            },
            {
                "eth0": {
                    "bytes_recv": 10,
                    "bytes_sent": 20,
                    "packets_recv": 2,
                    "packets_sent": 2,
                    "errin": 0,
                    "errout": 0,
                    "dropin": 0,
                    "dropout": 0,
                },
                "eth1": {
                    "bytes_recv": 100,
                    "bytes_sent": 200,
                    "packets_recv": 3,
                    "packets_sent": 4,
                    "errin": 0,
                    "errout": 0,
                    "dropin": 0,
                    "dropout": 0,
                },
            },
        ]
        index = 0

        def net_io_counters(self, *, pernic, nowrap):
            result = self.samples[min(self.index, len(self.samples) - 1)]
            self.index += 1
            return result

        def net_if_stats(self):
            return {}

    root = tmp_path / "net"
    for name, if_type in (("eth0", "1"), ("eth1", "1"), ("lo", "772")):
        folder = root / name
        folder.mkdir(parents=True)
        (folder / "type").write_text(if_type, encoding="ascii")
    collector = NetworkCollector(Provider(), aggregate_interface="eth1", sys_net_root=root)
    first = collector.collect(1.0, WALL)
    second = collector.collect(2.0, WALL)
    assert find(first, "network.aggregate.bytes_received").status == MetricStatus.UNAVAILABLE
    assert find(second, "network.aggregate.bytes_received").value == 100
    assert find(second, "network.interface.bytes_received", "eth0").value == 10
    assert find(second, "network.interface.kind", "eth1").value == "virtual_or_unknown"


def test_system_inventory_uses_guest_cpu_and_drm_metadata(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "hardware_pulse.telemetry.collectors.system.platform.system", lambda: "Linux"
    )
    proc_cpuinfo = tmp_path / "cpuinfo"
    proc_cpuinfo.write_text(
        "vendor_id : AuthenticAMD\nmodel name : Guest CPU model\ncpu family : 25\n",
        encoding="utf-8",
    )
    drm = tmp_path / "drm"
    device = drm / "card0" / "device"
    device.mkdir(parents=True)
    (device / "class").write_text("0x030000\n", encoding="ascii")
    (device / "vendor").write_text("0x1002\n", encoding="ascii")

    batch = SystemInfoCollector(proc_cpuinfo=proc_cpuinfo, drm_root=drm).collect(1.0, WALL)
    assert find(batch, "system.cpu.vendor_id").value == "AuthenticAMD"
    assert find(batch, "system.cpu.model").value == "Guest CPU model"
    assert find(batch, "system.gpu.visible_count").value == 1
    assert find(batch, "system.gpu.vendor", "gpu-0").value == "AMD"


def test_missing_drm_gpu_is_unavailable_not_measured_zero(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "hardware_pulse.telemetry.collectors.system.platform.system", lambda: "Linux"
    )
    collector = SystemInfoCollector(
        proc_cpuinfo=tmp_path / "missing-cpuinfo", drm_root=tmp_path / "missing-drm"
    )
    batch = collector.collect(1.0, WALL)
    gpu_count = find(batch, "system.gpu.visible_count")
    assert gpu_count.status == MetricStatus.UNAVAILABLE
    assert gpu_count.value is None


def test_diagnostics_import_does_not_load_audio_or_hardware_bindings() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, hardware_pulse.diagnostics; "
            "assert 'hardware_pulse.audio.audio_engine' not in sys.modules; "
            "assert 'fluidsynth' not in sys.modules; "
            "assert 'pedalboard' not in sys.modules; "
            "assert 'pynvml' not in sys.modules",
        ],
        check=True,
    )


def test_diagnostics_parser_and_platform_options_are_conservative() -> None:
    args = build_parser().parse_args([])
    assert args.duration == 3.0
    assert args.advanced is False
    options = TelemetryPlatformOptions()
    assert options.linux_perf_enabled is False
    assert options.linux_pressure_enabled is True
    selected = TelemetryPlatformOptions(network_aggregate_interface=" eth0 ")
    assert selected.network_aggregate_interface == "eth0"
