"""Phase 12.1.8 persisted preferences: atomic, versioned, recoverable, resettable."""

import json

import pytest

from hardware_pulse.config import AppConfig
from hardware_pulse.preferences import (
    SCHEMA_VERSION,
    PreferencesError,
    PreferencesStore,
    apply_preferences,
)


def store(tmp_path):
    instance = PreferencesStore(
        tmp_path / "state" / "preferences.json", clock=lambda: 1_700_000_000
    )
    instance.load()
    return instance


def test_absent_file_uses_defaults_and_survives_restart(tmp_path) -> None:
    first = store(tmp_path)
    assert first.load_report["status"] == "absent"
    first.update("audio", "master_volume", 0.4)
    first.update("mixer_line", "line:bass", {"volume": 90, "muted": True})
    first.update("longform", None, {"target_minutes": 5})
    second = store(tmp_path)
    assert second.load_report["status"] == "loaded"
    prefs = second.snapshot()["preferences"]
    assert prefs["audio"]["master_volume"] == 0.4
    assert prefs["mixer"]["lines"]["line:bass"] == {"volume": 90, "muted": True}
    assert prefs["longform"] == {"target_minutes": 5}
    assert json.loads(second.path.read_text())["version"] == SCHEMA_VERSION
    assert not list(second.path.parent.glob("*.tmp"))


def test_corrupt_file_is_quarantined_and_defaults_used(tmp_path) -> None:
    path = tmp_path / "state" / "preferences.json"
    path.parent.mkdir()
    path.write_text("{not json")
    instance = store(tmp_path)
    assert instance.load_report["status"] == "corrupt"
    assert instance.load_report["moved_to"].endswith(".corrupt-20231114T221320")
    assert not path.exists()
    assert instance.snapshot()["preferences"]["audio"] == {}


@pytest.mark.parametrize("document", [{"version": 99}, {"version": "1"}, [1, 2]])
def test_incompatible_version_is_not_guessed(tmp_path, document) -> None:
    path = tmp_path / "state" / "preferences.json"
    path.parent.mkdir()
    path.write_text(json.dumps(document))
    instance = store(tmp_path)
    assert instance.load_report["status"] in {"incompatible", "corrupt"}
    assert instance.snapshot()["preferences"]["mixer"] == {"lines": {}}


def test_invalid_values_are_rejected_and_file_untouched(tmp_path) -> None:
    instance = store(tmp_path)
    instance.update("audio", "master_volume", 0.3)
    before = instance.path.read_text()
    for section, key, value in [
        ("audio", "master_volume", 1.5),
        ("audio", "master_volume", True),
        ("audio", "effects", ["delay"]),  # no limiter: never restored
        ("mixer_line", "line:bass", {"volume": 200}),
        ("mixer_line", "line:bass", {"solo": True}),
        ("longform", None, {"x": [1]}),
        ("playback", None, {"state": "playing"}),
    ]:
        with pytest.raises(PreferencesError):
            instance.update(section, key, value)
    assert instance.path.read_text() == before


def test_reset_removes_file_and_mixer_reset_clears_overrides(tmp_path) -> None:
    instance = store(tmp_path)
    instance.update("mixer_line", "line:bass", {"volume": 90})
    instance.update("mixer_line", "line:bass", {"volume": None, "pan": None})
    assert instance.snapshot()["preferences"]["mixer"]["lines"] == {}
    result = instance.reset()
    assert result["removed"] is True and not instance.path.exists()
    assert instance.reset()["removed"] is False


def test_apply_uses_normal_setters_and_reports_failures(tmp_path) -> None:
    instance = store(tmp_path)
    instance.update("audio", "master_volume", 0.5)
    instance.update("audio", "effects", ["eq", "limiter"])
    instance.update("mixer_line", "line:ghost", {"volume": 10})
    calls = []

    class Audio:
        def set_master_volume(self, value):
            calls.append(("volume", value))

        def set_effect_selection(self, effects):
            calls.append(("effects", effects))

        def play(self):  # must never be called by preference restore
            calls.append(("play",))

    class Mixer:
        def set_mix(self, line_id, volume=None, pan=None):
            raise ValueError("linha desconhecida")

    report = apply_preferences(instance, audio=Audio(), mixer=Mixer(), composer=object())
    assert calls == [("volume", 0.5), ("effects", ["eq", "limiter"])]
    assert "mixer.line:ghost.mix" in report["failed"]


def test_preferences_path_precedence_from_env(tmp_path) -> None:
    assert AppConfig().preferences_path is None
    off = AppConfig.from_env({"PC_MUSIC_PREFERENCES_FILE": "off"}, package_dir=tmp_path)
    assert off.preferences_path is None
    custom = AppConfig.from_env({"PC_MUSIC_PREFERENCES_FILE": "p.json"}, package_dir=tmp_path)
    assert custom.preferences_path == (tmp_path / "p.json").resolve()
    default = AppConfig.from_env({}, package_dir=tmp_path)
    assert default.preferences_path.name == "preferences.json"
