"""Monotonic, beat-based MIDI scheduler with bounded lateness and note ownership."""

from __future__ import annotations

import heapq
import logging
import math
import threading
from collections import deque
from dataclasses import dataclass
from typing import Callable, Literal, Protocol

from hardware_pulse.contracts import AudioBackend
from hardware_pulse.music.controls import ControlPoint
from hardware_pulse.music.events import MusicalEvent

logger = logging.getLogger(__name__)


class MonotonicClock(Protocol):
    def monotonic(self) -> float: ...


class SystemMonotonicClock:
    def monotonic(self) -> float:
        import time

        return time.monotonic()


@dataclass(frozen=True, slots=True)
class SchedulerSnapshot:
    bpm: float
    pending_items: int
    active_notes: int
    note_ons: int
    note_offs: int
    late_note_ons_dropped: int
    cancelled_events: int
    max_dispatch_lateness_seconds: float
    p95_dispatch_lateness_seconds: float
    dispatch_lateness_sample_count: int
    paused: bool
    same_pitch_retriggers: int
    stale_note_offs: int
    duplicate_event_ids_rejected: int
    forced_note_offs_on_shutdown: int
    control_points_sent: int = 0
    controller_resets_sent: int = 0
    control_points_unsupported: int = 0
    events_accepted: int = 0


@dataclass(frozen=True, slots=True)
class _QueueItem:
    kind: Literal["on", "off", "ctl"]
    event: MusicalEvent
    beat: float
    control: ControlPoint | None = None

    @property
    def priority(self) -> int:
        return {"off": 0, "ctl": 1, "on": 2}[self.kind]


