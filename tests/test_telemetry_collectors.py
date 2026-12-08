from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from hardware_pulse.telemetry.collectors.counters import CounterBaselines
from hardware_pulse.telemetry.collectors.cpu import CPUCollector
from hardware_pulse.telemetry.collectors.devices import (
    BatteryCollector,
    GPUCollector,
    SensorCollector,
)
from hardware_pulse.telemetry.collectors.memory import MemoryCollector
from hardware_pulse.telemetry.collectors.network import NetworkCollector
from hardware_pulse.telemetry.collectors.process import ProcessCollector
from hardware_pulse.telemetry.collectors.storage import StorageCapacityCollector, StorageIOCollector
from hardware_pulse.telemetry.collectors.system import detect_environment
from hardware_pulse.telemetry.models import MetricStatus, TelemetryScope

WALL = datetime(2026, 1, 1, tzinfo=timezone.utc)


def find(batch, name, device_id=None):
    return next(
        sample for sample in batch.samples if sample.name == name and sample.device_id == device_id
    )


def test_counter_baselines_cover_warmup_rate_reset_invalid_and_removed_devices() -> None:
    baselines = CounterBaselines()

    assert baselines.update("eth0", {"bytes": 10}, 1.0).status == MetricStatus.WARMING_UP
    result = baselines.update("eth0", {"bytes": 210}, 3.0)
    assert result.status == MetricStatus.AVAILABLE
    assert result.rates == {"bytes": 100.0}
    assert baselines.update("eth0", {"bytes": 2}, 4.0).status == MetricStatus.WARMING_UP
    assert baselines.update("eth0", {"bytes": True}, 5.0).status == MetricStatus.ERROR
    assert baselines.retain_devices(set()) == {"eth0"}
    assert baselines.update("eth0", {"bytes": 10}, 6.0).status == MetricStatus.WARMING_UP


def test_cpu_collector_reports_measured_counters_and_unavailable_frequency_as_none() -> None:
    CpuTimes = namedtuple("CpuTimes", "user system idle")
    CpuStats = namedtuple("CpuStats", "ctx_switches interrupts soft_interrupts")
    Frequency = namedtuple("Frequency", "current min max")

    class Provider:
        def __init__(self):
            self.times = [CpuTimes(1, 2, 10), CpuTimes(3, 4, 14)]
            self.stats = [CpuStats(100, 200, 300), CpuStats(120, 240, 360)]

        def cpu_percent(self, interval=None, percpu=False):
            return [10.0, 20.0] if percpu else 15.0

        def cpu_count(self, logical=True):
            return 8 if logical else 4

        def cpu_freq(self):
            return Frequency(3000.0, 0.0, 4200.0)

        def cpu_times(self):
            return self.times.pop(0)

        def cpu_stats(self):
            return self.stats.pop(0)

    collector = CPUCollector(Provider())
    collector.start()
    first = collector.collect(1.0, WALL)
    second = collector.collect(3.0, WALL)

    assert find(first, "cpu.utilization.total_percent").status == MetricStatus.WARMING_UP
    assert find(second, "cpu.utilization.total_percent").value == 15.0
    assert find(second, "cpu.frequency.minimum_mhz").status == MetricStatus.UNAVAILABLE
    assert find(second, "cpu.frequency.minimum_mhz").value is None
    assert find(second, "cpu.time.user_seconds_per_second").value == 1.0
    assert find(second, "cpu.context_switches.per_second").value == 10.0


