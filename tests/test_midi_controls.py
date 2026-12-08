"""Phase 12.1 MIDI control contract: ControlPoint, scheduler ownership and resets."""

import pytest

from hardware_pulse.audio.pcm import AudioSynthCommand
from hardware_pulse.music.controls import ControlPoint, bend, cc
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.scheduler import MusicalScheduler
from test_scheduler import ManualClock, RecordingBackend


class ControlBackend(RecordingBackend):
    def send_control_at(self, channel, kind, controller, value, deadline, dispatched_at):
        self.calls.append(("ctl", channel, kind, controller, value))


def event(event_id, *, start=0.0, duration=1.0, pitch=60, controls=(), channel=0):
    return MusicalEvent(
        event_id, "keys", pitch, 100, start, duration, channel=channel, controls=controls
    )


def make(backend=None):
    clock = ManualClock()
    backend = backend or ControlBackend()
    scheduler = MusicalScheduler(backend, 120, clock=clock)
    scheduler.start(threaded=False)
    return clock, backend, scheduler


def ctl_calls(backend):
    return [call for call in backend.calls if call[0] == "ctl"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"offset_beats": -0.1, "kind": "cc", "value": 1, "controller": 1},
        {"offset_beats": 0.0, "kind": "cc", "value": 128, "controller": 1},
        {"offset_beats": 0.0, "kind": "cc", "value": 10, "controller": 7},
        {"offset_beats": 0.0, "kind": "cc", "value": True, "controller": 1},
        {"offset_beats": 0.0, "kind": "pitch_bend", "value": 8192},
        {"offset_beats": 0.0, "kind": "pitch_bend", "value": 0, "controller": 1},
        {"offset_beats": float("nan"), "kind": "cc", "value": 1, "controller": 1},
        {"offset_beats": 0.0, "kind": "sysex", "value": 1},
    ],
)
def test_control_point_rejects_invalid_values(kwargs) -> None:
    with pytest.raises(ValueError):
        ControlPoint(**kwargs)


def test_event_controls_are_validated_and_sorted() -> None:
    late, early = cc(0.5, 1, 40), cc(0.0, 64, 127)
    assert event("a", controls=(late, early)).controls == (early, late)
    with pytest.raises(ValueError):
        event("b", duration=1.0, controls=(cc(1.0, 1, 40),))
    with pytest.raises(ValueError):
        event("c", controls=[cc(0.0, 1, 40)])
    with pytest.raises(ValueError):
        event("d", controls=tuple(cc(0.0, 1, 1) for _ in range(65)))


def test_scheduler_sends_controls_on_the_tempo_map_and_resets_at_note_end() -> None:
    clock, backend, scheduler = make()
    scheduler.schedule(event("v", duration=1.0, controls=(cc(0.0, 64, 127), cc(0.5, 1, 60))))
    scheduler.dispatch_due()
    assert backend.calls[0] == ("ctl", 0, "cc", 64, 127)
    assert backend.calls[1][0] == "on"
    clock.advance(0.25)  # 0.5 beat at 120 BPM
    scheduler.dispatch_due()
    assert backend.calls[-1] == ("ctl", 0, "cc", 1, 60)
    clock.advance(0.25)
    scheduler.dispatch_due()
    resets = ctl_calls(backend)[2:]
    assert sorted(resets) == sorted([("ctl", 0, "cc", 64, 0), ("ctl", 0, "cc", 1, 0)])
    snap = scheduler.snapshot()
    assert snap.control_points_sent == 2 and snap.controller_resets_sent == 2
    scheduler.stop()


def test_reset_waits_for_last_note_using_the_controller() -> None:
    clock, backend, scheduler = make()
    scheduler.schedule(event("a", duration=0.5, pitch=60, controls=(cc(0.0, 64, 127),)))
    scheduler.schedule(event("b", duration=1.0, pitch=64, controls=(cc(0.0, 64, 127),)))
    scheduler.dispatch_due()
    clock.advance(0.25)  # a ends, b still holds the pedal
    scheduler.dispatch_due()
    assert ("ctl", 0, "cc", 64, 0) not in backend.calls
    clock.advance(0.25)
    scheduler.dispatch_due()
    assert backend.calls.count(("ctl", 0, "cc", 64, 0)) == 1
    scheduler.stop()


def test_pending_control_of_a_finished_note_is_not_sent_and_cancel_resets() -> None:
    clock, backend, scheduler = make()
    scheduler.schedule(event("b", duration=1.0, controls=(bend(0.0, -4096), bend(0.5, 0))))
    scheduler.dispatch_due()
    assert ("ctl", 0, "pitch_bend", None, -4096) in backend.calls
    scheduler.pause()
    assert backend.calls.count(("ctl", 0, "pitch_bend", None, 0)) == 1
    clock.advance(1.0)
    scheduler.dispatch_due()
    assert backend.calls.count(("ctl", 0, "pitch_bend", None, 0)) == 1
    scheduler.stop()


