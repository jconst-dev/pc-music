from pathlib import Path

import pytest

from hardware_pulse.config import (
    AppConfig,
    CompositionConfig,
    ConfigurationError,
    MusicalMappingConfig,
    OrchestrationConfig,
    TelemetryIntervals,
    TelemetryPlatformOptions,
)


def test_default_configuration_uses_loopback_and_existing_music_settings() -> None:
    config = AppConfig()

    assert config.host == "127.0.0.1"
    assert config.port == 8321
    assert config.music.bpm == 80
    assert config.sample_rate == 44100
    assert config.buffer_size == 512
    assert config.composition.mode == "legacy"


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("PC_MUSIC_PORT", "0"),
        ("PC_MUSIC_PORT", "70000"),
        ("PC_MUSIC_SAMPLE_RATE", "1000"),
        ("PC_MUSIC_BUFFER_SIZE", "12"),
        ("PC_MUSIC_TELEMETRY_INTERVAL", "0"),
        ("PC_MUSIC_BPM", "400"),
        ("PC_MUSIC_LOG_LEVEL", "TRACE"),
    ],
)
def test_invalid_settings_are_rejected(setting: str, value: str) -> None:
    with pytest.raises(ConfigurationError):
        AppConfig.from_env({setting: value})


def test_non_numeric_setting_has_clear_error() -> None:
    with pytest.raises(ConfigurationError, match="numérica inválida"):
        AppConfig.from_env({"PC_MUSIC_PORT": "abc"})


def test_audio_device_configuration_accepts_name_or_numeric_index() -> None:
    assert AppConfig.from_env({"PC_MUSIC_AUDIO_DEVICE": "Headphones"}).audio_device == "Headphones"
    assert AppConfig.from_env({"PC_MUSIC_AUDIO_DEVICE": "2"}).audio_device == 2
    assert AppConfig.from_env({}).audio_device is None


def test_audio_device_configuration_rejects_negative_index() -> None:
    with pytest.raises(ConfigurationError):
        AppConfig.from_env({"PC_MUSIC_AUDIO_DEVICE": "-1"})


def test_autonomous_composer_configuration_is_explicit_and_bounded() -> None:
    config = AppConfig.from_env(
        {
            "PC_MUSIC_COMPOSER_MODE": "autonomous",
            "PC_MUSIC_COMPOSER_SEED": "42",
            "PC_MUSIC_COMPOSER_PHRASE_MEASURES": "6",
            "PC_MUSIC_COMPOSER_OPERATION_BUDGET": "4096",
            "PC_MUSIC_COMPOSER_EVALUATION_WEIGHTS": '{"coerência_harmônica":4,"variedade":1}',
        }
    )
    assert config.composition.mode == "autonomous"
    assert config.composition.seed == 42
    assert config.composition.phrase_measures == 6
    assert config.composition.operation_budget == 4096
    assert config.composition.evaluation_weights == (
        ("coerência_harmônica", 4.0),
        ("variedade", 1.0),
    )


def test_advanced_orchestration_is_opt_in_and_configurable() -> None:
    defaults = AppConfig()
    assert defaults.orchestration.enabled is False
    config = AppConfig.from_env(
        {
            "PC_MUSIC_COMPOSER_MODE": "autonomous",
            "PC_MUSIC_ORCHESTRATION_ENABLED": "true",
            "PC_MUSIC_ORCHESTRATION_MAX_INSTRUMENTS": "4",
            "PC_MUSIC_ORCHESTRATION_MAX_POLYPHONY": "18",
            "PC_MUSIC_ORCHESTRATION_MIN_DWELL_PHRASES": "3",
            "PC_MUSIC_ORCHESTRATION_ALLOWED_FAMILIES": "Piano, Synth Lead, Bass",
        }
    )
    assert config.orchestration.enabled is True
    assert config.orchestration.maximum_active_instruments == 4
    assert config.orchestration.maximum_polyphony == 18
    assert config.orchestration.minimum_dwell_phrases == 3
    assert config.orchestration.allowed_families == ("Piano", "Synth Lead", "Bass")


