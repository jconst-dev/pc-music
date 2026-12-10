import array
import struct
import sys
import time
from types import SimpleNamespace

import pytest

from hardware_pulse.audio.audio_engine import AudioEngine
from hardware_pulse.audio.buffer import BoundedPCMBuffer
from hardware_pulse.audio.output import PCMOutputCallback
from hardware_pulse.audio.pcm import AudioFormat, AudioSynthCommand, PCMBlock
from hardware_pulse.config import AppConfig


def make_block(sequence: int, samples: tuple[float, ...] = (0.25, -0.25)) -> PCMBlock:
    order = "<" if sys.byteorder == "little" else ">"
    return PCMBlock(
        AudioFormat(),
        frames=len(samples) // 2,
        data=struct.pack(f"{order}{len(samples)}f", *samples),
        generated_at_monotonic=1.0,
        sequence=sequence,
    )


def test_pcm_contract_requires_finite_interleaved_stereo_float32() -> None:
    assert AudioFormat().sample_rate == 44_100
    assert make_block(0).duration_seconds > 0

    with pytest.raises(ValueError, match="float32"):
        AudioFormat(sample_format="int16")
    with pytest.raises(ValueError, match="estéreo"):
        AudioFormat(channels=1)
    with pytest.raises(ValueError, match="tamanho PCM"):
        PCMBlock(AudioFormat(), 1, b"\x00", 1.0, 0)
    with pytest.raises(ValueError, match="finito"):
        make_block(1, (float("nan"), 0.0))
    with pytest.raises(ValueError, match="intervalo"):
        make_block(2, (1.1, 0.0))


def test_synthesis_command_contract_validates_midi_and_monotonic_timestamps() -> None:
    command = AudioSynthCommand("note_on", 1.0, 1.1, channel=9, pitch=36, velocity=100)
    assert command.channel == 9
    with pytest.raises(ValueError, match="pitch"):
        AudioSynthCommand("note_off", 1.0, 1.0, channel=0, pitch=128)
    with pytest.raises(ValueError, match="channel"):
        AudioSynthCommand("control_change", 1.0, 1.0, channel=16, controller=10, value=64)
    with pytest.raises(ValueError, match="finito"):
        AudioSynthCommand("shutdown", 1.0, float("nan"))


def test_synthesis_command_contract_accepts_and_validates_channel_controls() -> None:
    command = AudioSynthCommand(
        "channel_controls", 1.0, 1.0, channel=12, value=90, pan=32, expression=100
    )
    assert (command.value, command.pan, command.expression) == (90, 32, 100)
    with pytest.raises(ValueError, match="pan"):
        AudioSynthCommand(
            "channel_controls", 1.0, 1.0, channel=12, value=90, pan=128, expression=100
        )


def test_bounded_pcm_buffer_drops_oldest_and_counts_overrun() -> None:
    buffer = BoundedPCMBuffer(capacity_blocks=1)
    first = make_block(1)
    second = make_block(2)

    buffer.push(first)
    buffer.push(second)

    assert buffer.occupancy_blocks == 1
    assert buffer.overruns == 1
    assert buffer.dropped_blocks == 1
    assert buffer.pop() == second
    assert buffer.pop() is None


class OutputBytes(bytearray):
    def fill(self, value: float) -> None:
        self[:] = bytes(len(self)) if value == 0.0 else bytes([int(value)]) * len(self)


def test_output_callback_copies_pcm_and_counts_safe_silence_on_underrun() -> None:
    audio_format = AudioFormat()
    buffer = BoundedPCMBuffer(capacity_blocks=2)
    buffer.push(make_block(0, (0.25, -0.25, 0.5, -0.5)))
    callback = PCMOutputCallback(audio_format, buffer)
    output = OutputBytes(4 * 2 * 4)

    callback(output, 4, None, None)
    received = array.array("f")
    received.frombytes(output)
    assert list(received) == [0.25, -0.25, 0.5, -0.5, 0.0, 0.0, 0.0, 0.0]
    assert callback.frames_consumed == 2
    assert callback.underruns == 1
    assert callback.silence_frames == 2
    assert callback.callback_errors == 0
    total, truncated, anomalies = callback.anomaly_snapshot()
    assert total == 1
    assert truncated is False
    assert anomalies[0]["kind"] == "pcm_underrun"
    assert anomalies[0]["output_frames_consumed"] == 2
    assert isinstance(anomalies[0]["monotonic_seconds"], float)


