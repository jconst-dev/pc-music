"""Diagnostic recording of the exact PCM handed to the audio device (Phase 12.1.1).

Off by default (``PC_MUSIC_AUDIO_RECORD_PATH``). The device callback only calls
:meth:`DeviceStreamRecorder.offer`, which appends an immutable ``bytes`` copy of
the frames it just wrote — including the silence it filled on an underrun — to a
bounded deque, never blocks and never allocates beyond that copy. A writer thread
converts to 16-bit WAV, keeping the header valid after every write. If the
writer falls behind, blocks are counted as ``dropped_blocks`` and the recording
is marked incomplete (gaps would otherwise look like dropouts in the analysis).

This is the post-DSP signal *as delivered to PortAudio*, not acoustic output:
a device-level underflow after the callback is reported by PortAudio flags, not
visible here.
"""

from __future__ import annotations

import threading
from collections import deque
from pathlib import Path
from typing import Any

QUEUE_BLOCKS = 1024


class DeviceStreamRecorder:
    """Record the PCM delivered to PortAudio.

    Diagnostic use (Phase 12.1): ``atomic=False``, 16-bit without dither,
    written in place. User recordings (Phase 13): ``atomic=True`` writes
    ``<name>.part`` and publishes it only in :meth:`finalize`; ``fmt`` may be
    ``pcm16`` (TPDF dither), ``pcm24`` or ``float32``; :meth:`pause` makes
    :meth:`offer` skip blocks (the skipped time is counted, not recorded).
    """

    def __init__(
        self,
        path: Path,
        sample_rate: int,
        channels: int,
        *,
        max_seconds: float,
        fmt: str = "pcm16",
        dither: bool = False,
        atomic: bool = False,
    ) -> None:
        if max_seconds <= 0:
            raise ValueError("max_seconds precisa ser positivo.")
        from hardware_pulse.recording.wavio import IncrementalWavWriter

        self.sample_rate = sample_rate
        self.channels = channels
        self.max_frames = int(max_seconds * sample_rate)
        self.atomic = atomic
        self._writer = IncrementalWavWriter(
            Path(path), sample_rate=sample_rate, channels=channels, fmt=fmt, dither=dither
        )
        if not atomic:
            self._writer.path = self._writer.final_path
        self.path = self._writer.path
        self.final_path = self._writer.final_path
        self.frames_offered = 0
        self.frames_written = 0
        self.frames_skipped_paused = 0
        self.dropped_blocks = 0
        self.queue_high_water = 0
        self.stopped_at_limit = False
        self.paused = False
        self.cancelled = False
        self.finalized = False
        self.error: str | None = None
        self._queue: deque[bytes] = deque()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._frame_bytes = 4 * channels

    # --------------------------------------------------------------- callback side
    def offer(self, data: Any, frames: int) -> None:
        """Called from the audio callback: O(1), non-blocking."""
        if self.paused:
            self.frames_skipped_paused += frames
            return
        if self.frames_offered >= self.max_frames:
            self.stopped_at_limit = True
            return
        if len(self._queue) >= QUEUE_BLOCKS:
            self.dropped_blocks += 1
            return
        self._queue.append(bytes(data[: frames * self._frame_bytes]))
        self.frames_offered += frames
        self._wake.set()

    # --------------------------------------------------------------- control
    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def start(self) -> None:
        self._writer.open()
        self._thread = threading.Thread(
            target=self._run, name="hardware-pulse-device-recorder", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        """Drain the queue; the header is rewritten after every drain so the file
        is valid up to the last drain even if the process is killed."""
        import numpy as np

        try:
            while True:
                self._wake.wait(0.5)
                self._wake.clear()
                wrote = False
                self.queue_high_water = max(self.queue_high_water, len(self._queue))
                while self._queue:
                    chunk = self._queue.popleft()
                    samples = np.frombuffer(chunk, dtype=np.float32)
                    self._writer.write(samples.reshape(-1, self.channels))
                    self.frames_written += samples.size // self.channels
                    wrote = True
                if wrote:
                    self._writer.flush()
                if self._stop.is_set() and not self._queue:
                    break
        except Exception as exc:  # recording must never take the audio down
            self.error = f"{type(exc).__name__}: {exc}"

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
        if not self.atomic and self.error is None:
            try:
                self._writer.close()
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"

    def finalize(self) -> Path:
        """Stop and atomically publish the WAV (user recordings)."""
        self.stop()
        if self.error is not None:
            raise RuntimeError(f"Gravação falhou: {self.error}")
        path = self._writer.finalize()
        self.finalized = True
        return path

    def cancel(self) -> None:
        self.cancelled = True
        self.stop()
        self._writer.discard()

    def snapshot(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "frames_offered": self.frames_offered,
            "frames_written": self.frames_written,
            "seconds_written": self.frames_written / self.sample_rate,
            "seconds_skipped_paused": self.frames_skipped_paused / self.sample_rate,
            "bytes_written": self._writer.data_bytes,
            "format": self._writer.fmt,
            "dither": "tpdf" if self._writer.dither else None,
            "dropped_blocks": self.dropped_blocks,
            "queue_high_water": self.queue_high_water,
            "queue_capacity": QUEUE_BLOCKS,
            "peak": round(self._writer.peak, 6),
            "clipped_samples": self._writer.clipped_samples,
            "paused": self.paused,
            "complete": self.dropped_blocks == 0 and self.error is None,
            "stopped_at_limit": self.stopped_at_limit,
            "error": self.error,
            "semantics": "PCM pós-DSP entregue ao PortAudio (inclui silêncio de underrun); "
            "não é o sinal acústico",
        }
