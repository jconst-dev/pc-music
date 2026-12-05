"""Validated, environment-backed application configuration."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


class ConfigurationError(ValueError):
    """Raised when an application setting is missing or invalid."""


@dataclass(frozen=True, slots=True)
class TelemetryIntervals:
    cpu_seconds: float = 0.25
    memory_seconds: float = 0.5
    network_seconds: float = 0.25
    storage_io_seconds: float = 0.25
    gpu_seconds: float = 0.5
    process_seconds: float = 1.0
    sensors_seconds: float = 2.0
    battery_seconds: float = 5.0
    storage_capacity_seconds: float = 30.0

    def __post_init__(self) -> None:
        for name, value in self.as_dict().items():
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0.05 <= value <= 3600
            ):
                message = f"Intervalo de telemetria {name} deve estar entre 0.05 e 3600 s."
                raise ConfigurationError(message)

    def as_dict(self) -> dict[str, float]:
        return {
            "cpu": self.cpu_seconds,
            "memory": self.memory_seconds,
            "network": self.network_seconds,
            "storage_io": self.storage_io_seconds,
            "gpu": self.gpu_seconds,
            "process": self.process_seconds,
            "sensors": self.sensors_seconds,
            "battery": self.battery_seconds,
            "storage_capacity": self.storage_capacity_seconds,
        }


@dataclass(frozen=True, slots=True)
class TelemetryPlatformOptions:
    """Optional sources whose availability and overhead depend on the platform."""

    linux_pressure_enabled: bool = True
    linux_pressure_seconds: float = 2.0
    linux_diskstats_enabled: bool = True
    linux_diskstats_seconds: float = 1.0
    linux_perf_enabled: bool = False
    linux_perf_seconds: float = 1.0
    network_aggregate_interface: str | None = None

    def __post_init__(self) -> None:
        for name in (
            "linux_pressure_enabled",
            "linux_diskstats_enabled",
            "linux_perf_enabled",
        ):
            if not isinstance(getattr(self, name), bool):
                raise ConfigurationError(f"{name} precisa ser booleano.")
        for name in (
            "linux_pressure_seconds",
            "linux_diskstats_seconds",
            "linux_perf_seconds",
        ):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0.1 <= value <= 3600
            ):
                raise ConfigurationError(f"{name} deve estar entre 0.1 e 3600 s.")
        selected_interface = self.network_aggregate_interface
        if selected_interface is not None and (
            not isinstance(selected_interface, str) or not selected_interface.strip()
        ):
            raise ConfigurationError("A interface agregada precisa ser texto não vazio ou None.")
        if selected_interface is not None:
            object.__setattr__(self, "network_aggregate_interface", selected_interface.strip())


def _resolve_path(value: str | Path | None, root: Path) -> Path | None:
    if value is None or str(value).strip() == "":
        return None
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    return candidate.resolve()


@dataclass(frozen=True, slots=True)
class MusicConfig:
    bpm: int = 80

    def __post_init__(self) -> None:
        if not 1 <= self.bpm <= 300:
            raise ConfigurationError("PC_MUSIC_BPM deve estar entre 1 e 300.")


@dataclass(frozen=True, slots=True)
class AppConfig:
    host: str = "127.0.0.1"
    port: int = 8321
    soundfont_path: Path | None = None
    native_library_path: Path | None = None
    audio_device: str | None = None
    audio_driver: str | None = None
    sample_rate: int = 44100
    buffer_size: int = 512
    telemetry_interval_seconds: float = 1.0
    telemetry_intervals: TelemetryIntervals = TelemetryIntervals()
    telemetry_platform: TelemetryPlatformOptions = TelemetryPlatformOptions()
    logging_level: str = "INFO"
    music: MusicConfig = MusicConfig()
    resource_root: Path = Path(__file__).resolve().parent

    def __post_init__(self) -> None:
        if not self.host.strip():
            raise ConfigurationError("PC_MUSIC_HOST não pode ser vazio.")
        if not 1 <= self.port <= 65535:
            raise ConfigurationError("PC_MUSIC_PORT deve estar entre 1 e 65535.")
        if not 8000 <= self.sample_rate <= 192000:
            raise ConfigurationError("PC_MUSIC_SAMPLE_RATE deve estar entre 8000 e 192000 Hz.")
        if not 64 <= self.buffer_size <= 8192:
            raise ConfigurationError("PC_MUSIC_BUFFER_SIZE deve estar entre 64 e 8192 frames.")
        if (
            isinstance(self.telemetry_interval_seconds, bool)
            or not isinstance(self.telemetry_interval_seconds, (int, float))
            or not math.isfinite(self.telemetry_interval_seconds)
            or not 0.05 <= self.telemetry_interval_seconds <= 60
        ):
            raise ConfigurationError("PC_MUSIC_TELEMETRY_INTERVAL deve estar entre 0.05 e 60 s.")
        if not isinstance(self.telemetry_intervals, TelemetryIntervals):
            raise ConfigurationError("telemetry_intervals precisa ser TelemetryIntervals.")
        if not isinstance(self.telemetry_platform, TelemetryPlatformOptions):
            raise ConfigurationError("telemetry_platform precisa ser TelemetryPlatformOptions.")
        allowed_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if self.logging_level.upper() not in allowed_levels:
            message = "PC_MUSIC_LOG_LEVEL deve ser DEBUG, INFO, WARNING, ERROR ou CRITICAL."
            raise ConfigurationError(message)
        object.__setattr__(self, "logging_level", self.logging_level.upper())
        if self.soundfont_path is not None and not self.soundfont_path.is_file():
            raise ConfigurationError(f"SoundFont não encontrado: {self.soundfont_path}")
        if self.native_library_path is not None and not self.native_library_path.is_dir():
            raise ConfigurationError(
                f"O diretório de bibliotecas nativas não existe: {self.native_library_path}"
            )

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        package_dir: Path | None = None,
    ) -> AppConfig:
        """Load `PC_MUSIC_*` settings; relative paths never use the process CWD."""
        values = os.environ if environ is None else environ
        package_root = (package_dir or Path(__file__).resolve().parent).expanduser().resolve()
        resource_root_setting = _resolve_path(values.get("PC_MUSIC_RESOURCE_ROOT"), package_root)
        root = resource_root_setting or package_root
        if not root.is_dir():
            raise ConfigurationError(f"Diretório de recursos não encontrado: {root}")

        try:
            port = int(values.get("PC_MUSIC_PORT", "8321"))
            sample_rate = int(values.get("PC_MUSIC_SAMPLE_RATE", "44100"))
            buffer_size = int(values.get("PC_MUSIC_BUFFER_SIZE", "512"))
            telemetry_interval = float(values.get("PC_MUSIC_TELEMETRY_INTERVAL", "1.0"))
            bpm = int(values.get("PC_MUSIC_BPM", "80"))
            telemetry_names = {
                "cpu_seconds": "CPU",
                "memory_seconds": "MEMORY",
                "network_seconds": "NETWORK",
                "storage_io_seconds": "STORAGE_IO",
                "gpu_seconds": "GPU",
                "process_seconds": "PROCESS",
                "sensors_seconds": "SENSORS",
                "battery_seconds": "BATTERY",
                "storage_capacity_seconds": "STORAGE_CAPACITY",
            }
            legacy_telemetry = values.get("PC_MUSIC_TELEMETRY_INTERVAL")
            telemetry_intervals = TelemetryIntervals(
                **{
                    attribute: float(
                        values.get(
                            f"PC_MUSIC_TELEMETRY_{suffix}_INTERVAL",
                            legacy_telemetry
                            if legacy_telemetry is not None
                            else str(getattr(TelemetryIntervals(), attribute)),
                        )
                    )
                    for attribute, suffix in telemetry_names.items()
                }
            )
            telemetry_platform = TelemetryPlatformOptions(
                linux_pressure_enabled=_parse_bool(
                    values.get("PC_MUSIC_TELEMETRY_LINUX_PRESSURE_ENABLED", "true"),
                    "PC_MUSIC_TELEMETRY_LINUX_PRESSURE_ENABLED",
                ),
                linux_pressure_seconds=float(
                    values.get("PC_MUSIC_TELEMETRY_LINUX_PRESSURE_INTERVAL", "2.0")
                ),
                linux_diskstats_enabled=_parse_bool(
                    values.get("PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_ENABLED", "true"),
                    "PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_ENABLED",
                ),
                linux_diskstats_seconds=float(
                    values.get("PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_INTERVAL", "1.0")
                ),
                linux_perf_enabled=_parse_bool(
                    values.get("PC_MUSIC_TELEMETRY_LINUX_PERF_ENABLED", "false"),
                    "PC_MUSIC_TELEMETRY_LINUX_PERF_ENABLED",
                ),
                linux_perf_seconds=float(
                    values.get("PC_MUSIC_TELEMETRY_LINUX_PERF_INTERVAL", "1.0")
                ),
                network_aggregate_interface=(
                    values.get("PC_MUSIC_TELEMETRY_NETWORK_AGGREGATE_INTERFACE") or ""
                ).strip()
                or None,
            )
        except ValueError as exc:
            raise ConfigurationError(f"Configuração numérica inválida: {exc}") from exc

        return cls(
            host=values.get("PC_MUSIC_HOST", "127.0.0.1").strip(),
            port=port,
            soundfont_path=_resolve_path(values.get("PC_MUSIC_SOUNDFONT"), root),
            native_library_path=_resolve_path(values.get("PC_MUSIC_NATIVE_LIBRARY_DIR"), root),
            audio_device=(values.get("PC_MUSIC_AUDIO_DEVICE") or "").strip() or None,
            audio_driver=(values.get("PC_MUSIC_AUDIO_DRIVER") or "").strip() or None,
            sample_rate=sample_rate,
            buffer_size=buffer_size,
            telemetry_interval_seconds=telemetry_interval,
            telemetry_intervals=telemetry_intervals,
            telemetry_platform=telemetry_platform,
            logging_level=values.get("PC_MUSIC_LOG_LEVEL", "INFO").strip().upper(),
            music=MusicConfig(bpm=bpm),
            resource_root=root,
        )


def _parse_bool(value: str, name: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"{name} precisa ser true/false, yes/no, on/off ou 1/0.")
