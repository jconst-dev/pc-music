"""Alternative Rock engine: dynamics form, harmony, texture, lift."""

from __future__ import annotations

import random

from hardware_pulse.music.engines.alternative_rock import (
    LOOPS,
    TECHNIQUES,
    AlternativeRockEngine,
)
from hardware_pulse.music.engines.registry import catalog, engine_for
from hardware_pulse.music.genres import GENRES
from hardware_pulse.music.genres.planner import PhraseDirective, plan_genre_phrase
from hardware_pulse.music.theory import KeyContext, Note

DIMS = (
    "energy",
    "tension",
    "rhythmic_density",
    "harmonic_complexity",
    "texture_density",
    "syncopation",
    "stability",
    "brightness",
)
PROFILE = GENRES["alternative_rock"]


def song(seed, phrases=16, level=0.6, mode="major", engine=None, meter=None, labels=None):
    engine = engine or AlternativeRockEngine()
    out = []
    for i in range(phrases):
        directive = PhraseDirective(labels=(labels[i],)) if labels else None
        p = plan_genre_phrase(
            genre=PROFILE,
            key=KeyContext(Note.parse("D"), mode),
            meter=meter or PROFILE.meters[0][0],
            quarter_bpm=112,
            measures=4,
            dims={d: level for d in DIMS},
            neutral=False,
            programs={r.role: r.programs[0] for r in PROFILE.roles},
            rng=random.Random(seed * 100 + i),
            humanize_seed=i,
            phrase_index=i,
            engine=engine,
            directive=directive,
        )
        out.append((engine._section.name, p))
    return engine, out


def notes(p, role):
    return [n for n in p.notes if n.role == role]


def test_registered_manual_only_and_complete():
    from hardware_pulse.music.genres.profiles import AUTO_GENRES

    assert isinstance(engine_for("alternative_rock"), AlternativeRockEngine)
    info = next(i for i in catalog() if i.style_id == "alternative_rock")
    assert info.runtime_genre == "alternative_rock"
    assert info.status.value == "technically_complete"
    assert "alternative_rock" not in AUTO_GENRES


def test_quiet_verse_loud_chorus():
    for seed in (1, 2, 3):
        _, phrases = song(seed)
        verse = next(p for n, p in phrases if n == "verse")
        chorus = next(p for n, p in phrases if n == "chorus")
        assert {n.tone for n in notes(verse, "harmony")} <= {"jangle", "hit"}
        assert {n.tone for n in notes(chorus, "harmony")} == {"downstroke"}
        vel = lambda p, r: sum(n.velocity for n in notes(p, r)) / len(notes(p, r))  # noqa: E731
        assert vel(chorus, "drums") > vel(verse, "drums")
        assert len(notes(chorus, "harmony")) > 2 * len(notes(verse, "harmony"))
        assert all(s.chord.spec == "power" or s.chord.spec == "7#9" for s in chorus.slots)


def test_verse_is_founded_on_a_melodic_bass_pattern():
    _, phrases = song(1)
    verses = [p for n, p in phrases if n == "verse"]
    cells = set()
    for p in verses:
        bass = sorted(notes(p, "bass"), key=lambda n: n.tick)
        assert {n.tone for n in bass} == {"melodic_bass"}
        assert len(bass) == 3 * p.measures  # three-note pattern per bar
        cells.add(tuple(b.pitch - bass[0].pitch for b in bass[:3]))
    assert len(cells) <= 2  # the pattern returns with the verse


def test_loops_are_sourced_shapes():
    assert [o for o, _ in LOOPS["non_functional"]] == [0, 5, 3, 8]  # I IV bIII bVI
    assert [o for o, _ in LOOPS["aeolian_cadence"]][1:3] == [8, 10]  # bVI bVII
    _, phrases = song(2, mode="aeolian")
    families = {p.harmony_info["alt_family"] for _, p in phrases}
    assert families <= {"aeolian_cadence", "minor_mediant", "non_functional"}


def test_section_loop_and_pedal_return_unchanged():
    _, phrases = song(4)
    by = {}
    for n, p in phrases[:8]:
        sig = (tuple(s.chord.symbol for s in p.slots), p.harmony_info["alt_pedal"])
        by.setdefault(n, set()).add(sig)
    assert all(len(v) == 1 for k, v in by.items() if k in ("verse",))


