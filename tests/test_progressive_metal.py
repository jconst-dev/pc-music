"""Progressive Metal engine."""

from __future__ import annotations

import random
from collections import Counter

from hardware_pulse.music.engines.progressive_metal import (
    CYCLES,
    TECHNIQUES,
    ProgressiveMetalEngine,
    prog_metal_scale,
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
PROFILE = GENRES["progressive_metal"]


def song(seed, phrases=14, level=0.6, mode="aeolian", engine=None, labels=None):
    engine = engine or ProgressiveMetalEngine()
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

    assert isinstance(engine_for("progressive_metal"), ProgressiveMetalEngine)
    info = next(i for i in catalog() if i.style_id == "progressive_metal")
    assert info.family == "metal" and info.status.value == "technically_complete"
    assert "progressive_metal" not in AUTO_GENRES
    assert any(not t.known for t in TECHNIQUES)  # honest limitations


def test_riff_cycle_is_odd_and_polymetric_against_four_four():
    engine, phrases = song(1)
    assert engine._cycle in CYCLES and engine._cycle % 2 == 1
    riff = next(p for n, p in phrases if n == "riff")
    assert riff.meter.label == "4/4"
    starts = sorted(round(n.tick / 240) for n in notes(riff, "bass", "riff_unison"))
    starts_mod_bar = {s % 16 for s in starts if s % engine._cycle == 0}
    assert len(starts_mod_bar) > 1  # the cycle downbeat drifts across the barline


def test_riff_cycle_carries_across_phrases():
    engine, phrases = song(2)
    riffs = [i for i, (n, _) in enumerate(phrases) if n == "riff"]
    assert len(riffs) >= 2
    second = phrases[riffs[1]][1]
    phase = (4 * 16) % engine._cycle  # 4 bars of 16 sixteenths into the cycle
    first_accent = min(
        round(n.tick / 240) for n in notes(second, "harmony") if n.articulation == "accent"
    )
    assert first_accent == (engine._cycle - phase) % engine._cycle


def test_low_b_register_and_palm_mute_chugs():
    _, phrases = song(1)
    riff = next(p for n, p in phrases if n == "riff")
    chugs = notes(riff, "harmony", "chug")
    assert chugs and min(n.pitch for n in chugs) >= 35
    assert Counter(n.articulation for n in chugs)["palm_mute"] > len(chugs) / 3


def test_odd_meter_section_changes_meter():
    found = False
    for seed in range(1, 6):
        _, phrases = song(seed)
        for n, p in phrases:
            if n == "odd":
                found = True
                assert p.meter.label in ("7/8", "5/4")
                assert notes(p, "harmony", "odd_chug")
            else:
                assert p.meter.label == "4/4"
    assert found


def test_bridge_hemiola_and_metric_modulation():
    found = False
    for seed in range(1, 6):
        _, phrases = song(seed)
        for n, p in phrases:
            if n != "bridge":
                continue
            found = True
            hem = sorted(round(x.tick) % p.meter.bar_ticks for x in notes(p, "drums", "hemiola"))
            assert hem
            mm = sorted(x.tick for x in notes(p, "drums", "metric_modulation"))
            assert mm and min(mm) >= p.total_ticks // 2 - 20
    assert found


def test_clean_section_extended_chords_and_pad():
    _, phrases = song(1)
    clean = next(p for n, p in phrases if n == "clean")
    specs = {s.chord.spec for s in clean.slots}
    assert specs & {"m9", "maj9", "m11", "maj7#11", "add9", "maj7"}
    assert notes(clean, "harmony", "clean_arpeggio") and notes(clean, "pad", "pad")


def test_trading_solos_guitar_then_keys():
    found = False
    for seed in range(1, 8):
        _, phrases = song(seed, phrases=16)
        solos = [p for n, p in phrases if n == "solo"]
        if len(solos) >= 2:
            found = True
            assert notes(solos[0], "melody") and not notes(solos[0], "pad", "keys_solo")
            assert notes(solos[1], "pad", "keys_solo") and not notes(solos[1], "melody")
    assert found


def test_heavy_scale_adds_flat_two():
    from types import SimpleNamespace

    from hardware_pulse.music.genres.harmony import make_choice

    key = KeyContext(Note.parse("E"), "aeolian")
    chord = make_choice(key, 4, "power", degree=None, function="T", device=None)
    frame = SimpleNamespace(key=key, scale_pcs=lambda: key.scale.pitch_classes, section="riff")
    assert 5 in prog_metal_scale(frame, chord)
    frame.section = "clean"
    assert 5 not in prog_metal_scale(frame, chord)


def test_deterministic():
    a = [tuple((n.tick, n.pitch) for n in p.notes) for _, p in song(4)[1]]
    b = [tuple((n.tick, n.pitch) for n in p.notes) for _, p in song(4)[1]]
    assert a == b


def test_bass_kick_and_guitar_share_the_riff_cycle():
    _, phrases = song(2)
    for n, p in phrases:
        if n not in ("riff", "riff_return"):
            continue
        acc = {round(x.tick / 240) for x in notes(p, "harmony") if x.articulation == "accent"}
        bass = {round(x.tick / 240) for x in notes(p, "bass", "riff_unison")}
        kicks = {round(x.tick / 240) for x in notes(p, "drums", "riff_kick")}
        assert acc and acc <= bass and acc == kicks
