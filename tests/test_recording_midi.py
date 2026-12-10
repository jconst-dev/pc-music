"""SMF encoding and session -> MIDI export, checked with an independent reader (mido)."""

import io

import mido
import pytest

from hardware_pulse.recording import smf
from hardware_pulse.recording.midi_export import export_midi, key_signature_for
from hardware_pulse.recording.model import build_model


def _ev(eid, beat, dur, *, ch=0, pitch=60, vel=90, role="melody", prog=0, ctl=(), step=None):
    return {
        "t": "ev",
        "id": eid,
        "step": int(beat * 4) if step is None else step,
        "beat": beat,
        "dur": dur,
        "ch": ch,
        "pitch": pitch,
        "vel": vel,
        "inst": role,
        "role": role,
        "prog": prog,
        "bank": 0,
        "art": None,
        "vol": 100,
        "pan": 64,
        "expr": 100,
        "ctl": list(ctl),
    }


def _session(*events, extra=()):
    records = [
        {"t": "header", "version": 1, "title": "Teste"},
        {"t": "anchor", "step": 0, "beat": 0.0, "mono": 100.0, "bpm": 120.0},
        {
            "t": "ctx",
            "step": 0,
            "phrase": 0,
            "phrase_start_beat": 0.0,
            "bar_beats": 4.0,
            "meter": "4/4",
            "key_tonic": "C",
            "key_mode": "major",
            "genre": "lofi",
        },
    ]
    for event in events:
        records.append(event)
        records.append({"t": "on", "id": event["id"], "deadline": 0, "mono": 0})
    records.extend(extra)
    records.append({"t": "footer", "complete": True})
    return build_model(records)


def _read(data):
    return mido.MidiFile(file=io.BytesIO(data))


def test_vlq_and_header_roundtrip_with_independent_reader():
    data = smf.encode_file(
        [[smf.tempo(0, 90)], [smf.note_on(0, 0, 60, 100), smf.note_off(200_000, 0, 60)]]
    )
    midi = _read(data)
    assert midi.type == 1 and midi.ticks_per_beat == 960 and len(midi.tracks) == 2
    notes = [m for m in midi.tracks[1] if m.type in ("note_on", "note_off")]
    assert notes[1].time == 200_000  # multi-byte VLQ
    assert mido.tempo2bpm(midi.tracks[0][0].tempo) == pytest.approx(90)
    ours = smf.decode_file(data)
    assert [e.kind for e in ours.tracks[1]] == ["note_on", "note_off", "end_of_track"]


def test_notes_programs_controls_and_bend_survive_export():
    bend = [{"offset_beats": 0.5, "kind": "pitch_bend", "value": 4096, "controller": None}]
    sustain = [{"offset_beats": 0.0, "kind": "cc", "value": 127, "controller": 64}]
    model = _session(
        _ev("a", 0.0, 1.0, prog=24, ctl=bend),
        _ev("b", 1.0, 1.0, prog=40, ctl=sustain),
        _ev("d", 0.0, 0.25, ch=9, pitch=36, role="drums", prog=None),
    )
    data, report = export_midi(model)
    midi = _read(data)
    melody = midi.tracks[1]
    kinds = [m.type for m in melody]
    assert kinds.count("note_on") == 2 and kinds.count("program_change") == 2
    assert [m.program for m in melody if m.type == "program_change"] == [24, 40]
    bends = [m.pitch for m in melody if m.type == "pitchwheel"]
    assert bends == [4096, 0]  # applied, then reset at note end
    assert any(m.type == "control_change" and m.control == 64 and m.value == 0 for m in melody)
    drums = midi.tracks[2]
    assert all(m.channel == 9 for m in drums if hasattr(m, "channel"))
    assert not any(m.type == "program_change" for m in drums)
    assert report.notes_written == 3


