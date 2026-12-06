import pytest

from hardware_pulse.audio.effects import StatefulEffects
from hardware_pulse.audio.pcm import AudioControls, AudioFormat
from hardware_pulse.audio.processor import PCMProcessor

np = pytest.importorskip("numpy")
pedalboard = pytest.importorskip("pedalboard")


def sine(frequency: float, sample_rate: int, frames: int, amplitude: float = 0.5):
    times = np.arange(frames, dtype=np.float64) / sample_rate
    signal = amplitude * np.sin(2 * np.pi * frequency * times)
    return np.vstack((signal, signal)).astype(np.float32)


def rms(samples) -> float:
    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))


def test_lowpass_filter_attenuates_frequencies_above_cutoff() -> None:
    sample_rate = 44_100
    frames = sample_rate
    source_low = sine(200, sample_rate, frames)
    source_high = sine(8_000, sample_rate, frames)
    plugin = pedalboard.LowpassFilter(cutoff_frequency_hz=1_000)
    board = pedalboard.Pedalboard([plugin])

    low = board.process(source_low, sample_rate, reset=True)
    high = board.process(source_high, sample_rate, reset=True)

    assert rms(high[:, 2_000:]) < rms(source_high[:, 2_000:]) * 0.2
    assert rms(low[:, 2_000:]) > rms(high[:, 2_000:]) * 5


def test_gain_plugin_has_expected_linear_amplitude_ratio() -> None:
    source = sine(440, 44_100, 8_192, amplitude=0.1)
    board = pedalboard.Pedalboard([pedalboard.Gain(gain_db=6.0)])

    output = board.process(source, 44_100, reset=True)

    assert rms(output) / rms(source) == pytest.approx(10 ** (6 / 20), rel=0.02)


def test_delay_and_reverb_keep_state_between_blocks() -> None:
    sample_rate = 44_100
    frames = 512
    delay_board = pedalboard.Pedalboard(
        [pedalboard.Delay(delay_seconds=(frames + 1) / sample_rate, feedback=0.0, mix=0.5)]
    )
    impulse = np.zeros((2, frames), dtype=np.float32)
    impulse[:, 0] = 0.5
    silence = np.zeros_like(impulse)
    delay_board.process(impulse, sample_rate, reset=False)
    delayed = delay_board.process(silence, sample_rate, reset=False)
    assert rms(delayed) > 1e-5

    reverb_board = pedalboard.Pedalboard(
        [pedalboard.Reverb(room_size=0.8, wet_level=0.7, dry_level=0.0)]
    )
    reverb_outputs = [reverb_board.process(impulse, sample_rate, reset=False)]
    reverb_outputs.extend(reverb_board.process(silence, sample_rate, reset=False) for _ in range(4))
    assert rms(reverb_outputs[0]) == 0
    assert any(rms(block) > 0 for block in reverb_outputs[1:])


def test_project_processor_changes_pcm_and_enforces_safe_peak() -> None:
    sample_rate = 44_100
    frames = 512
    source = sine(440, sample_rate, frames, amplitude=0.9)
    signed = np.rint(np.clip(source.T.reshape(-1), -1, 1) * 32_767).astype(np.int16)
    effects = StatefulEffects(sample_rate)
    processor = PCMProcessor(AudioFormat(sample_rate=sample_rate), effects)

    result = processor.process_s16(
        signed,
        frames,
        AudioControls(master_volume=0.5, effects_enabled=True),
        sequence=1,
        generated_at_monotonic=1.0,
        synthesis_ms=0.2,
    )
    output = np.frombuffer(result.block.data, dtype=np.float32).reshape(frames, 2).T

    assert result.block.frames == frames
    assert result.dsp_ms >= 0
    assert result.peak <= 0.98
    assert result.rms > 0
    assert np.isfinite(output).all()
    assert not np.array_equal(output, source)


def test_stateful_effects_support_dry_bypass_and_individual_plugin_selection() -> None:
    sample_rate = 44_100
    source = sine(440, sample_rate, 2_048, amplitude=0.2)
    effects = StatefulEffects(sample_rate)

    dry = effects.process(
        source,
        AudioControls(effects_enabled=True, enabled_effects=()),
    )
    assert np.array_equal(dry, source)

    lowpass = effects.process(
        source,
        AudioControls(
            effects_enabled=True,
            brightness=0.0,
            enabled_effects=("lowpass",),
        ),
    )
    assert lowpass.shape == source.shape
    assert np.isfinite(lowpass).all()
    assert not np.array_equal(lowpass, source)

    bypass_transition = effects.process(
        source,
        AudioControls(effects_enabled=False, enabled_effects=()),
    )
    assert np.isfinite(bypass_transition).all()
    assert np.array_equal(bypass_transition[:, -1], source[:, -1])

    for effect in (
        "compressor",
        "distortion",
        "bitcrusher",
        "delay",
        "reverb",
        "limiter",
    ):
        output = effects.process(
            source,
            AudioControls(effects_enabled=True, enabled_effects=(effect,)),
        )
        assert output.shape == source.shape
        assert np.isfinite(output).all()
