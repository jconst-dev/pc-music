"""PortAudio callback adapter. It only copies prepared PCM or fills safe silence."""

from __future__ import annotations

import time
from collections import deque
from typing import Any

from hardware_pulse.audio.buffer import BoundedPCMBuffer
from hardware_pulse.audio.pcm import AudioFormat, PCMBlock


class PCMOutputCallback:
    def __init__(self, audio_format: AudioFormat, buffer: BoundedPCMBuffer) -> None:
        self.audio_format = audio_format
        self.buffer = buffer
        self.frames_consumed = 0
        self.underruns = 0
        self.silence_frames = 0
        self.callback_errors = 0
        self.device_underflows = 0
        self.callback_durations_ms: deque[float] = deque(maxlen=4096)
        self._current: PCMBlock | None = None
        self._offset_frames = 0

    @property
    def queued_frames(self) -> int:
        remaining = 0
        if self._current is not None:
            remaining = max(0, self._current.frames - self._offset_frames)
        return remaining + self.buffer.queued_frames

    def __call__(
        self,
        outdata: Any,
        frames: int,
        time_info: Any,
        status: Any,
    ) -> None:
        del time_info
        started = time.perf_counter()
        try:
            if getattr(status, "output_underflow", False):
                self.device_underflows += 1
            outdata.fill(0.0)
            target = memoryview(outdata).cast("B")
            frame_bytes = self.audio_format.channels * 4
            target_frame = 0
            while target_frame < frames:
                if self._current is None:
                    self._current = self.buffer.pop()
                    self._offset_frames = 0
                    if self._current is None:
                        self.underruns += 1
                        self.silence_frames += frames - target_frame
                        break
                if self._current.audio_format != self.audio_format:
                    self.callback_errors += 1
                    self._current = None
                    self._offset_frames = 0
                    continue
                available = self._current.frames - self._offset_frames
                copied = min(available, frames - target_frame)
                source_start = self._offset_frames * frame_bytes
                source_end = source_start + copied * frame_bytes
                target_start = target_frame * frame_bytes
                target_end = target_start + copied * frame_bytes
                target[target_start:target_end] = self._current.data[source_start:source_end]
                target_frame += copied
                self._offset_frames += copied
                self.frames_consumed += copied
                if self._offset_frames == self._current.frames:
                    self._current = None
                    self._offset_frames = 0
        except Exception:
            self.callback_errors += 1
            try:
                outdata.fill(0.0)
            except Exception:
                pass
        finally:
            duration = (time.perf_counter() - started) * 1000.0
            self.callback_durations_ms.append(duration)


def enumerate_output_devices() -> tuple[dict[str, object], ...]:
    """Enumerate output endpoints only on explicit request; no device opens here."""
    try:
        import sounddevice
    except (ImportError, OSError) as exc:
        raise RuntimeError("sounddevice/PortAudio não está disponível.") from exc
    devices = sounddevice.query_devices()
    selected: list[dict[str, object]] = []
    for index, device in enumerate(devices):
        if int(device.get("max_output_channels", 0)) < 2:
            continue
        selected.append(
            {
                "index": index,
                "name": str(device.get("name", "")),
                "max_output_channels": int(device["max_output_channels"]),
                "default_samplerate": float(device.get("default_samplerate", 0.0)),
                "hostapi": int(device.get("hostapi", -1)),
            }
        )
    return tuple(selected)
