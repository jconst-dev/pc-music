"""Phase 13: incremental WAV writer (controlled synthetic signals only)."""

import wave

import numpy as np
import pytest

from hardware_pulse.recording.wavio import IncrementalWavWriter, inspect_wav


def _sine(frames, rate=48000, amp=0.5):
    t = np.arange(frames) / rate
    mono = (amp * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    return np.stack([mono, -mono], axis=1)


@pytest.mark.parametrize(
    ("fmt", "width", "tag"), [("pcm16", 2, 1), ("pcm24", 3, 1), ("float32", 4, 3)]
)
def test_formats_have_consistent_headers_and_exact_frame_counts(tmp_path, fmt, width, tag):
    writer = IncrementalWavWriter(tmp_path / "x.wav", sample_rate=48000, fmt=fmt)
    writer.open()
    for _ in range(10):
        writer.write(_sine(4801))
    path = writer.finalize()
    info = inspect_wav(path)
    assert info["consistent"] and info["format_tag"] == tag
    assert info["frames"] == 48010 and info["block_align"] == 2 * width
    assert not (tmp_path / "x.wav.part").exists()


def test_pcm16_and_pcm24_values_match_source_within_one_lsb(tmp_path):
    source = _sine(2048)
    for fmt, scale in (("pcm16", 32767), ("pcm24", 8388607)):
        writer = IncrementalWavWriter(
            tmp_path / f"{fmt}.wav", sample_rate=48000, fmt=fmt, dither=False
        )
        writer.open()
        writer.write(source)
        path = writer.finalize()
        raw = path.read_bytes()[44:]
        if fmt == "pcm16":
            values = np.frombuffer(raw, "<i2").astype(np.float64)
        else:
            b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
            values = (b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)).astype(np.int32)
            values = np.where(values >= 1 << 23, values - (1 << 24), values).astype(np.float64)
        assert np.max(np.abs(values - source.reshape(-1) * scale)) <= 1.0


def test_tpdf_dither_is_bounded_and_decorrelates_quantisation(tmp_path):
    quiet = np.full((48000, 2), 0.3 / 32767, dtype=np.float32)  # 0.3 LSB
    writer = IncrementalWavWriter(tmp_path / "d.wav", sample_rate=48000, fmt="pcm16", dither=True)
    writer.open()
    writer.write(quiet)
    path = writer.finalize()
    values = np.frombuffer(path.read_bytes()[44:], "<i2")
    assert np.max(np.abs(values)) <= 2  # +-1 LSB dither plus rounding
    assert abs(values.mean() - 0.3) < 0.05  # mean preserved (no truncation to 0)


def test_standard_library_reader_accepts_pcm_output(tmp_path):
    writer = IncrementalWavWriter(tmp_path / "s.wav", sample_rate=44100, channels=1, fmt="pcm16")
    writer.open()
    writer.write(_sine(1000, rate=44100)[:, 0])
    path = writer.finalize()
    with wave.open(str(path)) as handle:
        assert handle.getnchannels() == 1 and handle.getframerate() == 44100
        assert handle.getnframes() == 1000


def test_partial_file_is_valid_before_finalize_and_discard_removes_it(tmp_path):
    writer = IncrementalWavWriter(tmp_path / "p.wav", sample_rate=48000)
    writer.open()
    writer.write(_sine(1000))
    writer.flush()  # what the periodic flush leaves on disk if the process dies
    info = inspect_wav(writer.path)
    assert info["frames"] == 1000 and info["consistent"]
    assert writer.path.name.endswith(".part") and not writer.final_path.exists()
    writer.discard()
    assert not writer.path.exists()


def test_never_overwrites_and_counts_clipping(tmp_path):
    (tmp_path / "taken.wav").write_bytes(b"x")
    writer = IncrementalWavWriter(tmp_path / "taken.wav", sample_rate=48000)
    writer.open()
    writer.write(np.full((10, 2), 1.5, dtype=np.float32))
    assert writer.clipped_samples == 20
    with pytest.raises(FileExistsError):
        writer.finalize()
    assert (tmp_path / "taken.wav").read_bytes() == b"x"