def test_output_callback_measures_large_sample_jump_between_adjacent_pcm_blocks() -> None:
    audio_format = AudioFormat()
    buffer = BoundedPCMBuffer(capacity_blocks=2)
    buffer.push(make_block(0, (0.0, 0.0, 0.1, 0.1)))
    buffer.push(make_block(1, (0.8, 0.8, 0.9, 0.9)))
    callback = PCMOutputCallback(audio_format, buffer)
    callback(OutputBytes(4 * 2 * 4), 4, None, None)

    assert callback.block_boundary_count == 1
    assert callback.block_boundary_large_delta_count == 1
    assert callback.maximum_block_boundary_delta == pytest.approx(0.7)
    assert callback.block_sequence_gaps == 0
    total, _, anomalies = callback.anomaly_snapshot()
    assert total == 1
    assert anomalies[0]["kind"] == "large_block_boundary_delta"
    assert anomalies[0]["delta"] == pytest.approx(0.7)


def test_output_callback_records_device_underflow_on_monotonic_timeline() -> None:
    callback = PCMOutputCallback(AudioFormat(), BoundedPCMBuffer(capacity_blocks=1))
    callback(OutputBytes(2 * 4), 1, None, SimpleNamespace(output_underflow=True))

    total, _, anomalies = callback.anomaly_snapshot()
    assert callback.device_underflows == 1
    assert total == 2  # device status plus the missing PCM frame
    assert [event["kind"] for event in anomalies] == ["device_underflow", "pcm_underrun"]
    assert anomalies[0]["monotonic_seconds"] <= anomalies[1]["monotonic_seconds"]


def test_headless_backend_is_explicit_and_does_not_initialize_native_audio() -> None:
    engine = AudioEngine(AppConfig(audio_backend="disabled"))
    engine.play_note("keys", 60, 100)
    engine.stop_note("keys", 60)

    assert engine.get_diagnostics().backend == "disabled"
    assert engine.get_diagnostics().state == "disabled"
    engine.shutdown()


def test_audio_controls_ignore_stale_or_low_quality_mapping_dimensions() -> None:
    engine = AudioEngine(AppConfig(audio_backend="disabled"))
    now = time.monotonic()
    dimensions = (
        SimpleNamespace(
            name="brightness",
            value=0.9,
            status="AVAILABLE",
            confidence=0.9,
            quality=0.9,
            degraded=False,
            measured_at_monotonic=now,
        ),
        SimpleNamespace(
            name="tension",
            value=1.0,
            status="AVAILABLE",
            confidence=0.1,
            quality=0.9,
            degraded=False,
            measured_at_monotonic=now,
        ),
        SimpleNamespace(
            name="energy",
            value=1.0,
            status="AVAILABLE",
            confidence=0.9,
            quality=0.9,
            degraded=False,
            measured_at_monotonic=now - 100,
        ),
    )
    engine.update_musical_controls(SimpleNamespace(dimensions=dimensions))
    assert engine._target_controls.brightness == 0.9
    assert engine._target_controls.tension == 0.5
    assert engine._target_controls.energy == 0.5
    assert engine._target_controls.dimensions_used == ("brightness",)
    engine.shutdown()


def test_audio_config_parses_and_bounds_pipeline_settings(tmp_path) -> None:
    settings = AppConfig.from_env(
        {
            "PC_MUSIC_AUDIO_BACKEND": "disabled",
            "PC_MUSIC_AUDIO_CHANNELS": "2",
            "PC_MUSIC_AUDIO_QUEUE_BLOCKS": "3",
            "PC_MUSIC_AUDIO_PREBUFFER_BLOCKS": "2",
            "PC_MUSIC_AUDIO_LATENCY": "0.1",
            "PC_MUSIC_AUDIO_MASTER_VOLUME": "0.2",
            "PC_MUSIC_AUDIO_EFFECTS_ENABLED": "false",
            "PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED": "true",
        },
        package_dir=tmp_path,
    )
    assert settings.audio_backend == "disabled"
    assert settings.audio_queue_blocks == 3
    assert settings.audio_prebuffer_blocks == 2
    assert settings.audio_latency == 0.1
    assert AppConfig().audio_latency is None
    assert settings.audio_master_volume == 0.2
    assert settings.audio_effects_enabled is False
    assert settings.audio_diagnostics_enabled is True

    with pytest.raises(ValueError, match="QUEUE_BLOCKS"):
        AppConfig(audio_queue_blocks=0)
    with pytest.raises(ValueError, match="MASTER_VOLUME"):
        AppConfig(audio_master_volume=0.75)
    with pytest.raises(ValueError, match="PREBUFFER_BLOCKS"):
        AppConfig(audio_queue_blocks=1, audio_prebuffer_blocks=2)
    for bad in (0, -0.1, 1.5, True):
        with pytest.raises(ValueError, match="AUDIO_LATENCY"):
            AppConfig(audio_latency=bad)