def test_truck_driver_lift_only_in_last_chorus():
    lifted = 0
    for seed in range(1, 25):
        engine, phrases = song(seed, phrases=9)
        keys = [(n, p.key.tonic.pitch_class) for n, p in phrases]
        up = [(n, k) for n, k in keys if k != 2]
        if not up:
            continue
        lifted += 1
        assert up[0][0] == "chorus"
        assert all(n in ("chorus", "coda") for n, _ in up)
        assert (up[0][1] - 2) % 12 in (1, 2)
    assert lifted  # available, not compulsory


def test_stop_start_hits_end_the_pre_chorus():
    for seed in range(1, 30):
        _, phrases = song(seed)
        pre = [p for n, p in phrases if n == "pre_chorus"]
        if pre:
            hits = [n for n in notes(pre[0], "harmony") if n.tone == "hit"]
            assert len({round(n.tick / 480) for n in hits}) == 3
            return
    raise AssertionError("no pre-chorus in 29 seeds")


def test_feedback_drone_only_when_loud():
    _, phrases = song(1)
    for n, p in phrases:
        fb = [x for x in p.notes if x.role == "counter"]
        if n not in ("chorus", "loud_verse", "coda"):
            assert not fb


def test_director_defers_key_and_maps_roles():
    labels = ["introduction"] * 2 + ["exposition"] * 3 + ["climax"] * 3
    engine, phrases = song(1, phrases=8, labels=labels)
    assert phrases[2][0] == "verse" and phrases[5][0] == "chorus"
    assert {"boundary"} <= set(engine.director_log[0])


def test_unsupported_meter_falls_back():
    from hardware_pulse.music.genres.timing import Meter

    _, phrases = song(1, phrases=3, meter=Meter.parse("12/8"))
    assert all(p.meter.label == "12/8" and p.notes for _, p in phrases)


def test_technique_table_is_honest():
    known = {t.technique: t.known for t in TECHNIQUES}
    assert known["jangle_arpeggio"] and known["fuzz"] is False


def test_hendrix_chord_is_voiced_not_only_labelled():
    for seed in range(1, 20):
        _, phrases = song(seed, level=0.8)
        for n, p in phrases:
            if any(s.chord.spec == "7#9" for s in p.slots):
                slot = next(s for s in p.slots if s.chord.spec == "7#9")
                pcs = {
                    x.pitch % 12
                    for x in notes(p, "harmony")
                    if slot.start_tick - 30 <= x.tick < slot.start_tick + slot.duration_ticks - 60
                }
                root = slot.chord.root_pc
                assert {(root + i) % 12 for i in (0, 4, 10, 3)} <= pcs
                return
    raise AssertionError("no 7#9 chord found")


def test_jangle_notes_stop_at_the_chord_change():
    _, phrases = song(1)
    p = next(p for n, p in phrases if n == "verse")
    bar = p.meter.bar_ticks
    for x in notes(p, "harmony"):
        nominal = round(x.tick / 480) * 480  # undo the humanize offset
        assert (nominal + x.duration) // bar == nominal // bar or (nominal + x.duration) % bar < 40


def test_melody_scale_uses_available_tensions():
    from types import SimpleNamespace

    from hardware_pulse.music.engines.alternative_rock import alt_scale
    from hardware_pulse.music.genres.harmony import make_choice

    key = KeyContext(Note.parse("C"), "major")
    chord = make_choice(key, 5, "maj", degree=None, function="PD", device=None)  # F
    frame = SimpleNamespace(key=key)
    pcs = set(alt_scale(frame, chord))
    assert {5, 9, 0} <= pcs  # chord tones
    assert 7 in pcs  # G = 9th of F: available
    assert 4 not in pcs  # E = maj7 over F is kept only if available


def test_opt_in_automatic_selection_can_choose_alternative_rock():
    """'Manual-only' means outside the *default* automatic pool (AUTO_GENRES);
    a user who allows it in auto mode gets it chosen by telemetry affinity."""
    from hardware_pulse.music.genres.selection import GenreSelector

    selector = GenreSelector(mode="auto", allowed=("alternative_rock", "lofi"))
    dims = dict(PROFILE.affinity)
    chosen = set()
    for _ in range(30):
        chosen.add(selector.decide(dims, neutral=False).genre)
    assert "alternative_rock" in chosen
