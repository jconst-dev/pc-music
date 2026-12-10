"""Progressive Rock engine: suite form, leitmotif, meters, keys."""

from __future__ import annotations

import random

from hardware_pulse.music.engines.progressive_rock import (
    MODULATIONS,
    PROG_FORMS,
    TECHNIQUES,
    ProgressiveRockEngine,
)
from hardware_pulse.music.engines.registry import catalog, engine_for
from hardware_pulse.music.genres import GENRES
from hardware_pulse.music.genres.planner import plan_genre_phrase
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
PROFILE = GENRES["progressive_rock"]


def song(seed, phrases=16, level=0.65, mode="dorian", engine=None, meter=None, labels=None):
    from hardware_pulse.music.genres.planner import PhraseDirective

    engine = engine or ProgressiveRockEngine()
    out = []
    for i in range(phrases):
        directive = PhraseDirective(labels=(labels[i],)) if labels else None
        p = plan_genre_phrase(
            genre=PROFILE,
            key=KeyContext(Note.parse("D"), mode),
            meter=meter or PROFILE.meters[0][0],
            quarter_bpm=110,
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


def test_registered_manual_only_and_complete():
    from hardware_pulse.music.genres.profiles import AUTO_GENRES
    from hardware_pulse.music.genres.selection import GenreSelector

    assert isinstance(engine_for("progressive_rock"), ProgressiveRockEngine)
    info = next(i for i in catalog() if i.style_id == "progressive_rock")
    assert info.runtime_genre == "progressive_rock"
    assert info.status.value == "technically_complete"
    assert "progressive_rock" not in AUTO_GENRES
    assert GenreSelector(mode="manual", genre="progressive_rock").current == "progressive_rock"


def test_suite_has_movements_from_a_template():
    names = {t.name: [s.name for s in t.sections] for t in PROG_FORMS}
    _, phrases = song(1, phrases=8)
    played = [name for name, _ in phrases]
    assert played[0] == "overture"
    assert any(played[: len(seq)] == seq[: len(played)] for seq in names.values()) or set(
        played
    ) <= {"overture", "verse", "interlude", "development", "finale", "coda"}
    assert "finale" in played and "development" in played and "interlude" in played


def test_interlude_changes_meter_but_keeps_the_quarter_pulse():
    for seed in (1, 2, 3):
        _, phrases = song(seed)
        home = {p.meter.label for n, p in phrases if n in ("overture", "verse", "finale")}
        odd = {(p.meter.label, p.meter.grouping) for n, p in phrases if n == "interlude"}
        assert home == {"4/4"}
        assert odd and all(label in ("7/8", "5/4") for label, _ in odd)
        assert {p.quarter_bpm for _, p in phrases} == {110}


def test_interlude_ostinato_is_polymetric_against_the_bar():
    _, phrases = song(1)
    p = next(p for n, p in phrases if n == "interlude")
    cycle = p.harmony_info["prog_ostinato_cycle"]
    ostinato = sorted(
        (n for n in p.notes if n.role == "harmony" and n.tone == "ostinato"),
        key=lambda n: n.tick,
    )
    units_per_bar = p.meter.bar_ticks // 480
    assert ostinato and units_per_bar % cycle != 0  # cycle and bar realign later
    accents = [n.tick for n in ostinato if n.articulation == "accent"]
    assert any(t % p.meter.bar_ticks for t in accents)  # cycle starts off the barline
    bass = [n for n in p.notes if n.role == "bass"]
    assert len(bass) == len(ostinato)  # the bass doubles the ostinato
    assert all(n.tone == "ostinato" for n in bass)


def test_development_modulates_and_finale_returns_home():
    for seed in (1, 2, 5):
        engine, phrases = song(seed, phrases=8)
        dev = next(p for n, p in phrases if n == "development")
        fin = next(p for n, p in phrases if n == "finale")
        offsets = {o % 12 for o, _ in MODULATIONS}
        assert (dev.key.tonic.pitch_class - 2) % 12 in offsets
        assert fin.key.tonic.pitch_class == 2
        assert dev.harmony_info["prog_modulation"] in {k for _, k in MODULATIONS}


def test_mediant_modulation_keeps_a_common_tone():
    home = {2, 5, 9}  # D minor triad
    for seed in range(1, 30):
        engine, phrases = song(seed, phrases=8)
        if engine._modulation[1] != "chromatic_mediant":
            continue
        dev = next(p for n, p in phrases if n == "development")
        assert home & set(dev.slots[0].chord.structure.pitch_classes)


def test_leitmotif_returns_in_the_finale_and_develops():
    for seed in (1, 2, 3):
        engine, phrases = song(seed, phrases=8)
        assert "A" in engine._themes and "B" in engine._themes

        def head(name):
            p = next(p for n, p in phrases if n == name)
            mel = sorted((n for n in p.notes if n.role == "melody"), key=lambda n: n.tick)
            return [round(n.tick / 240) for n in mel[:5]], [
                b.pitch - a.pitch for a, b in zip(mel[:4], mel[1:4])
            ]

        over, fin = head("overture"), head("finale")
        assert over[0] == fin[0]  # the theme's rhythm returns
        assert over[1][:2] == fin[1][:2]  # and its head motif


def test_extended_chords_and_mellotron():
    _, phrases = song(2, phrases=8)
    specs = {s.chord.spec for _, p in phrases for s in p.slots}
    assert specs & {"m9", "maj7", "m11", "add9", "9", "sus2", "maj9"}
    assert not specs & {"power"}
    over = next(p for n, p in phrases if n == "overture")
    assert any(n.role == "pad" and n.tone == "mellotron" for n in over.notes)
    verse = next(p for n, p in phrases if n == "verse")
    assert not any(n.role == "pad" for n in verse.notes)


def test_odd_meter_drums_follow_the_groups():
    _, phrases = song(1)
    p = next(p for n, p in phrases if n == "interlude")
    bar = p.meter.bar_ticks
    snares = {n.tick % bar for n in p.notes if n.role == "drums" and n.tone == "backbeat"}
    assert snares == {p.meter.group_starts[-1]}
    kicks = {n.tick % bar for n in p.notes if n.role == "drums" and n.pitch == 36}
    assert 0 in kicks


def test_director_keeps_meter_and_defers_key():
    labels = ["introduction"] * 2 + ["contrast"] * 3 + ["recapitulation"] * 3
    engine, phrases = song(1, phrases=8, labels=labels)
    assert {p.meter.label for _, p in phrases} == {"4/4"}
    assert [e["boundary"] for e in engine.director_log if "boundary" in e][2] == "section"


def test_unsupported_meter_falls_back_to_generic():
    from hardware_pulse.music.genres.timing import Meter

    _, phrases = song(1, phrases=2, meter=Meter.parse("12/8"))
    assert all(p.meter.label == "12/8" for _, p in phrases)


def test_technique_table_is_honest():
    known = {t.technique: t.known for t in TECHNIQUES}
    assert known["polymetre"] and known["mellotron_pad"]
    assert known["leslie_speed"] is False
