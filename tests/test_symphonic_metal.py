"""Symphonic Metal engine."""

from __future__ import annotations

import random

from hardware_pulse.music.engines.registry import catalog, engine_for
from hardware_pulse.music.engines.symphonic_metal import (
    CHORUS_LOOPS,
    TECHNIQUES,
    SymphonicMetalEngine,
)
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
PROFILE = GENRES["symphonic_metal"]


def song(seed, phrases=14, level=0.6, mode="aeolian", engine=None, labels=None):
    engine = engine or SymphonicMetalEngine()
    out = []
    for i in range(phrases):
        directive = PhraseDirective(labels=(labels[i],)) if labels else None
        p = plan_genre_phrase(
            genre=PROFILE,
            key=KeyContext(Note.parse("E"), mode),
            meter=PROFILE.meters[0][0],
            quarter_bpm=120,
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


def notes(p, role, tone=None):
    return [n for n in p.notes if n.role == role and (tone is None or n.tone == tone)]


def test_registered_manual_by_default():
    from hardware_pulse.music.genres.profiles import AUTO_GENRES

    assert isinstance(engine_for("symphonic_metal"), SymphonicMetalEngine)
    info = next(i for i in catalog() if i.style_id == "symphonic_metal")
    assert info.family == "metal" and info.status.value == "technically_complete"
    assert "symphonic_metal" not in AUTO_GENRES
    assert any(not t.known for t in TECHNIQUES)


def test_soprano_register_and_operatic_vibrato():
    _, phrases = song(1)
    lead = [n for name, p in phrases if name in ("verse", "chorus") for n in notes(p, "melody")]
    assert lead and all(60 <= n.pitch <= 86 for n in lead)  # lyric soprano C4-D6
    # legato is realised up to the next attack (genres/articulation.py), so a
    # rendered legato note may be long; the rule checked is vibrato = sustain
    vib = [n for n in lead if n.articulation == "vibrato"]
    assert len(vib) >= 0.2 * len(lead) and all(n.duration >= 900 for n in vib)


def test_chorus_is_major_chord_fanfare_and_verse_is_minor():
    _, phrases = song(2)
    chorus = next(p for n, p in phrases if n == "chorus")
    verse = next(p for n, p in phrases if n == "verse")
    assert sum(s.chord.spec == "maj" for s in chorus.slots) >= 3
    assert verse.slots[0].chord.spec == "min"
    assert all(all(spec in ("maj", "min") for _, spec in loop) for loop in CHORUS_LOOPS)


def test_rapid_strings_and_choir_in_chorus_double_bass():
    _, phrases = song(1)
    chorus = next(p for n, p in phrases if n == "chorus")
    assert len(notes(chorus, "counter", "rapid_strings")) >= 4 * 16 - 2
    assert notes(chorus, "pad", "choir")
    assert len(notes(chorus, "drums", "double_bass")) >= 4 * 16 - 4


def test_band_plays_simple_parts_in_verse():
    _, phrases = song(1)
    verse = next(p for n, p in phrases if n == "verse")
    chugs = notes(verse, "harmony", "simple_chug")
    roots = {s.chord.root_pc for s in verse.slots}
    assert chugs and {n.pitch % 12 for n in chugs} <= roots
    assert {round(n.tick / 240) % 2 for n in chugs} == {0}  # eighths only
    assert notes(verse, "counter", "cello_accompaniment")
    assert not notes(verse, "pad")


def test_orchestral_overture_without_band():
    _, phrases = song(3)
    name, overture = phrases[0]
    assert name == "overture"
    assert not notes(overture, "harmony") and not notes(overture, "melody")
    assert notes(overture, "pad", "choir") and notes(overture, "counter")


def test_interlude_strings_restate_chorus_hook():
    found = False
    for seed in range(1, 6):
        engine, phrases = song(seed, phrases=16)
        names = [n for n, _ in phrases]
        if "interlude" not in names or "chorus" not in names[: names.index("interlude")]:
            continue
        found = True
        inter = phrases[names.index("interlude")][1]
        chorus = phrases[names.index("chorus")][1]
        hook = notes(inter, "counter", "strings_unison_hook")
        ticks_hook = {round(n.tick / 240) for n in hook}
        ticks_chorus = {round(n.tick / 240) for n in notes(chorus, "melody")}
        assert hook and len(ticks_hook & ticks_chorus) >= 0.8 * len(ticks_hook)
        assert not notes(inter, "melody")
    assert found


def test_chorus_hook_returns():
    _, phrases = song(1, phrases=16)
    ch = [p for n, p in phrases if n in ("chorus", "final_chorus")]
    heads = [
        tuple(round(n.tick / 240) for n in sorted(notes(p, "melody"), key=lambda n: n.tick))[:3]
        for p in ch
    ]
    assert len(heads) >= 2 and heads[0] == heads[1]


def test_deterministic():
    a = [tuple((n.tick, n.pitch) for n in p.notes) for _, p in song(4)[1]]
    b = [tuple((n.tick, n.pitch) for n in p.notes) for _, p in song(4)[1]]
    assert a == b