def test_backend_without_control_support_is_counted_not_hidden() -> None:
    clock, backend, scheduler = make(RecordingBackend())
    scheduler.schedule(event("a", controls=(cc(0.0, 64, 127),)))
    scheduler.dispatch_due()
    assert scheduler.snapshot().control_points_unsupported >= 1
    assert scheduler.snapshot().note_ons == 1
    scheduler.stop()


def test_pitch_bend_command_validation() -> None:
    AudioSynthCommand("pitch_bend", 1.0, 1.0, channel=0, value=-8192)
    with pytest.raises(ValueError):
        AudioSynthCommand("pitch_bend", 1.0, 1.0, channel=0, value=8192)
    with pytest.raises(ValueError):
        AudioSynthCommand("pitch_bend", 1.0, 1.0, channel=16, value=0)


def test_audio_engine_applies_controls_and_releases_pedal_on_mute(tmp_path, monkeypatch) -> None:
    import time

    import hardware_pulse.audio.audio_engine as audio_engine_module
    from hardware_pulse.config import AppConfig
    from test_audio_runtime import FakeEffects, FakeNativeSynth, FakeProcessor, FakeSoundDevice

    class BendSynth(FakeNativeSynth):
        def pitch_bend(self, channel, value):
            self.calls.append(("bend", channel, value))

    soundfont = tmp_path / "verified-by-test.sf2"
    soundfont.touch()
    native = BendSynth(44_100, soundfont)
    monkeypatch.setattr(audio_engine_module, "FluidSynthPCM", lambda *args: native)
    monkeypatch.setattr(audio_engine_module, "StatefulEffects", lambda sample_rate: FakeEffects())
    monkeypatch.setattr(audio_engine_module, "PCMProcessor", FakeProcessor)
    monkeypatch.setattr(audio_engine_module, "load_sounddevice", lambda: FakeSoundDevice())
    monkeypatch.setattr(
        audio_engine_module,
        "validate_output_device",
        lambda sounddevice, device, audio_format: (
            {"max_output_channels": 2, "default_samplerate": 44_100},
            "test output",
            1,
        ),
    )
    engine = audio_engine_module.AudioEngine(
        AppConfig(
            soundfont_path=soundfont, audio_backend="pcm", audio_queue_blocks=2, buffer_size=128
        )
    )

    def wait_for(predicate):
        deadline = time.monotonic() + 1.0
        while not predicate() and time.monotonic() < deadline:
            time.sleep(0.001)
        assert predicate()

    try:
        now = time.monotonic()
        engine.send_control_at(2, "cc", 64, 127, now, now)
        engine.send_control_at(2, "pitch_bend", None, -4096, now, now)
        wait_for(lambda: ("bend", 2, -4096) in native.calls)
        assert ("cc", 2, 64, 127) in native.calls
        with pytest.raises(ValueError):
            engine.send_control_at(2, "cc", 7, 10, now, now)  # not in the allow-list
        with pytest.raises(ValueError):
            engine.send_control_at(2, "pitch_bend", None, 9000, now, now)

        engine.set_channel_muted(2, True)
        wait_for(lambda: ("cc", 2, 64, 0) in native.calls)
        before = len(native.calls)
        engine.send_control_at(2, "cc", 64, 127, now, now)  # pedal must stay up while muted
        engine.send_control_at(2, "cc", 1, 30, now, now)
        wait_for(lambda: ("cc", 2, 1, 30) in native.calls[before:])
        assert ("cc", 2, 64, 127) not in native.calls[before:]
        state = engine.get_diagnostic_state()["command_queue"]
        assert state["pitch_bends_applied"] == 1
        assert state["control_changes_applied"] >= 2
    finally:
        engine.shutdown()


def test_all_notes_off_releases_sustain_before_cc123() -> None:
    from hardware_pulse.audio.synthesizer import release_expressive_controls

    class Recorder:
        def __init__(self):
            self.calls = []

        def cc(self, channel, controller, value):
            self.calls.append(("cc", channel, controller, value))

        def pitch_bend(self, channel, value):
            self.calls.append(("bend", channel, value))

    synth = Recorder()
    release_expressive_controls(synth, 3)
    assert synth.calls == [
        ("cc", 3, 64, 0),
        ("cc", 3, 65, 0),
        ("cc", 3, 1, 0),
        ("bend", 3, 0),
    ]
    from hardware_pulse.audio.synthesizer import FluidSynthPCM

    synth = Recorder()
    FluidSynthPCM.all_notes_off_on(object.__new__(FluidSynthPCM), synth)
    per_channel = [c for c in synth.calls if c[1] == 9]
    assert per_channel[0] == ("cc", 9, 64, 0) and per_channel[-1] == ("cc", 9, 123, 0)


