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
    def __init__(self, path: Path, sample_rate: int, channels: int, *, max_seconds: float) -> None:
        if max_seconds <= 0:
            raise ValueError("max_seconds precisa ser positivo.")
        self.path = Path(path)
        self.sample_rate = sample_rate
        self.channels = channels
        self.max_frames = int(max_seconds * sample_rate)
        self.frames_offered = 0
        self.frames_written = 0
        self.dropped_blocks = 0
        self.stopped_at_limit = False
        self.error: str | None = None
        self._queue: deque[bytes] = deque()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._frame_bytes = 4 * channels

    # --------------------------------------------------------------- callback side
    def offer(self, data: Any, frames: int) -> None:
        """Called from the audio callback: O(1), non-blocking."""
        if self.frames_offered >= self.max_frames:
            self.stopped_at_limit = True
            return
        if len(self._queue) >= QUEUE_BLOCKS:
            self.dropped_blocks += 1
            return
        self._queue.append(bytes(data[: frames * self._frame_bytes]))
        self.frames_offered += frames
        self._wake.set()

    # --------------------------------------------------------------- writer side
    def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._thread = threading.Thread(
            target=self._run, name="hardware-pulse-device-recorder", daemon=True
        )
        self._thread.start()

    def _header(self, data_bytes: int) -> bytes:
        import struct

        block_align = 2 * self.channels
        return (
            b"RIFF"
            + struct.pack("<I", 36 + data_bytes)
            + b"WAVEfmt "
            + struct.pack(
                "<IHHIIHH",
                16,
                1,
                self.channels,
                self.sample_rate,
                self.sample_rate * block_align,
                block_align,
                16,
            )
            + b"data"
            + struct.pack("<I", data_bytes)
        )

    def _run(self) -> None:
        """Write 16-bit WAV, rewriting the header after every drain so the file is
        valid up to the last drain even if the process is killed (Windows
        ``Stop-Process`` gives no orderly shutdown)."""
        import numpy as np

        try:
            with open(self.path, "wb") as handle:
                data_bytes = 0
                handle.write(self._header(0))
                while True:
                    self._wake.wait(0.5)
                    self._wake.clear()
                    wrote = False
                    while self._queue:
                        chunk = self._queue.popleft()
                        samples = np.frombuffer(chunk, dtype=np.float32)
                        pcm = np.rint(np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
                        handle.write(pcm.tobytes())
                        data_bytes += pcm.nbytes
                        self.frames_written += samples.size // self.channels
                        wrote = True
                    if wrote:
                        position = handle.tell()
                        handle.seek(0)
                        handle.write(self._header(data_bytes))
                        handle.seek(position)
                        handle.flush()
                    if self._stop.is_set() and not self._queue:
                        break
        except Exception as exc:  # recording must never take the audio down
            self.error = f"{type(exc).__name__}: {exc}"

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def snapshot(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "frames_offered": self.frames_offered,
            "frames_written": self.frames_written,
            "seconds_written": self.frames_written / self.sample_rate,
            "dropped_blocks": self.dropped_blocks,
            "complete": self.dropped_blocks == 0 and self.error is None,
            "stopped_at_limit": self.stopped_at_limit,
            "error": self.error,
            "semantics": "PCM pós-DSP entregue ao PortAudio (inclui silêncio de underrun); "
            "não é o sinal acústico",
        }
