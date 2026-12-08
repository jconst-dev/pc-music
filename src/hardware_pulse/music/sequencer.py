"""Deadline-based 16th-note producer for the legacy procedural composer."""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from hardware_pulse.contracts import CompositionEngine
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.scheduler import MonotonicClock, MusicalScheduler

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SequencerSnapshot:
    steps_scheduled: int
    steps_skipped: int
    next_step: int


DEFAULT_LOOKAHEAD_SECONDS = 0.06


class CompositionSequencer:
    """Hand 16th-note steps to the scheduler ahead of their absolute deadlines.

    With ``lookahead_seconds == 0`` (the original Phase 7–12 behaviour) a step
    is produced only when it is already due, so events at the start of a step
    reach the scheduler at or after their deadline and any stall of this thread
    becomes dispatch lateness. A small lookahead lets the scheduler, which waits
    on exact deadlines in its own thread, dispatch on time. Steps whose beat has
    already passed are still skipped, never played late in a burst.
    """

    def __init__(
        self,
        composer: CompositionEngine,
        scheduler: MusicalScheduler,
        *,
        clock: MonotonicClock | None = None,
        after_step: Callable[[], None] | None = None,
        event_observer: Callable[[tuple[MusicalEvent, ...], int, Any], None] | None = None,
        lookahead_seconds: float = 0.0,
    ) -> None:
        if (
            isinstance(lookahead_seconds, bool)
            or not isinstance(lookahead_seconds, (int, float))
            or not math.isfinite(lookahead_seconds)
            or not 0.0 <= lookahead_seconds <= 0.5
        ):
            raise ValueError("lookahead_seconds deve estar entre 0 e 0,5 s.")
        self.lookahead_seconds = float(lookahead_seconds)
        self.composer = composer
        self.scheduler = scheduler
        self.clock = clock or scheduler.clock
        self.after_step = after_step
        self.event_observer = event_observer
        self._next_step = 0
        self._steps_scheduled = 0
        self._steps_skipped = 0
        self._condition = threading.Condition(threading.RLock())
        self._paused = False

    def snapshot(self) -> SequencerSnapshot:
        with self._condition:
            return SequencerSnapshot(
                steps_scheduled=self._steps_scheduled,
                steps_skipped=self._steps_skipped,
                next_step=self._next_step,
            )

    def produce_due_step(self, now: float | None = None) -> int:
        """Skip obsolete steps and schedule only the step due at the supplied instant."""
        with self._condition:
            return self._produce_due_step_locked(now)

    def _produce_due_step_locked(self, now: float | None) -> int:
        if self._paused:
            return 0
        if not self.scheduler.started:
            raise RuntimeError("Inicie o scheduler antes do sequenciador.")
        if self.scheduler.failure is not None:
            raise RuntimeError("A thread do scheduler encerrou após uma falha.") from (
                self.scheduler.failure
            )
        instant = self.clock.monotonic() if now is None else now
        if not math.isfinite(instant):
            raise ValueError("now deve ser finito.")

        current_bpm = self.composer.bpm
        if current_bpm != self.scheduler.bpm:
            self.scheduler.set_bpm(current_bpm)

        beat_position = max(0.0, self.scheduler.beat_at_time(instant))
        current_step = math.floor(beat_position * 4 + 1e-9)
        lookahead_beats = self.lookahead_seconds * self.scheduler.bpm / 60.0
        horizon_step = math.floor((beat_position + lookahead_beats) * 4 + 1e-9)
        if horizon_step < self._next_step:
            return 0

        skipped = current_step - self._next_step
        if skipped > 0:
            self.composer.skip_steps(skipped)
            self._steps_skipped += skipped
            self._next_step = current_step

        produced = 0
        while self._next_step <= horizon_step:
            produced += self._produce_step_locked()
        return produced

    def _produce_step_locked(self) -> int:
        absolute_step = self._next_step
        events = self.composer.get_next_step(absolute_step % 16)
        if self.event_observer is not None:
            snapshotter = getattr(self.composer, "get_state_snapshot", None)
            try:
                self.event_observer(
                    tuple(events), absolute_step, snapshotter() if callable(snapshotter) else None
                )
            except Exception:
                logger.exception("Falha isolada no observador de diagnóstico musical.")
        self.scheduler.schedule_many(events)
        self._next_step += 1
        self._steps_scheduled += 1
        if self.after_step is not None:
            self.after_step()
        return len(events)

    def pause(self) -> None:
        """Pause at the current beat; active notes are released by the scheduler."""
        with self._condition:
            if self._paused:
                return
            self.scheduler.pause()
            self._paused = True
            self._condition.notify_all()

    def resume(self) -> None:
        """Resume from the same musical beat after a pause."""
        with self._condition:
            if not self._paused:
                return
            self.scheduler.resume()
            self._paused = False
            self._condition.notify_all()

    def run(self, stop_event: threading.Event) -> None:
        """Run until cancellation; each wake is anchored to the next absolute beat."""
        if not self.scheduler.started:
            raise RuntimeError("Inicie o scheduler antes do sequenciador.")
        while not stop_event.is_set():
            with self._condition:
                if self._paused:
                    self._condition.wait(timeout=0.1)
                    continue
            self.produce_due_step()
            deadline = self.scheduler.time_at_beat(self._next_step / 4) - self.lookahead_seconds
            timeout = max(0.0, deadline - self.clock.monotonic())
            with self._condition:
                if not self._paused and not stop_event.is_set():
                    self._condition.wait(timeout=min(timeout, 0.1))