class NetworkProvider:
    def __init__(self):
        self.index = 0
        self.last_sample = None
        self.states_denied = False
        self.samples = [
            {
                "eth0": {
                    "bytes_recv": 100,
                    "bytes_sent": 50,
                    "packets_recv": 10,
                    "packets_sent": 5,
                    "errin": 0,
                    "errout": 0,
                    "dropin": 0,
                    "dropout": 0,
                }
            },
            {
                "eth0": {
                    "bytes_recv": 300,
                    "bytes_sent": 150,
                    "packets_recv": 30,
                    "packets_sent": 15,
                    "errin": 0,
                    "errout": 0,
                    "dropin": 0,
                    "dropout": 0,
                },
                "eth1": {
                    "bytes_recv": 10,
                    "bytes_sent": 20,
                    "packets_recv": 1,
                    "packets_sent": 2,
                    "errin": 0,
                    "errout": 0,
                    "dropin": 0,
                    "dropout": 0,
                },
            },
            {
                "eth1": {
                    "bytes_recv": 40,
                    "bytes_sent": 50,
                    "packets_recv": 4,
                    "packets_sent": 5,
                    "errin": 0,
                    "errout": 0,
                    "dropin": 0,
                    "dropout": 0,
                }
            },
        ]

    def net_io_counters(self, *, pernic, nowrap):
        sample = self.samples[min(self.index, len(self.samples) - 1)]
        if pernic:
            self.last_sample = sample
            self.index += 1
            return sample
        sample = self.last_sample or self.samples[0]
        rx = sum(item["bytes_recv"] for item in sample.values())
        tx = sum(item["bytes_sent"] for item in sample.values())
        return SimpleNamespace(
            bytes_recv=rx,
            bytes_sent=tx,
            packets_recv=10,
            packets_sent=20,
            errin=0,
            errout=0,
            dropin=0,
            dropout=0,
        )

    def net_if_stats(self):
        if self.states_denied:
            raise PermissionError("hidden test detail")
        return {
            "eth0": SimpleNamespace(isup=True, speed=1000),
            "eth1": SimpleNamespace(isup=False, speed=0),
        }


def test_network_rates_aggregate_source_and_device_lifecycle() -> None:
    provider = NetworkProvider()
    collector = NetworkCollector(provider)

    first = collector.collect(1.0, WALL)
    second = collector.collect(3.0, WALL)
    assert (
        find(first, "network.interface.bytes_received_rate", "eth0").status
        == MetricStatus.WARMING_UP
    )
    assert find(second, "network.interface.bytes_received_rate", "eth0").value == 100.0
    assert (
        find(first, "network.aggregate.bytes_received_rate").status == MetricStatus.WARMING_UP
    )
    assert (
        find(second, "network.aggregate.bytes_received").status == MetricStatus.UNAVAILABLE
    )
    assert find(second, "network.aggregate.bytes_received").value is None
    assert "múltiplas interfaces" in find(
        second, "network.aggregate.bytes_received"
    ).message
    assert find(second, "network.interface.is_up", "eth1").value is False

    third = collector.collect(5.0, WALL)
    assert (
        find(third, "network.interface.bytes_received", "eth0").status == MetricStatus.UNAVAILABLE
    )
    assert (
        find(third, "network.interface.bytes_received_rate", "eth1").status
        == MetricStatus.AVAILABLE
    )
    assert (
        find(third, "network.aggregate.bytes_received_rate").status == MetricStatus.WARMING_UP
    )


def test_network_aggregate_rate_aliases_single_visible_interface_only() -> None:
    class SingleInterfaceProvider:
        def __init__(self):
            self.value = 100

        def net_io_counters(self, *, pernic, nowrap):
            assert pernic is True
            result = {
                "eth0": {
                    "bytes_recv": self.value,
                    "bytes_sent": self.value,
                    "packets_recv": 10,
                    "packets_sent": 10,
                    "errin": 0,
                    "errout": 0,
                    "dropin": 0,
                    "dropout": 0,
                }
            }
            self.value += 200
            return result

        def net_if_stats(self):
            return {"eth0": SimpleNamespace(isup=True, speed=1000)}

    collector = NetworkCollector(SingleInterfaceProvider())
    first = collector.collect(1.0, WALL)
    second = collector.collect(3.0, WALL)

    assert find(first, "network.aggregate.bytes_received").value == 100
    assert find(second, "network.aggregate.bytes_received_rate").value == 100.0
    assert find(second, "network.aggregate.bytes_received_rate").status == MetricStatus.AVAILABLE


def test_network_permission_error_is_local_to_interface_state() -> None:
    provider = NetworkProvider()
    provider.states_denied = True
    batch = NetworkCollector(provider).collect(1.0, WALL)

    assert find(batch, "network.interface.bytes_received", "eth0").status == MetricStatus.AVAILABLE
    assert find(batch, "network.interface.is_up", "eth0").status == MetricStatus.PERMISSION_DENIED
    assert find(batch, "network.aggregate.bytes_received").status == MetricStatus.AVAILABLE


