"""Validated, environment-backed application configuration."""

from __future__ import annotations

import json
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


@dataclass(frozen=True, slots=True)
class MusicalMappingConfig:
    """Bounded, time-based controls for the telemetry-to-music mapping layer."""

    enabled: bool = True
    update_interval_seconds: float = 0.25
    immediate_horizon_seconds: float = 0.5
    short_horizon_seconds: float = 5.0
    medium_horizon_seconds: float = 30.0
    long_horizon_seconds: float = 180.0
    immediate_feature_interval_seconds: float = 0.25
    short_feature_interval_seconds: float = 0.5
    medium_feature_interval_seconds: float = 1.0
    long_feature_interval_seconds: float = 5.0
    history_seconds: float = 300.0
    history_capacity_per_metric: int = 2048
    maximum_metric_series: int = 256
    maximum_sample_age_seconds: float = 10.0
    smoothing_seconds: float = 2.0
    recovery_seconds: float = 4.0
    normalizer_adaptation_seconds: float = 60.0
    outlier_cap: float = 0.2
    slew_per_second: float = 0.25
    dwell_seconds: float = 0.5
    deadzone: float = 0.015
    hysteresis: float = 0.02
    stale_hold_seconds: float = 5.0
    network_rate_scale_bytes_per_second: float = 10_000_000.0
    storage_rate_scale_bytes_per_second: float = 50_000_000.0
    storage_queue_scale: float = 4.0
    cpu_weight: float = 0.4
    memory_weight: float = 0.3
    gpu_weight: float = 0.3
    pressure_weight: float = 0.15
    cpu_trend_scale_percent_per_second: float = 100.0
    network_interface: str | None = None
    storage_device: str | None = None
    dimension_weights: tuple[tuple[str, float], ...] = ()
    dimension_directions: tuple[tuple[str, int], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise ConfigurationError("mapping.enabled precisa ser booleano.")
        ranges = {
            "update_interval_seconds": (0.05, 60.0),
            "immediate_horizon_seconds": (0.25, 1.0),
            "short_horizon_seconds": (2.0, 10.0),
            "medium_horizon_seconds": (15.0, 60.0),
            "long_horizon_seconds": (60.0, 300.0),
            "immediate_feature_interval_seconds": (0.05, 60.0),
            "short_feature_interval_seconds": (0.05, 60.0),
            "medium_feature_interval_seconds": (0.05, 60.0),
            "long_feature_interval_seconds": (0.05, 60.0),
            "history_seconds": (1.0, 3600.0),
            "maximum_sample_age_seconds": (0.1, 3600.0),
            "smoothing_seconds": (0.0, 600.0),
            "recovery_seconds": (0.0, 600.0),
            "normalizer_adaptation_seconds": (1.0, 3600.0),
            "outlier_cap": (0.05, 1.0),
            "slew_per_second": (0.0, 10.0),
            "dwell_seconds": (0.0, 60.0),
            "deadzone": (0.0, 0.5),
            "hysteresis": (0.0, 0.5),
            "stale_hold_seconds": (0.0, 300.0),
            "network_rate_scale_bytes_per_second": (1.0, 1e15),
            "storage_rate_scale_bytes_per_second": (1.0, 1e15),
            "storage_queue_scale": (0.01, 1e9),
            "cpu_weight": (0.0, 10.0),
            "memory_weight": (0.0, 10.0),
            "gpu_weight": (0.0, 10.0),
            "pressure_weight": (0.0, 10.0),
            "cpu_trend_scale_percent_per_second": (1.0, 1000.0),
        }
        for name, (minimum, maximum) in ranges.items():
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not minimum <= value <= maximum
            ):
                raise ConfigurationError(
                    f"mapping.{name} deve estar entre {minimum:g} e {maximum:g}."
                )
        if not (
            self.immediate_horizon_seconds
            <= self.short_horizon_seconds
            <= self.medium_horizon_seconds
            <= self.long_horizon_seconds
            <= self.history_seconds
        ):
            raise ConfigurationError(
                "Os horizontes musicais devem ser ordenados e caber no histórico."
            )
        if (
            isinstance(self.history_capacity_per_metric, bool)
            or not isinstance(self.history_capacity_per_metric, int)
            or not 2 <= self.history_capacity_per_metric <= 100_000
        ):
            raise ConfigurationError("history_capacity_per_metric deve estar entre 2 e 100000.")
        if (
            isinstance(self.maximum_metric_series, bool)
            or not isinstance(self.maximum_metric_series, int)
            or not 1 <= self.maximum_metric_series <= 100_000
        ):
            raise ConfigurationError("maximum_metric_series deve estar entre 1 e 100000.")
        for name in ("network_interface", "storage_device"):
            value = getattr(self, name)
            if value is not None:
                if not isinstance(value, str) or not value.strip():
                    raise ConfigurationError(f"{name} precisa ser texto não vazio ou None.")
                object.__setattr__(self, name, value.strip())
        allowed_dimensions = {
            "energy",
            "tension",
            "rhythmic_density",
            "melodic_activity",
            "harmonic_complexity",
            "texture_density",
            "brightness",
            "dynamics",
            "syncopation",
            "stability",
            "novelty",
            "transition_pressure",
        }
        for name, allowed_values in (
            ("dimension_weights", None),
            ("dimension_directions", {-1, 1}),
        ):
            overrides = getattr(self, name)
            if not isinstance(overrides, tuple):
                raise ConfigurationError(f"{name} precisa ser uma tupla imutável de regras.")
            seen = set()
            normalized = []
            for item in overrides:
                if not isinstance(item, tuple) or len(item) != 2:
                    raise ConfigurationError(f"Entrada inválida em {name}.")
                key, value = item
                if not isinstance(key, str) or ":" not in key:
                    raise ConfigurationError(f"{name} usa chaves '<dimensão>:<nome_da_métrica>'.")
                dimension, metric_name = key.split(":", 1)
                if dimension not in allowed_dimensions or not metric_name.strip() or key in seen:
                    raise ConfigurationError(f"Regra duplicada ou desconhecida em {name}: {key}.")
                if name == "dimension_weights":
                    if (
                        isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or not math.isfinite(value)
                        or not 0.0 <= value <= 10.0
                    ):
                        raise ConfigurationError("Pesos por dimensão devem estar entre 0 e 10.")
                    value = float(value)
                elif (
                    isinstance(value, bool)
                    or not isinstance(value, int)
                    or value not in allowed_values
                ):
                    raise ConfigurationError("Direção por dimensão deve ser -1 ou 1.")
                seen.add(key)
                normalized.append((key, value))
            object.__setattr__(self, name, tuple(sorted(normalized)))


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
    musical_mapping: MusicalMappingConfig = MusicalMappingConfig()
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
        if not isinstance(self.musical_mapping, MusicalMappingConfig):
            raise ConfigurationError("musical_mapping precisa ser MusicalMappingConfig.")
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
                    values.get("PC_MUSIC_MAPPING_NETWORK_INTERFACE")
                    or values.get("PC_MUSIC_TELEMETRY_NETWORK_AGGREGATE_INTERFACE")
                    or ""
                ).strip()
                or None,
            )
            mapping_defaults = MusicalMappingConfig()
            weight_overrides = _parse_mapping_overrides(
                values.get("PC_MUSIC_MAPPING_DIMENSION_WEIGHTS", ""),
                "PC_MUSIC_MAPPING_DIMENSION_WEIGHTS",
            )
            direction_overrides = _parse_mapping_overrides(
                values.get("PC_MUSIC_MAPPING_DIMENSION_DIRECTIONS", ""),
                "PC_MUSIC_MAPPING_DIMENSION_DIRECTIONS",
            )
            mapping_values: dict[str, object] = {
                "enabled": _parse_bool(
                    values.get("PC_MUSIC_MAPPING_ENABLED", "true"),
                    "PC_MUSIC_MAPPING_ENABLED",
                ),
                "history_capacity_per_metric": int(
                    values.get(
                        "PC_MUSIC_MAPPING_HISTORY_CAPACITY",
                        str(mapping_defaults.history_capacity_per_metric),
                    )
                ),
                "maximum_metric_series": int(
                    values.get(
                        "PC_MUSIC_MAPPING_MAXIMUM_METRIC_SERIES",
                        str(mapping_defaults.maximum_metric_series),
                    )
                ),
                "network_interface": (
                    values.get("PC_MUSIC_MAPPING_NETWORK_INTERFACE") or ""
                ).strip()
                or telemetry_platform.network_aggregate_interface,
                "storage_device": (values.get("PC_MUSIC_MAPPING_STORAGE_DEVICE") or "").strip()
                or None,
                "dimension_weights": weight_overrides,
                "dimension_directions": direction_overrides,
            }
            mapping_env_names = {
                "update_interval_seconds": "UPDATE_INTERVAL",
                "immediate_horizon_seconds": "IMMEDIATE_HORIZON",
                "short_horizon_seconds": "SHORT_HORIZON",
                "medium_horizon_seconds": "MEDIUM_HORIZON",
                "long_horizon_seconds": "LONG_HORIZON",
                "immediate_feature_interval_seconds": "IMMEDIATE_FEATURE_INTERVAL",
                "short_feature_interval_seconds": "SHORT_FEATURE_INTERVAL",
                "medium_feature_interval_seconds": "MEDIUM_FEATURE_INTERVAL",
                "long_feature_interval_seconds": "LONG_FEATURE_INTERVAL",
                "history_seconds": "HISTORY_SECONDS",
                "maximum_sample_age_seconds": "MAXIMUM_SAMPLE_AGE",
                "smoothing_seconds": "SMOOTHING_SECONDS",
                "recovery_seconds": "RECOVERY_SECONDS",
                "normalizer_adaptation_seconds": "NORMALIZER_ADAPTATION_SECONDS",
                "outlier_cap": "OUTLIER_CAP",
                "slew_per_second": "SLEW_PER_SECOND",
                "dwell_seconds": "DWELL_SECONDS",
                "deadzone": "DEADZONE",
                "hysteresis": "HYSTERESIS",
                "stale_hold_seconds": "STALE_HOLD_SECONDS",
                "network_rate_scale_bytes_per_second": "NETWORK_RATE_SCALE",
                "storage_rate_scale_bytes_per_second": "STORAGE_RATE_SCALE",
                "storage_queue_scale": "STORAGE_QUEUE_SCALE",
                "cpu_weight": "CPU_WEIGHT",
                "memory_weight": "MEMORY_WEIGHT",
                "gpu_weight": "GPU_WEIGHT",
                "pressure_weight": "PRESSURE_WEIGHT",
                "cpu_trend_scale_percent_per_second": "CPU_TREND_SCALE",
            }
            mapping_values.update(
                {
                    attribute: float(
                        values.get(
                            f"PC_MUSIC_MAPPING_{suffix}",
                            str(getattr(mapping_defaults, attribute)),
                        )
                    )
                    for attribute, suffix in mapping_env_names.items()
                }
            )
            musical_mapping = MusicalMappingConfig(**mapping_values)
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
            musical_mapping=musical_mapping,
            logging_level=values.get("PC_MUSIC_LOG_LEVEL", "INFO").strip().upper(),
            music=MusicConfig(bpm=bpm),
            resource_root=root,
        )


def _parse_mapping_overrides(value: str, name: str) -> tuple[tuple[str, object], ...]:
    if not value.strip():
        return ()
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"{name} deve conter um objeto JSON.") from exc
    if not isinstance(parsed, dict):
        raise ConfigurationError(f"{name} deve conter um objeto JSON.")
    return tuple(parsed.items())


def _parse_bool(value: str, name: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"{name} precisa ser true/false, yes/no, on/off ou 1/0.")
