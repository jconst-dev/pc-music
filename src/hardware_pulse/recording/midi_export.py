"""Export a :class:`SessionModel` as a Standard MIDI File (Type 1 or 0).

Track 0 (conductor): composition name, tempo map, time signatures, key
signatures and markers (composition, section, genre, modulation, pause).
Tracks 1..n: one per musical line (``role`` + MIDI channel), named, with bank
select / program change, channel volume (CC7), pan (CC10), expression (CC11)
emitted only when they change, per-note controls (modulation, portamento,
sustain, expression, pitch bend) at their offsets and reset when the note ends
(as the scheduler does live).

Every tick is computed from the note's absolute beat (no accumulated rounding).
Micro-timing, humanisation, swing and polyrhythm are already in each event's
``start_beat``/``duration_beats`` and are preserved at 960 PPQ (~0.5 ms at 120
BPM); nothing is re-quantised. Rubato is the scheduler tempo map.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from hardware_pulse.music.controls import RESET_VALUES
from hardware_pulse.recording import smf
from hardware_pulse.recording.model import Note, SessionModel

PERCUSSION_CHANNEL = 9
MODES = ("performance", "planned")

# Semitone offset from a mode's tonic to the tonic of the major scale that
# shares its key signature.
_PARENT_MAJOR_OFFSET = {
    "major": 0,
    "natural_minor": 3,
    "harmonic_minor": 3,
    "melodic_minor": 3,
    "dorian": 10,
    "phrygian": 8,
    "lydian": 7,
    "mixolydian": 5,
    "locrian": 1,
}
_MINOR_MODES = {"natural_minor", "harmonic_minor", "melodic_minor"}
_LETTER_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
# Major-key signatures by pitch class; enharmonic choice prefers <= 6 accidentals.
_MAJOR_FIFTHS = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 8: -4, 3: -3, 10: -2, 5: -1}


def key_signature_for(tonic: str, mode: str) -> tuple[int, bool, bool]:
    """(sharps/flats, minor flag, exact) for a tonic like ``Eb`` and a mode name.

    ``exact`` is False for modes MIDI cannot name (dorian, lydian, ...): the
    signature is the parent major's (correct accidentals), and the mode itself
    goes to a text event and the manifest.
    """
    letter = tonic[:1].upper()
    if letter not in _LETTER_PC:
        raise ValueError(f"Tônica inválida: {tonic!r}")
    accidental = tonic[1:].count("#") - tonic[1:].count("b")
    pitch_class = (_LETTER_PC[letter] + accidental) % 12
    normalized = {"minor": "natural_minor", "aeolian": "natural_minor", "ionian": "major"}.get(
        mode, mode
    )
    if normalized not in _PARENT_MAJOR_OFFSET:
        raise ValueError(f"Modo desconhecido: {mode!r}")
    parent = (pitch_class + _PARENT_MAJOR_OFFSET[normalized]) % 12
    fifths = _MAJOR_FIFTHS[parent]
    if fifths == 6 and accidental < 0:
        fifths = -6  # Gb rather than F# when the tonic is spelled with flats
    if fifths == -5 and accidental > 0:
        fifths = 7  # C# rather than Db
    exact = normalized in {"major", *_MINOR_MODES}
    return fifths, normalized in _MINOR_MODES, exact


@dataclass(slots=True)
class ExportReport:
    mode: str
    midi_type: int
    tracks: int = 0
    notes_written: int = 0
    notes_excluded: dict[str, int] = field(default_factory=dict)
    overlaps_truncated: int = 0
    channel_program_conflicts: int = 0
    origin_beat: float = 0.0
    end_beat: float = 0.0
    tempo_changes: int = 0
    meter_changes: int = 0
    key_changes: int = 0
    markers: int = 0
    modes_not_representable: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self.__slots__}


def session_origin(model: SessionModel, mode: str) -> float:
    """Origin shared by every export of a session, whatever role subset is selected.

    Per-line MIDI files and WAV stems used the
    first note of their own subset as origin, so each file started at a different bar and
    stems summed to the mix with a -5 dB residual instead of lining up sample-exactly.
    """
    excluded = (
        {"dropped", "suppressed", "planned_only", "outside_window", "at_stop"}
        if mode == "performance"
        else set()
    )
    return _origin(model, [note for note in model.notes if note.status not in excluded])


def _origin(model: SessionModel, notes: list[Note]) -> float:
    """Bar-aligned start: last bar line of the phrase in effect at the first note."""
    if not notes:
        return 0.0
    first = min(note.beat for note in notes)
    context = None
    for beat, ctx in model.contexts:
        if beat <= first + 1e-9:
            context = ctx
    if context and context.get("phrase_start_beat") is not None and context.get("bar_beats"):
        start = float(context["phrase_start_beat"])
        bar = float(context["bar_beats"])
        if start <= first:
            return start + math.floor((first - start) / bar + 1e-9) * bar
    return math.floor(first / 4.0 + 1e-9) * 4.0  # legacy 4/4 grid


def _track_label(role: str, channel: int, program: int | None) -> str:
    if channel == PERCUSSION_CHANNEL:
        return f"{role} (percussão, canal 10)"
    try:
        from hardware_pulse.music.orchestration.catalog import get_program

        name = get_program(program).name if program is not None else None
    except Exception:
        name = None
    return f"{role} ({name})" if name else role


def export_midi(
    model: SessionModel,
    *,
    mode: str = "performance",
    midi_type: int = 1,
    roles: list[str] | None = None,
    title: str | None = None,
) -> tuple[bytes, ExportReport]:
    if mode not in MODES:
        raise ValueError(f"mode deve ser {MODES}")
    report = ExportReport(mode=mode, midi_type=midi_type)
    selected: list[Note] = []
    for note in model.notes:
        if roles is not None and note.role not in roles:
            continue
        if mode == "performance":
            status = note.status
            if status in {"dropped", "suppressed", "planned_only", "outside_window", "at_stop"}:
                report.notes_excluded[status] = report.notes_excluded.get(status, 0) + 1
                continue
        selected.append(note)
    origin = session_origin(model, mode) if selected else 0.0
    report.origin_beat = origin

    def tick(beat: float) -> int:
        return max(0, round((beat - origin) * smf.PPQ))

    # ---------------------------------------------------------------- note tracks
    groups: dict[tuple[str, int], list[Note]] = {}
    for note in selected:
        groups.setdefault((note.role, note.channel), []).append(note)
    channel_programs: dict[int, set[int]] = {}
    tracks: list[list[smf.TrackEvent]] = []
    last_tick = 0
    for (role, channel), notes in groups.items():
        notes.sort(key=lambda n: (n.beat, n.pitch))
        events: list[smf.TrackEvent] = [
            smf.track_name(0, _track_label(role, channel, notes[0].program))
        ]
        state: dict[str, Any] = {
            "program": None,
            "bank": None,
            "vol": None,
            "pan": None,
            "expr": None,
        }
        # Same-pitch overlap on one channel is a retrigger: the earlier note
        # ends where the next begins (scheduler behaviour).
        ends: dict[int, list[float]] = {}
        open_by_pitch: dict[int, Note] = {}
        for note in notes:
            end = note.performed_end() if mode == "performance" else note.end
            previous = open_by_pitch.get(note.pitch)
            if previous is not None and ends[id(previous)][0] > note.beat:
                ends[id(previous)][0] = note.beat
                report.overlaps_truncated += 1
            ends[id(note)] = [end]
            open_by_pitch[note.pitch] = note
        for note in notes:
            start = tick(note.beat)
            end_tick = max(start + 1, tick(ends[id(note)][0]))
            if channel != PERCUSSION_CHANNEL and note.program is not None:
                if note.bank != state["bank"]:
                    events.append(smf.control_change(start, channel, 0, (note.bank >> 7) & 0x7F))
                    events.append(smf.control_change(start, channel, 32, note.bank & 0x7F))
                    state["bank"] = note.bank
                    state["program"] = None
                if note.program != state["program"]:
                    events.append(smf.program_change(start, channel, note.program))
                    state["program"] = note.program
                channel_programs.setdefault(channel, set()).add(note.program)
            for key, controller in (("vol", 7), ("pan", 10), ("expr", 11)):
                value = getattr(note, {"vol": "volume", "pan": "pan", "expr": "expression"}[key])
                if value != state[key]:
                    events.append(smf.control_change(start, channel, controller, value))
                    state[key] = value
            used: set = set()
            for point in note.controls:
                at = note.beat + float(point["offset_beats"])
                if at >= ends[id(note)][0]:
                    continue
                point_tick = tick(at)
                if point["kind"] == "pitch_bend":
                    events.append(smf.pitch_bend(point_tick, channel, int(point["value"])))
                    used.add("pitch_bend")
                else:
                    controller = int(point["controller"])
                    events.append(
                        smf.control_change(point_tick, channel, controller, int(point["value"]))
                    )
                    used.add(controller)
            events.append(smf.note_on(start, channel, note.pitch, note.velocity))
            events.append(smf.note_off(end_tick, channel, note.pitch))
            for item in used:
                if item == "pitch_bend":
                    events.append(smf.pitch_bend(end_tick, channel, 0))
                else:
                    events.append(
                        smf.control_change(end_tick, channel, item, RESET_VALUES.get(item, 0))
                    )
                    if item == 11:
                        state["expr"] = RESET_VALUES[11]
            last_tick = max(last_tick, end_tick)
            report.notes_written += 1
        tracks.append(events)
        report.roles.append(role)
    report.channel_program_conflicts = sum(
        1
        for ch, programs in channel_programs.items()
        if len(programs) > 1 and sum(1 for (r, c) in groups if c == ch) > 1
    )

    # ---------------------------------------------------------------- conductor
    conductor: list[smf.TrackEvent] = []
    name = title or model.header.get("title") or "Hardware Pulse"
    conductor.append(smf.track_name(0, name))
    conductor.append(smf.text(0, f"Hardware Pulse; export {mode}; origem beat {origin:.4f}"))
    tempo_points = [(beat, bpm) for beat, bpm in model.tempo]
    if not tempo_points:
        tempo_points = [(origin, float(model.header.get("bpm") or 120))]
    current_bpm = tempo_points[0][1]
    for beat, bpm in tempo_points:
        if beat <= origin:
            current_bpm = bpm
    conductor.append(smf.tempo(0, current_bpm))
    for beat, bpm in tempo_points:
        if beat > origin and tick(beat) <= last_tick:
            conductor.append(smf.tempo(tick(beat), bpm))
            report.tempo_changes += 1
    last: dict[str, Any] = {}
    for beat, ctx in model.contexts:
        at = tick(max(beat, origin))
        if beat > origin and at > last_tick:
            break
        meter = ctx.get("meter")
        if meter and meter != last.get("meter"):
            numerator, denominator = (int(part) for part in str(meter).split("/"))
            conductor.append(smf.time_signature(at, numerator, denominator))
            report.meter_changes += last.get("meter") is not None
            last["meter"] = meter
        tonic, mode_name = ctx.get("key_tonic"), ctx.get("key_mode")
        if tonic and mode_name and (tonic, mode_name) != last.get("key"):
            fifths, minor, exact = key_signature_for(tonic, mode_name)
            conductor.append(smf.key_signature(at, fifths, minor))
            if not exact:
                conductor.append(smf.text(at, f"modo: {tonic} {mode_name}"))
                label = f"{tonic} {mode_name}"
                if label not in report.modes_not_representable:
                    report.modes_not_representable.append(label)
            report.key_changes += last.get("key") is not None
            last["key"] = (tonic, mode_name)
        for field_name, label in (
            ("composition", "composição"),
            ("section", "seção"),
            ("genre", "gênero"),
            ("theme", "tema"),
            ("modulation", "modulação"),
        ):
            value = ctx.get(field_name)
            if value and value != last.get(field_name):
                conductor.append(smf.marker(at, f"{label}: {value}"))
                report.markers += 1
                last[field_name] = value
    for start, end in model.pauses:
        if start >= origin and tick(start) <= last_tick:
            conductor.append(smf.marker(tick(start), "gravação pausada"))
            if end is not None:
                conductor.append(smf.marker(tick(end), "gravação retomada"))
            report.markers += 1
    report.tracks = 1 + len(tracks)
    report.end_beat = origin + last_tick / smf.PPQ
    data = smf.encode_file([conductor, *tracks], midi_type=midi_type)
    return data, report