def test_captured_controls_roundtrip_and_rescale_for_replay() -> None:
    from hardware_pulse.audio.diagnostic_sessions import _rescaled_controls
    from hardware_pulse.music.controls import controls_as_dicts, controls_from_dicts

    points = (cc(0.0, 65, 127), cc(0.5, 1, 60))
    record = {"duration_beats": 1.0, "controls": controls_as_dicts(points)}
    assert controls_from_dicts(record["controls"]) == points
    rescaled = _rescaled_controls(record, 2.0)
    assert [p.offset_beats for p in rescaled] == [0.0, 1.0]
    assert _rescaled_controls({"duration_beats": 1.0}, 2.0) == ()


def _engine_with_fake_synth(tmp_path, monkeypatch):
    import hardware_pulse.audio.audio_engine as audio_engine_module
    from hardware_pulse.config import AppConfig
    from test_audio_runtime import FakeEffects, FakeNativeSynth, FakeProcessor, FakeSoundDevice

    soundfont = tmp_path / "verified-by-test.sf2"
    soundfont.touch()
    native = FakeNativeSynth(44_100, soundfont)
    monkeypatch.setattr(audio_engine_module, "FluidSynthPCM", lambda *args: native)
    monkeypatch.setattr(audio_engine_module, "StatefulEffects", lambda sample_rate: FakeEffects())
    monkeypatch.setattr(audio_engine_module, "PCMProcessor", FakeProcessor)
    monkeypatch.setattr(audio_engine_module, "load_sounddevice", lambda: FakeSoundDevice())
    monkeypatch.setattr(
        audio_engine_module,
        "validate_output_device",
        lambda sounddevice, device, audio_format: (
            {"max_output_channels": 2, "default_samplerate": 44_100},
            "test output",
            1,
        ),
    )
    engine = audio_engine_module.AudioEngine(
        AppConfig(
            soundfont_path=soundfont, audio_backend="pcm", audio_queue_blocks=2, buffer_size=128
        )
    )
    return engine, native


def _wait(predicate):
    import time

    deadline = time.monotonic() + 1.0
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.001)
    assert predicate()


def test_mix_override_is_immediate_and_survives_per_event_controls(tmp_path, monkeypatch) -> None:
    engine, native = _engine_with_fake_synth(tmp_path, monkeypatch)
    try:
        engine.set_channel_controls(4, 100, 64, 90)  # value an event would carry
        _wait(lambda: ("cc", 4, 7, 100) in native.calls)
        engine.set_channel_mix_override(4, 30, None)
        _wait(lambda: ("cc", 4, 7, 30) in native.calls)  # immediate, sustained notes too
        mark = len(native.calls)
        engine.set_channel_controls(4, 110, 20, 80)  # a later event must not undo it
        _wait(lambda: ("cc", 4, 11, 80) in native.calls[mark:])
        tail = native.calls[mark:]
        assert ("cc", 4, 7, 30) in tail and ("cc", 4, 7, 110) not in tail
        assert ("cc", 4, 10, 20) in tail  # pan not overridden → event value
        mark = len(native.calls)
        engine.set_channel_mix_override(4, None, None)  # clear → last event values
        _wait(lambda: ("cc", 4, 7, 110) in native.calls[mark:])
        assert engine.mix_overrides() == {}
        with pytest.raises(ValueError):
            engine.set_channel_mix_override(16, 10, None)
        with pytest.raises(ValueError):
            engine.set_channel_mix_override(4, 128, None)
    finally:
        engine.shutdown()


def test_line_mixer_prefers_immediate_synth_route() -> None:
    from hardware_pulse.music.mixer import LineMixer

    class Audio:
        def __init__(self):
            self.overrides = []

        def set_channel_mix_override(self, channel, volume, pan):
            self.overrides.append((channel, volume, pan))

    class Composer:  # legacy source: five fixed channels
        pass

    audio = Audio()
    mixer = LineMixer(Composer(), audio)
    result = mixer.set_mix("line:bass", volume=40)
    assert result["applies"].startswith("imediato")
    assert mixer.lines()["mix_override_route"] == "synth_immediate"
    mixer.reset_mix("line:bass")
    assert audio.overrides[-1][1:] == (None, None)
