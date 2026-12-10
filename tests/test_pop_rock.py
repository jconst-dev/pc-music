"""Pop Rock engine: functional harmony, song form, hook, gear change."""

from __future__ import annotations

import random

from hardware_pulse.music.engines.pop_rock import (
    LOOPS,
    PRE_LOOPS,
    TECHNIQUES,
    PopRockEngine,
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
PROFILE = GENRES["pop_rock"]


def song(seed, phrases=12, level=0.6, engine=None, meter=None, labels=None):
    engine = engine or PopRockEngine()
    out = []
    for i in range(phrases):
        directive = PhraseDirective(labels=(labels[i],)) if labels else None
        p = plan_genre_phrase(
            genre=PROFILE,
            key=KeyContext(Note.parse("A"), "major"),
            meter=meter or PROFILE.meters[0][0],
            quarter_bpm=116,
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


def test_registered_manual_by_default():
    from hardware_pulse.music.genres.profiles import AUTO_GENRES

    assert isinstance(engine_for("pop_rock"), PopRockEngine)
    info = next(i for i in catalog() if i.style_id == "pop_rock")
    assert info.runtime_genre == "pop_rock" and info.status.value == "technically_complete"
    assert "pop_rock" not in AUTO_GENRES


def test_sourced_progressions():
    assert [o for o, _ in LOOPS["axis"]] == [0, 7, 9, 5]  # I V vi IV
    assert [o for o, _ in LOOPS["axis_minor_start"]] == [9, 5, 0, 7]  # vi IV I V
    assert [o for o, _ in LOOPS["fifties"]] == [0, 9, 5, 7]  # I vi IV V
    assert LOOPS["fifties_borrowed"][2] == (5, "min")  # borrowed iv
    assert all(loop[-2:] == ((2, "7"), (7, "7")) for loop in PRE_LOOPS)  # V7/V → V


def test_harmony_is_functional_and_diatonic_with_marked_exceptions():
    diatonic = {0, 2, 4, 5, 7, 9, 11}
    for seed in (1, 2, 3):
        _, phrases = song(seed)
        for _, p in phrases:
            tonic = p.key.tonic.pitch_class
            for s in p.slots:
                off = (s.chord.root_pc - tonic) % 12
                ok = off in diatonic or s.chord.device in ("axis_bvii", "middle_eight")
                assert ok, (s.chord.symbol, s.chord.device)
                assert s.chord.spec != "power"


def test_chorus_hook_returns_with_backing_vocals_and_pad():
    engine, phrases = song(1)
    choruses = [p for n, p in phrases if n == "chorus"]
    assert len(choruses) >= 2
    rhythms = [
        tuple(round(n.tick / 240) for n in sorted(notes(p, "melody"), key=lambda n: n.tick))
        for p in choruses
    ]
    assert rhythms[0][:4] == rhythms[1][:4]
    for p in choruses:
        assert notes(p, "counter") and all(n.tone == "backing_vocal" for n in notes(p, "counter"))
        assert notes(p, "pad")


def test_chorus_is_denser_and_louder_than_verse():
    _, phrases = song(2)
    verse = next(p for n, p in phrases if n == "verse")
    chorus = next(p for n, p in phrases if n == "chorus")
    assert len(notes(chorus, "harmony")) > len(notes(verse, "harmony"))
    assert len(notes(chorus, "bass")) > len(notes(verse, "bass"))


def test_middle_eight_is_eight_bars_and_ends_on_the_dominant():
    for seed in (1, 2, 3, 4):
        _, phrases = song(seed)
        bridge = [p for n, p in phrases if n == "bridge"]
        assert len(bridge) == 2
        last = bridge[-1].slots[-1].chord
        assert (last.root_pc - bridge[-1].key.tonic.pitch_class) % 12 == 7


def test_gear_change_only_at_the_end():
    lifted = 0
    for seed in range(1, 20):
        _, phrases = song(seed)
        song_one = []
        for n, p in phrases:
            if song_one and n == "intro":
                break
            song_one.append((n, p.key.tonic.pitch_class))
        up = [(n, k) for n, k in song_one if k != 9]
        if up:
            lifted += 1
            assert all(n in ("chorus", "outro") for n, _ in up)
            assert (up[0][1] - 9) % 12 in (1, 2)
    assert lifted


def test_outro_fades_out():
    engine = PopRockEngine()
    assert engine.dynamics_curve("outro")[1] < engine.dynamics_curve("outro")[0]


def test_fill_into_chorus():
    _, phrases = song(1)
    for (n, p), (n2, _) in zip(phrases, phrases[1:]):
        if n2 == "chorus" and n in ("pre_chorus", "verse"):
            bar = p.meter.bar_ticks
            fills = [x for x in notes(p, "drums") if x.tone == "fill"]
            assert fills and all(x.tick >= (p.measures - 1) * bar + 2 * 960 for x in fills)
            return
    raise AssertionError("no transition into a chorus")


def test_director_and_unsupported_meter():
    from hardware_pulse.music.genres.timing import Meter

    labels = ["introduction"] * 2 + ["exposition"] * 3 + ["climax"] * 3
    engine, phrases = song(1, phrases=8, labels=labels)
    assert phrases[2][0] == "verse" and phrases[6][0] == "chorus"
    _, phrases = song(1, phrases=2, meter=Meter.parse("12/8"))
    assert all(p.meter.label == "12/8" and p.notes for _, p in phrases)


def test_technique_table_is_honest():
    known = {t.technique: t.known for t in TECHNIQUES}
    assert known["backing_vocals"] and known["twelve_string_jangle"] is False
