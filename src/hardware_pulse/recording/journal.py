"""Performance journal: an incremental, recoverable record of a live session.

The journal is the single source for MIDI export and offline rendering. It is
fed by the observers that already exist (no second musical architecture):

* sequencer step observer  -> ``planned`` events (handed to the scheduler, i.e.
  accepted) plus tempo anchors and musical context (phrase, key, meter, genre,
  composition, section);
* scheduler event observer -> ``dispatched`` note-ons, ``dropped`` note-ons
  (with reason) and early note-offs (same-pitch retrigger, pause, shutdown);
* audio render observer    -> ``applied`` / ``suppressed`` per note-on and the
  PCM frame where the synthesizer received it.

Observer methods run on the sequencer, scheduler and renderer threads. They
only append an immutable tuple to a bounded deque (O(1), no I/O, no locks
shared with the audio path). A writer thread serialises to JSON Lines with
periodic flush/fsync; if the deque overflows, the overflow is counted and the
journal is marked incomplete — never silently.

File layout (``events.jsonl``), one JSON object per line, ``"t"`` = record type:
``header``, ``anchor`` (scheduler tempo anchor), ``ctx`` (musical context),
``ev`` (planned event), ``on``, ``drop``, ``cut``, ``apply``, ``pause``,
``resume``, ``footer``.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from hardware_pulse.music.controls import controls_as_dicts

JOURNAL_VERSION = 1
MAX_PENDING = 65_536
FLUSH_SECONDS = 0.5
FSYNC_SECONDS = 5.0
PRUNE_EVERY_STEPS = 256
PRUNE_MARGIN_BEATS = 128.0  # > longest note (64 beats) + lookahead


def event_record(event: Any, step: int) -> dict[str, Any]:
    return {
        "t": "ev",
        "id": event.event_id,
        "step": step,
        "beat": event.start_beat,
        "dur": event.duration_beats,
        "ch": event.channel,
        "pitch": event.pitch,
        "vel": event.velocity,
        "inst": event.instrument,
        "role": event.role or event.instrument,
        "prog": event.program_index_0_based,
        "bank": event.midi_bank,
        "art": event.articulation,
        "vol": event.channel_volume,
        "pan": event.channel_pan,
        "expr": event.channel_expression,
        "ctl": controls_as_dicts(event.controls),
    }


class PerformanceJournal:
    def __init__(
        self,
        path: Path,
        *,
        header: dict[str, Any],
        clock=time.monotonic,
        max_pending: int = MAX_PENDING,
    ) -> None:
        self.path = Path(path)
        self.clock = clock
        self.max_pending = max_pending
        self._pending: deque[tuple] = deque()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._header = {"t": "header", "version": JOURNAL_VERSION, **header}
        self.overflow = 0
        self.records_written = 0
        self.bytes_written = 0
        self.write_error: str | None = None
        self.paused = False
        self.planned = 0
        self.dispatched = 0
        self.dropped = 0
        self.cut = 0
        self.applied = 0
        self.suppressed = 0
        self.first_beat: float | None = None
        self.last_beat: float | None = None
        self.composition_ids: list[str] = []
        # Engine provenance: distinct (engine, version, status) seen; bounded
        # by the engine catalog size, never by session length
        self.engines: list[dict[str, str]] = []
        self._last_anchor: tuple | None = None
        self._last_context: tuple | None = None
        # Planned ids accepted while not paused, with their end beat; pruned so
        # the journal's memory stays bounded in long sessions.
        self._ids: dict[str, float] = {}

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._push(("raw", self._header))
        self._thread = threading.Thread(
            target=self._run, name="hardware-pulse-journal", daemon=True
        )
        self._thread.start()

    def stop(self, footer: dict[str, Any] | None = None, timeout: float = 10.0) -> None:
        self._push(("raw", {"t": "footer", **(footer or {}), **self.counters()}))
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def pause(self) -> None:
        if not self.paused:
            self.paused = True
            self._push(("raw", {"t": "pause", "mono": self.clock()}))

    def resume(self) -> None:
        if self.paused:
            self.paused = False
            self._push(("raw", {"t": "resume", "mono": self.clock()}))

    def counters(self) -> dict[str, Any]:
        return {
            "planned": self.planned,
            "dispatched": self.dispatched,
            "dropped": self.dropped,
            "cut_early": self.cut,
            "applied": self.applied,
            "suppressed": self.suppressed,
            "overflow": self.overflow,
            "complete": self.overflow == 0 and self.write_error is None,
        }

    # ------------------------------------------------------------------ observers
    def _push(self, item: tuple) -> None:
        if len(self._pending) >= self.max_pending:
            self.overflow += 1
            return
        self._pending.append(item)
        self._wake.set()

    def observe_step(
        self,
        events: tuple,
        absolute_step: int,
        *,
        anchor: tuple[float, float, float] | None,
        context: dict[str, Any] | None,
    ) -> None:
        """Sequencer thread. ``anchor`` = (beat, monotonic time, bpm) of the scheduler."""
        if anchor is not None and anchor != self._last_anchor:
            self._last_anchor = anchor
            self._push(("anchor", absolute_step, anchor))
        if context is not None:
            signature = tuple(sorted((k, str(v)) for k, v in context.items()))
            if signature != self._last_context:
                self._last_context = signature
                composition = context.get("composition")
                if composition and composition not in self.composition_ids:
                    self.composition_ids.append(composition)
                engine = context.get("engine")
                if engine:
                    entry = {
                        "engine": str(engine),
                        "version": str(context.get("engine_version")),
                        "status": str(context.get("engine_status")),
                    }
                    if entry not in self.engines and len(self.engines) < 64:
                        self.engines.append(entry)
                self._push(("ctx", absolute_step, dict(context)))
        if absolute_step % PRUNE_EVERY_STEPS == 0 and self._ids:
            horizon = absolute_step / 4 - PRUNE_MARGIN_BEATS
            # Rebuild and swap: readers on other threads see either dict whole.
            self._ids = {key: end for key, end in self._ids.items() if end >= horizon}
        if self.paused or not events:
            return
        for event in events:
            self._ids[event.event_id] = event.start_beat + event.duration_beats
            self.planned += 1
            beat = event.start_beat
            if self.first_beat is None:
                self.first_beat = beat
            self.last_beat = max(self.last_beat or 0.0, beat + event.duration_beats)
            self._push(("ev", absolute_step, event))

    def observe_scheduler(
        self,
        kind: str,
        event: Any,
        deadline: float,
        observed_at: float,
        end_deadline: float | None = None,
        reason: str | None = None,
    ) -> None:
        """Scheduler thread (inside its lock): O(1) append only."""
        if event.event_id not in self._ids:
            return
        if kind == "note_on":
            self.dispatched += 1
            self._push(("on", event.event_id, deadline, observed_at))
        elif kind == "dropped_note_on":
            self.dropped += 1
            self._push(("drop", event.event_id, deadline, observed_at, reason))
        elif kind == "note_off" and reason is not None:
            self.cut += 1
            self._push(("cut", event.event_id, deadline, observed_at, reason))

    def observe_render(
        self,
        kind: str,
        event_id: str | None,
        frame: int,
        applied_at: float,
        *,
        submitted_at: float = 0.0,
        deadline: float = 0.0,
        suppressed: bool = False,
        applied: bool = True,
    ) -> None:
        """Renderer thread: only note-on application/suppression is journaled."""
        if kind != "note_on" or event_id is None or event_id not in self._ids:
            return
        if suppressed:
            self.suppressed += 1
        elif applied:
            self.applied += 1
        self._push(("apply", event_id, frame, suppressed, applied))

    # ------------------------------------------------------------------ writer
    def _serialise(self, item: tuple) -> dict[str, Any]:
        kind = item[0]
        if kind == "raw":
            return item[1]
        if kind == "ev":
            return event_record(item[2], item[1])
        if kind == "anchor":
            beat, mono, bpm = item[2]
            return {"t": "anchor", "step": item[1], "beat": beat, "mono": mono, "bpm": bpm}
        if kind == "ctx":
            return {"t": "ctx", "step": item[1], **item[2]}
        if kind == "on":
            return {"t": "on", "id": item[1], "deadline": item[2], "mono": item[3]}
        if kind == "drop":
            return {
                "t": "drop",
                "id": item[1],
                "deadline": item[2],
                "mono": item[3],
                "reason": item[4],
            }
        if kind == "cut":
            return {
                "t": "cut",
                "id": item[1],
                "deadline": item[2],
                "mono": item[3],
                "reason": item[4],
            }
        if kind == "apply":
            return {
                "t": "apply",
                "id": item[1],
                "frame": item[2],
                "suppressed": item[3],
                "applied": item[4],
            }
        raise ValueError(kind)

    def _run(self) -> None:
        last_fsync = time.monotonic()
        try:
            with open(self.path, "a", encoding="utf-8", newline="\n") as handle:
                while True:
                    self._wake.wait(FLUSH_SECONDS)
                    self._wake.clear()
                    lines = []
                    while self._pending:
                        lines.append(
                            json.dumps(
                                self._serialise(self._pending.popleft()), separators=(",", ":")
                            )
                        )
                    if lines:
                        chunk = "\n".join(lines) + "\n"
                        handle.write(chunk)
                        handle.flush()
                        self.records_written += len(lines)
                        self.bytes_written += len(chunk.encode("utf-8"))
                    now = time.monotonic()
                    if now - last_fsync >= FSYNC_SECONDS:
                        os.fsync(handle.fileno())
                        last_fsync = now
                    if self._stop.is_set() and not self._pending:
                        handle.flush()
                        os.fsync(handle.fileno())
                        break
        except Exception as exc:  # recording must never take music down
            self.write_error = f"{type(exc).__name__}: {exc}"


def read_journal(path: Path) -> list[dict[str, Any]]:
    """Read all complete lines; a torn last line (crash mid-write) is ignored."""
    records: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.endswith("\n"):
                break
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                break
    return records