def test_every_note_on_has_a_note_off_and_absolute_ticks_do_not_drift():
    # 2000 notes at 1/3-beat triplets: positions must equal round(beat*960) exactly.
    events = [_ev(f"n{i}", i / 3, 0.3, pitch=60 + i % 12) for i in range(2000)]
    data, _ = export_midi(_session(*events))
    midi = _read(data)
    tick = 0
    on_ticks, active = [], {}
    for message in midi.tracks[1]:
        tick += message.time
        if message.type == "note_on" and message.velocity > 0:
            on_ticks.append(tick)
            active[message.note] = active.get(message.note, 0) + 1
        elif message.type in ("note_off", "note_on"):
            active[message.note] -= 1
    assert on_ticks == [round(i / 3 * 960) for i in range(2000)]
    assert all(count == 0 for count in active.values())


def test_dropped_and_suppressed_notes_are_not_exported_as_played():
    records = [
        {"t": "header", "version": 1},
        {"t": "anchor", "step": 0, "beat": 0.0, "mono": 0.0, "bpm": 120.0},
        _ev("played", 0.0, 1.0),
        {"t": "on", "id": "played", "deadline": 0, "mono": 0},
        _ev("late", 1.0, 1.0),
        {"t": "drop", "id": "late", "deadline": 0.5, "mono": 0.6, "reason": "expired"},
        _ev("muted", 2.0, 1.0),
        {"t": "on", "id": "muted", "deadline": 1.0, "mono": 1.0},
        {"t": "apply", "id": "muted", "frame": 1, "suppressed": True, "applied": False},
    ]
    model = build_model(records)
    performance, report = export_midi(model, mode="performance")
    planned, _ = export_midi(model, mode="planned")
    count = lambda data: sum(  # noqa: E731
        1 for m in _read(data).tracks[1] if m.type == "note_on" and m.velocity
    )
    assert count(performance) == 1 and count(planned) == 3
    assert report.notes_excluded == {"dropped": 1, "suppressed": 1}


def test_cut_note_ends_at_the_real_cut_and_tempo_changes_are_written():
    records = [
        {"t": "header", "version": 1},
        {"t": "anchor", "step": 0, "beat": 0.0, "mono": 0.0, "bpm": 120.0},
        {"t": "anchor", "step": 8, "beat": 2.0, "mono": 1.0, "bpm": 90.0},
        _ev("long", 0.0, 4.0),
        {"t": "on", "id": "long", "deadline": 0, "mono": 0},
        # cut 0.5 s after the 90 BPM anchor -> beat 2.75
        {"t": "cut", "id": "long", "deadline": 1.5, "mono": 1.5, "reason": "pause"},
    ]
    data, report = export_midi(build_model(records))
    midi = _read(data)
    tick = 0
    for message in midi.tracks[1]:
        tick += message.time
        if message.type == "note_off":
            assert tick == round(2.75 * 960)
    tempos = [mido.tempo2bpm(m.tempo) for m in midi.tracks[0] if m.type == "set_tempo"]
    assert tempos == pytest.approx([120, 90])
    assert report.tempo_changes == 1


def test_meter_key_and_section_markers():
    ctx2 = {
        "t": "ctx",
        "step": 16,
        "phrase": 1,
        "phrase_start_beat": 4.0,
        "bar_beats": 3.0,
        "meter": "6/8",
        "key_tonic": "Eb",
        "key_mode": "dorian",
        "genre": "jazz",
        "section": "development",
        "composition": "c0001-abcd",
    }
    model = _session(_ev("a", 0.0, 1.0), _ev("b", 5.0, 1.0), extra=[ctx2])
    data, report = export_midi(model)
    conductor = _read(data).tracks[0]
    signatures = [(m.numerator, m.denominator) for m in conductor if m.type == "time_signature"]
    assert signatures == [(4, 4), (6, 8)]
    keys = [m.key for m in conductor if m.type == "key_signature"]
    assert keys == ["C", "Db"]  # Eb dorian shares Db major's signature
    markers = [m.text for m in conductor if m.type == "marker"]
    assert "secao: development" in markers and "composicao: c0001-abcd" in markers
    assert report.modes_not_representable == ["Eb dorian"]


