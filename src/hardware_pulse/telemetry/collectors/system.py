"""Execution environment inventory, including explicit WSL guest detection."""

from __future__ import annotations

import platform
from datetime import datetime
from pathlib import Path

from hardware_pulse.telemetry.collectors.base import BaseCollector, CollectorBatch
from hardware_pulse.telemetry.models import (
    CollectorCapability,
    EnvironmentInfo,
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

    def __init__(self) -> None:
        super().__init__(interval_seconds=3600.0)

    def collect(self, now: float, wall_time: datetime) -> CollectorBatch:
        env = self.environment
        samples = (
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
        )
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
        return CollectorBatch(samples, capabilities)
