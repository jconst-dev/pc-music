"""Bounded PCM handoff between the renderer and audio callback."""

from __future__ import annotations

import queue

from hardware_pulse.audio.pcm import PCMBlock


class BoundedPCMBuffer:
    """A non-blocking consumer queue that drops stale audio rather than growing."""

    def __init__(self, capacity_blocks: int = 4) -> None:
        if isinstance(capacity_blocks, bool) or not isinstance(capacity_blocks, int):
            raise ValueError("capacity_blocks precisa ser um inteiro.")
        if not 1 <= capacity_blocks <= 64:
            raise ValueError("capacity_blocks deve estar entre 1 e 64.")
        self._queue: queue.Queue[PCMBlock] = queue.Queue(maxsize=capacity_blocks)
        self.capacity_blocks = capacity_blocks
        self.overruns = 0
        self.dropped_blocks = 0

    def push(self, block: PCMBlock) -> None:
        if not isinstance(block, PCMBlock):
            raise TypeError("O buffer aceita apenas PCMBlock.")
        try:
            self._queue.put_nowait(block)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            self.overruns += 1
            self.dropped_blocks += 1
            try:
                self._queue.put_nowait(block)
            except queue.Full:
                self.dropped_blocks += 1

    def pop(self) -> PCMBlock | None:
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    @property
    def occupancy_blocks(self) -> int:
        return self._queue.qsize()

    @property
    def queued_frames(self) -> int:
        with self._queue.mutex:
            return sum(block.frames for block in self._queue.queue)

    def clear(self) -> None:
        while self.pop() is not None:
            pass
