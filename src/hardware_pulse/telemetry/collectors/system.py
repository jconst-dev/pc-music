"""Execution environment inventory, including explicit WSL guest detection."""

from __future__ import annotations

import platform
import re
from datetime import datetime
from pathlib import Path

from hardware_pulse.telemetry.collectors.base import BaseCollector, CollectorBatch
from hardware_pulse.telemetry.models import (
    CollectorCapability,
    EnvironmentInfo,
    MeasurementScope,
    MetricKind,
    MetricStatus,
    TelemetryScope,
)


def detect_environment() -> EnvironmentInfo:
    system = platform.system()
    release = platform.release()
    proc_version = ""
    try:
        proc_version = Path("/proc/version").read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    is_wsl = "microsoft" in release.lower() or "microsoft" in proc_version.lower()
    container_markers = Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()
    try:
        proc_cgroup = Path("/proc/1/cgroup").read_text(encoding="utf-8", errors="replace")
    except OSError:
        proc_cgroup = ""
    cgroup_markers = ("docker", "containerd", "kubepods", "lxc")
    containerized = container_markers or any(
        marker in proc_cgroup.lower() for marker in cgroup_markers
    )
    if is_wsl:
        scope = TelemetryScope.WSL_GUEST
    elif containerized:
        scope = TelemetryScope.CONTAINER
    elif system in {"Windows", "Linux", "Darwin"}:
        scope = TelemetryScope.HOST_NATIVE
    else:
        scope = TelemetryScope.OTHER_ENVIRONMENT

    os_name = system
    if system == "Linux":
        try:
            for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
                if line.startswith("PRETTY_NAME="):
                    os_name = line.partition("=")[2].strip().strip('"')
                    break
        except OSError:
            pass
    return EnvironmentInfo(
        os_name=os_name,
        os_release=release,
        architecture=platform.machine(),
        python_version=platform.python_version(),
        scope=scope,
        containerized=containerized,
    )


