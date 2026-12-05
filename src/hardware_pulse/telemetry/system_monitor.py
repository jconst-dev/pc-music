"""Legacy system metrics collector with explicit optional NVML lifecycle."""

from __future__ import annotations

import importlib
import json
import logging
import os
import shutil
import subprocess
import time
from typing import Any

import psutil

logger = logging.getLogger(__name__)


def get_ram_slots() -> list[dict[str, Any]]:
    """Read Windows DIMM inventory when PowerShell is available."""
    executable = shutil.which("powershell") or shutil.which("powershell.exe")
    if executable is None:
        return []

    command = (
        "Get-CimInstance Win32_PhysicalMemory | "
        "Select-Object Capacity, DeviceLocator, Manufacturer, Speed | ConvertTo-Json"
    )
    try:
        output = subprocess.check_output(
            [executable, "-NoProfile", "-Command", command],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        data = json.loads(output)
        if isinstance(data, dict):
            return [data]
        return data if isinstance(data, list) else []
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        logger.debug("A consulta PowerShell de slots de RAM falhou.", exc_info=True)
        return []


class SystemMonitor:
    """Expose current psutil metrics and optionally initialized NVIDIA metrics."""

    def __init__(self) -> None:
        self._nvml: Any | None = None
        self._nvml_initialized = False

    def start(self) -> None:
        """Initialize NVML explicitly; absence of its package or driver is optional."""
        if self._nvml is not None or self._nvml_initialized:
            return
        try:
            nvml = importlib.import_module("pynvml")
        except ImportError:
            logger.info("NVML indisponível; métricas NVIDIA não serão coletadas.")
            return

        try:
            nvml.nvmlInit()
        except Exception:
            logger.warning(
                "Não foi possível inicializar NVML; métricas NVIDIA indisponíveis.",
                exc_info=True,
            )
            return
        self._nvml = nvml
        self._nvml_initialized = True

    def get_detailed_stats(self) -> dict[str, Any]:
        stats: dict[str, Any] = {}

        cpu_frequency = psutil.cpu_freq()
        stats["cpu"] = {
            "total_percent": psutil.cpu_percent(interval=None),
            "per_core_percent": psutil.cpu_percent(interval=None, percpu=True),
            "frequency": cpu_frequency._asdict() if cpu_frequency else None,
            "stats": psutil.cpu_stats()._asdict(),
            "count_logical": psutil.cpu_count(),
            "count_physical": psutil.cpu_count(logical=False),
            "load_avg": os.getloadavg() if hasattr(os, "getloadavg") else "N/A",
        }

        memory = psutil.virtual_memory()
        swap = psutil.swap_memory()
        stats["memory"] = {
            "virtual": memory._asdict(),
            "swap": swap._asdict(),
            "slots": get_ram_slots(),
        }

        partitions = psutil.disk_partitions()
        disk_io = psutil.disk_io_counters()
        stats["disk"] = {
            "partitions": [partition._asdict() for partition in partitions],
            "usage": {
                partition.mountpoint: psutil.disk_usage(partition.mountpoint)._asdict()
                for partition in partitions
                if "cdrom" not in partition.opts
            },
            "io_counters": disk_io._asdict() if disk_io else None,
        }

        network_io = psutil.net_io_counters()
        stats["network"] = {
            "io_counters": network_io._asdict() if network_io else None,
            "interfaces_stats": {
                name: interface._asdict() for name, interface in psutil.net_if_stats().items()
            },
            "connections_count": len(psutil.net_connections()),
        }

        if self._nvml is not None and self._nvml_initialized:
            try:
                nvml = self._nvml
                gpu_count = nvml.nvmlDeviceGetCount()
                gpus = []
                for index in range(gpu_count):
                    handle = nvml.nvmlDeviceGetHandleByIndex(index)
                    memory_info = nvml.nvmlDeviceGetMemoryInfo(handle)
                    utilization = nvml.nvmlDeviceGetUtilizationRates(handle)
                    temperature = nvml.nvmlDeviceGetTemperature(
                        handle, nvml.NVML_TEMPERATURE_GPU
                    )
                    name = nvml.nvmlDeviceGetName(handle)
                    if isinstance(name, bytes):
                        name = name.decode("utf-8", errors="replace")
                    gpus.append(
                        {
                            "index": index,
                            "name": name,
                            "memory": {
                                "total": memory_info.total,
                                "free": memory_info.free,
                                "used": memory_info.used,
                            },
                            "utilization": {
                                "gpu": utilization.gpu,
                                "memory": utilization.memory,
                            },
                            "temperature": temperature,
                        }
                    )
                stats["gpu"] = gpus
            except Exception as exc:
                stats["gpu_error"] = str(exc)

        if hasattr(psutil, "sensors_battery"):
            battery = psutil.sensors_battery()
            stats["battery"] = battery._asdict() if battery else None

        return stats

    def shutdown(self) -> None:
        if self._nvml_initialized and self._nvml is not None:
            try:
                self._nvml.nvmlShutdown()
            except Exception:
                logger.debug("Falha ao encerrar NVML.", exc_info=True)
        self._nvml = None
        self._nvml_initialized = False


def get_detailed_stats() -> dict[str, Any]:
    """Compatibility function; NVML remains disabled unless explicitly started."""
    return SystemMonitor().get_detailed_stats()


if __name__ == "__main__":
    monitor = SystemMonitor()
    monitor.start()
    logger.info("Iniciando monitoramento de hardware; Ctrl+C para encerrar.")
    try:
        while True:
            stats = monitor.get_detailed_stats()
            print(
                f"CPU: {stats['cpu']['total_percent']}% | "
                f"RAM: {stats['memory']['virtual']['percent']}%"
            )
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        monitor.shutdown()
