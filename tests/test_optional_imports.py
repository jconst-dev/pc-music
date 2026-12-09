import importlib
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from hardware_pulse.audio.audio_engine import (
    AudioEngine,
    AudioInitializationError,
    add_native_library_search_path,
)
from hardware_pulse.config import AppConfig
from hardware_pulse.telemetry.collectors.devices import GPUCollector
from hardware_pulse.telemetry.models import MetricStatus
from hardware_pulse.telemetry.system_monitor import SystemMonitor


def test_importing_components_does_not_import_hardware_libraries() -> None:
    source_root = Path(__file__).resolve().parents[1] / "src"
    script = (
        "import sys; "
        "import hardware_pulse.audio.audio_engine; "
        "import hardware_pulse.telemetry.system_monitor; "
        "assert 'fluidsynth' not in sys.modules; "
        "assert 'pedalboard' not in sys.modules; "
        "assert 'pynvml' not in sys.modules"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(source_root)

    subprocess.run([sys.executable, "-c", script], check=True, env=env)


def test_missing_nvml_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing_module(name: str) -> object:
        if name == "pynvml":
            raise ModuleNotFoundError(name)
        return importlib.import_module(name)

    monkeypatch.setattr(importlib, "import_module", missing_module)
    monitor = SystemMonitor()
    assert monitor.started is False
    collector = GPUCollector()
    collector.start()
    batch = collector.collect(1.0, datetime.now(timezone.utc))

    assert batch.capabilities[0].status == MetricStatus.UNAVAILABLE
    assert monitor.started is False
    collector.shutdown()
    monitor.shutdown()


def test_missing_fluidsynth_is_reported_without_loading_native_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    soundfont = tmp_path / "user-supplied.sf2"
    soundfont.touch()
    config = AppConfig.from_env(
        {"PC_MUSIC_SOUNDFONT": str(soundfont)},
        package_dir=tmp_path,
    )

    def missing_module(name: str) -> object:
        if name == "fluidsynth":
            raise ModuleNotFoundError(name)
        return importlib.import_module(name)

    monkeypatch.setattr(importlib, "import_module", missing_module)

    with pytest.raises(AudioInitializationError, match="extra `audio`"):
        AudioEngine(config)


def test_platform_selects_dll_registration_only_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library_directory = tmp_path / "native"
    library_directory.mkdir()
    marker = object()
    calls: list[str] = []

    def register(path: str) -> object:
        calls.append(path)
        return marker

    monkeypatch.setattr(os, "add_dll_directory", register, raising=False)

    assert add_native_library_search_path(library_directory, platform_name="posix") is None
    assert add_native_library_search_path(library_directory, platform_name="nt") is marker
    assert calls == [str(library_directory)]


def test_native_library_directory_is_prepended_to_path_once_for_find_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Regression (Phase 12.1 native Windows run): pyfluidsynth's find_library
    # only scans PATH, so add_dll_directory alone left the DLL unfound.
    library_directory = tmp_path / "native"
    library_directory.mkdir()
    monkeypatch.setattr(os, "add_dll_directory", lambda path: object(), raising=False)
    monkeypatch.setenv("PATH", os.pathsep.join(["/usr/bin", "/bin"]))
    add_native_library_search_path(library_directory, platform_name="nt")
    add_native_library_search_path(library_directory, platform_name="nt")
    entries = os.environ["PATH"].split(os.pathsep)
    assert entries[0] == str(library_directory)
    assert entries.count(str(library_directory)) == 1
    assert entries[1:] == ["/usr/bin", "/bin"]