def test_advanced_orchestration_requires_autonomous_mode_and_valid_families() -> None:
    with pytest.raises(ConfigurationError, match="autonomous"):
        AppConfig.from_env({"PC_MUSIC_ORCHESTRATION_ENABLED": "true"})
    with pytest.raises(ConfigurationError, match="família GM"):
        OrchestrationConfig(allowed_families=("Unknown family",))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": "surprise"},
        {"phrase_measures": 1},
        {"candidates_per_decision": 0},
        {"operation_budget": 0},
        {"planning_buffer_phrases": 8},
        {"minimum_confidence": 1.5},
    ],
)
def test_autonomous_composer_rejects_invalid_limits(kwargs) -> None:
    with pytest.raises(ConfigurationError):
        CompositionConfig(**kwargs)


def test_telemetry_intervals_have_per_category_defaults_and_legacy_override() -> None:
    defaults = AppConfig().telemetry_intervals
    assert defaults.cpu_seconds == 0.25
    assert defaults.memory_seconds == 0.5
    assert defaults.storage_capacity_seconds == 30.0

    config = AppConfig.from_env(
        {
            "PC_MUSIC_TELEMETRY_INTERVAL": "0.75",
            "PC_MUSIC_TELEMETRY_CPU_INTERVAL": "0.1",
        }
    )
    assert config.telemetry_intervals.cpu_seconds == 0.1
    assert config.telemetry_intervals.memory_seconds == 0.75


@pytest.mark.parametrize(
    "value",
    [float("nan"), float("inf"), True, 0.01, 4000],
)
def test_telemetry_intervals_reject_non_finite_and_out_of_range_values(value) -> None:
    with pytest.raises(ConfigurationError):
        TelemetryIntervals(cpu_seconds=value)


def test_advanced_telemetry_options_are_configurable_and_optional() -> None:
    config = AppConfig.from_env(
        {
            "PC_MUSIC_TELEMETRY_LINUX_PRESSURE_ENABLED": "false",
            "PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_INTERVAL": "2.5",
            "PC_MUSIC_TELEMETRY_LINUX_PERF_ENABLED": "yes",
            "PC_MUSIC_TELEMETRY_LINUX_PERF_INTERVAL": "1.5",
            "PC_MUSIC_TELEMETRY_NETWORK_AGGREGATE_INTERFACE": " lo ",
        }
    )
    assert config.telemetry_platform.linux_pressure_enabled is False
    assert config.telemetry_platform.linux_diskstats_seconds == 2.5
    assert config.telemetry_platform.linux_perf_enabled is True
    assert config.telemetry_platform.linux_perf_seconds == 1.5
    assert config.telemetry_platform.network_aggregate_interface == "lo"
    assert TelemetryPlatformOptions().linux_perf_enabled is False


def test_invalid_advanced_telemetry_options_are_rejected() -> None:
    with pytest.raises(ConfigurationError):
        AppConfig.from_env({"PC_MUSIC_TELEMETRY_LINUX_PERF_ENABLED": "sometimes"})
    with pytest.raises(ConfigurationError):
        TelemetryPlatformOptions(linux_pressure_seconds=0.01)


