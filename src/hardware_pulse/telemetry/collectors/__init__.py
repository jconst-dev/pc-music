"""Independent, platform-aware collectors used by TelemetrySampler."""

from __future__ import annotations

from hardware_pulse.config import TelemetryIntervals
from hardware_pulse.telemetry.collectors.cpu import CPUCollector
from hardware_pulse.telemetry.collectors.devices import (
    BatteryCollector,
    GPUCollector,
    SensorCollector,
)
from hardware_pulse.telemetry.collectors.memory import MemoryCollector, RamInventoryCollector
from hardware_pulse.telemetry.collectors.network import NetworkCollector
from hardware_pulse.telemetry.collectors.process import ProcessCollector
from hardware_pulse.telemetry.collectors.storage import StorageCapacityCollector, StorageIOCollector
from hardware_pulse.telemetry.collectors.system import SystemInfoCollector


def default_collectors(intervals: TelemetryIntervals):
    """Build collector instances without opening hardware or native libraries."""
    return (
        (CPUCollector(), intervals.cpu_seconds),
        (MemoryCollector(), intervals.memory_seconds),
        (NetworkCollector(), intervals.network_seconds),
        (StorageIOCollector(), intervals.storage_io_seconds),
        (GPUCollector(), intervals.gpu_seconds),
        (ProcessCollector(), intervals.process_seconds),
        (SensorCollector(), intervals.sensors_seconds),
        (BatteryCollector(), intervals.battery_seconds),
        (StorageCapacityCollector(), intervals.storage_capacity_seconds),
        (RamInventoryCollector(), None),
        (SystemInfoCollector(), None),
    )


__all__ = [
    "BatteryCollector",
    "CPUCollector",
    "GPUCollector",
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
