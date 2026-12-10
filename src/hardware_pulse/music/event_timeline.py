"""Bounded record of MIDI events actually dispatched to the scheduler (dashboard)."""

from __future__ import annotations

import threading
import time
from collections import Counter, deque
from typing import Any

from hardware_pulse.music.controls import controls_as_dicts
from hardware_pulse.music.events import MusicalEvent


class EventTimeline:
    """Keeps the last ``capacity`` dispatched events; never planned/future ones.

    "Dispatched" means handed by the sequencer to the scheduler at its step. It
    does not prove the synthesizer rendered the note (that confirmation exists
    only in the diagnostic Lead capture).
    """

    def __init__(self, capacity: int = 600, clock=time.monotonic) -> None:
        if capacity < 16:
            raise ValueError("capacity deve ser pelo menos 16.")
        self.capacity = capacity
        self.clock = clock
        self._events: deque[dict[str, Any]] = deque(maxlen=capacity)
        self._lock = threading.Lock()
        self._sequence = 0
        self._total = 0
        self._by_role: Counter[str] = Counter()

    def observe(self, events: tuple[MusicalEvent, ...], absolute_step: int, _snapshot=None) -> None:
        now = self.clock()
        with self._lock:
            for event in events:
                self._sequence += 1
                self._total += 1
                role = event.role or event.instrument
                self._by_role[role] += 1
                self._events.append(
                    {
                        "sequence": self._sequence,
                        "event_id": event.event_id,
                        "instrument": event.instrument,
                        "role": role,
                        "channel": event.channel,
                        "pitch": event.pitch,
                        "velocity": event.velocity,
                        "start_beat": event.start_beat,
                        "duration_beats": event.duration_beats,
                        "articulation": event.articulation,
                        "controls": controls_as_dicts(event.controls),
                        "program_index_0_based": event.program_index_0_based,
                        "step": absolute_step,
                        "dispatched_monotonic": now,
                        "status": "dispatched",
                    }
                )

    def snapshot(self, *, after: int = 0, limit: int = 256) -> dict[str, Any]:
        limit = max(1, min(self.capacity, limit))
        with self._lock:
            items = [item for item in self._events if item["sequence"] > after][-limit:]
            return {
                "capacity": self.capacity,
                "total_dispatched": self._total,
                "last_sequence": self._sequence,
                "by_role": dict(self._by_role),
                "now_monotonic": self.clock(),
                "events": [dict(item) for item in items],
            }