@pytest.mark.parametrize(
    ("tonic", "mode", "expected"),
    [
        ("C", "major", (0, False, True)),
        ("A", "natural_minor", (0, True, True)),
        ("D", "dorian", (0, False, False)),
        ("F#", "major", (6, False, True)),
        ("Gb", "major", (-6, False, True)),
        ("Bb", "mixolydian", (-3, False, False)),
    ],
)
def test_key_signature_mapping(tonic, mode, expected):
    assert key_signature_for(tonic, mode) == expected


def test_type0_and_role_filter():
    model = _session(_ev("a", 0.0, 1.0), _ev("b", 0.0, 1.0, ch=2, role="bass", prog=33))
    data, _ = export_midi(model, midi_type=0)
    assert _read(data).type == 0 and len(_read(data).tracks) == 1
    data, report = export_midi(model, roles=["bass"])
    midi = _read(data)
    assert len(midi.tracks) == 2 and report.roles == ["bass"]


def test_same_pitch_overlap_in_planned_export_is_truncated_not_stuck():
    model = _session(_ev("a", 0.0, 2.0), _ev("b", 1.0, 2.0))
    data, report = export_midi(model, mode="planned")
    events = []
    tick = 0
    for message in _read(data).tracks[1]:
        tick += message.time
        if message.type in ("note_on", "note_off"):
            events.append((tick, message.type if message.velocity else "note_off"))
    assert events[:3] == [(0, "note_on"), (960, "note_off"), (960, "note_on")]
    assert report.overlaps_truncated == 1


def test_notes_due_after_the_stop_are_outside_the_window_not_lost():
    """Regression (metal export, seed 1): a note planned inside the lookahead but
    due after the recording stopped was reported as "planned_only"."""
    records = [
        {"t": "header", "version": 1},
        {"t": "anchor", "step": 0, "beat": 0.0, "mono": 0.0, "bpm": 120.0},
        _ev("played", 0.0, 1.0),
        {"t": "on", "id": "played", "deadline": 0, "mono": 0},
        _ev("pending", 1.0, 1.0),  # due at 0.5 s, before the stop, never dispatched
        _ev("after", 4.2, 0.5),  # due at 2.1 s, after the stop at 2.0 s
        {"t": "footer", "complete": True, "stop_mono": 2.0},
    ]
    model = build_model(records)
    assert model.counts() == {"planned": 3, "played": 1, "planned_only": 1, "outside_window": 1}
    _data, report = export_midi(model, mode="performance")
    assert report.notes_excluded == {"planned_only": 1, "outside_window": 1}
    # without the stop instant (old journals) nothing is reclassified
    old = build_model(records[:-1] + [{"t": "footer", "complete": True}])
    assert old.counts().get("outside_window") is None


def test_notes_due_within_one_tick_before_the_stop_are_reported_at_stop():
    """Regression (hard rock export, seed 1): notes due 0–2 ms before the stop
    were planned in time but the stop came before the scheduler tick."""
    records = [
        {"t": "header", "version": 1},
        {"t": "anchor", "step": 0, "beat": 0.0, "mono": 0.0, "bpm": 120.0},
        _ev("played", 0.0, 1.0),
        {"t": "on", "id": "played", "deadline": 0, "mono": 0},
        _ev("edge", 3.996, 0.5),  # due 2 ms before the stop at 2.0 s
        _ev("missed", 2.0, 0.5),  # due 1 s before the stop: a real undispatched note
        {"t": "footer", "complete": True, "stop_mono": 2.0},
    ]
    counts = build_model(records).counts()
    assert counts == {"planned": 3, "played": 1, "at_stop": 1, "planned_only": 1}


def test_theme_marker_is_written_once_per_theme_change():
    ctx = {
        "t": "ctx",
        "step": 16,
        "phrase": 1,
        "phrase_start_beat": 4.0,
        "bar_beats": 4.0,
        "meter": "4/4",
        "key_tonic": "C",
        "key_mode": "major",
        "genre": "jazz",
        "theme": "Noite",
        "instrumentation": "solo",
    }
    model = _session(_ev("a", 0.0, 1.0), _ev("b", 5.0, 1.0), extra=[ctx])
    data, _ = export_midi(model)
    markers = [m.text for m in _read(data).tracks[0] if m.type == "marker"]
    assert markers.count("tema: Noite") == 1
