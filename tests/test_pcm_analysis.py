"""Phase 12.1.1: objective PCM checks and block-processing continuity of the real DSP chain."""

from __future__ import annotations

import wave

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pedalboard")

from hardware_pulse.audio.effects import StatefulEffects  # noqa: E402
from hardware_pulse.audio.pcm import AudioControls, AudioFormat  # noqa: E402
from hardware_pulse.audio.pcm_analysis import analyze_pcm, read_wav  # noqa: E402
from hardware_pulse.audio.processor import PCMProcessor  # noqa: E402

RATE = 48_000


def tone(seconds: float = 1.0, frequency: float = 440.0, amplitude: float = 0.5):
    t = np.arange(int(RATE * seconds)) / RATE
    mono = amplitude * np.sin(2 * np.pi * frequency * t)
    return np.column_stack([mono, mono])


def test_clean_sine_has_no_candidates_clipping_or_dropouts() -> None:
    result = analyze_pcm(tone(), RATE, block_size=256)
    assert result["discontinuity_candidates"] == 0
    assert result["clipped_samples"] == 0
    assert result["dropouts"] == 0


def test_step_at_block_boundaries_is_detected_and_block_aligned() -> None:
    signal = tone()
    for boundary in (256 * 40, 256 * 90, 256 * 150):
        signal[boundary:] += 0.2  # DC step = classic block-boundary click
    result = analyze_pcm(signal, RATE, block_size=256)
    assert result["discontinuity_candidates"] == 3
    assert result["block_alignment"]["aligned"] == 3
    assert result["block_alignment"]["fraction"] == 1.0


def test_dropout_and_clipping_are_reported() -> None:
    signal = tone(amplitude=1.2)
    signal[20_000:20_480] = 0.0  # ~10 ms of exact digital silence mid-signal
    result = analyze_pcm(signal, RATE)
    assert result["dropouts"] == 1
    assert result["dropout_total_ms"] == pytest.approx(480 / RATE * 1000)
    assert result["clipped_samples"] > 0


def test_leading_and_trailing_silence_is_not_a_dropout() -> None:
    signal = np.concatenate([np.zeros((4800, 2)), tone(0.5), np.zeros((4800, 2))])
    assert analyze_pcm(signal, RATE)["dropouts"] == 0


def test_wav_round_trip(tmp_path) -> None:
    path = tmp_path / "x.wav"
    data = (tone() * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(data.tobytes())
    frames, rate = read_wav(str(path))
    assert rate == RATE and frames.shape == (RATE, 2)


@pytest.mark.parametrize("block", [128, 256, 512, 1024])
def test_real_dsp_chain_is_continuous_across_blocks_and_control_changes(block) -> None:
    """Continuous input through the real PCMProcessor (Pedalboard chain) in blocks,
    with master-volume changes, mute/unmute and effect bypass toggles: the output
    must contain no block-boundary discontinuities and no clipping."""
    source = tone(seconds=3.0, frequency=220.0, amplitude=0.6)
    signed = np.rint(source * 32767).astype(np.int16)
    processor = PCMProcessor(AudioFormat(sample_rate=RATE), StatefulEffects(RATE))
    schedule = [
        AudioControls(master_volume=0.3),
        AudioControls(master_volume=0.8),
        AudioControls(master_volume=0.8, muted=True),
        AudioControls(master_volume=0.5),
        AudioControls(master_volume=0.5, effects_enabled=False),
        AudioControls(master_volume=0.5, effects_enabled=True),
    ]
    blocks = []
    total = signed.shape[0] // block
    for index in range(total):
        controls = schedule[min(len(schedule) - 1, index * len(schedule) // total)]
        chunk = signed[index * block : (index + 1) * block].reshape(-1)
        result = processor.process_s16(
            chunk,
            block,
            controls,
            sequence=index,
            generated_at_monotonic=float(index),
            synthesis_ms=0.0,
        )
        blocks.append(np.frombuffer(result.block.data, dtype=np.float32).reshape(block, 2))
    output = np.concatenate(blocks)
    analysis = analyze_pcm(output, RATE, block_size=block)
    assert analysis["clipped_samples"] == 0
    assert analysis["block_alignment"]["aligned"] == 0, analysis["discontinuity_seconds"]