class StorageProvider:
    def __init__(self):
        self.index = 0
        self.values = [
            {
                "sda": {
                    "read_bytes": 100,
                    "write_bytes": 100,
                    "read_count": 1,
                    "write_count": 1,
                    "read_time": 10,
                    "write_time": 10,
                    "busy_time": 20,
                },
                "ram0": {
                    "read_bytes": 999,
                    "write_bytes": 999,
                    "read_count": 9,
                    "write_count": 9,
                    "read_time": 9,
                    "write_time": 9,
                    "busy_time": 9,
                },
            },
            {
                "sda": {
                    "read_bytes": 300,
                    "write_bytes": 500,
                    "read_count": 5,
                    "write_count": 3,
                    "read_time": 30,
                    "write_time": 50,
                    "busy_time": 80,
                },
                "sdb": {
                    "read_bytes": 0,
                    "write_bytes": 0,
                    "read_count": 0,
                    "write_count": 0,
                    "read_time": 0,
                    "write_time": 0,
                    "busy_time": 0,
                },
            },
            {
                "sdb": {
                    "read_bytes": 20,
                    "write_bytes": 20,
                    "read_count": 2,
                    "write_count": 2,
                    "read_time": 2,
                    "write_time": 2,
                    "busy_time": 4,
                }
            },
        ]

    def disk_io_counters(self, *, perdisk, nowrap):
        value = self.values[min(self.index, len(self.values) - 1)]
        self.index += 1
        return value


def test_storage_io_calculates_per_device_rates_and_removal_states() -> None:
    collector = StorageIOCollector(StorageProvider())
    first = collector.collect(1.0, WALL)
    second = collector.collect(3.0, WALL)
    third = collector.collect(5.0, WALL)

    assert find(first, "storage.device.read_bytes_rate", "sda").status == MetricStatus.WARMING_UP
    assert find(second, "storage.device.read_bytes_rate", "sda").value == 100.0
    assert find(second, "storage.device.write_operations_rate", "sda").value == 1.0
    latency = find(second, "storage.device.read_average_latency_ms", "sda")
    assert latency.value == 5.0
    assert latency.window_seconds == 2.0
    assert find(second, "storage.device.read_bytes_rate", "sdb").status == MetricStatus.WARMING_UP
    assert find(third, "storage.device.read_bytes", "sda").status == MetricStatus.UNAVAILABLE
    assert all(sample.device_id != "ram0" for sample in first.samples)


def test_storage_capacity_deduplicates_same_source_and_does_not_publish_mount_path() -> None:
    class Provider:
        def __init__(self):
            self.paths = []

        def disk_partitions(self, *, all):
            return [
                SimpleNamespace(device="/dev/disk-test", fstype="ext4", mountpoint="/private/a"),
                SimpleNamespace(
                    device="/dev/disk-test", fstype="ext4", mountpoint="/private/a/bind"
                ),
            ]

        def disk_usage(self, path):
            self.paths.append(path)
            return SimpleNamespace(total=1000, used=400, free=600, percent=40.0)

    provider = Provider()
    batch = StorageCapacityCollector(provider).collect(1.0, WALL)

    assert len(provider.paths) == 1
    assert find(batch, "storage.volume.capacity_bytes", "volume-0").value == 1000
    assert all("/private" not in str(sample.value) for sample in batch.samples)


