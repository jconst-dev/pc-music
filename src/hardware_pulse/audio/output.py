"""PortAudio callback adapter. It only copies prepared PCM or fills safe silence."""

from __future__ import annotations

import struct
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from hardware_pulse.audio.buffer import BoundedPCMBuffer
from hardware_pulse.audio.pcm import AudioFormat, PCMBlock


class PCMOutputCallback:
    def __init__(
        self,
        audio_format: AudioFormat,
        buffer: BoundedPCMBuffer,
        *,
        on_buffer_space: Callable[[], None] | None = None,
        record_anomalies: bool = True,
    ) -> None:
        self.audio_format = audio_format
        self.buffer = buffer
        self.frames_consumed = 0
        self.underruns = 0
        self.silence_frames = 0
        self.callback_errors = 0
        self.device_underflows = 0
        self.callback_durations_ms: deque[float] = deque(maxlen=4096)
        self.anomaly_events: deque[dict[str, int | float | str]] = deque(maxlen=16_384)
        self.anomaly_event_total = 0
        self.block_boundary_count = 0
        self.block_boundary_large_delta_count = 0
        self.block_sequence_gaps = 0
        self.maximum_block_boundary_delta = 0.0
        self._previous_last_frame: tuple[float, float] | None = None
        self._previous_sequence: int | None = None
        self._on_buffer_space = on_buffer_space
        self._record_anomalies = record_anomalies
        self._current: PCMBlock | None = None
        self._offset_frames = 0
        self.recorder: Any | None = None  # DeviceStreamRecorder (diagnostic, off by default)
        # Phase 13 user recordings; replaced as a whole tuple (atomic swap).
        self.extra_recorders: tuple[Any, ...] = ()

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
                self._record_anomaly("device_underflow")
            outdata.fill(0.0)
            target = memoryview(outdata).cast("B")
            frame_bytes = self.audio_format.channels * 4
            target_frame = 0
            while target_frame < frames:
                if self._current is None:
                    self._current = self.buffer.pop()
                    self._offset_frames = 0
                    if self._current is not None and self._on_buffer_space is not None:
                        self._on_buffer_space()
                    if self._current is None:
                        self.underruns += 1
                        self.silence_frames += frames - target_frame
                        self._record_anomaly(
                            "pcm_underrun", silence_frames=frames - target_frame
                        )
                        self._previous_last_frame = None
                        break
                    self._measure_block_boundary(self._current)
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
                    byte_offset = (self._current.frames - 1) * frame_bytes
                    self._previous_last_frame = struct.unpack_from(
                        "=ff", self._current.data, byte_offset
                    )
                    self._previous_sequence = self._current.sequence
                    self._current = None
                    self._offset_frames = 0
            if self.recorder is not None:
                self.recorder.offer(target, frames)
            for extra in self.extra_recorders:
                extra.offer(target, frames)
        except Exception:
            self.callback_errors += 1
            self._record_anomaly("callback_error")
            try:
                outdata.fill(0.0)
            except Exception:
                pass
        finally:
            duration = (time.perf_counter() - started) * 1000.0
            self.callback_durations_ms.append(duration)

    def _measure_block_boundary(self, block: PCMBlock) -> None:
        if self._previous_sequence is not None:
            self.block_boundary_count += 1
            if block.sequence != self._previous_sequence + 1:
                self.block_sequence_gaps += 1
                self._record_anomaly(
                    "block_sequence_gap",
                    previous_sequence=self._previous_sequence,
                    sequence=block.sequence,
                )
        if self._previous_last_frame is None:
            return
        first_frame = struct.unpack_from("=ff", block.data, 0)
        delta = max(
            abs(first_frame[0] - self._previous_last_frame[0]),
            abs(first_frame[1] - self._previous_last_frame[1]),
        )
        self.maximum_block_boundary_delta = max(self.maximum_block_boundary_delta, delta)
        if delta > 0.5:
            self.block_boundary_large_delta_count += 1
            self._record_anomaly(
                "large_block_boundary_delta",
                sequence=block.sequence,
                delta=delta,
            )

    def _record_anomaly(self, kind: str, **details: int | float) -> None:
        """Keep a bounded monotonic trace so PCM events can be compared with MIDI events."""
        if not self._record_anomalies:
            return
        self.anomaly_event_total += 1
        self.anomaly_events.append(
            {
                "kind": kind,
                "monotonic_seconds": time.monotonic(),
                "output_frames_consumed": self.frames_consumed,
                **details,
            }
        )

    def anomaly_snapshot(self) -> tuple[int, bool, list[dict[str, int | float | str]]]:
        for _ in range(3):
            total = self.anomaly_event_total
            try:
                events = [dict(event) for event in self.anomaly_events]
            except RuntimeError:
                continue
            return total, total > len(events), events
        return self.anomaly_event_total, True, []

    def anomaly_counts(self) -> tuple[int, int, bool]:
        total = self.anomaly_event_total
        capacity = self.anomaly_events.maxlen or 0
        return total, capacity, total > capacity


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