class MusicalScheduler:
    """Schedule note events against a tempo map; Python timing is not hard real-time."""

    def __init__(
        self,
        backend: AudioBackend,
        bpm: int,
        *,
        clock: MonotonicClock | None = None,
        max_lateness_seconds: float = 0.075,
        max_pending_items: int = 4096,
        event_observer: Callable[[str, MusicalEvent, float, float, float | None, str | None], None]
        | None = None,
    ) -> None:
        self.backend = backend
        self.event_observer = event_observer
        self.clock = clock or SystemMonotonicClock()
        self._validate_bpm(bpm)
        if not math.isfinite(max_lateness_seconds) or max_lateness_seconds < 0:
            raise ValueError("max_lateness_seconds deve ser finito e não negativo.")
        if max_pending_items < 1:
            raise ValueError("max_pending_items deve ser positivo.")

        self.max_lateness_seconds = max_lateness_seconds
        self.max_pending_items = max_pending_items
        self._condition = threading.Condition(threading.RLock())
        self._timeline_origin = 0.0
        self._anchor_time = 0.0
        self._anchor_beat = 0.0
        self._bpm = float(bpm)
        self._queue: list[tuple[float, int, int, _QueueItem]] = []
        self._order = 0
        self._known_ids: set[str] = set()
        self._cancelled_ids: set[str] = set()
        self._active_notes: dict[tuple[int, int], MusicalEvent] = {}
        self._worker: threading.Thread | None = None
        self._started = False
        self._stopped = False
        self._stop_requested = False
        self._failure: Exception | None = None
        self._note_ons = 0
        self._events_accepted = 0
        self._note_offs = 0
        self._late_note_ons_dropped = 0
        self._cancelled_events = 0
        self._max_dispatch_lateness = 0.0
        self._dispatch_lateness_samples: deque[float] = deque(maxlen=8192)
        self._dispatch_lateness_sample_count = 0
        self._same_pitch_retriggers = 0
        self._stale_note_offs = 0
        self._duplicate_event_ids_rejected = 0
        self._forced_note_offs_on_shutdown = 0
        self._paused = False
        self._paused_at: float | None = None
        # (channel, (kind, controller)) -> ids of sounding notes that set it.
        self._control_users: dict[tuple[int, tuple[str, int | None]], set[str]] = {}
        self._control_points_sent = 0
        self._controller_resets_sent = 0
        self._control_points_unsupported = 0

    @staticmethod
    def _validate_bpm(bpm: int | float) -> None:
        if isinstance(bpm, bool) or not isinstance(bpm, (int, float)):
            raise ValueError("BPM deve ser numérico.")
        if not math.isfinite(bpm) or not 1 <= bpm <= 300:
            raise ValueError("BPM deve estar entre 1 e 300.")

    @property
    def bpm(self) -> float:
        with self._condition:
            return self._bpm

    @property
    def started(self) -> bool:
        with self._condition:
            return self._started and not self._stopped

    @property
    def active_notes(self) -> tuple[MusicalEvent, ...]:
        with self._condition:
            return tuple(self._active_notes.values())

    @property
    def failure(self) -> Exception | None:
        with self._condition:
            return self._failure

    def snapshot(self) -> SchedulerSnapshot:
        with self._condition:
            samples = sorted(self._dispatch_lateness_samples)
            p95_index = max(0, math.ceil(len(samples) * 0.95) - 1)
            return SchedulerSnapshot(
                bpm=self._bpm,
                pending_items=len(self._queue),
                active_notes=len(self._active_notes),
                note_ons=self._note_ons,
                events_accepted=self._events_accepted,
                note_offs=self._note_offs,
                late_note_ons_dropped=self._late_note_ons_dropped,
                cancelled_events=self._cancelled_events,
                max_dispatch_lateness_seconds=self._max_dispatch_lateness,
                p95_dispatch_lateness_seconds=(samples[p95_index] if samples else 0.0),
                dispatch_lateness_sample_count=self._dispatch_lateness_sample_count,
                paused=self._paused,
                same_pitch_retriggers=self._same_pitch_retriggers,
                stale_note_offs=self._stale_note_offs,
                duplicate_event_ids_rejected=self._duplicate_event_ids_rejected,
                forced_note_offs_on_shutdown=self._forced_note_offs_on_shutdown,
                control_points_sent=self._control_points_sent,
                controller_resets_sent=self._controller_resets_sent,
                control_points_unsupported=self._control_points_unsupported,
            )

    def start(self, *, threaded: bool = True) -> None:
        with self._condition:
            if self._started:
                return
            if self._stopped:
                raise RuntimeError("O scheduler já foi encerrado e não pode ser reiniciado.")
            now = self.clock.monotonic()
            self._timeline_origin = now
            self._anchor_time = now
            self._anchor_beat = 0.0
            self._started = True
            if threaded:
                self._worker = threading.Thread(
                    target=self._run,
                    name="hardware-pulse-midi-scheduler",
                    daemon=False,
                )
                self._worker.start()

    def time_at_beat(self, beat: float) -> float:
        if not math.isfinite(beat) or beat < 0:
            raise ValueError("beat deve ser finito e não negativo.")
        with self._condition:
            self._require_started()
            return self._anchor_time + (beat - self._anchor_beat) * 60.0 / self._bpm

    def beat_at_time(self, instant: float) -> float:
        if not math.isfinite(instant):
            raise ValueError("instant deve ser finito.")
        with self._condition:
            self._require_started()
            if self._paused:
                return self._anchor_beat
            return self._anchor_beat + (instant - self._anchor_time) * self._bpm / 60.0

    def set_bpm(self, bpm: int | float) -> None:
        self._validate_bpm(bpm)
        with self._condition:
            self._require_started()
            now = self.clock.monotonic()
            if float(bpm) == self._bpm:
                return
            if self._paused:
                self._bpm = float(bpm)
                self._rebuild_queue()
                self._condition.notify_all()
                return
            current_beat = self._anchor_beat
            current_beat += (now - self._anchor_time) * self._bpm / 60.0
            self._anchor_time = now
            self._anchor_beat = current_beat
            self._bpm = float(bpm)
            self._rebuild_queue()
            self._condition.notify_all()

    def tempo_anchor(self) -> tuple[float, float, float]:
        """(beat, monotonic time, bpm) of the current tempo anchor (recording journal)."""
        with self._condition:
            return (self._anchor_beat, self._anchor_time, self._bpm)

    def pause(self) -> None:
        """Freeze the beat clock and release held notes while paused."""
        with self._condition:
            self._require_started()
            if self._paused:
                return
            now = self.clock.monotonic()
            current_beat = self._anchor_beat + (now - self._anchor_time) * self._bpm / 60.0
            self._anchor_beat = max(0.0, current_beat)
            self._anchor_time = now
            self._paused_at = now
            self._paused = True
            try:
                for key, event in tuple(self._active_notes.items()):
                    self._stop_backend_event(event, now, now)
                    self._release_controls(event, now, now)
                    self._observe_event("note_off", event, now, now, reason="pause")
                    self._active_notes.pop(key, None)
                    self._known_ids.discard(event.event_id)
                    self._cancelled_ids.add(event.event_id)
                    self._note_offs += 1
            except Exception as exc:
                self._failure = exc
                self._stop_requested = True
                self._condition.notify_all()
                raise
            self._condition.notify_all()

    def resume(self) -> None:
        """Resume the frozen beat clock without counting paused wall time."""
        with self._condition:
            self._require_started()
            if not self._paused:
                return
            now = self.clock.monotonic()
            pause_started = self._paused_at
            if pause_started is not None:
                self._anchor_time += max(0.0, now - pause_started)
            self._paused_at = None
            self._paused = False
            self._rebuild_queue()
            self._condition.notify_all()

    def schedule(self, event: MusicalEvent) -> None:
        self.schedule_many((event,))

    def schedule_many(self, events: tuple[MusicalEvent, ...] | list[MusicalEvent]) -> None:
        materialized = tuple(events)
        if any(not isinstance(event, MusicalEvent) for event in materialized):
            raise TypeError("O scheduler aceita apenas MusicalEvent validados.")
        if not materialized:
            return
        scheduled: list[tuple[MusicalEvent, float, float]] = []
        with self._condition:
            self._require_started()
            if self._stop_requested:
                raise RuntimeError("O scheduler está encerrando.")
            batch_ids = [event.event_id for event in materialized]
            if len(set(batch_ids)) != len(batch_ids) or any(
                event_id in self._known_ids or event_id in self._cancelled_ids
                for event_id in batch_ids
            ):
                self._duplicate_event_ids_rejected += 1
                raise ValueError("event_id precisa ser único durante a reprodução.")
            if len(self._queue) + 2 * len(materialized) > self.max_pending_items:
                raise OverflowError("A fila do scheduler atingiu o limite de eventos pendentes.")
            for event in materialized:
                self._known_ids.add(event.event_id)
                self._events_accepted += 1
                scheduled.append(
                    (
                        event,
                        self._time_at_beat_locked(event.start_beat),
                        self._time_at_beat_locked(event.end_beat),
                    )
                )
                self._push(_QueueItem("on", event, event.start_beat))
            self._condition.notify_all()
        observed_at = self.clock.monotonic()
        for event, deadline, end_deadline in scheduled:
            self._observe_event("scheduled", event, deadline, observed_at, end_deadline)

    def clear_pending(self) -> int:
        """Discard future scheduler items while paused; pause() has released active notes."""
        with self._condition:
            self._require_started()
            if not self._paused:
                raise RuntimeError("A fila só pode ser limpa com o scheduler pausado.")
            pending_ids = {
                item.event.event_id for _, _, _, item in self._queue if item.kind == "on"
            }
            self._queue.clear()
            self._known_ids.clear()
            self._cancelled_ids.clear()
            self._cancelled_events += len(pending_ids)
            self._condition.notify_all()
            return len(pending_ids)

    def take_pending_events(self) -> tuple[MusicalEvent, ...]:
        """Remove pending note-ons while retaining their event objects for later restoration."""
        with self._condition:
            self._require_started()
            if not self._paused:
                raise RuntimeError(
                    "Eventos pendentes só podem ser preservados com o scheduler pausado."
                )
            unique = {
                item.event.event_id: item.event
                for _, _, _, item in self._queue
                if item.kind == "on"
            }
            self._queue.clear()
            self._known_ids.clear()
            self._cancelled_ids.clear()
            self._cancelled_events += len(unique)
            self._condition.notify_all()
            return tuple(
                sorted(unique.values(), key=lambda event: (event.start_beat, event.event_id))
            )

    def cancel(self, event_id: str) -> bool:
        with self._condition:
            self._require_started()
            if event_id not in self._known_ids:
                return False
            if event_id in self._cancelled_ids:
                return False
            self._cancelled_ids.add(event_id)
            self._cancelled_events += 1
            try:
                for key, active_event in tuple(self._active_notes.items()):
                    if active_event.event_id == event_id:
                        self.backend.stop_note(active_event.instrument, active_event.pitch)
                        now = self.clock.monotonic()
                        self._release_controls(active_event, now, now)
                        del self._active_notes[key]
                        self._known_ids.discard(event_id)
                        self._note_offs += 1
                        break
            except Exception as exc:
                self._failure = exc
                self._stop_requested = True
                self._condition.notify_all()
                raise
            self._condition.notify_all()
            return True

    def dispatch_due(self, now: float | None = None) -> int:
        """Dispatch due items synchronously; intended for deterministic tests."""
        if self._worker is not None and self._worker.is_alive():
            raise RuntimeError("dispatch_due não pode concorrer com a thread do scheduler.")
        instant = self.clock.monotonic() if now is None else now
        if not math.isfinite(instant):
            raise ValueError("now deve ser finito.")

        dispatched = 0
        while True:
            with self._condition:
                self._require_started()
                if not self._queue or self._queue[0][0] > instant:
                    break
                if self._paused:
                    return dispatched
                deadline, _, _, item = heapq.heappop(self._queue)
            self._dispatch_item(item, deadline, instant)
            dispatched += 1
        return dispatched

    def stop(self, timeout: float | None = 5.0) -> None:
        with self._condition:
            if self._stopped:
                return
            self._stop_requested = True
            self._condition.notify_all()
            worker = self._worker

        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=timeout)
            if worker.is_alive():
                raise TimeoutError("A thread do scheduler não encerrou dentro do prazo.")
        else:
            with self._condition:
                self._finish_locked()

    close = stop

    def _run(self) -> None:
        try:
            while True:
                with self._condition:
                    item = None
                    deadline = 0.0
                    while item is None:
                        if self._stop_requested:
                            return
                        if self._paused:
                            self._condition.wait()
                            continue
                        if self._queue:
                            deadline, _, _, candidate = self._queue[0]
                            wait = deadline - self.clock.monotonic()
                            if wait <= 0:
                                _, _, _, item = heapq.heappop(self._queue)
                                break
                            self._condition.wait(timeout=wait)
                        else:
                            self._condition.wait()
                self._dispatch_item(item, deadline, self.clock.monotonic())
        except Exception as exc:
            logger.exception("Falha na thread do scheduler MIDI.")
            with self._condition:
                self._failure = exc
                self._stop_requested = True
        finally:
            with self._condition:
                self._finish_locked()

    def _dispatch_item(self, item: _QueueItem, deadline: float, now: float) -> None:
        event = item.event
        with self._condition:
            if self._stop_requested:
                return
            if self._paused:
                self._push(item)
                self._condition.notify_all()
                return
            deadline = self._time_at_beat_locked(item.beat)
            if deadline > now:
                self._push(item)
                self._condition.notify_all()
                return
            if item.kind == "ctl":
                active = self._active_notes.get((event.channel, event.pitch))
                if active is not None and active.event_id == event.event_id:
                    self._send_control(event, item.control, deadline, now)
                return
            if event.event_id in self._cancelled_ids:
                self._known_ids.discard(event.event_id)
                self._cancelled_ids.discard(event.event_id)
                return

            try:
                if item.kind == "on":
                    lateness = max(0.0, now - deadline)
                    self._max_dispatch_lateness = max(self._max_dispatch_lateness, lateness)
                    self._dispatch_lateness_samples.append(lateness)
                    self._dispatch_lateness_sample_count += 1
                    expired = self._time_at_beat_locked(event.end_beat) <= now
                    if lateness > self.max_lateness_seconds or expired:
                        self._late_note_ons_dropped += 1
                        self._observe_event(
                            "dropped_note_on",
                            event,
                            deadline,
                            now,
                            reason="expired" if expired else "maximum_lateness",
                        )
                        self._known_ids.discard(event.event_id)
                        return
                    key = (event.channel, event.pitch)
                    previous = self._active_notes.get(key)
                    if previous is not None:
                        self._same_pitch_retriggers += 1
                        self._stop_backend_event(previous, deadline, now)
                        self._release_controls(previous, deadline, now)
                        self._observe_event(
                            "note_off", previous, deadline, now, reason="same_pitch_retrigger"
                        )
                        self._active_notes.pop(key, None)
                        self._known_ids.discard(previous.event_id)
                        self._cancelled_ids.add(previous.event_id)
                        self._note_offs += 1

                    for point in event.controls:
                        if point.offset_beats == 0:
                            self._send_control(event, point, deadline, now)
                    play_event_at = getattr(self.backend, "play_musical_event_at", None)
                    play_at = getattr(self.backend, "play_note_at", None)
                    if callable(play_event_at):
                        play_event_at(event, deadline, now)
                    elif callable(play_at):
                        play_at(event.instrument, event.pitch, event.velocity, deadline, now)
                    else:
                        self.backend.play_note(event.instrument, event.pitch, event.velocity)
                    self._observe_event("note_on", event, deadline, now)
                    self._active_notes[key] = event
                    self._note_ons += 1
                    for point in event.controls:
                        if point.offset_beats > 0:
                            self._push(
                                _QueueItem(
                                    "ctl", event, event.start_beat + point.offset_beats, point
                                )
                            )
                    self._push(_QueueItem("off", event, event.end_beat))
                    self._condition.notify_all()
                    return

                key = (event.channel, event.pitch)
                active = self._active_notes.get(key)
                if active is not None and active.event_id == event.event_id:
                    self._stop_backend_event(event, deadline, now)
                    self._release_controls(event, deadline, now)
                    self._observe_event("note_off", event, deadline, now)
                    self._active_notes.pop(key, None)
                    self._note_offs += 1
                else:
                    self._stale_note_offs += 1
                self._known_ids.discard(event.event_id)
                self._cancelled_ids.discard(event.event_id)
            except Exception as exc:
                self._failure = exc
                self._stop_requested = True
                self._condition.notify_all()
                raise

    def _push(self, item: _QueueItem) -> None:
        self._order += 1
        heapq.heappush(
            self._queue,
            (self._time_at_beat_locked(item.beat), item.priority, self._order, item),
        )

    def _rebuild_queue(self) -> None:
        self._queue = [
            (self._time_at_beat_locked(item.beat), item.priority, order, item)
            for _, _, order, item in self._queue
        ]
        heapq.heapify(self._queue)

    def _time_at_beat_locked(self, beat: float) -> float:
        return self._anchor_time + (beat - self._anchor_beat) * 60.0 / self._bpm

    def _require_started(self) -> None:
        if not self._started or self._stopped:
            raise RuntimeError("O scheduler não está iniciado.")

    def _finish_locked(self) -> None:
        if self._stopped:
            return
        self._queue.clear()
        self._known_ids.clear()
        self._cancelled_ids.clear()
        for event in tuple(self._active_notes.values()):
            try:
                now = self.clock.monotonic()
                self._stop_backend_event(event, now, now)
                self._release_controls(event, now, now)
                self._observe_event("note_off", event, now, now, reason="shutdown")
                self._note_offs += 1
                self._forced_note_offs_on_shutdown += 1
            except Exception:
                logger.exception("Não foi possível liberar uma nota MIDI durante o shutdown.")
        self._active_notes.clear()
        try:
            self.backend.all_notes_off()
        except Exception:
            logger.exception("O backend falhou no all-notes-off de emergência.")
        self._started = False
        self._stopped = True
        self._condition.notify_all()

    def _send_control(
        self, event: MusicalEvent, point: ControlPoint, deadline: float, now: float
    ) -> None:
        sender = getattr(self.backend, "send_control_at", None)
        if not callable(sender):
            self._control_points_unsupported += 1
            return
        sender(event.channel, point.kind, point.controller, point.value, deadline, now)
        self._control_points_sent += 1
        self._control_users.setdefault((event.channel, point.key), set()).add(event.event_id)

    def _release_controls(self, event: MusicalEvent, deadline: float, now: float) -> None:
        """Reset controllers this note set, unless another sounding note still uses them."""
        if not event.controls:
            return
        sender = getattr(self.backend, "send_control_at", None)
        seen: set[tuple[str, int | None]] = set()
        for point in event.controls:
            if point.key in seen:
                continue
            seen.add(point.key)
            users = self._control_users.get((event.channel, point.key))
            if users is None or event.event_id not in users:
                continue
            users.discard(event.event_id)
            if users:
                continue
            del self._control_users[(event.channel, point.key)]
            if callable(sender):
                sender(
                    event.channel, point.kind, point.controller, point.reset_value(), deadline, now
                )
                self._controller_resets_sent += 1

    def _stop_backend_event(self, event: MusicalEvent, deadline: float, now: float) -> None:
        stop_event_at = getattr(self.backend, "stop_musical_event_at", None)
        stop_at = getattr(self.backend, "stop_note_at", None)
        if callable(stop_event_at):
            stop_event_at(event, deadline, now)
        elif callable(stop_at):
            stop_at(event.instrument, event.pitch, deadline, now)
        else:
            self.backend.stop_note(event.instrument, event.pitch)

    def _observe_event(
        self,
        kind: str,
        event: MusicalEvent,
        deadline: float,
        observed_at: float,
        end_deadline: float | None = None,
        reason: str | None = None,
    ) -> None:
        observer = self.event_observer
        if observer is None:
            return
        try:
            observer(kind, event, deadline, observed_at, end_deadline, reason)
        except Exception:
            logger.exception("Falha isolada no observador de eventos MIDI.")
