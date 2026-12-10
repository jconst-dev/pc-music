"""Turn a performance journal into an explicit, exportable session model.

Every note keeps its lifecycle so exports never present a dropped note as
played:

* ``planned``     handed to the scheduler (accepted);
* ``dispatched``  the scheduler sent its note-on (``on`` record);
* ``dropped``     the scheduler refused it (too late / expired), with reason;
* ``cut``         released early (same-pitch retrigger, pause, shutdown);
* ``applied``     the synthesizer received it (render observer);
* ``suppressed``  the line mixer muted it before the synthesizer.

``performance`` export = dispatched and not suppressed (what was audible, with
the actual end when cut). ``planned`` export = every accepted event at its
planned time and length (the composition as written, including notes that were
later dropped or muted).
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class Note:
    event_id: str
    step: int
    beat: float
    duration: float
    channel: int
    pitch: int
    velocity: int
    instrument: str
    role: str
    program: int | None
    bank: int
    articulation: str | None
    volume: int
    pan: int
    expression: int
    controls: list[dict[str, Any]]
    dispatched: bool = False
    dropped_reason: str | None = None
    cut_beat: float | None = None
    cut_reason: str | None = None
    applied: bool | None = None  # None = no render observation (e.g. audio off)
    suppressed: bool = False
    applied_frame: int | None = None
    outside_window: bool = False  # due after the recording stopped (never due inside it)
    at_stop: bool = False  # due within one scheduler tick before the stop (not dispatched in time)

    @property
    def end(self) -> float:
        return self.beat + self.duration

    def performed_end(self) -> float:
        if self.cut_beat is not None and self.beat < self.cut_beat < self.end:
            return self.cut_beat
        return self.end

    @property
    def status(self) -> str:
        if self.dropped_reason is not None:
            return "dropped"
        if self.suppressed:
            return "suppressed"
        if self.dispatched:
            return "cut" if self.cut_beat is not None and self.cut_beat < self.end else "played"
        if self.outside_window:
            return "outside_window"
        if self.at_stop:
            return "at_stop"
        return "planned_only"


@dataclass(slots=True)
class SessionModel:
    header: dict[str, Any]
    footer: dict[str, Any] | None
    notes: list[Note]
    tempo: list[tuple[float, float]]  # (beat, bpm), first at session start
    contexts: list[tuple[float, dict[str, Any]]]  # (beat, ctx)
    pauses: list[tuple[float, float | None]]  # beats
    anchors: list[tuple[float, float, float]] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return bool(self.footer) and bool(self.footer.get("complete", False))

    def counts(self) -> dict[str, int]:
        result = {"planned": len(self.notes)}
        for note in self.notes:
            result[note.status] = result.get(note.status, 0) + 1
        return result

    def roles(self) -> list[str]:
        seen: dict[str, None] = {}
        for note in self.notes:
            seen.setdefault(note.role, None)
        return list(seen)


# one scheduler tick (the dispatch loop period is 5–10 ms): a note due this
# close to the stop was planned in time but the stop came before its tick
STOP_TOLERANCE_SECONDS = 0.02


def build_model(records: list[dict[str, Any]]) -> SessionModel:
    header: dict[str, Any] = {}
    footer: dict[str, Any] | None = None
    notes: dict[str, Note] = {}
    order: list[str] = []
    anchors: list[tuple[float, float, float]] = []  # (mono, beat, bpm)
    contexts: list[tuple[float, dict[str, Any]]] = []
    pause_monos: list[tuple[str, float]] = []
    pending_cuts: list[tuple[str, float, str]] = []
    for record in records:
        kind = record.get("t")
        if kind == "header":
            header = record
        elif kind == "footer":
            footer = record
        elif kind == "anchor":
            anchors.append((float(record["mono"]), float(record["beat"]), float(record["bpm"])))
        elif kind == "ctx":
            ctx = {k: v for k, v in record.items() if k not in {"t", "step"}}
            contexts.append((int(record["step"]) / 4, ctx))
        elif kind == "ev":
            note = Note(
                event_id=record["id"],
                step=int(record["step"]),
                beat=float(record["beat"]),
                duration=float(record["dur"]),
                channel=int(record["ch"]),
                pitch=int(record["pitch"]),
                velocity=int(record["vel"]),
                instrument=record["inst"],
                role=record["role"],
                program=record.get("prog"),
                bank=int(record.get("bank") or 0),
                articulation=record.get("art"),
                volume=int(record.get("vol", 100)),
                pan=int(record.get("pan", 64)),
                expression=int(record.get("expr", 100)),
                controls=list(record.get("ctl") or ()),
            )
            if note.event_id not in notes:
                order.append(note.event_id)
            notes[note.event_id] = note
        elif kind == "on":
            note = notes.get(record["id"])
            if note is not None:
                note.dispatched = True
        elif kind == "drop":
            note = notes.get(record["id"])
            if note is not None:
                note.dropped_reason = record.get("reason") or "dropped"
        elif kind == "cut":
            pending_cuts.append(
                (record["id"], float(record["deadline"]), record.get("reason") or "")
            )
        elif kind == "apply":
            note = notes.get(record["id"])
            if note is not None:
                note.suppressed = bool(record.get("suppressed"))
                note.applied = bool(record.get("applied")) and not note.suppressed
                note.applied_frame = record.get("frame")
        elif kind in {"pause", "resume"}:
            pause_monos.append((kind, float(record["mono"])))

    anchors.sort()
    monos = [item[0] for item in anchors]

    def beat_at(mono: float) -> float | None:
        index = bisect.bisect_right(monos, mono) - 1
        if index < 0:
            return None
        anchor_mono, anchor_beat, bpm = anchors[index]
        return anchor_beat + (mono - anchor_mono) * bpm / 60.0

    stop_mono = (footer or {}).get("stop_mono")
    if stop_mono is not None and anchors:
        stop_beat = beat_at(float(stop_mono))
        if stop_beat is not None:
            bpm = next((b for m, _b, b in reversed(anchors) if m <= float(stop_mono)), 120.0)
            tolerance = STOP_TOLERANCE_SECONDS * bpm / 60.0
            for note in notes.values():
                if note.dispatched or note.dropped_reason is not None:
                    continue
                if note.beat > stop_beat:
                    note.outside_window = True
                elif note.beat >= stop_beat - tolerance:
                    note.at_stop = True

    for event_id, deadline, reason in pending_cuts:
        note = notes.get(event_id)
        beat = beat_at(deadline)
        if note is not None and beat is not None:
            note.cut_beat = beat
            note.cut_reason = reason

    tempo: list[tuple[float, float]] = []
    for _mono, beat, bpm in anchors:
        if tempo and abs(tempo[-1][1] - bpm) < 1e-9:
            continue
        if tempo and beat <= tempo[-1][0]:
            tempo[-1] = (tempo[-1][0], bpm)
            continue
        tempo.append((beat, bpm))

    pauses: list[tuple[float, float | None]] = []
    for kind, mono in pause_monos:
        beat = beat_at(mono)
        if beat is None:
            continue
        if kind == "pause":
            pauses.append((beat, None))
        elif pauses and pauses[-1][1] is None:
            pauses[-1] = (pauses[-1][0], beat)
    return SessionModel(
        header=header,
        footer=footer,
        notes=[notes[key] for key in order],
        tempo=tempo,
        contexts=contexts,
        pauses=pauses,
        anchors=anchors,
    )
