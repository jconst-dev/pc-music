import pytest

from hardware_pulse.audio.audio_engine import AudioEngine
from hardware_pulse.music.events import CHANNEL_FOR_INSTRUMENT


class StubSynth:
    def __init__(self) -> None:
        self.calls = []

    def noteon(self, channel: int, pitch: int, velocity: int) -> None:
        self.calls.append(("on", channel, pitch, velocity))

    def noteoff(self, channel: int, pitch: int) -> None:
        self.calls.append(("off", channel, pitch))

    def cc(self, channel: int, controller: int, value: int) -> None:
        self.calls.append(("cc", channel, controller, value))

    def delete(self) -> None:
        self.calls.append(("delete",))


def make_engine() -> tuple[AudioEngine, StubSynth]:
    engine = AudioEngine.__new__(AudioEngine)
    synth = StubSynth()
    engine.fs = synth
    engine.board = None
    engine._sfid = 1
    engine._dll_directory_handle = None
    engine._shutdown = False
    engine.instruments = CHANNEL_FOR_INSTRUMENT.copy()
    return engine, synth


def test_backend_routes_roles_to_explicit_midi_channels_without_fallback() -> None:
    engine, synth = make_engine()
    for instrument, channel in CHANNEL_FOR_INSTRUMENT.items():
        engine.play_note(instrument, 60, 100)
        assert synth.calls[-1] == ("on", channel, 60, 100)

    with pytest.raises(ValueError, match="desconhecido"):
        engine.play_note("unknown", 60, 100)
    assert len(synth.calls) == len(CHANNEL_FOR_INSTRUMENT)


@pytest.mark.parametrize("pitch", [-1, 128, True])
def test_backend_rejects_invalid_pitch(pitch) -> None:
    engine, _ = make_engine()
    with pytest.raises(ValueError, match="pitch"):
        engine.play_note("keys", pitch, 100)


@pytest.mark.parametrize("velocity", [0, 128, True])
def test_backend_rejects_invalid_velocity(velocity) -> None:
    engine, _ = make_engine()
    with pytest.raises(ValueError, match="velocity"):
        engine.play_note("keys", 60, velocity)


def test_backend_accepts_midi_range_edges_and_sends_note_off() -> None:
    engine, synth = make_engine()
    engine.play_note("keys", 0, 1)
    engine.play_note("lead", 127, 127)
    engine.stop_note("lead", 127)

    assert synth.calls == [
        ("on", 0, 0, 1),
        ("on", 3, 127, 127),
        ("off", 3, 127),
    ]


def test_backend_rejects_invalid_configured_channel() -> None:
    engine, synth = make_engine()
    engine.instruments["keys"] = 16

    with pytest.raises(ValueError, match="Canal MIDI inválido"):
        engine.play_note("keys", 60, 100)

    assert synth.calls == []


def test_emergency_all_notes_off_and_shutdown_are_idempotent() -> None:
    engine, synth = make_engine()

    engine.all_notes_off()
    engine.shutdown()
    engine.shutdown()

    all_off_channels = [call[1] for call in synth.calls if call[0] == "cc"]
    assert all_off_channels == [0, 1, 2, 3, 9, 0, 1, 2, 3, 9]
    assert synth.calls.count(("delete",)) == 1
