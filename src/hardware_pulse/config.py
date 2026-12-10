"""Validated, environment-backed application configuration."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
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
class CompositionConfig:
    """Explicit composer selection and bounded autonomous-planning controls."""

    mode: str = "legacy"
    seed: int = 0
    key: str = "C"
    scale: str = "major"
    phrase_measures: int = 4
    candidates_per_decision: int = 8
    operation_budget: int = 1024
    planning_buffer_phrases: int = 2
    maximum_dimension_age_seconds: float = 10.0
    minimum_confidence: float = 0.2
    minimum_quality: float = 0.2
    memory_event_capacity: int = 128
    memory_phrase_capacity: int = 8
    memory_motif_capacity: int = 8
    maximum_voicings: int = 4
    evaluation_weights: tuple[tuple[str, float], ...] = ()

    def __post_init__(self) -> None:
        if self.mode not in {"legacy", "autonomous"}:
            raise ConfigurationError("PC_MUSIC_COMPOSER_MODE deve ser legacy ou autonomous.")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise ConfigurationError("PC_MUSIC_COMPOSER_SEED deve ser inteiro.")
        if not isinstance(self.key, str) or not self.key.strip():
            raise ConfigurationError("A tonalidade inicial deve ser texto não vazio.")
        object.__setattr__(self, "key", self.key.strip())
        allowed_scales = {
            "major",
            "natural_minor",
            "harmonic_minor",
            "melodic_minor",
            "dorian",
            "phrygian",
            "lydian",
            "mixolydian",
            "locrian",
        }
        if self.scale not in allowed_scales:
            raise ConfigurationError("PC_MUSIC_COMPOSER_SCALE não é um modo tonal suportado.")
        integer_ranges = {
            "phrase_measures": (2, 8),
            "candidates_per_decision": (1, 16),
            "operation_budget": (64, 100_000),
            "planning_buffer_phrases": (2, 3),
            "memory_event_capacity": (16, 4096),
            "memory_phrase_capacity": (1, 128),
            "memory_motif_capacity": (1, 128),
            "maximum_voicings": (1, 16),
        }
        for name, (minimum, maximum) in integer_ranges.items():
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not minimum <= value <= maximum
            ):
                raise ConfigurationError(
                    f"composition.{name} deve estar entre {minimum} e {maximum}."
                )
        if (
            isinstance(self.maximum_dimension_age_seconds, bool)
            or not isinstance(self.maximum_dimension_age_seconds, (int, float))
            or not math.isfinite(self.maximum_dimension_age_seconds)
            or not 0.1 <= self.maximum_dimension_age_seconds <= 3600
        ):
            raise ConfigurationError("A idade máxima da dimensão deve estar entre 0.1 e 3600 s.")
        for name in ("minimum_confidence", "minimum_quality"):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0.0 <= value <= 1.0
            ):
                raise ConfigurationError(f"composition.{name} deve estar entre 0 e 1.")
        allowed_weight_names = {
            "coerência_harmônica",
            "continuidade_musical",
            "adequação_telemetria",
            "identidade_motívica",
            "desenvolvimento",
            "variedade",
        }
        if not isinstance(self.evaluation_weights, tuple):
            raise ConfigurationError("evaluation_weights precisa ser uma tupla imutável.")
        seen_weights: set[str] = set()
        normalized_weights = []
        for item in self.evaluation_weights:
            if not isinstance(item, tuple) or len(item) != 2:
                raise ConfigurationError("evaluation_weights requer pares nome/peso.")
            name, value = item
            if (
                name not in allowed_weight_names
                or name in seen_weights
                or isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0 <= value <= 10
            ):
                raise ConfigurationError("Peso de avaliação desconhecido, duplicado ou inválido.")
            seen_weights.add(name)
            normalized_weights.append((name, float(value)))
        object.__setattr__(self, "evaluation_weights", tuple(sorted(normalized_weights)))


@dataclass(frozen=True, slots=True)
class OrchestrationConfig:
    """Bounded opt-in controls for the advanced instrumental layer."""

    enabled: bool = False
    maximum_active_instruments: int = 5
    maximum_polyphony: int = 24
    minimum_dwell_phrases: int = 2
    hysteresis: float = 0.18
    minimum_confidence: float = 0.2
    minimum_quality: float = 0.2
    maximum_dimension_age_seconds: float = 10.0
    allowed_families: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise ConfigurationError("orchestration.enabled precisa ser booleano.")
        integer_ranges = {
            "maximum_active_instruments": (1, 12),
            "maximum_polyphony": (1, 128),
            "minimum_dwell_phrases": (1, 32),
        }
        for name, (minimum, maximum) in integer_ranges.items():
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not minimum <= value <= maximum
            ):
                raise ConfigurationError(
                    f"orchestration.{name} deve estar entre {minimum} e {maximum}."
                )
        for name in ("hysteresis", "minimum_confidence", "minimum_quality"):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0.0 <= value <= 1.0
            ):
                raise ConfigurationError(f"orchestration.{name} deve estar entre 0 e 1.")
        if (
            isinstance(self.maximum_dimension_age_seconds, bool)
            or not isinstance(self.maximum_dimension_age_seconds, (int, float))
            or not math.isfinite(self.maximum_dimension_age_seconds)
            or not 0.1 <= self.maximum_dimension_age_seconds <= 3600
        ):
            raise ConfigurationError("orchestration.maximum_dimension_age_seconds inválido.")
        if not isinstance(self.allowed_families, tuple) or any(
            not isinstance(name, str) or not name.strip() for name in self.allowed_families
        ):
            raise ConfigurationError("allowed_families precisa ser uma tupla de nomes.")
        allowed = {
            "Piano",
            "Chromatic Percussion",
            "Organ",
            "Guitar",
            "Bass",
            "Strings",
            "Ensemble",
            "Brass",
            "Reed",
            "Pipe",
            "Synth Lead",
            "Synth Pad",
            "Synth Effects",
            "Ethnic",
            "Percussive",
            "Sound Effects",
        }
        normalized = tuple(dict.fromkeys(name.strip() for name in self.allowed_families))
        if any(name not in allowed for name in normalized):
            raise ConfigurationError("allowed_families contém uma família GM desconhecida.")
        object.__setattr__(self, "allowed_families", normalized)


@dataclass(frozen=True, slots=True)
class GenreConfig:
    """Opt-in genre composer (requires the autonomous composer mode)."""

    enabled: bool = False
    mode: str = "manual"
    genre: str = "lofi"
    allowed: tuple[str, ...] = ()
    minimum_dwell_phrases: int = 4
    hysteresis: float = 0.08
    maximum_polyphony: int = 32
    meter: str = ""
    grouping: tuple[int, ...] = ()
    pulse_bpm: int = 0

    def __post_init__(self) -> None:
        from hardware_pulse.music.genres.profiles import GENRE_NAMES
        from hardware_pulse.music.genres.timing import Meter

        if not isinstance(self.enabled, bool):
            raise ConfigurationError("PC_MUSIC_GENRES_ENABLED precisa ser booleano.")
        if self.mode not in {"manual", "auto"}:
            raise ConfigurationError("PC_MUSIC_GENRE_MODE deve ser manual ou auto.")
        names = (self.genre, *self.allowed)
        if any(name not in GENRE_NAMES for name in names):
            raise ConfigurationError(f"Gênero desconhecido; use um de {', '.join(GENRE_NAMES)}.")
        if not 1 <= self.minimum_dwell_phrases <= 64:
            raise ConfigurationError("PC_MUSIC_GENRE_MIN_DWELL_PHRASES deve estar entre 1 e 64.")
        if not 0.0 <= self.hysteresis <= 1.0:
            raise ConfigurationError("PC_MUSIC_GENRE_HYSTERESIS deve estar entre 0 e 1.")
        if not 4 <= self.maximum_polyphony <= 64:
            raise ConfigurationError("PC_MUSIC_GENRE_MAX_POLYPHONY deve estar entre 4 e 64.")
        if self.pulse_bpm and not 30 <= self.pulse_bpm <= 240:
            raise ConfigurationError("PC_MUSIC_GENRE_BPM deve ser 0 (automático) ou 30–240.")
        if self.meter:
            try:
                Meter.parse(self.meter, self.grouping or None)
            except ValueError as exc:
                raise ConfigurationError(str(exc)) from exc
        elif self.grouping:
            raise ConfigurationError("PC_MUSIC_GENRE_GROUPING exige PC_MUSIC_GENRE_METER.")


@dataclass(frozen=True, slots=True)
class LongFormConfig:
    """Opt-in long-form composition (requires the genre composer)."""

    enabled: bool = False
    form: str = "auto"
    target_minutes: float = 6.0
    section_min_phrases: int = 1
    section_max_phrases: int = 6
    allow_modulation: bool = True
    allow_meter_change: bool = True
    allow_genre_change: bool = True
    maximum_roles: int = 0
    seed: int | None = None
    continuous: bool = False
    new_compositions: bool = True
    rest_bars: int = 2
    theme_capacity: int = 12
    # Between compositions: "bridge" holds the final tonic dyad softly on the
    # pad across the rest (musical link); "silence" keeps the plain pause.
    transition: str = "bridge"

    def __post_init__(self) -> None:
        from hardware_pulse.music.longform.forms import FormKind

        for name in (
            "enabled",
            "allow_modulation",
            "allow_meter_change",
            "allow_genre_change",
            "continuous",
            "new_compositions",
        ):
            if not isinstance(getattr(self, name), bool):
                raise ConfigurationError(f"longform.{name} precisa ser booleano.")
        if self.form != "auto" and self.form not in {kind.value for kind in FormKind}:
            raise ConfigurationError(
                "PC_MUSIC_LONGFORM_FORM deve ser auto ou "
                + ", ".join(kind.value for kind in FormKind)
                + "."
            )
        if not 0.5 <= self.target_minutes <= 120:
            raise ConfigurationError("PC_MUSIC_LONGFORM_MINUTES deve estar entre 0,5 e 120.")
        if not 1 <= self.section_min_phrases <= self.section_max_phrases <= 16:
            raise ConfigurationError(
                "PC_MUSIC_LONGFORM_SECTION_MIN/MAX_PHRASES devem satisfazer 1 ≤ mín ≤ máx ≤ 16."
            )
        if not 0 <= self.maximum_roles <= 9:
            raise ConfigurationError("PC_MUSIC_LONGFORM_MAX_ROLES deve estar entre 0 e 9.")
        if self.seed is not None and not 0 <= self.seed <= 2**32 - 1:
            raise ConfigurationError("PC_MUSIC_LONGFORM_SEED deve estar entre 0 e 2^32-1.")
        if not 0 <= self.rest_bars <= 8:
            raise ConfigurationError("PC_MUSIC_LONGFORM_REST_BARS deve estar entre 0 e 8.")
        if not 3 <= self.theme_capacity <= 32:
            raise ConfigurationError("PC_MUSIC_LONGFORM_THEME_CAPACITY deve estar entre 3 e 32.")
        if self.transition not in {"bridge", "silence"}:
            raise ConfigurationError("PC_MUSIC_LONGFORM_TRANSITION deve ser bridge ou silence.")


@dataclass(frozen=True, slots=True)
class AppConfig:
    host: str = "127.0.0.1"
    port: int = 8321
    soundfont_path: Path | None = None
    native_library_path: Path | None = None
    audio_device: str | int | None = None
    audio_driver: str | None = None
    audio_backend: str = "pcm"
    audio_channels: int = 2
    audio_queue_blocks: int = 4
    audio_prebuffer_blocks: int = 1
    # Device-side output latency in seconds; None keeps PortAudio's low-latency default.
    audio_latency: float | None = None
    sequencer_lookahead_ms: int = 60
    # None disables persistence (direct construction, tests); from_env enables it.
    preferences_path: Path | None = None
    # None disables the recordings library (direct construction, tests).
    recordings_path: Path | None = None
    audio_master_volume: float = 0.25
    audio_effects_enabled: bool = True
    audio_diagnostics_enabled: bool = False
    audio_record_path: Path | None = None
    audio_record_max_seconds: float = 3900.0
    sample_rate: int = 44100
    buffer_size: int = 512
    telemetry_interval_seconds: float = 1.0
    telemetry_intervals: TelemetryIntervals = TelemetryIntervals()
    telemetry_platform: TelemetryPlatformOptions = TelemetryPlatformOptions()
    musical_mapping: MusicalMappingConfig = MusicalMappingConfig()
    composition: CompositionConfig = CompositionConfig()
    orchestration: OrchestrationConfig = OrchestrationConfig()
    genres: GenreConfig = field(default_factory=GenreConfig)
    longform: LongFormConfig = LongFormConfig()
    logging_level: str = "INFO"
    music: MusicConfig = MusicConfig()
    resource_root: Path = Path(__file__).resolve().parent

    def __post_init__(self) -> None:
        if not self.host.strip():
            raise ConfigurationError("PC_MUSIC_HOST não pode ser vazio.")
        if not 1 <= self.port <= 65535:
            raise ConfigurationError("PC_MUSIC_PORT deve estar entre 1 e 65535.")
        if self.audio_device is not None and (
            isinstance(self.audio_device, bool)
            or not isinstance(self.audio_device, (str, int))
            or isinstance(self.audio_device, int)
            and self.audio_device < 0
            or isinstance(self.audio_device, str)
            and not self.audio_device.strip()
        ):
            raise ConfigurationError("PC_MUSIC_AUDIO_DEVICE deve ser nome ou índice não negativo.")
        if not 8000 <= self.sample_rate <= 192000:
            raise ConfigurationError("PC_MUSIC_SAMPLE_RATE deve estar entre 8000 e 192000 Hz.")
        if not 64 <= self.buffer_size <= 8192:
            raise ConfigurationError("PC_MUSIC_BUFFER_SIZE deve estar entre 64 e 8192 frames.")
        if not 1.0 <= self.audio_record_max_seconds <= 4 * 3600.0:
            raise ConfigurationError(
                "PC_MUSIC_AUDIO_RECORD_MAX_SECONDS deve estar entre 1 e 14400."
            )
        if not isinstance(self.audio_backend, str) or self.audio_backend not in {
            "pcm",
            "disabled",
        }:
            raise ConfigurationError("PC_MUSIC_AUDIO_BACKEND deve ser `pcm` ou `disabled`.")
        if self.audio_channels != 2:
            raise ConfigurationError("PC_MUSIC_AUDIO_CHANNELS deve ser 2 (estéreo).")
        if (
            isinstance(self.audio_queue_blocks, bool)
            or not isinstance(self.audio_queue_blocks, int)
            or not 1 <= self.audio_queue_blocks <= 64
        ):
            raise ConfigurationError("PC_MUSIC_AUDIO_QUEUE_BLOCKS deve estar entre 1 e 64.")
        if (
            isinstance(self.audio_prebuffer_blocks, bool)
            or not isinstance(self.audio_prebuffer_blocks, int)
            or not 1 <= self.audio_prebuffer_blocks <= self.audio_queue_blocks
        ):
            raise ConfigurationError(
                "PC_MUSIC_AUDIO_PREBUFFER_BLOCKS deve estar entre 1 e AUDIO_QUEUE_BLOCKS."
            )
        if self.audio_latency is not None and (
            isinstance(self.audio_latency, bool)
            or not isinstance(self.audio_latency, (int, float))
            or not 0 < self.audio_latency <= 1
        ):
            raise ConfigurationError("PC_MUSIC_AUDIO_LATENCY deve estar entre 0 e 1 segundo.")
        if (
            isinstance(self.sequencer_lookahead_ms, bool)
            or not isinstance(self.sequencer_lookahead_ms, int)
            or not 0 <= self.sequencer_lookahead_ms <= 500
        ):
            raise ConfigurationError(
                "PC_MUSIC_SEQUENCER_LOOKAHEAD_MS deve ser inteiro entre 0 e 500."
            )
        if (
            isinstance(self.audio_master_volume, bool)
            or not isinstance(self.audio_master_volume, (int, float))
            or not math.isfinite(self.audio_master_volume)
            or not 0.0 <= self.audio_master_volume <= 0.5
        ):
            raise ConfigurationError("PC_MUSIC_AUDIO_MASTER_VOLUME deve estar entre 0 e 0.5.")
        if not isinstance(self.audio_effects_enabled, bool):
            raise ConfigurationError("PC_MUSIC_AUDIO_EFFECTS_ENABLED precisa ser booleano.")
        if not isinstance(self.audio_diagnostics_enabled, bool):
            raise ConfigurationError("PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED precisa ser booleano.")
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
        if not isinstance(self.composition, CompositionConfig):
            raise ConfigurationError("composition precisa ser CompositionConfig.")
        if not isinstance(self.orchestration, OrchestrationConfig):
            raise ConfigurationError("orchestration precisa ser OrchestrationConfig.")
        if self.orchestration.enabled and self.composition.mode != "autonomous":
            raise ConfigurationError(
                "A orquestração avançada exige PC_MUSIC_COMPOSER_MODE=autonomous."
            )
        if not isinstance(self.genres, GenreConfig):
            raise ConfigurationError("genres precisa ser GenreConfig.")
        if self.genres.enabled and self.composition.mode != "autonomous":
            raise ConfigurationError("Os gêneros exigem PC_MUSIC_COMPOSER_MODE=autonomous.")
        if self.genres.enabled and self.orchestration.enabled:
            raise ConfigurationError(
                "PC_MUSIC_GENRES_ENABLED e PC_MUSIC_ORCHESTRATION_ENABLED são exclusivos: "
                "o compositor de gêneros já atribui programas e canais."
            )
        if not isinstance(self.longform, LongFormConfig):
            raise ConfigurationError("longform precisa ser LongFormConfig.")
        if self.longform.enabled and not self.genres.enabled:
            raise ConfigurationError(
                "PC_MUSIC_LONGFORM_ENABLED exige PC_MUSIC_GENRES_ENABLED=true: a composição "
                "de longo prazo dirige o compositor de gêneros."
            )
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
            audio_backend = values.get("PC_MUSIC_AUDIO_BACKEND", "pcm").strip().lower()
            audio_device_setting = (values.get("PC_MUSIC_AUDIO_DEVICE") or "").strip()
            audio_device: str | int | None = (
                int(audio_device_setting)
                if audio_device_setting.lstrip("+-").isdecimal()
                else audio_device_setting or None
            )
            audio_channels = int(values.get("PC_MUSIC_AUDIO_CHANNELS", "2"))
            audio_queue_blocks = int(values.get("PC_MUSIC_AUDIO_QUEUE_BLOCKS", "4"))
            audio_prebuffer_blocks = int(values.get("PC_MUSIC_AUDIO_PREBUFFER_BLOCKS", "1"))
            audio_latency_setting = (values.get("PC_MUSIC_AUDIO_LATENCY") or "").strip()
            audio_latency = float(audio_latency_setting) if audio_latency_setting else None
            sequencer_lookahead_ms = int(values.get("PC_MUSIC_SEQUENCER_LOOKAHEAD_MS", "60"))
            audio_master_volume = float(values.get("PC_MUSIC_AUDIO_MASTER_VOLUME", "0.25"))
            audio_effects_enabled = _parse_bool(
                values.get("PC_MUSIC_AUDIO_EFFECTS_ENABLED", "true"),
                "PC_MUSIC_AUDIO_EFFECTS_ENABLED",
            )
            audio_diagnostics_enabled = _parse_bool(
                values.get("PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED", "false"),
                "PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED",
            )
            telemetry_interval = float(values.get("PC_MUSIC_TELEMETRY_INTERVAL", "1.0"))
            bpm = int(values.get("PC_MUSIC_BPM", "80"))
            composition = CompositionConfig(
                mode=values.get("PC_MUSIC_COMPOSER_MODE", "legacy").strip().lower(),
                seed=int(values.get("PC_MUSIC_COMPOSER_SEED", "0")),
                key=values.get("PC_MUSIC_COMPOSER_KEY", "C"),
                scale=values.get("PC_MUSIC_COMPOSER_SCALE", "major").strip().lower(),
                phrase_measures=int(values.get("PC_MUSIC_COMPOSER_PHRASE_MEASURES", "4")),
                candidates_per_decision=int(values.get("PC_MUSIC_COMPOSER_CANDIDATES", "8")),
                operation_budget=int(values.get("PC_MUSIC_COMPOSER_OPERATION_BUDGET", "1024")),
                planning_buffer_phrases=int(values.get("PC_MUSIC_COMPOSER_BUFFER_PHRASES", "2")),
                maximum_dimension_age_seconds=float(
                    values.get("PC_MUSIC_COMPOSER_DIMENSION_MAX_AGE", "10")
                ),
                minimum_confidence=float(values.get("PC_MUSIC_COMPOSER_MIN_CONFIDENCE", "0.2")),
                minimum_quality=float(values.get("PC_MUSIC_COMPOSER_MIN_QUALITY", "0.2")),
                memory_event_capacity=int(values.get("PC_MUSIC_COMPOSER_MEMORY_EVENTS", "128")),
                memory_phrase_capacity=int(values.get("PC_MUSIC_COMPOSER_MEMORY_PHRASES", "8")),
                memory_motif_capacity=int(values.get("PC_MUSIC_COMPOSER_MEMORY_MOTIFS", "8")),
                maximum_voicings=int(values.get("PC_MUSIC_COMPOSER_MAX_VOICINGS", "4")),
                evaluation_weights=_parse_composition_weights(
                    values.get("PC_MUSIC_COMPOSER_EVALUATION_WEIGHTS", "")
                ),
            )
            family_setting = values.get("PC_MUSIC_ORCHESTRATION_ALLOWED_FAMILIES", "")
            orchestration = OrchestrationConfig(
                enabled=_parse_bool(
                    values.get("PC_MUSIC_ORCHESTRATION_ENABLED", "false"),
                    "PC_MUSIC_ORCHESTRATION_ENABLED",
                ),
                maximum_active_instruments=int(
                    values.get("PC_MUSIC_ORCHESTRATION_MAX_INSTRUMENTS", "5")
                ),
                maximum_polyphony=int(values.get("PC_MUSIC_ORCHESTRATION_MAX_POLYPHONY", "24")),
                minimum_dwell_phrases=int(
                    values.get("PC_MUSIC_ORCHESTRATION_MIN_DWELL_PHRASES", "2")
                ),
                hysteresis=float(values.get("PC_MUSIC_ORCHESTRATION_HYSTERESIS", "0.18")),
                minimum_confidence=float(
                    values.get("PC_MUSIC_ORCHESTRATION_MIN_CONFIDENCE", "0.2")
                ),
                minimum_quality=float(values.get("PC_MUSIC_ORCHESTRATION_MIN_QUALITY", "0.2")),
                maximum_dimension_age_seconds=float(
                    values.get("PC_MUSIC_ORCHESTRATION_MAX_DIMENSION_AGE", "10")
                ),
                allowed_families=tuple(
                    name.strip() for name in family_setting.split(",") if name.strip()
                ),
            )
            genre_grouping = (values.get("PC_MUSIC_GENRE_GROUPING") or "").strip()
            genres = GenreConfig(
                enabled=_parse_bool(
                    values.get("PC_MUSIC_GENRES_ENABLED", "false"), "PC_MUSIC_GENRES_ENABLED"
                ),
                mode=values.get("PC_MUSIC_GENRE_MODE", "manual").strip().lower(),
                genre=values.get("PC_MUSIC_GENRE", "lofi").strip().lower(),
                allowed=tuple(
                    name.strip().lower()
                    for name in values.get("PC_MUSIC_GENRE_ALLOWED", "").split(",")
                    if name.strip()
                ),
                minimum_dwell_phrases=int(values.get("PC_MUSIC_GENRE_MIN_DWELL_PHRASES", "4")),
                hysteresis=float(values.get("PC_MUSIC_GENRE_HYSTERESIS", "0.08")),
                maximum_polyphony=int(values.get("PC_MUSIC_GENRE_MAX_POLYPHONY", "32")),
                meter=(values.get("PC_MUSIC_GENRE_METER") or "").strip(),
                grouping=tuple(int(item) for item in genre_grouping.split("+") if item.strip()),
                pulse_bpm=int(values.get("PC_MUSIC_GENRE_BPM", "0")),
            )
            longform_seed = (values.get("PC_MUSIC_LONGFORM_SEED") or "").strip()

            def flag(name: str, default: str) -> bool:
                return _parse_bool(values.get(name, default), name)

            longform = LongFormConfig(
                enabled=flag("PC_MUSIC_LONGFORM_ENABLED", "false"),
                form=values.get("PC_MUSIC_LONGFORM_FORM", "auto").strip().lower(),
                target_minutes=float(values.get("PC_MUSIC_LONGFORM_MINUTES", "6")),
                section_min_phrases=int(values.get("PC_MUSIC_LONGFORM_SECTION_MIN_PHRASES", "1")),
                section_max_phrases=int(values.get("PC_MUSIC_LONGFORM_SECTION_MAX_PHRASES", "6")),
                allow_modulation=flag("PC_MUSIC_LONGFORM_MODULATION", "true"),
                allow_meter_change=flag("PC_MUSIC_LONGFORM_METER_CHANGE", "true"),
                allow_genre_change=flag("PC_MUSIC_LONGFORM_GENRE_CHANGE", "true"),
                maximum_roles=int(values.get("PC_MUSIC_LONGFORM_MAX_ROLES", "0")),
                seed=int(longform_seed) if longform_seed else None,
                continuous=flag("PC_MUSIC_LONGFORM_CONTINUOUS", "false"),
                new_compositions=flag("PC_MUSIC_LONGFORM_NEW_COMPOSITIONS", "true"),
                rest_bars=int(values.get("PC_MUSIC_LONGFORM_REST_BARS", "2")),
                theme_capacity=int(values.get("PC_MUSIC_LONGFORM_THEME_CAPACITY", "12")),
                transition=values.get("PC_MUSIC_LONGFORM_TRANSITION", "bridge").strip().lower(),
            )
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
            audio_device=audio_device,
            audio_driver=(values.get("PC_MUSIC_AUDIO_DRIVER") or "").strip() or None,
            audio_backend=audio_backend,
            audio_channels=audio_channels,
            audio_queue_blocks=audio_queue_blocks,
            audio_prebuffer_blocks=audio_prebuffer_blocks,
            audio_latency=audio_latency,
            sequencer_lookahead_ms=sequencer_lookahead_ms,
            preferences_path=_preferences_path(values.get("PC_MUSIC_PREFERENCES_FILE"), root),
            recordings_path=_recordings_path(values.get("PC_MUSIC_RECORDINGS_DIR"), root),
            audio_master_volume=audio_master_volume,
            audio_effects_enabled=audio_effects_enabled,
            audio_diagnostics_enabled=audio_diagnostics_enabled,
            audio_record_path=_resolve_path(values.get("PC_MUSIC_AUDIO_RECORD_PATH"), root),
            audio_record_max_seconds=float(values.get("PC_MUSIC_AUDIO_RECORD_MAX_SECONDS", "3900")),
            sample_rate=sample_rate,
            buffer_size=buffer_size,
            telemetry_interval_seconds=telemetry_interval,
            telemetry_intervals=telemetry_intervals,
            telemetry_platform=telemetry_platform,
            musical_mapping=musical_mapping,
            composition=composition,
            orchestration=orchestration,
            genres=genres,
            longform=longform,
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


def _parse_composition_weights(value: str) -> tuple[tuple[str, float], ...]:
    if not value.strip():
        return ()
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(
            "PC_MUSIC_COMPOSER_EVALUATION_WEIGHTS deve conter um objeto JSON."
        ) from exc
    if not isinstance(parsed, dict):
        raise ConfigurationError("PC_MUSIC_COMPOSER_EVALUATION_WEIGHTS deve conter um objeto JSON.")
    if any(
        isinstance(weight, bool) or not isinstance(weight, (int, float))
        for weight in parsed.values()
    ):
        raise ConfigurationError("Pesos de avaliação devem ser números.")
    return tuple((name, float(weight)) for name, weight in parsed.items())


def _parse_bool(value: str, name: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"{name} precisa ser true/false, yes/no, on/off ou 1/0.")


def default_preferences_path() -> Path:
    """Per-user state location: %LOCALAPPDATA% on Windows, XDG state dir elsewhere."""
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"])
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "hardware-pulse" / "preferences.json"


def default_recordings_path() -> Path:
    """Per-user data location for recordings (same base rules as preferences)."""
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"])
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "hardware-pulse" / "recordings"


def _recordings_path(value: str | None, root: Path) -> Path | None:
    """PC_MUSIC_RECORDINGS_DIR: unset → default location; "off" → disabled."""
    if value is None or not value.strip():
        return default_recordings_path()
    if value.strip().lower() in {"off", "none", "disabled"}:
        return None
    return _resolve_path(value, root)


def _preferences_path(value: str | None, root: Path) -> Path | None:
    """PC_MUSIC_PREFERENCES_FILE: unset → default location; "off" → disabled."""
    if value is None or not value.strip():
        return default_preferences_path()
    if value.strip().lower() in {"off", "none", "disabled"}:
        return None
    return _resolve_path(value, root)
