"""Hard Rock engine: identity, harmony, riffs, feel, form, director."""

from __future__ import annotations

import random
from collections import Counter

import pytest

from hardware_pulse.music.engines.hard_rock import (
    BLUES_12,
    PROGRESSIONS,
    SECTION_FEELS,
    TECHNIQUES,
    HardRockEngine,
    hard_rock_scale,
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
PROFILE = GENRES["hard_rock"]


def song(seed, phrases=14, level=0.65, mode="mixolydian", engine=None, meter=None):
    engine = engine or HardRockEngine()
    out = []
    for i in range(phrases):
        p = plan_genre_phrase(
            genre=PROFILE,
            key=KeyContext(Note.parse("A"), mode),
            meter=meter or PROFILE.meters[0][0],
            quarter_bpm=128,
            measures=4,
            dims={d: level for d in DIMS},
            neutral=False,
            programs={r.role: r.programs[0] for r in PROFILE.roles},
            rng=random.Random(seed * 100 + i),
            humanize_seed=i,
            phrase_index=i,
            engine=engine,
        )
        out.append((engine._section.name, p))
    return engine, out


def test_hard_rock_is_registered_manual_only_and_complete():
    from hardware_pulse.music.genres.profiles import AUTO_GENRES
    from hardware_pulse.music.genres.selection import GenreSelector

    assert isinstance(engine_for("hard_rock"), HardRockEngine)
    info = next(i for i in catalog() if i.style_id == "hard_rock")
    assert info.runtime_genre == "hard_rock" and info.status.value == "technically_complete"
    assert "hard_rock" not in AUTO_GENRES
    assert "hard_rock" not in GenreSelector(mode="auto").allowed
    assert GenreSelector(mode="manual", genre="hard_rock").current == "hard_rock"


def test_riffs_outline_the_chord_progression():
    """Hard rock riffs move with the changes (unlike the metal pedal riff)."""
    for seed in range(5):
        _e, s = song(seed)
        for name, p in s:
            bar = p.meter.bar_ticks
            guitar = [n for n in p.notes if n.role == "harmony"]
            for b in range(p.measures):
                root = p.slots[b].chord.root_pc
                downbeat = [n for n in guitar if abs(n.tick - b * bar) < 60]
                if downbeat:
                    assert min(n.pitch for n in downbeat) % 12 == root, (name, b)


def test_progressions_come_from_the_documented_families():
    allowed = {loop for loops in PROGRESSIONS.values() for loop in loops} | {BLUES_12}
    fams = Counter()
    for seed in range(8):
        for mode in ("mixolydian", "aeolian"):
            _e, s = song(seed, mode=mode)
            for _n, p in s:
                assert p.harmony_info["hard_rock_loop"] in allowed
                assert all(sl.chord.spec == "power" for sl in p.slots)
                fams[p.harmony_info["hard_rock_family"]] += 1
    for family in ("mixolydian", "monochord", "blues_12", "aeolian", "pentatonic_ascent"):
        assert fams[family] > 0, family


def test_solo_is_a_twelve_bar_blues_chorus_on_the_blues_scale():
    for seed in range(10):
        _e, s = song(seed)
        solo = [p for n, p in s if n in ("solo", "outro_solo")]
        if len(solo) >= 3:
            roots = [sl.chord.root_pc for p in solo[:3] for sl in p.slots]
            assert [(r - 9) % 12 for r in roots] == list(BLUES_12)
            return
    pytest.fail("no complete solo chorus")


def test_solo_scale_is_the_blues_scale_and_vocal_line_is_pentatonic():
    from types import SimpleNamespace

    key = KeyContext(Note.parse("A"), "mixolydian")
    chord = SimpleNamespace(structure=SimpleNamespace(pitch_classes=(9, 4)))
    solo = hard_rock_scale(SimpleNamespace(section="solo", key=key), chord)
    assert set(solo) >= {9, 0, 2, 3, 4, 7}  # A C D Eb E G
    verse = hard_rock_scale(SimpleNamespace(section="verse", key=key), chord)
    assert 1 in verse and 0 not in verse  # A major pentatonic: C#, not C


def test_returning_sections_restate_their_riff_and_loop():
    for seed in range(4):
        engine, s = song(seed, phrases=10)
        seen = {}
        for name, p in s:
            if name == "intro":
                seen = {}
            if name in seen and name in ("verse", "chorus"):
                assert p.harmony_info["hard_rock_loop_returned"]
                assert p.harmony_info["hard_rock_loop"] == seen[name]
                assert p.line_stats.get("riff_returns", 0) > 0
            seen.setdefault(name, p.harmony_info["hard_rock_loop"])


def test_shuffle_songs_swing_the_offbeats_and_straight_songs_do_not():
    found = {True: False, False: False}
    for seed in range(20):
        engine, s = song(seed, phrases=3)
        offs = Counter()
        for _n, p in s:
            for n in p.notes:
                if n.role == "drums" and n.pitch == 42:
                    offs[round((n.tick % 960) / 160)] += 1
        if engine._shuffle:
            assert offs[4] > offs[3]  # 640 ticks: the third triplet
        else:
            assert offs[3] >= offs[4]  # 480 ticks: straight eighth
        found[engine._shuffle] = True
        if all(found.values()):
            return
    pytest.fail(f"feels found: {found}")


def test_backbeat_kick_and_feels_follow_sections():
    _e, s = song(3, level=0.65)
    for name, p in s:
        feel = p.harmony_info["hard_rock_feel"]
        assert feel in SECTION_FEELS[name]
        snares = [
            n for n in p.notes if n.role == "drums" and n.pitch == 38 and n.tone == "backbeat"
        ]
        if feel != "half":
            assert snares
            for n in snares:
                pos = n.tick % 3840
                # beats 2 and 4, or the delayed / doubled "4 and" (straight or shuffled)
                assert min(abs(pos - t) for t in (960, 2880, 3360, 3520)) < 60, pos
    high = song(3, level=0.95)[1]
    assert any(p.line_stats.get("double_backbeats") for n, p in high)


def test_verse_voice_and_riff_answer_each_other():
    _e, s = song(2)
    for name, p in s:
        if name == "verse":
            bar = p.meter.bar_ticks
            voice = [n for n in p.notes if n.role == "melody"]
            assert all((n.tick // bar) % 2 == 0 for n in voice)
            licks = [n for n in p.notes if n.role == "harmony" and n.tone in ("lick", "boogie")]
            if licks:
                assert any((n.tick // bar) % 2 == 1 for n in licks)


def test_bass_backs_the_band_and_sometimes_doubles_the_riff():
    stats = Counter()
    for seed in range(6):
        _e, s = song(seed, level=0.75)
        for _n, p in s:
            stats.update({k: v for k, v in p.line_stats.items() if k.startswith("bass_")})
            bass = [n for n in p.notes if n.role == "bass"]
            assert bass
    assert stats["bass_riff_unison_bars"] > 0


def test_dual_lead_harmonizes_in_thirds_in_the_solo():
    for seed in range(10):
        _e, s = song(seed, level=0.8)
        for name, p in s:
            counter = [n for n in p.notes if n.role == "counter"]
            if name in ("solo", "outro_solo") and counter:
                assert all(n.tone == "harmony_third" for n in counter)
                return
    pytest.fail("no dual lead")


def test_director_maps_roles_and_defers_keys_inside_a_section():
    e = HardRockEngine()
    dims = {d: 0.6 for d in DIMS}
    a, d = KeyContext(Note.parse("A"), "mixolydian"), KeyContext(Note.parse("D"), "mixolydian")
    got = []
    for i, (role, key) in enumerate((("exposition", a), ("exposition", d), ("climax", d))):
        e.begin_phrase(i, dims, random.Random(i), director_section=role, key=key)
        got.append(e.phrase_key(key, e._section.name, directed=True).tonic.name)
    assert got == ["A", "A", "D"]
    assert [x["section"] for x in e.director_log if "section" in x] == ["verse", "verse", "solo"]
    assert e.phrase_key(a, "verse", directed=False) == a  # no engine modulation


def test_unsupported_meter_is_reported_not_hidden():
    from hardware_pulse.music.genres.timing import Meter

    _e, s = song(1, phrases=2, meter=Meter.parse("3/4"))
    assert all(p.harmony_info["hard_rock_meter"] == "unsupported" for _n, p in s)
    assert any(p.line_stats.get("hard_rock_meter_unsupported") for _n, p in s)


def test_technique_table_is_honest():
    from hardware_pulse.music.genres.articulation import REALIZATION

    for t in TECHNIQUES:
        if t.articulation:
            assert t.articulation in REALIZATION
        if not t.known:
            assert t.articulation is None


def test_solo_articulations_bend_vibrato_legato():
    arts = Counter()
    for seed in range(8):
        _e, s = song(seed, level=0.8)
        for name, p in s:
            if name in ("solo", "outro_solo"):
                arts.update(n.articulation for n in p.notes if n.role == "melody")
    assert arts["bend_full"] and arts["vibrato"] and arts["legato"]
