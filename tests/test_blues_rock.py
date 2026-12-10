"""Blues Rock engine: blues forms, AAB, call/response, feel."""

from __future__ import annotations

import random

from hardware_pulse.music.engines.blues_rock import (
    BLUES_FORMS,
    EIGHT,
    MINOR_TWELVE,
    QUICK,
    SIXTEEN,
    TECHNIQUES,
    TWELVE,
    BluesRockEngine,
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
PROFILE = GENRES["blues_rock"]


def song(seed, phrases=20, level=0.6, mode="mixolydian", engine=None, meter=None, labels=None):
    engine = engine or BluesRockEngine()
    out = []
    for i in range(phrases):
        directive = PhraseDirective(labels=(labels[i],)) if labels else None
        p = plan_genre_phrase(
            genre=PROFILE,
            key=KeyContext(Note.parse("A"), mode),
            meter=meter or PROFILE.meters[0][0],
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


def notes(p, role):
    return [n for n in p.notes if n.role == role]


def test_registered_and_selectable():
    from hardware_pulse.music.genres.profiles import AUTO_GENRES

    assert isinstance(engine_for("blues_rock"), BluesRockEngine)
    info = next(i for i in catalog() if i.style_id == "blues_rock")
    assert info.runtime_genre == "blues_rock" and info.status.value == "technically_complete"
    assert "blues_rock" not in AUTO_GENRES


def test_forms_are_the_sourced_blues_progressions():
    assert TWELVE == (0, 0, 0, 0, 5, 5, 0, 0, 7, 5, 0, 7)  # I I I I IV IV I I V IV I V
    assert QUICK[1] == 5  # quick change: IV in bar 2
    assert EIGHT[:3] == (0, 7, 5)  # I V IV: IV at bar 3, V in bar 2
    assert SIXTEEN[8:] == TWELVE[4:] and SIXTEEN[:8] == (0,) * 8  # bars 1–4 extended
    assert MINOR_TWELVE[8:10] == (8, 7)  # bVI7 V7


def test_chorus_spans_the_form_and_turns_around_on_v():
    for seed in (1, 2, 3, 4):
        engine, phrases = song(seed, phrases=8)
        form = BLUES_FORMS[engine._form_name] if engine._form_name in BLUES_FORMS else TWELVE
        for name, p in phrases:
            if name != "verse":
                continue
            bars = p.harmony_info["blues_bars"]
            assert p.harmony_info["skeleton"] == tuple(form[(b - 1) % len(form)] for b in bars)
            if p.harmony_info["cadence"] == "turnaround":
                assert p.slots[-1].chord.root_pc == (9 + 7) % 12  # E7 in A


def test_dominant_sevenths_and_minor_blues():
    _, phrases = song(1, phrases=6)
    assert {s.chord.spec for _, p in phrases for s in p.slots} == {"7"}
    _, phrases = song(1, phrases=6, mode="aeolian")
    specs = {(s.chord.root_pc - 9) % 12: s.chord.spec for _, p in phrases for s in p.slots}
    assert specs.get(0) == "m7" and specs.get(5, "m7") == "m7"


def test_song_ends_on_the_tonic():
    for seed in (1, 2, 3):
        _, phrases = song(seed, phrases=30)
        finals = [p for _, p in phrases if p.harmony_info["cadence"] == "final"]
        assert finals and all(p.slots[-1].chord.root_pc == 9 for p in finals)


def test_aab_lines_and_guitar_answers():
    engine, phrases = song(2, phrases=8)
    verses = [p for n, p in phrases if n == "verse"]
    bar = verses[0].meter.bar_ticks
    for p in verses:
        mel = notes(p, "melody")
        fill = notes(p, "counter")
        assert mel and all(n.tick < 2 * bar + 60 for n in mel)  # sung in bars 1–2
        assert fill and all(n.tick >= 2 * bar - 60 for n in fill)  # answered in bars 3–4
    assert 0 in engine._lines  # the A line is kept for its repetition


def test_walking_bass_in_solo_boogie_in_head():
    _, phrases = song(1)
    head = next(p for n, p in phrases if n == "verse")
    solo = next(p for n, p in phrases if n == "solo")
    assert {n.tone for n in notes(head, "bass")} == {"boogie"}
    assert {n.tone for n in notes(solo, "bass")} == {"walking"}
    assert len(notes(solo, "bass")) == 4 * solo.measures


def test_solo_spans_several_choruses_and_builds():
    engine, phrases = song(1)
    solo = [p for n, p in phrases if n == "solo"]
    lines = len(BLUES_FORMS.get(engine._form_name, TWELVE)) // 4
    assert len(solo) >= 2 * lines
    density = [len(notes(p, "melody")) for p in solo]
    assert sum(density[-lines:]) >= sum(density[:lines]) * 0.8


def test_backbeat_and_straight_or_shuffle():
    straight = shuffled = 0
    for seed in range(1, 15):
        engine, phrases = song(seed, phrases=3)
        p = phrases[1][1]
        bar = p.meter.bar_ticks
        snares = {
            round((n.tick % bar) / 240) * 240 for n in notes(p, "drums") if n.tone == "backbeat"
        }
        assert snares == {960, 2880}
        hats = {round((n.tick % 960) / 40) * 40 for n in notes(p, "drums") if n.tone == "time"}
        if engine._shuffle:
            shuffled += 1
            assert 640 in hats
        else:
            straight += 1
            assert 480 in hats
    assert straight > shuffled > 0  # straight rock eighths by default (source)


def test_blue_note_glide_on_the_major_third():
    count = 0
    for seed in range(1, 6):
        _, phrases = song(seed)
        for _, p in phrases:
            for n in notes(p, "melody"):
                if n.articulation == "bend":
                    assert (n.pitch - 9) % 12 == 4
                    count += 1
    assert count


def test_director_and_unsupported_meter():
    from hardware_pulse.music.genres.timing import Meter

    labels = ["introduction"] * 2 + ["exposition"] * 3 + ["climax"] * 3
    engine, phrases = song(1, phrases=8, labels=labels)
    assert phrases[2][0] == "verse" and phrases[6][0] == "solo"
    _, phrases = song(1, phrases=2, meter=Meter.parse("12/8"))
    assert all(p.meter.label == "12/8" and p.notes for _, p in phrases)


def test_technique_table_is_honest():
    known = {t.technique: t.known for t in TECHNIQUES}
    assert known["blue_note_bend"] and known["microtonal_blue_note"] is False
