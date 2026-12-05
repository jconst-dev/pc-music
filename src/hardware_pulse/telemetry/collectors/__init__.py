"""Independent, platform-aware collectors used by TelemetrySampler."""

from __future__ import annotations

from hardware_pulse.config import TelemetryIntervals, TelemetryPlatformOptions
from hardware_pulse.telemetry.collectors.cpu import CPUCollector
from hardware_pulse.telemetry.collectors.devices import (
    BatteryCollector,
    GPUCollector,
    SensorCollector,
)
from hardware_pulse.telemetry.collectors.linux_advanced import (
    LinuxDiskstatsCollector,
    LinuxPerfCollector,
    LinuxPressureCollector,
)
from hardware_pulse.telemetry.collectors.memory import MemoryCollector, RamInventoryCollector
from hardware_pulse.telemetry.collectors.network import NetworkCollector
from hardware_pulse.telemetry.collectors.process import ProcessCollector
from hardware_pulse.telemetry.collectors.storage import StorageCapacityCollector, StorageIOCollector
from hardware_pulse.telemetry.collectors.system import SystemInfoCollector


def default_collectors(
    intervals: TelemetryIntervals,
    platform_options: TelemetryPlatformOptions | None = None,
):
    """Build collector instances without opening hardware or native libraries."""
    options = platform_options or TelemetryPlatformOptions()
    return (
        (CPUCollector(), intervals.cpu_seconds),
        (MemoryCollector(), intervals.memory_seconds),
        (
            NetworkCollector(aggregate_interface=options.network_aggregate_interface),
            intervals.network_seconds,
        ),
        (StorageIOCollector(), intervals.storage_io_seconds),
        (GPUCollector(), intervals.gpu_seconds),
        (ProcessCollector(), intervals.process_seconds),
        (SensorCollector(), intervals.sensors_seconds),
        (BatteryCollector(), intervals.battery_seconds),
        (StorageCapacityCollector(), intervals.storage_capacity_seconds),
        (RamInventoryCollector(), None),
        (SystemInfoCollector(), None),
        (
            LinuxPressureCollector(
                interval_seconds=options.linux_pressure_seconds,
                enabled=options.linux_pressure_enabled,
            ),
            options.linux_pressure_seconds if options.linux_pressure_enabled else None,
        ),
        (
            LinuxDiskstatsCollector(
                interval_seconds=options.linux_diskstats_seconds,
                enabled=options.linux_diskstats_enabled,
            ),
            options.linux_diskstats_seconds if options.linux_diskstats_enabled else None,
        ),
        (
            LinuxPerfCollector(
                enabled=options.linux_perf_enabled,
                interval_seconds=options.linux_perf_seconds,
            ),
            options.linux_perf_seconds if options.linux_perf_enabled else None,
        ),
    )


__all__ = [
    "BatteryCollector",
    "CPUCollector",
    "GPUCollector",
    "LinuxDiskstatsCollector",
    "LinuxPerfCollector",
    "LinuxPressureCollector",
    "MemoryCollector",
    "NetworkCollector",
    "ProcessCollector",
    "RamInventoryCollector",
    "SensorCollector",
    "StorageCapacityCollector",
    "StorageIOCollector",
    "SystemInfoCollector",
    "default_collectors",
]
