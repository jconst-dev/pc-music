from pathlib import Path

import pytest

from hardware_pulse.config import (
    AppConfig,
    ConfigurationError,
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
