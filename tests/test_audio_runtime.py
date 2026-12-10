import time
from pathlib import Path

import pytest

import hardware_pulse.audio.audio_engine as audio_engine_module
from hardware_pulse.audio.pcm import PCMBlock
from hardware_pulse.audio.processor import ProcessedBlock
from hardware_pulse.config import AppConfig


class FakeNativeSynth:
    def __init__(self, sample_rate, soundfont_path, native_library_path=None):
        self.synth = self
        self.calls = []
        self.closed = False

    def render_s16(self, frames):
        return [0] * (frames * 2)

    def note_on(self, channel, pitch, velocity):
        self.calls.append(("on", channel, pitch, velocity))

    def note_off(self, channel, pitch):
        self.calls.append(("off", channel, pitch))

    def control_change(self, channel, controller, value):
        self.calls.append(("cc", channel, controller, value))

    def all_notes_off(self):
        self.calls.append(("all_off",))

    def shutdown(self):
        self.closed = True


class FakeEffects:
    board = object()


class FakeProcessor:
    def __init__(self, audio_format, effects):
        self.audio_format = audio_format

    def process_s16(
        self,
        samples,
        frames,
        controls,
        *,
        sequence,
        generated_at_monotonic,
        synthesis_ms,
    ):
        block = PCMBlock(
            self.audio_format,
            frames,
            bytes(frames * 2 * 4),
            generated_at_monotonic,
            sequence,
        )
        return ProcessedBlock(block, synthesis_ms, 0.1, 0.0, 0.0, 0, 0)


class FakeStream:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.callback = kwargs["callback"]
        self.latency = 0.012
        self.started = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        self.started = False

    def close(self):
        self.closed = True


class FakeSoundDevice:
    OutputStream = FakeStream


def test_pcm_backend_serializes_synth_access_and_measures_block_quantization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    config = AppConfig(
        soundfont_path=soundfont,
        audio_backend="pcm",
        audio_queue_blocks=2,
        buffer_size=128,
    )
    engine = audio_engine_module.AudioEngine(config)
    assert engine._stream.started is True
    assert engine._stream.kwargs["latency"] == "low"
    assert engine._buffer.occupancy_blocks <= config.audio_queue_blocks
    assert (
        engine.get_diagnostic_state()["prebuffer"]["blocks_at_stream_start"]
        == config.audio_prebuffer_blocks
    )

    now = time.monotonic()
    engine.play_note_at("keys", 60, 100, now - 0.01, now)
    deadline = time.monotonic() + 1.0
    while not any(call[0] == "on" for call in native.calls) and time.monotonic() < deadline:
        time.sleep(0.001)
    assert ("on", 0, 60, 100) in native.calls

    output = bytearray(config.buffer_size * 2 * 4)

    class Buffer(bytearray):
        def fill(self, value):
            self[:] = bytes(len(self))

    callback_output = Buffer(output)
    engine._callback(callback_output, config.buffer_size, None, None)
    deadline = time.monotonic() + 1.0
    while engine.get_diagnostics().command_to_render_count == 0 and time.monotonic() < deadline:
        time.sleep(0.001)
    diagnostics = engine.get_diagnostics()
    assert diagnostics.command_to_render_count == 1
    assert diagnostics.block_boundary_quantization_frames == config.buffer_size
    assert diagnostics.maximum_quantization_error_frames >= 0
    detailed = engine.get_diagnostic_state()
    assert detailed["render_timing"]["maximum_deadline_lateness_frames"] == (
        diagnostics.maximum_quantization_error_frames
    )
    assert detailed["command_queue"]["wait_count"] > 0

    engine.stop_note("keys", 60)
    deadline = time.monotonic() + 1.0
    while not any(call[0] == "off" for call in native.calls) and time.monotonic() < deadline:
        time.sleep(0.001)
    engine.shutdown()

    assert ("off", 0, 60) in native.calls
    assert native.closed is True
    assert engine.get_diagnostics().state == "stopped"


def test_prebuffer_larger_than_one_block_fills_before_the_stream_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Regression: the producer paused after its first block until the stream
    # started, so PC_MUSIC_AUDIO_PREBUFFER_BLOCKS > 1 always timed out at startup.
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
    config = AppConfig(
        soundfont_path=soundfont,
        audio_backend="pcm",
        audio_queue_blocks=4,
        audio_prebuffer_blocks=3,
        audio_latency=0.1,
        buffer_size=128,
    )
    engine = audio_engine_module.AudioEngine(config)
    try:
        assert engine._stream.started is True
        assert engine._stream.kwargs["latency"] == 0.1
        prebuffer = engine.get_diagnostic_state()["prebuffer"]
        assert prebuffer["blocks_at_stream_start"] >= 3
        assert engine._buffer.occupancy_blocks <= config.audio_queue_blocks
    finally:
        engine.shutdown()


def test_diagnostic_role_mute_is_applied_on_synth_worker_without_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    settings = AppConfig(
        soundfont_path=soundfont,
        audio_backend="pcm",
        audio_diagnostics_enabled=True,
        audio_queue_blocks=2,
        buffer_size=128,
    )
    engine = audio_engine_module.AudioEngine(settings)
    stream = engine._stream

    engine.set_role_muted("lead", True)
    engine.play_note("lead", 60, 100)
    deadline = time.monotonic() + 1.0
    while engine._suppressed_note_ons == 0 and time.monotonic() < deadline:
        time.sleep(0.001)
    assert engine._role_mutes["lead"] is True
    assert engine._suppressed_note_ons == 1
    assert not any(call[0] == "on" and call[1] == 3 for call in native.calls)

    engine.set_role_muted("lead", False)
    engine.play_note("lead", 62, 100)
    deadline = time.monotonic() + 1.0
    while (
        not any(call == ("on", 3, 62, 100) for call in native.calls) and time.monotonic() < deadline
    ):
        time.sleep(0.001)
    assert any(call == ("on", 3, 62, 100) for call in native.calls)
    assert engine._stream is stream

    engine.set_effect_selection(["delay"])
    state = engine.get_diagnostic_state()
    assert state["effects"]["selected"] == ["delay"]
    assert state["roles"]["lead"]["suppressed_note_ons"] == 1
    assert state["roles"]["keys"]["suppressed_note_ons"] == 0
    engine.shutdown()
