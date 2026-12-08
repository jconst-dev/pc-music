"""Phase 12.1.1: diagnostic recording of the PCM delivered to the device."""

from __future__ import annotations

import wave

import pytest

np = pytest.importorskip("numpy")

from hardware_pulse.audio.buffer import BoundedPCMBuffer  # noqa: E402
from hardware_pulse.audio.output import PCMOutputCallback  # noqa: E402
from hardware_pulse.audio.pcm import AudioFormat, PCMBlock  # noqa: E402
from hardware_pulse.audio.recorder import QUEUE_BLOCKS, DeviceStreamRecorder  # noqa: E402
from hardware_pulse.config import AppConfig, ConfigurationError  # noqa: E402

RATE = 48_000
FRAMES = 256


def _block(sequence: int, value: float) -> PCMBlock:
    data = np.full(FRAMES * 2, value, dtype=np.float32).tobytes()
    return PCMBlock(AudioFormat(sample_rate=RATE), FRAMES, data, 0.0, sequence)


def test_recorder_captures_exact_callback_output_including_underrun_silence(tmp_path) -> None:
    fmt = AudioFormat(sample_rate=RATE)
    buffer = BoundedPCMBuffer(8)
    callback = PCMOutputCallback(fmt, buffer)
    recorder = DeviceStreamRecorder(tmp_path / "dev.wav", RATE, 2, max_seconds=10)
    recorder.start()
    callback.recorder = recorder
    buffer.push(_block(0, 0.25))
    for _ in range(2):  # second call underruns -> silence must be recorded too
        out = np.zeros((FRAMES, 2), dtype=np.float32)
        callback(out, FRAMES, None, None)
    recorder.stop()
    assert callback.underruns == 1
    with wave.open(str(tmp_path / "dev.wav"), "rb") as wav:
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").reshape(-1, 2)
    assert pcm.shape == (2 * FRAMES, 2)
    assert np.all(pcm[:FRAMES] == round(0.25 * 32767))
    assert np.all(pcm[FRAMES:] == 0)
    snap = recorder.snapshot()
    assert snap["complete"] and snap["frames_written"] == 2 * FRAMES


def test_offer_never_blocks_and_counts_drops_when_writer_lags(tmp_path) -> None:
    recorder = DeviceStreamRecorder(tmp_path / "x.wav", RATE, 2, max_seconds=100)
    payload = memoryview(bytes(FRAMES * 8))
    for _ in range(QUEUE_BLOCKS + 5):  # writer not started: queue fills
        recorder.offer(payload, FRAMES)
    assert recorder.dropped_blocks == 5
    assert recorder.snapshot()["complete"] is False


def test_recording_stops_at_limit(tmp_path) -> None:
    recorder = DeviceStreamRecorder(tmp_path / "x.wav", RATE, 2, max_seconds=FRAMES / RATE)
    payload = memoryview(bytes(FRAMES * 8))
    recorder.offer(payload, FRAMES)
    recorder.offer(payload, FRAMES)
    assert recorder.frames_offered == FRAMES and recorder.stopped_at_limit


def test_config_reads_record_path_and_validates_limit(tmp_path) -> None:
    config = AppConfig.from_env(
        {"PC_MUSIC_AUDIO_RECORD_PATH": str(tmp_path / "r.wav")}, package_dir=tmp_path
    )
    assert config.audio_record_path == (tmp_path / "r.wav").resolve()
    assert AppConfig.from_env({}, package_dir=tmp_path).audio_record_path is None
    with pytest.raises(ConfigurationError):
        AppConfig.from_env({"PC_MUSIC_AUDIO_RECORD_MAX_SECONDS": "0"}, package_dir=tmp_path)


def test_wav_header_is_valid_before_stop(tmp_path) -> None:
    """A killed process must still leave a readable WAV (header rewritten per drain)."""
    import time

    recorder = DeviceStreamRecorder(tmp_path / "live.wav", RATE, 2, max_seconds=10)
    recorder.start()
    recorder.offer(memoryview(np.full(FRAMES * 2, 0.5, dtype=np.float32).tobytes()), FRAMES)
    deadline = time.monotonic() + 3
    while recorder.frames_written < FRAMES and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.05)
    with wave.open(str(tmp_path / "live.wav"), "rb") as wav:
        assert wav.getnframes() == FRAMES
    recorder.stop()