class SystemInfoCollector(BaseCollector):
    name = "system"
    source = "platform"

    def __init__(
        self,
        *,
        proc_cpuinfo: Path = Path("/proc/cpuinfo"),
        drm_root: Path = Path("/sys/class/drm"),
    ) -> None:
        super().__init__(interval_seconds=3600.0)
        self.proc_cpuinfo = Path(proc_cpuinfo)
        self.drm_root = Path(drm_root)

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        env = self.environment
        samples = [
            self.metric(
                "system.os.name",
                env.os_name,
                "text",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            ),
            self.metric(
                "system.os.release",
                env.os_release,
                "text",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            ),
            self.metric(
                "system.architecture",
                env.architecture,
                "text",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            ),
            self.metric(
                "system.python.version",
                env.python_version,
                "text",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            ),
            self.metric(
                "system.scope",
                env.scope.value,
                "scope",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            ),
            self.metric(
                "system.containerized",
                env.containerized,
                "boolean",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE,
                now,
                wall_time,
            ),
        ]
        samples.extend(self._linux_cpu_inventory(now, wall_time))
        samples.extend(self._linux_gpu_inventory(now, wall_time))
        capabilities = (
            self.capability(MetricStatus.AVAILABLE),
            CollectorCapability(
                collector="gpu_amd",
                status=MetricStatus.UNSUPPORTED,
                source="not_implemented",
                scope=self.scope,
                message="Coletor AMD ainda não foi implementado.",
            ),
            CollectorCapability(
                collector="gpu_intel",
                status=MetricStatus.UNSUPPORTED,
                source="not_implemented",
                scope=self.scope,
                message="Coletor Intel ainda não foi implementado.",
            ),
        )
        return CollectorBatch(tuple(samples), capabilities)

    def _linux_cpu_inventory(self, now: float, wall_time: datetime):
        field_names = {
            "vendor_id": "system.cpu.vendor_id",
            "model name": "system.cpu.model",
            "cpu family": "system.cpu.family",
        }
        values = {}
        status = MetricStatus.UNAVAILABLE
        message = "Identificação de CPU não exposta pelo guest."
        if platform.system() == "Linux":
            try:
                for line in self.proc_cpuinfo.read_text(encoding="utf-8").splitlines():
                    key, separator, value = line.partition(":")
                    if separator and key.strip() in field_names:
                        values.setdefault(key.strip(), value.strip())
                status = MetricStatus.AVAILABLE if values else MetricStatus.UNAVAILABLE
                message = None if values else "Campos de identificação ausentes em /proc/cpuinfo."
            except PermissionError:
                status, message = MetricStatus.PERMISSION_DENIED, "Leitura de /proc/cpuinfo negada."
            except OSError:
                status, message = MetricStatus.UNAVAILABLE, "Identificação de CPU não acessível."
        else:
            status, message = (
                MetricStatus.UNSUPPORTED,
                "Esta fonte de identificação é específica do Linux.",
            )

        return [
            self.metric(
                metric_name,
                values.get(field),
                "identifier" if field != "model name" else "text",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE if field in values else status,
                now,
                wall_time,
                source="linux.proc_cpuinfo",
                measurement_scope=MeasurementScope.SYSTEM,
                message=None if field in values else message,
            )
            for field, metric_name in field_names.items()
        ]

    def _linux_gpu_inventory(self, now: float, wall_time: datetime):
        if platform.system() != "Linux":
            status = MetricStatus.UNSUPPORTED
            message = "Inventário DRM via sysfs é específico do Linux."
            return [
                self.metric(
                    "system.gpu.visible_count",
                    None,
                    "devices",
                    MetricKind.INVENTORY,
                    status,
                    now,
                    wall_time,
                    source="linux.sysfs.drm",
                    measurement_scope=MeasurementScope.SYSTEM,
                    message=message,
                ),
                self.metric(
                    "system.gpu.vendor",
                    None,
                    "text",
                    MetricKind.INVENTORY,
                    status,
                    now,
                    wall_time,
                    source="linux.sysfs.drm",
                    measurement_scope=MeasurementScope.DEVICE,
                    message=message,
                ),
            ]

        cards = []
        try:
            candidates = self.drm_root.iterdir()
            for candidate in candidates:
                if re.fullmatch(r"card\d+", candidate.name):
                    try:
                        device_class = (
                            (candidate / "device" / "class").read_text(encoding="ascii").strip()
                        )
                        if device_class.lower().startswith("0x03"):
                            cards.append(candidate)
                    except OSError:
                        continue
        except FileNotFoundError:
            cards = []
        except PermissionError:
            return [
                self.metric(
                    "system.gpu.visible_count",
                    None,
                    "devices",
                    MetricKind.INVENTORY,
                    MetricStatus.PERMISSION_DENIED,
                    now,
                    wall_time,
                    source="linux.sysfs.drm",
                    measurement_scope=MeasurementScope.SYSTEM,
                    message="Leitura de inventário DRM negada.",
                ),
                self.metric(
                    "system.gpu.vendor",
                    None,
                    "text",
                    MetricKind.INVENTORY,
                    MetricStatus.PERMISSION_DENIED,
                    now,
                    wall_time,
                    source="linux.sysfs.drm",
                    measurement_scope=MeasurementScope.DEVICE,
                    message="Leitura de inventário DRM negada.",
                ),
            ]
        except OSError:
            cards = []

        samples = [
            self.metric(
                "system.gpu.visible_count",
                len(cards) if cards else None,
                "devices",
                MetricKind.INVENTORY,
                MetricStatus.AVAILABLE if cards else MetricStatus.UNAVAILABLE,
                now,
                wall_time,
                source="linux.sysfs.drm",
                measurement_scope=MeasurementScope.SYSTEM,
                message=(
                    None
                    if cards
                    else "Nenhum dispositivo DRM visível; isso não prova ausência no host."
                ),
            )
        ]
        if not cards:
            samples.append(
                self.metric(
                    "system.gpu.vendor",
                    None,
                    "text",
                    MetricKind.INVENTORY,
                    MetricStatus.UNAVAILABLE,
                    now,
                    wall_time,
                    source="linux.sysfs.drm",
                    measurement_scope=MeasurementScope.DEVICE,
                    message="Nenhum fabricante DRM está visível neste guest.",
                )
            )
            return samples
        for index, card in enumerate(sorted(cards, key=lambda item: item.name)):
            try:
                raw_vendor = (card / "device" / "vendor").read_text(encoding="ascii").strip()
            except OSError:
                vendor = None
                status = MetricStatus.UNAVAILABLE
                vendor_message = "Fabricante não reportado pelo sysfs."
            else:
                vendor_ids = {"0x1002": "AMD", "0x8086": "Intel", "0x10de": "NVIDIA"}
                vendor = vendor_ids.get(raw_vendor.lower(), raw_vendor)
                status = MetricStatus.AVAILABLE
                vendor_message = None
            samples.append(
                self.metric(
                    "system.gpu.vendor",
                    vendor,
                    "text",
                    MetricKind.INVENTORY,
                    status,
                    now,
                    wall_time,
                    device_id=f"gpu-{index}",
                    source="linux.sysfs.drm",
                    measurement_scope=MeasurementScope.DEVICE,
                    message=vendor_message,
                )
            )
        return samples