def test_memory_collects_ram_swap_page_faults_and_measured_delta(tmp_path: Path) -> None:
    VirtualMemory = namedtuple("VirtualMemory", "total available used percent cached shared")
    Swap = namedtuple("Swap", "total used free percent sin sout")

    class Provider:
        used = 400

        def virtual_memory(self):
            return VirtualMemory(1000, 600, self.used, 40.0, 200, 20)

        def swap_memory(self):
            return Swap(500, 0, 500, 0.0, 0, 0)

    tmp_path.joinpath("vmstat").write_text("pgfault 10\npgmajfault 1\n", encoding="ascii")
    provider = Provider()
    collector = MemoryCollector(provider, proc_root=tmp_path)
    first = collector.collect(1.0, WALL)
    provider.used = 450
    tmp_path.joinpath("vmstat").write_text("pgfault 30\npgmajfault 3\n", encoding="ascii")
    second = collector.collect(3.0, WALL)

    assert find(first, "memory.used_delta_bytes").status == MetricStatus.WARMING_UP
    assert find(second, "memory.used_delta_bytes").value == 50
    assert find(second, "memory.page_faults.per_second").value == 10.0
    assert find(second, "memory.swap.used").value == 0


def test_gpu_collector_is_optional_isolates_metric_errors_and_marks_removed_devices() -> None:
    class FakeNVML:
        count = 2
        NVML_TEMPERATURE_GPU = 0

        def __init__(self):
            self.shutdowns = 0

        def nvmlInit(self):
            pass

        def nvmlShutdown(self):
            self.shutdowns += 1

        def nvmlDeviceGetCount(self):
            return self.count

        def nvmlDeviceGetHandleByIndex(self, index):
            return index

        def nvmlDeviceGetName(self, handle):
            return f"GPU {handle}"

        def nvmlDeviceGetUtilizationRates(self, handle):
            return SimpleNamespace(gpu=20 + handle, memory=30 + handle)

        def nvmlDeviceGetMemoryInfo(self, handle):
            return SimpleNamespace(used=100 + handle, total=1000 + handle)

        def nvmlDeviceGetTemperature(self, handle, _sensor):
            if handle == 1:
                raise RuntimeError("local metric failure")
            return 50

        def nvmlDeviceGetClockInfo(self, _handle, _clock):
            return 1000

        def nvmlDeviceGetPowerUsage(self, _handle):
            return 55000

        def nvmlDeviceGetPowerManagementLimit(self, _handle):
            return 75000

    nvml = FakeNVML()
    collector = GPUCollector(lambda _name: nvml)
    collector.start()
    first = collector.collect(1.0, WALL)

    assert find(first, "gpu.utilization_percent", "nvidia-0").value == 20
    assert find(first, "gpu.temperature_celsius", "nvidia-0").value == 50
    assert find(first, "gpu.temperature_celsius", "nvidia-1").status == MetricStatus.ERROR
    nvml.count = 1
    second = collector.collect(2.0, WALL)
    assert find(second, "gpu.name", "nvidia-1").status == MetricStatus.UNAVAILABLE
    collector.shutdown()
    assert nvml.shutdowns == 1


def test_missing_gpu_package_is_reported_without_substitution() -> None:
    collector = GPUCollector(lambda _name: (_ for _ in ()).throw(ImportError("absent")))
    collector.start()
    batch = collector.collect(1.0, WALL)

    assert find(batch, "gpu.utilization_percent").value is None
    assert find(batch, "gpu.utilization_percent").status == MetricStatus.UNAVAILABLE
    assert batch.capabilities[0].status == MetricStatus.UNAVAILABLE


def test_sensor_errors_are_local_and_zero_battery_charge_is_a_real_value() -> None:
    class SensorProvider:
        def sensors_temperatures(self):
            return {"cpu": [SimpleNamespace(current=0.0, high=80.0, critical=None)]}

        def sensors_fans(self):
            raise PermissionError("detail must not escape")

        def sensors_battery(self):
            return SimpleNamespace(percent=0.0, power_plugged=False, secsleft=-2)

    provider = SensorProvider()
    sensors = SensorCollector(provider).collect(1.0, WALL)
    battery = BatteryCollector(provider).collect(1.0, WALL)

    assert find(sensors, "sensor.temperature_celsius", "cpu-0").value == 0.0
    assert find(sensors, "sensor.fan_rpm").status == MetricStatus.PERMISSION_DENIED
    assert find(battery, "battery.charge_percent").value == 0.0
    assert find(battery, "battery.time_remaining_seconds").status == MetricStatus.UNAVAILABLE