def test_musical_mapping_configuration_and_network_selection_are_environment_backed() -> None:
    config = AppConfig.from_env(
        {
            "PC_MUSIC_MAPPING_ENABLED": "yes",
            "PC_MUSIC_MAPPING_UPDATE_INTERVAL": "0.5",
            "PC_MUSIC_MAPPING_SHORT_HORIZON": "8",
            "PC_MUSIC_MAPPING_IMMEDIATE_FEATURE_INTERVAL": "0.3",
            "PC_MUSIC_MAPPING_SHORT_FEATURE_INTERVAL": "0.8",
            "PC_MUSIC_MAPPING_MEDIUM_FEATURE_INTERVAL": "1.2",
            "PC_MUSIC_MAPPING_LONG_FEATURE_INTERVAL": "5.5",
            "PC_MUSIC_MAPPING_HISTORY_SECONDS": "240",
            "PC_MUSIC_MAPPING_HISTORY_CAPACITY": "128",
            "PC_MUSIC_MAPPING_MAXIMUM_METRIC_SERIES": "16",
            "PC_MUSIC_MAPPING_CPU_WEIGHT": "0.8",
            "PC_MUSIC_MAPPING_CPU_TREND_SCALE": "50",
            "PC_MUSIC_MAPPING_NETWORK_INTERFACE": " lo ",
            "PC_MUSIC_MAPPING_STORAGE_DEVICE": " sdd ",
            "PC_MUSIC_MAPPING_DIMENSION_WEIGHTS": ('{"energy:cpu.utilization.total_percent": 0.7}'),
            "PC_MUSIC_MAPPING_DIMENSION_DIRECTIONS": (
                '{"energy:cpu.utilization.total_percent": -1}'
            ),
        }
    )
    assert config.musical_mapping.enabled is True
    assert config.musical_mapping.update_interval_seconds == 0.5
    assert config.musical_mapping.short_horizon_seconds == 8.0
    assert config.musical_mapping.immediate_feature_interval_seconds == 0.3
    assert config.musical_mapping.short_feature_interval_seconds == 0.8
    assert config.musical_mapping.medium_feature_interval_seconds == 1.2
    assert config.musical_mapping.long_feature_interval_seconds == 5.5
    assert config.musical_mapping.history_seconds == 240.0
    assert config.musical_mapping.history_capacity_per_metric == 128
    assert config.musical_mapping.maximum_metric_series == 16
    assert config.musical_mapping.cpu_weight == 0.8
    assert config.musical_mapping.cpu_trend_scale_percent_per_second == 50.0
    assert config.musical_mapping.network_interface == "lo"
    assert config.musical_mapping.storage_device == "sdd"
    assert config.musical_mapping.dimension_weights == (
        ("energy:cpu.utilization.total_percent", 0.7),
    )
    assert config.musical_mapping.dimension_directions == (
        ("energy:cpu.utilization.total_percent", -1),
    )
    assert config.telemetry_platform.network_aggregate_interface == "lo"


@pytest.mark.parametrize(
    "values",
    [
        {"PC_MUSIC_MAPPING_ENABLED": "perhaps"},
        {"PC_MUSIC_MAPPING_DEADZONE": "nan"},
        {"PC_MUSIC_MAPPING_IMMEDIATE_FEATURE_INTERVAL": "0.049"},
        {"PC_MUSIC_MAPPING_HISTORY_CAPACITY": "1"},
        {"PC_MUSIC_MAPPING_SHORT_HORIZON": "15"},
        {"PC_MUSIC_MAPPING_MAXIMUM_METRIC_SERIES": "0"},
        {"PC_MUSIC_MAPPING_CPU_TREND_SCALE": "0.5"},
        {"PC_MUSIC_MAPPING_DIMENSION_WEIGHTS": "[]"},
        {"PC_MUSIC_MAPPING_DIMENSION_DIRECTIONS": '{"energy:cpu.utilization.total_percent": 0}'},
    ],
)
def test_invalid_musical_mapping_settings_are_rejected(values) -> None:
    with pytest.raises(ConfigurationError):
        AppConfig.from_env(values)


def test_musical_mapping_config_rejects_invalid_horizon_order_and_nonfinite_weights() -> None:
    with pytest.raises(ConfigurationError, match="horizontes"):
        MusicalMappingConfig(history_seconds=100.0)
    with pytest.raises(ConfigurationError):
        MusicalMappingConfig(cpu_weight=float("inf"))


def test_relative_resource_path_is_independent_of_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_root = tmp_path / "package"
    soundfont_directory = package_root / "assets"
    soundfont_directory.mkdir(parents=True)
    soundfont = soundfont_directory / "licensed.sf2"
    soundfont.touch()
    unrelated_directory = tmp_path / "elsewhere"
    unrelated_directory.mkdir()
    monkeypatch.chdir(unrelated_directory)

    config = AppConfig.from_env(
        {"PC_MUSIC_SOUNDFONT": "assets/licensed.sf2"},
        package_dir=package_root,
    )

    assert config.soundfont_path == soundfont.resolve()


def test_configured_missing_soundfont_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="SoundFont não encontrado"):
        AppConfig.from_env(
            {"PC_MUSIC_SOUNDFONT": "missing.sf2"},
            package_dir=tmp_path,
        )
