"""Power Metal engine."""

from __future__ import annotations

import random

from hardware_pulse.music.engines.power_metal import (
    MINOR_LOOPS,
    TECHNIQUES,
    PowerMetalEngine,
    power_metal_scale,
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
PROFILE = GENRES["power_metal"]


def song(seed, phrases=12, level=0.6, mode="aeolian", engine=None, meter=None, labels=None):
    engine = engine or PowerMetalEngine()
    out = []
    for i in range(phrases):
        directive = PhraseDirective(labels=(labels[i],)) if labels else None
        p = plan_genre_phrase(
            genre=PROFILE,
            key=KeyContext(Note.parse("A"), mode),
            meter=meter or PROFILE.meters[0][0],
            quarter_bpm=160,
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

    assert isinstance(engine_for("power_metal"), PowerMetalEngine)
    info = next(i for i in catalog() if i.style_id == "power_metal")
    assert info.family == "metal" and info.status.value == "technically_complete"
    assert "power_metal" not in AUTO_GENRES


def test_slow_harmonic_rhythm_one_chord_per_bar():
    _, phrases = song(1)
    for _, p in phrases:
        assert all(s.duration_ticks == p.meter.bar_ticks for s in p.slots)


def test_harmonic_minor_dominant_is_major():
    assert MINOR_LOOPS["harmonic"][2] == (7, "maj")
    from types import SimpleNamespace

    from hardware_pulse.music.genres.harmony import make_choice

    key = KeyContext(Note.parse("A"), "aeolian")
    chord = make_choice(key, 9, "min", degree=None, function="T", device=None)
    frame = SimpleNamespace(key=key, scale_pcs=lambda: key.scale.pitch_classes)
    pcs = set(power_metal_scale(frame, chord))
    assert 8 in pcs and 7 not in pcs  # G# leading tone, not G


def test_verse_gallop_and_bass_roots():
    _, phrases = song(2)
    verse = next(p for n, p in phrases if n == "verse")
    gallop = notes(verse, "harmony", "gallop")
    assert gallop and all(n.articulation == "palm_mute" for n in gallop)
    ticks = sorted({round(n.tick / 240) * 240 % 960 for n in gallop})
    assert ticks == [0, 480, 720]  # eighth + two sixteenths
    roots = {s.chord.root_pc for s in verse.slots}
    assert {n.pitch % 12 for n in notes(verse, "bass")} <= roots


def test_double_bass_sixteenths_in_chorus_bursts_elsewhere():
    _, phrases = song(1, level=0.5)
    chorus = next(p for n, p in phrases if n == "chorus")
    verse = next(p for n, p in phrases if n == "verse")
    assert len(notes(chorus, "drums", "double_bass")) >= 3 * 16 - 4
    bursts = notes(verse, "drums", "double_bass_burst")
    assert 3 * verse.measures <= len(bursts) <= 6 * verse.measures
    snares = {round((n.tick % 3840) / 240) * 240 for n in notes(chorus, "drums", "backbeat")}
    assert snares == {960, 2880}


def test_choral_layer_and_keys_in_chorus_twin_lead_in_solo():
    _, phrases = song(1)
    chorus = next(p for n, p in phrases if n == "chorus")
    solo = [p for n, p in phrases if n == "solo"]
    assert notes(chorus, "counter", "choir") and notes(chorus, "pad")
    assert notes(solo[0], "counter", "twin_lead")
    assert notes(solo[1], "melody", "sweep")  # second solo phrase: sweep arpeggios


def test_chorus_hook_returns():
    _, phrases = song(3)
    ch = [p for n, p in phrases if n in ("chorus", "final_chorus")]
    heads = [
        tuple(round(n.tick / 240) for n in sorted(notes(p, "melody"), key=lambda n: n.tick))[:3]
        for p in ch
    ]
    assert heads[0] == heads[1]


def test_diminished_seventh_pivot_into_lifted_final_chorus():
    found = 0
    for seed in range(1, 12):
        engine, phrases = song(seed)
        for (n, p), (n2, p2) in zip(phrases, phrases[1:]):
            if n2 == "final_chorus" and n != "final_chorus" and p.harmony_info["power_pivot"]:
                found += 1
                dim = p.slots[-1].chord
                assert dim.spec == "dim7"
                assert (dim.root_pc + 1) % 12 == p2.key.tonic.pitch_class  # leading tone
    assert found


def test_director_and_unsupported_meter():
    from hardware_pulse.music.genres.timing import Meter

    labels = ["introduction"] * 2 + ["exposition"] * 3 + ["climax"] * 3
    engine, phrases = song(1, phrases=8, labels=labels)
    assert phrases[2][0] == "verse" and phrases[6][0] == "final_chorus"
    assert {p.key.tonic.pitch_class for _, p in phrases} == {9}  # no own lift under a director
    _, phrases = song(1, phrases=2, meter=Meter.parse("7/8", (2, 2, 3)))
    assert all(p.notes for _, p in phrases)


def test_technique_table_is_honest():
    known = {t.technique: t.known for t in TECHNIQUES}
    assert known["gallop"] and known["tapping"] is False