def test_process_cpu_percent_has_explicit_one_core_semantics_and_monotonic_uptime() -> None:
    class Process:
        def __init__(self):
            self.cpu_values = iter([25.0, 125.0])

        def cpu_percent(self, interval=None):
            return next(self.cpu_values)

        def memory_info(self):
            return SimpleNamespace(rss=1000, vms=5000)

        def num_threads(self):
            return 3

    class Provider:
        def Process(self):
            return Process()

    collector = ProcessCollector(Provider())
    first = collector.collect(10.0, WALL)
    second = collector.collect(12.0, WALL)

    assert find(first, "process.cpu_percent_one_core").status == MetricStatus.WARMING_UP
    assert find(second, "process.cpu_percent_one_core").value == 125.0
    assert find(second, "process.uptime_seconds").value == 2.0
    assert find(second, "process.thread_count").value == 3


def test_environment_detects_wsl_scope(monkeypatch):
    import hardware_pulse.telemetry.collectors.system as system

    monkeypatch.setattr(system.platform, "system", lambda: "Linux")
    monkeypatch.setattr(system.platform, "release", lambda: "6.6.87.2-microsoft-standard-WSL2")

    assert detect_environment().scope == TelemetryScope.WSL_GUEST


def test_environment_identifies_container_scope(monkeypatch):
    import hardware_pulse.telemetry.collectors.system as system

    monkeypatch.setattr(system.platform, "system", lambda: "Linux")
    monkeypatch.setattr(system.platform, "release", lambda: "6.8.0")
    monkeypatch.setattr(
        system.Path,
        "exists",
        lambda path: path.as_posix() == "/run/.containerenv",
    )

    def read_text(path, encoding=None, errors=None):
        if path.as_posix() == "/etc/os-release":
            return 'PRETTY_NAME="Linux test"'
        return "Linux"

    monkeypatch.setattr(system.Path, "read_text", read_text)
    environment = detect_environment()

    assert environment.containerized is True
    assert environment.scope == TelemetryScope.CONTAINER


def _two_interface_provider(names):
    class Provider:
        def __init__(self):
            self.value = 100

        def net_io_counters(self, *, pernic, nowrap):
            row = {
                "bytes_recv": self.value,
                "bytes_sent": self.value,
                "packets_recv": 10,
                "packets_sent": 10,
                "errin": 0,
                "errout": 0,
                "dropin": 0,
                "dropout": 0,
            }
            self.value += 200
            return {name: dict(row) for name in names}

        def net_if_stats(self):
            return {name: SimpleNamespace(isup=True, speed=1000) for name in names}

    return Provider()


def _sysfs(tmp_path, types):
    for name, kind in types.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "type").write_text(f"{kind}\n", encoding="ascii")
        if kind != 772:
            (tmp_path / name / "device").mkdir()
    return tmp_path


def test_network_aggregate_ignores_loopback_when_one_external_interface(tmp_path) -> None:
    root = _sysfs(tmp_path, {"lo": 772, "eth0": 1})
    collector = NetworkCollector(_two_interface_provider(["lo", "eth0"]), sys_net_root=root)
    collector.collect(1.0, WALL)
    second = collector.collect(3.0, WALL)

    rate = find(second, "network.aggregate.bytes_received_rate")
    assert rate.status == MetricStatus.AVAILABLE
    assert rate.value == 100.0


def test_network_aggregate_still_unavailable_with_two_external_interfaces(tmp_path) -> None:
    root = _sysfs(tmp_path, {"lo": 772, "eth0": 1, "wlan0": 1})
    collector = NetworkCollector(
        _two_interface_provider(["lo", "eth0", "wlan0"]), sys_net_root=root
    )
    batch = collector.collect(1.0, WALL)
    assert find(batch, "network.aggregate.bytes_received").status == MetricStatus.UNAVAILABLE


def test_network_aggregate_ignores_loopback_by_name_without_sysfs(tmp_path) -> None:
    collector = NetworkCollector(
        _two_interface_provider(["Loopback Pseudo-Interface 1", "Ethernet"]),
        sys_net_root=tmp_path / "missing",
    )
    batch = collector.collect(1.0, WALL)
    assert find(batch, "network.aggregate.bytes_received").status == MetricStatus.AVAILABLE
