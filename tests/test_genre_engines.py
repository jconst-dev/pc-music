"""Genre engine contracts, registry and the first specialized engines.

Style checks use ``engines.analysis`` (computed from performed notes only, never
from generator tags), so a test passes because the music has the property, not
because the generator labelled a note.
"""

from __future__ import annotations

import random
from collections import Counter

import pytest

from hardware_pulse.music.engines import analysis, identity
from hardware_pulse.music.engines.contracts import (
    EngineInfo,
    EngineMemory,
    EngineStatus,
    GenreEngine,
)
from hardware_pulse.music.engines.jazz import JazzEngine, _tone
from hardware_pulse.music.engines.registry import catalog, engine_for, summary
from hardware_pulse.music.engines.rock import ClassicRockEngine
from hardware_pulse.music.genres.planner import plan_genre_phrase
from hardware_pulse.music.genres.profiles import GENRES
from hardware_pulse.music.theory import KeyContext, Note

DIMS = (
    "energy",
    "tension",
    "rhythmic_density",
    "harmonic_complexity",
    "texture_density",
    "dynamics",
    "syncopation",
    "stability",
    "novelty",
    "brightness",
)


def phrase(genre, seed=1, level=0.6, measures=8, engine=None, index=1):
    profile = GENRES[genre]
    meter = profile.meters[0][0]
    return plan_genre_phrase(
        genre=profile,
        key=KeyContext(Note.parse("C"), profile.modes[0][0]),
        meter=meter,
        quarter_bpm=110,
        measures=measures,
        dims={d: level for d in DIMS},
        neutral=False,
        programs={r.role: r.programs[0] for r in profile.roles},
        rng=random.Random(seed),
        humanize_seed=seed * 31 + index,
        phrase_index=index,
        engine=engine,
    )


def generic(name):
    return GenreEngine(EngineInfo(name, name, "legacy", "0", EngineStatus.PLANNED, name))


def feats(p):
    return analysis.features(p.notes, p.meter.bar_ticks, p.total_ticks)


# ----------------------------------------------------------------------------- registry


def test_catalog_lists_43_styles_with_honest_status():
    infos = catalog()
    assert len(infos) == 43
    assert len({i.style_id for i in infos}) == 43
    by_status = summary()["by_status"]
    # no engine claims auditory validation without a human listening evaluation
    assert set(by_status) <= {"planned", "in_progress", "technically_complete"}
    for info in infos:
        if info.status in (EngineStatus.IN_PROGRESS, EngineStatus.TECHNICALLY_COMPLETE):
            assert info.specialized_roles, info.style_id
            assert info.limitations, info.style_id
        else:
            assert not info.specialized_roles
    # a technically complete engine specializes every role its profile can play
    for info in infos:
        if info.status is EngineStatus.TECHNICALLY_COMPLETE:
            roles = {r.role for r in GENRES[info.runtime_genre].roles}
            assert roles <= set(info.specialized_roles), info.style_id


def test_engine_for_maps_runtime_genres_and_isolates_memory():
    assert isinstance(engine_for("rock"), ClassicRockEngine)
    assert isinstance(engine_for("jazz"), JazzEngine)
    base = engine_for("ambient")
    assert type(base) is GenreEngine and base.info.status is EngineStatus.PLANNED
    a, b = engine_for("rock"), engine_for("rock")
    a.memory.remember("fills", "x")
    assert b.memory.recent("fills") == ()


def test_engine_memory_is_bounded():
    memory = EngineMemory(size=3)
    for i in range(50):
        memory.remember("grooves", i)
    assert memory.recent("grooves") == (47, 48, 49)


def test_composer_keeps_one_engine_per_genre():
    from hardware_pulse.music.genres.engine import GenreComposerEngine

    composer = object.__new__(GenreComposerEngine)
    first = composer._genre_engine("rock")
    assert composer._genre_engine("rock") is first
    assert composer._genre_engine("jazz") is not first


# --------------------------------------------------------------------------------- rock


@pytest.mark.parametrize("level", [0.2, 0.5, 0.85])
def test_rock_keeps_backbeat_at_every_energy_and_voices_by_section(level):
    engine = ClassicRockEngine()
    thirds = {"power": [], "triad": []}
    for index in range(16):
        p = phrase("rock", seed=index, level=level, engine=engine, index=index)
        f = feats(p)
        assert f["backbeat"] >= 0.6, (index, level, f)
        if not any(n.role == "harmony" for n in p.notes):
            continue
        kind = "triad" if engine._section.name in ("verse", "bridge", "outro") else "power"
        thirds[kind].append(f["harmony_thirds"])
    # power chords (no thirds) in choruses/solos; triads with thirds in verses/bridges
    assert thirds["power"] and max(thirds["power"]) == 0.0
    assert thirds["triad"] and min(thirds["triad"]) > 0.5


def test_rock_bars_vary_more_than_the_generic_loop():
    new = [
        feats(phrase("rock", seed=s, engine=engine_for("rock")))["drum_variety"] for s in range(8)
    ]
    old = [feats(phrase("rock", seed=s, engine=generic("rock")))["drum_variety"] for s in range(8)]
    assert sum(new) / len(new) > sum(old) / len(old) + 0.25


def test_rock_engine_does_not_repeat_the_same_fill_twice_in_a_row():
    engine = ClassicRockEngine()
    for index in range(10):
        phrase("rock", seed=index, level=0.7, engine=engine, index=index)
    fills = engine.memory.recent("fills")
    assert all(a != b for a, b in zip(fills, fills[1:]))
    assert len(engine.memory.recent("fills")) <= engine.memory.size


def test_rock_bass_approaches_chord_changes():
    approaches = 0
    for seed in range(8):
        p = phrase("rock", seed=seed, level=0.6)
        bass = sorted((n for n in p.notes if n.role == "bass"), key=lambda n: n.tick)
        for slot, nxt in zip(p.slots, p.slots[1:]):
            before = [n for n in bass if slot.start_tick <= n.tick < slot.end_tick]
            if before and nxt.chord.bass_pc != slot.chord.bass_pc:
                if (before[-1].pitch - nxt.chord.bass_pc) % 12 in (1, 2, 10, 11):
                    approaches += 1
    assert approaches >= 5


def test_rock_12_8_is_specialized_with_dotted_backbeat():
    from hardware_pulse.music.genres.timing import Meter

    profile = GENRES["rock"]
    meter = Meter.parse("12/8")
    for seed in range(3):
        p = plan_genre_phrase(
            genre=profile,
            key=KeyContext(Note.parse("E"), "aeolian"),
            meter=meter,
            quarter_bpm=90,
            measures=4,
            dims={d: 0.6 for d in DIMS},
            neutral=False,
            programs={r.role: r.programs[0] for r in profile.roles},
            rng=random.Random(seed),
            humanize_seed=seed,
            phrase_index=seed,
            engine=ClassicRockEngine(),
        )
        assert not p.line_stats.get("engine_generic_meter_fallback")
        assert p.line_stats.get("rock_compound_groove") == 1
        bar, dotted = meter.bar_ticks, 3 * meter.unit_ticks
        snares = [
            n for n in p.notes if n.role == "drums" and n.pitch == 38 and n.tone == "backbeat"
        ]
        assert snares
        for n in snares:
            pos = (n.tick % bar) / dotted
            assert abs(pos - round(pos)) < 0.05 and round(pos) in (1, 3)


# --------------------------------------------------------------------------------- jazz


def test_jazz_bass_walks_and_approaches_the_next_root():
    hits = total = 0
    for seed in range(8):
        p = phrase("jazz", seed=seed, level=0.7)
        f = feats(p)
        assert f["walking"] >= 0.85, f
        bass = sorted((n for n in p.notes if n.role == "bass"), key=lambda n: n.tick)
        for slot, nxt in zip(p.slots, p.slots[1:]):
            # humanization may pull the next downbeat a few ticks early: exclude it
            before = [n for n in bass if slot.start_tick <= n.tick < slot.end_tick - 60]
            # a real change, with at least two beats to walk towards it
            if (
                not before
                or nxt.chord.bass_pc == slot.chord.bass_pc
                or slot.duration_ticks < 2 * p.meter.unit_ticks
            ):
                continue
            total += 1
            interval = (before[-1].pitch - nxt.chord.bass_pc) % 12
            if interval in (1, 11, 7, 2, 10):  # half step, dominant fifth or whole step
                hits += 1
    assert total and hits / total >= 0.8


def test_jazz_comping_states_guide_tones():
    checked = with_guides = 0
    for seed in range(6):
        p = phrase("jazz", seed=seed, level=0.7)
        comp = [n for n in p.notes if n.role == "harmony"]
        for slot in p.slots:
            pcs = {n.pitch % 12 for n in comp if slot.start_tick <= n.tick < slot.end_tick}
            if not pcs:
                continue
            checked += 1
            third = _tone(slot.chord, 3)
            seventh = _tone(slot.chord, 7) or _tone(slot.chord, 6)
            if third in pcs and (seventh is None or seventh in pcs):
                with_guides += 1
    assert checked and with_guides / checked >= 0.8


def test_jazz_ride_is_swung_and_differs_from_rock():
    jazz = [feats(phrase("jazz", seed=s, level=0.6))["offbeat"] for s in range(6)]
    rock = [feats(phrase("rock", seed=s, level=0.6))["offbeat"] for s in range(6)]
    assert sum(jazz) / 6 > 0.58 and sum(rock) / 6 < 0.55
    assert all(feats(phrase("jazz", seed=s))["backbeat"] < 0.4 for s in range(6))


def test_engines_respect_role_registers_and_midi_limits():
    for genre in ("rock", "jazz"):
        profile = GENRES[genre]
        registers = {r.role: r.register for r in profile.roles}
        for seed in range(4):
            for note in phrase(genre, seed=seed, level=0.9).notes:
                assert 0 <= note.pitch <= 127 and 1 <= note.velocity <= 127
                if note.role in ("bass", "harmony"):
                    low, high = registers[note.role]
                    assert low <= note.pitch <= high, (genre, note)


# -------------------------------------------------------------------------------- metal


def metal_phrase(seed, level, meter_text=None, grouping=None, engine=None):
    from hardware_pulse.music.genres.timing import Meter

    profile = GENRES["metal"]
    meter = Meter.parse(meter_text, grouping) if meter_text else profile.meters[0][0]
    return plan_genre_phrase(
        genre=profile,
        key=KeyContext(Note.parse("E"), "phrygian"),
        meter=meter,
        quarter_bpm=150,
        measures=4,
        dims={d: level for d in DIMS},
        neutral=False,
        programs={r.role: r.programs[0] for r in profile.roles},
        rng=random.Random(seed),
        humanize_seed=seed,
        phrase_index=seed,
        engine=engine,
    )


def test_metal_engine_is_registered():
    from hardware_pulse.music.engines.metal import HeavyMetalEngine

    assert isinstance(engine_for("metal"), HeavyMetalEngine)


@pytest.mark.parametrize(
    "meter_text,grouping", [("4/4", None), ("7/8", (2, 2, 3)), ("5/4", (3, 2)), ("12/8", None)]
)
def test_metal_riff_fills_every_bar_of_every_meter_and_repeats_as_a_riff(meter_text, grouping):
    p = metal_phrase(2, 0.7, meter_text, grouping)
    bar = p.meter.bar_ticks
    guitar = [n for n in p.notes if n.role == "harmony"]
    assert guitar
    for b in range(p.measures):
        in_bar = [n for n in guitar if b * bar <= n.tick < (b + 1) * bar]
        assert in_bar, (meter_text, b)
        assert max(n.tick for n in in_bar) - b * bar < bar  # nothing spills into the next bar
    # bars 0 and 1 state the same riff rhythm (riff identity), within humanization
    # quantize first (humanization can pull a downbeat a few ticks into the previous bar)
    per_bar = bar // 120

    def rhythm(b):
        grid = {round(n.tick / 120) for n in guitar}
        return sorted(g - b * per_bar for g in grid if b * per_bar <= g < (b + 1) * per_bar)

    assert rhythm(0) == rhythm(1)


def test_metal_low_energy_stays_heavy_and_riff_based():
    for seed in range(6):
        p = metal_phrase(seed, 0.15)
        f = feats(p)
        assert f["harmony_thirds"] == 0.0
        guitar = [n for n in p.notes if n.role == "harmony"]
        low_pedal = [n for n in guitar if n.pitch <= 52]
        assert len(low_pedal) >= len(guitar) * 0.3, "pedal-tone riff must persist at low energy"
        snares = [n for n in p.notes if n.role == "drums" and n.pitch == 38 and n.velocity >= 40]
        assert snares, "a heavy backbeat remains"


def test_metal_kick_and_bass_lock_to_the_riff():
    p = metal_phrase(4, 0.6)
    f = feats(p)
    assert f["kick_bass"] >= 0.6, f


def test_metal_riffs_vary_between_phrases_with_bounded_memory():
    from hardware_pulse.music.engines.metal import HeavyMetalEngine

    engine = HeavyMetalEngine()
    for seed in range(12):
        metal_phrase(seed, 0.6, engine=engine)
    riffs = engine.memory.recent("riffs")
    assert len(riffs) <= engine.memory.size
    assert len(set(riffs)) == len(riffs)


# ----------------------------------------------------------------------------- director integration


@pytest.mark.parametrize(
    ("engine_cls", "genre", "expected"),
    ((ClassicRockEngine, "rock", {"exposition": "verse", "climax": "chorus", "coda": "outro"}),),
)
def test_engines_follow_the_long_form_director_sections(engine_cls, genre, expected):
    """One form authority: with a director, the engine translates its section role."""
    from hardware_pulse.music.genres.directive import PhraseDirective

    engine = engine_cls()
    profile = GENRES[genre]
    for index, (role, name) in enumerate(expected.items()):
        plan_genre_phrase(
            genre=profile,
            key=KeyContext(Note.parse("C"), profile.modes[0][0]),
            meter=profile.meters[0][0],
            quarter_bpm=110,
            measures=4,
            dims={d: 0.6 for d in DIMS},
            neutral=False,
            programs={r.role: r.programs[0] for r in profile.roles},
            rng=random.Random(index),
            humanize_seed=index,
            phrase_index=index,
            directive=PhraseDirective(labels=(role,)),
            engine=engine,
        )
        assert engine._section.name == name
    assert engine.form.template == "director"


def test_director_restart_counts_a_new_composition():
    engine = ClassicRockEngine()
    form = engine.form
    roles = ("introduction", "exposition", "climax", "coda", "introduction", "exposition")
    for i, role in enumerate(roles):
        form.follow(i, role, engine.DIRECTOR_SECTIONS)
    assert form.compositions == 2
    # re-planning the same phrase index does not advance
    before = form.describe()
    form.follow(len(roles) - 1, "climax", engine.DIRECTOR_SECTIONS)
    assert form.describe() == before


def test_phrases_carry_engine_provenance():
    p = phrase("rock", engine=ClassicRockEngine())
    assert p.engine["style"] == "classic_rock" and p.engine["status"] == "technically_complete"
    assert p.engine["section"]
    legacy = phrase("rock", engine=generic("rock"))
    assert legacy.engine["status"] == "planned" and legacy.engine["section"] == ""


# ----------------------------------------------------------------------------- rock harmony


def rock_song(seed, phrases=24, level=0.6):
    engine = ClassicRockEngine()
    out = []
    for i in range(phrases):
        p = phrase("rock", seed=seed * 100 + i, level=level, engine=engine, index=i)
        out.append((engine._section.name, p))
    return engine, out


def test_rock_engine_owns_its_progression_with_corpus_vocabulary():
    """de Clercq & Temperley (2011): I, IV, V, bVII, vi most frequent; IV > V."""
    from collections import Counter

    counts = Counter()
    for seed in range(6):
        _e, song = rock_song(seed)
        for _s, p in song:
            assert p.harmony_info.get("rock_loop")  # decided by the engine, not the skeleton
            for slot in p.slots:
                counts[(slot.chord.root_pc - p.key.tonic.pitch_class) % 12] += 1
    total = sum(counts.values())
    core = counts[0] + counts[5] + counts[7] + counts[10] + counts[9] + counts[8]
    assert core / total > 0.85
    assert counts[5] > counts[7]  # IV more frequent than V
    assert counts[10] > 0  # bVII present


def test_rock_sections_return_with_their_loop_and_bridge_prepares():
    for seed in range(4):
        _e, song = rock_song(seed)
        loops: dict[str, tuple] = {}
        for section, p in song:
            info = p.harmony_info
            if section == "bridge":
                assert (p.slots[-1].chord.root_pc - p.key.tonic.pitch_class) % 12 == 7
            if (
                section in ("verse", "chorus")
                and info["rock_loop_reused"]
                and not info["rock_loop_varied"]
                and info["cadence"] == "loop"
            ):
                first = tuple(s.chord.root_pc for s in p.slots[:4])
                if section in loops and p.key == loops[section][1]:
                    assert first == loops[section][0]
            if section in ("verse", "chorus") and not info["rock_loop_reused"]:
                loops[section] = (tuple(s.chord.root_pc for s in p.slots[:4]), p.key)


def test_rock_power_sections_have_power_symbols_and_triad_sections_thirds():
    _e, song = rock_song(3)
    for section, p in song:
        specs = {s.chord.spec for s in p.slots}
        if section in ("verse", "bridge", "outro"):
            assert "power" not in specs
        else:
            assert specs <= {"power"}


def test_truck_driver_modulation_is_late_upward_and_never_returns():
    seen = 0
    for seed in range(30):
        engine, song = rock_song(seed, phrases=16)
        tonic0 = song[0][1].key.tonic.pitch_class
        shifted = [(s, (p.key.tonic.pitch_class - tonic0) % 12) for s, p in song]
        up = [i for i, (_s, d) in enumerate(shifted) if d]
        if up:
            seen += 1
            first = up[0]
            assert shifted[first][0] == "chorus" and shifted[first][1] in (1, 2)
            # stays up until the composition ends (a new song resets)
            comp_end = next(
                (
                    i
                    for i in range(first + 1, len(song))
                    if song[i][0] in ("intro", "verse") and shifted[i][1] == 0
                ),
                len(song),
            )
            assert all(d == shifted[first][1] for _s, d in shifted[first:comp_end])
    assert 0 < seen < 30  # a device, not a rule


def test_rock_honours_director_cadence_and_does_not_modulate_under_director():
    from hardware_pulse.music.genres.directive import PhraseDirective

    engine = ClassicRockEngine()
    profile = GENRES["rock"]
    key = KeyContext(Note.parse("C"), profile.modes[0][0])
    for index, (role, cadence) in enumerate(
        (("exposition", "half"), ("climax", "authentic"), ("climax", "plagal"))
    ):
        p = plan_genre_phrase(
            genre=profile,
            key=key,
            meter=profile.meters[0][0],
            quarter_bpm=110,
            measures=4,
            dims={d: 0.8 for d in DIMS},
            neutral=False,
            programs={r.role: r.programs[0] for r in profile.roles},
            rng=random.Random(index),
            humanize_seed=index,
            phrase_index=index,
            directive=PhraseDirective(labels=(role,), cadence=cadence),
            engine=engine,
        )
        assert p.key == key
        last = (p.slots[-1].chord.root_pc - key.tonic.pitch_class) % 12
        assert last == {"half": 7, "authentic": 0, "plagal": 0}[cadence]
        assert p.harmony_info["cadence"] == cadence


def test_rock_sections_contrast_dynamically():
    verse, chorus = [], []
    for seed in range(4):
        _e, song = rock_song(seed, phrases=16)
        for section, p in song:
            vel = [n.velocity for n in p.notes if n.role != "drums"]
            if not vel:
                continue
            mean = sum(vel) / len(vel)
            (verse if section == "verse" else chorus if section == "chorus" else []).append(mean)
            if section == "outro":
                half = p.total_ticks // 2
                a = [n.velocity for n in p.notes if n.tick < half]
                b = [n.velocity for n in p.notes if n.tick >= half]
                assert sum(b) / len(b) < sum(a) / len(a)  # fades
    assert sum(chorus) / len(chorus) > sum(verse) / len(verse)


def test_rock_counter_answers_in_melody_gaps_only():
    answered = 0
    for seed in range(4):
        _e, song = rock_song(seed, phrases=12)
        for _section, p in song:
            mel = [n for n in p.notes if n.role == "melody"]
            fills = [n for n in p.notes if n.role == "counter"]
            for f in fills:
                assert not any(m.tick <= f.tick < m.tick + m.duration - 30 for m in mel)
            answered += len(fills)
    assert answered > 0


def test_motif_development_operations():
    from hardware_pulse.music.engines.melodic import MOTIF_DEVELOPMENTS, develop_motif
    from hardware_pulse.music.genres.lines import Motif

    m = Motif((0, 480, 960, 1440), (2, 2, -3))
    assert develop_motif(m, "inversion", 7680).intervals == (-2, -2, 3)
    assert develop_motif(m, "fragment", 7680).onsets == (0, 480)
    assert develop_motif(m, "augmentation", 7680).onsets == (0, 960, 1920, 2880)
    assert develop_motif(m, "diminution", 7680).onsets == (0, 240, 480, 720)
    r = develop_motif(m, "retrograde", 7680)
    assert r.intervals == (3, -2, -2) and r.onsets[0] == 0
    for op in MOTIF_DEVELOPMENTS:
        assert develop_motif(m, op, 7680).transformation == op


def test_rock_bridge_develops_the_verse_hook():
    developed = 0
    for seed in range(8):
        _e, song = rock_song(seed, phrases=16)
        for section, p in song:
            if section == "bridge" and p.melody_info.get("development"):
                developed += 1
    assert developed > 0


def test_rock_whole_step_bend_is_realized_as_pitch_bend():
    from hardware_pulse.music.controls import PITCH_BEND

    found = False
    for seed in range(10):
        _e, song = rock_song(seed, phrases=12, level=0.8)
        for _s, p in song:
            for n in p.notes:
                if n.articulation == "bend_full":
                    bends = [c for c in n.controls if c[1] == PITCH_BEND]
                    assert bends and bends[0][2] == -8192 and bends[-1][2] == 0
                    found = True
    assert found


def test_repetition_profile_recognizes_classic_developments():
    from hardware_pulse.music.engines.analysis import NoteView
    from hardware_pulse.music.engines.identity import repetition_profile

    bar_ticks = 3840

    def bar(i, pitches, onsets):
        return [NoteView("melody", i * bar_ticks + o, 200, p, 80) for p, o in zip(pitches, onsets)]

    notes = (
        bar(0, [60, 62, 64, 62, 60], [0, 480, 960, 1440, 1920])
        + bar(1, [67, 65, 63, 65, 67], [0, 480, 960, 1440, 1920])  # inversion
        + bar(2, [60, 62, 64, 62, 60], [0, 960, 1920, 2880, 3840 - 240])  # ~augmentation
        + bar(3, [55, 57, 59], [0, 960, 1920])  # fragment of the intervals (+2, +2)
        + bar(4, [60, 62, 64, 62, 60], [0, 480, 960, 1440, 1920])  # exact
    )
    rep = repetition_profile(notes, bar_ticks)
    assert rep["inversion"] > 0 and rep["exact"] > 0 and rep["fragment"] > 0


def test_rock_organ_leaves_verses_and_sustains_chorus_chords():
    seen = False
    for seed in range(6):
        _e, song = rock_song(seed, phrases=12)
        for section, p in song:
            organ = [n for n in p.notes if n.role == "pad"]
            if section in ("verse", "intro"):
                assert not organ
            elif organ:
                seen = True
                for slot in p.slots:
                    sounding = {n.pitch % 12 for n in organ if abs(n.tick - slot.start_tick) <= 60}
                    assert slot.chord.root_pc in sounding
    assert seen


# --------------------------------------------------------------------------- jazz chart


def _jazz_run(seed: int, phrases: int = 60):
    profile = GENRES["jazz"]
    engine = JazzEngine()
    rng = random.Random(seed)
    key = KeyContext(Note.parse("F"), profile.modes[0][0])
    out = []
    for index in range(phrases):
        phrase = plan_genre_phrase(
            genre=profile,
            key=key,
            meter=profile.meters[0][0],
            quarter_bpm=140,
            measures=4,
            dims={"energy": 0.6, "harmonic_complexity": 0.7},
            neutral=False,
            programs={r.role: r.programs[0] for r in profile.roles},
            rng=rng,
            humanize_seed=index,
            phrase_index=index,
            engine=engine,
        )
        out.append(phrase)
    return engine, out


def _chords(phrase):
    return tuple((s.chord.root_pc, s.chord.spec) for s in phrase.slots)


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_jazz_plays_a_tune_form_head_solos_head_out_coda(seed):
    _, phrases = _jazz_run(seed)
    sections = [p.engine["section"] for p in phrases]
    first = sections.index("head")
    solo = next(i for i, s in enumerate(sections) if s in ("solo_horn", "solo_piano", "trading"))
    out = sections.index("head_out")
    coda = sections.index("coda")
    assert first < solo < out < coda
    # the coda is followed by a new tune (head or intro again)
    assert sections[coda + 1] in ("intro", "head")


def test_jazz_solo_choruses_keep_the_chart_with_light_reharmonization():
    _, phrases = _jazz_run(3)
    heads = {
        p.harmony_info["jazz_chart_bar"]: _chords(p)
        for p in phrases
        if p.engine["section"] in ("head", "head_b") and p.harmony_info["jazz_chorus"] == 0
    }
    same = changed = 0
    for p in phrases:
        if p.engine["section"] in ("solo_horn", "solo_piano", "trading"):
            bar = p.harmony_info["jazz_chart_bar"]
            if bar in heads:
                same += _chords(p) == heads[bar]
                changed += p.harmony_info["jazz_reharmonized_bars"] > 0
    assert same > 0 and changed > 0  # same form, some substitutions


def test_jazz_head_out_returns_the_head_melody_literally():
    _, phrases = _jazz_run(2, phrases=80)

    def melody(p):
        # humanization moves ticks a little; the tune is the pitch sequence on
        # the 16th-note grid (240 ticks)
        return tuple((round(n.tick / 240), n.pitch) for n in p.notes if n.role == "melody")

    first = {}
    for p in phrases:
        bar = p.harmony_info.get("jazz_chart_bar")
        if p.engine["section"] in ("head", "head_b") and bar not in first:
            first[bar] = melody(p)
        if p.engine["section"] == "head_out":
            assert melody(p) == first[bar]
            break
    else:
        pytest.fail("no head out")


def test_jazz_trading_gives_alternate_bars_to_the_drums():
    for seed in range(8):
        engine, phrases = _jazz_run(seed, phrases=80)
        trading = [p for p in phrases if p.engine["section"] == "trading"]
        if trading:
            break
    else:
        pytest.skip("no trading chorus in these seeds")
    bar = GENRES["jazz"].meters[0][0].bar_ticks
    for p in trading:
        start = p.harmony_info["jazz_chart_bar"]
        for n in p.notes:
            drummer = ((start + n.tick // bar) // 4) % 2 == 1
            if drummer:
                assert n.role == "drums"


def test_jazz_horn_backgrounds_are_guide_tones():
    _, phrases = _jazz_run(3)
    count = 0
    for p in phrases:
        for n in p.notes:
            if n.role != "counter":
                continue
            slot = next(
                s for s in p.slots if s.start_tick <= n.tick + 90 < s.start_tick + s.duration_ticks
            )
            pcs = {(n.pitch - slot.chord.root_pc) % 12}
            assert pcs <= {3, 4, 10, 11, 9}  # 3rd or 7th (dim7 = 9)
            count += 1
    assert count > 0


def test_jazz_section_dynamics_head_softer_than_trading():
    from hardware_pulse.music.engines.jazz import SECTION_DYNAMICS

    assert SECTION_DYNAMICS["trading"][0] > SECTION_DYNAMICS["head"][0]
    assert SECTION_DYNAMICS["coda"][1] < SECTION_DYNAMICS["coda"][0]


def test_jazz_later_tunes_may_change_key_but_never_inside_a_tune():
    moved = False
    for seed in range(6):
        _, phrases = _jazz_run(seed, phrases=120)
        tune_key = None
        for previous, p in zip([None, *phrases], phrases):
            starts = previous is None or previous.engine["section"] == "coda"
            if starts:
                tune_key = p.key.tonic.name
                moved |= tune_key != "F"
            assert p.key.tonic.name == tune_key
    assert moved


# --------------------------------------------------------------------------- jazz × director


def _directed_jazz(roles, *, measures=4, seed=0):
    from hardware_pulse.music.genres.directive import PhraseDirective

    profile = GENRES["jazz"]
    engine = JazzEngine()
    rng = random.Random(seed)
    phrases = []
    for index, role in enumerate(roles):
        phrases.append(
            plan_genre_phrase(
                genre=profile,
                key=KeyContext(Note.parse("C"), profile.modes[0][0]),
                meter=profile.meters[0][0],
                quarter_bpm=140,
                measures=measures,
                dims={"energy": 0.6, "harmonic_complexity": 0.6},
                neutral=False,
                programs={r.role: r.programs[0] for r in profile.roles},
                rng=rng,
                humanize_seed=index,
                phrase_index=index,
                directive=PhraseDirective(labels=(role,)),
                engine=engine,
            )
        )
    return engine, phrases


def test_jazz_under_the_director_keeps_its_chorus_form():
    """The director's roles are requests the tune answers at chorus boundaries:
    a chorus is never cut, the head comes first, and 'recapitulation' leads to
    the head out at the next boundary."""
    roles = ["introduction"] + ["exposition"] * 8 + ["development"] * 16 + ["recapitulation"] * 12
    engine, phrases = _directed_jazz(roles)
    assert engine.form.template == "director"
    sections = [p.engine["section"] for p in phrases]
    bars = [p.harmony_info["jazz_chart_bar"] for p in phrases]
    for prev, cur, bar in zip(sections, sections[1:], bars[1:]):
        if prev != cur and {prev, cur} - {"head", "head_b"} and prev != "intro" and cur != "coda":
            assert bar == 0, (prev, cur, bar)  # changes only at a chorus boundary
    assert "head_out" in sections
    first_out = sections.index("head_out")
    # head out begins at a boundary after the recapitulation request
    assert first_out >= roles.index("recapitulation")
    assert any(s in ("solo_horn", "solo_piano", "trading") for s in sections[:first_out])


def test_jazz_director_climax_turns_the_next_solo_chorus_into_trading():
    roles = ["exposition"] * 8 + ["development"] * 8 + ["climax"] * 16
    engine, phrases = _directed_jazz(roles)
    sections = [p.engine["section"] for p in phrases]
    assert "trading" in sections[16:]
    assert any(log.get("request") == "trade" for log in engine.director_log)


def test_jazz_defers_a_director_key_change_to_the_chorus_boundary():
    from hardware_pulse.music.genres.directive import PhraseDirective

    profile = GENRES["jazz"]
    engine = JazzEngine()
    rng = random.Random(4)
    keys = []
    for index in range(20):
        key = KeyContext(Note.parse("C" if index < 3 else "F"), profile.modes[0][0])
        p = plan_genre_phrase(
            genre=profile,
            key=key,
            meter=profile.meters[0][0],
            quarter_bpm=140,
            measures=4,
            dims={"energy": 0.6},
            neutral=False,
            programs={r.role: r.programs[0] for r in profile.roles},
            rng=rng,
            humanize_seed=index,
            phrase_index=index,
            directive=PhraseDirective(
                labels=("development",) + (("modulation:pivot",) if index >= 3 else ())
            ),
            engine=engine,
        )
        keys.append((p.key.tonic.name, p.harmony_info))
    change = next(i for i, (k, _) in enumerate(keys) if k == "F")
    assert keys[change][1]["jazz_chart_bar"] == 0  # accepted at a boundary
    assert keys[3][1]["jazz_key_deferred"] or change == 3
    assert any(info["jazz_modulation_prepared"] for _, info in keys[:change])


# ------------------------------------------------------------- tone classes (metric validation)


def _cmaj7_bar(melody):
    """C bass + Cmaj7 shell sustained for a bar; ``melody``: (tick, dur, pitch)."""
    from hardware_pulse.music.engines.analysis import NoteView

    notes = [NoteView("bass", 0, 3840, 36, 80)]
    notes += [NoteView("harmony", 0, 3840, p, 60) for p in (52, 59)]  # E, B
    notes += [NoteView("melody", t, d, p, 90) for t, d, p in melody]
    return notes


def test_tension_rules_follow_the_documented_avoid_note_rule():
    from hardware_pulse.music.theory.tensions import tone_class

    cmaj7 = {0, 4, 7, 11}
    assert tone_class(2, cmaj7, 0) == "tension"  # 9
    assert tone_class(6, cmaj7, 0) == "tension"  # #11
    assert tone_class(9, cmaj7, 0) == "tension"  # 13
    assert tone_class(5, cmaj7, 0) == "avoid"  # natural 11
    assert tone_class(1, cmaj7, 0) == "avoid"  # b9
    g7 = {7, 11, 2, 5}
    for pc in (8, 10, 1, 4):  # b9, #9, #11, 13
        assert tone_class(pc, g7, 7) == "tension"
    assert tone_class(0, g7, 7) == "avoid"  # natural 11 (3rd + ½)
    assert tone_class(6, g7, 7) == "avoid"  # major 7 (7th + ½)
    dm7 = {2, 5, 9, 0}
    assert tone_class(4, dm7, 2) == "tension" and tone_class(7, dm7, 2) == "tension"
    assert tone_class(3, dm7, 2) == "avoid"  # b9


def test_coherence_metric_separates_tension_approach_and_clash():
    q = 960
    # D (9th) on beat 1 = tension; C# weak approach → D; F on beat 3 resolving to
    # E = intentional dissonance; then F on beat 1 of nothing (no resolution)
    good = _cmaj7_bar([(0, q, 74), (q + q // 2, q // 2, 73), (2 * q, q, 74), (3 * q, q, 76)])
    prof = identity.coherence_profile(good, 3840)
    assert prof["tone_unjustified"] == 0
    assert prof["tone_tension"] > 0 and prof["tone_approach"] > 0
    appoggiatura = _cmaj7_bar([(2 * q, q, 77), (3 * q, q, 76)])
    prof = identity.coherence_profile(appoggiatura, 3840)
    assert prof["tone_intentional_dissonance"] == 0.5 and prof["tone_unjustified"] == 0
    clash = _cmaj7_bar([(0, 2 * q, 77), (2 * q, 2 * q, 72)])  # F held, leaps to C
    prof = identity.coherence_profile(clash, 3840)
    assert prof["tone_unjustified"] == 0.5 and prof["resolution_rate"] == 0.0


def test_repetition_intent_separates_returns_from_loops():
    from hardware_pulse.music.engines.analysis import NoteView

    bar = 3840

    def melody(patterns):
        out = []
        for b, pitches in enumerate(patterns):
            out += [
                NoteView("melody", b * bar + i * 960, 900, p, 80) for i, p in enumerate(pitches)
            ]
        return out

    a, b_, c = (60, 62, 64), (65, 64, 62), (67, 65, 64)
    theme = identity.repetition_intent(melody([a, b_, c, a, b_, c]), bar)
    assert theme["thematic_return"] == 0.5 and theme["excessive_loop"] == 0
    loop = identity.repetition_intent(melody([a, a, a, a, a, b_]), bar)
    assert loop["immediate_repeat"] == 4 / 6 and loop["excessive_loop"] == 5 / 6


def test_jazz_starts_a_new_tune_when_the_director_starts_a_new_composition():
    """A key change *without* a modulation label is a new composition: the set
    moves on to a new tune at once, in the new key."""
    from hardware_pulse.music.genres.directive import PhraseDirective

    profile = GENRES["jazz"]
    engine = JazzEngine()
    rng = random.Random(2)
    tunes = []
    for index in range(10):
        key = KeyContext(Note.parse("C" if index < 5 else "Eb"), profile.modes[0][0])
        p = plan_genre_phrase(
            genre=profile,
            key=key,
            meter=profile.meters[0][0],
            quarter_bpm=140,
            measures=4,
            dims={"energy": 0.6},
            neutral=False,
            programs={r.role: r.programs[0] for r in profile.roles},
            rng=rng,
            humanize_seed=index,
            phrase_index=index,
            directive=PhraseDirective(labels=("exposition",)),
            engine=engine,
        )
        tunes.append((engine._tunes, p.key.tonic.name))
    assert tunes[5] == (2, "Eb") and tunes[4][0] == 1


# --------------------------------------------------------------------------- jazz head composer


def _composer(seed, form=None, *, bar=3840, minor=False):
    from hardware_pulse.music.engines.jazz_harmony import make_chart
    from hardware_pulse.music.engines.jazz_theme import HeadComposer

    rng = random.Random(seed)
    for _ in range(20):
        chart = make_chart(rng, minor=minor)
        if form is None or chart.form == form:
            break
    middle = bar // 2 if bar == 3840 else 1920
    return chart, HeadComposer(
        rng, chart, bar_ticks=bar, beat=960, middle=middle, register=(62, 79), minor=minor
    )


@pytest.mark.parametrize("bar", [3840, 2880])
@pytest.mark.parametrize("seed", range(6))
def test_head_is_a_period_with_literal_a_sections_and_one_climax_in_the_bridge(seed, bar):
    from hardware_pulse.music.theory.tensions import available

    chart, composer = _composer(seed, "aaba_32", bar=bar)
    if chart.form != "aaba_32":
        pytest.skip("no AABA chart for this seed")
    plan = composer.compose()
    bars = plan.bars
    # A3 returns A2 literally; A2 states A1 where the changes are the same
    for b in range(24, 32):
        assert bars[b] == bars[b - 16]
    assert plan.info["a_literal_bars"] >= 4
    # a single climax, inside the bridge
    assert all(16 <= b < 24 for b in plan.info["climax_bars"])

    # antecedent ends open (not the tonic root), the final cadence closes on 1 or 3
    def last(b0, b1):
        notes = [n for b in range(b0, b1) for n in bars.get(b, [])]
        return notes[-1].pitch % 12

    assert last(0, 4) != 0
    assert last(24, 32) in (0, 3, 4)
    # key notes are chord tones or available tensions
    for b, notes in bars.items():
        for n in notes:
            if n.tick % 1920 == 0 or n.duration >= 960:
                root, pcs = composer.chord_at(
                    b + (1 if n.tick + n.duration > bar and n.tick % 960 else 0),
                    0 if n.tick + n.duration > bar and n.tick % 960 else n.tick,
                )
                assert available(n.pitch % 12, pcs, root) or n.tone == "approach"
    # syncopation and rests: the idea breathes
    assert plan.info.get("syncopations", 0) >= 1
    for b in (1, 3, 5):  # the second bar of each 2-bar idea ends before the bar line
        notes = bars.get(b, [])
        if notes:
            assert notes[-1].tick + notes[-1].duration < bar


def test_blues_head_is_call_call_answer():
    for seed in range(20):
        chart, composer = _composer(seed, "blues_12")
        if chart.form == "blues_12":
            break
    plan = composer.compose()
    call = [(n.tick, n.duration) for n in plan.bars[0]]
    again = [(n.tick, n.duration) for n in plan.bars[4]]
    assert call == again  # same rhythm over IV (pitches adapted)
    assert plan.info["blues_answer"] == 1
    answer_end = [n for b in (8, 9, 10) for n in plan.bars.get(b, [])][-1]
    assert answer_end.pitch % 12 in (0, 3, 4, 10)  # closes on the tonic chord


def test_head_is_composed_not_improvised():
    """Composition and improvisation differ measurably: the head is sparser,
    holds more long notes and recurs literally; solos run eighth-note lines."""
    _, phrases = _jazz_run(3, phrases=60)

    def stats(names):
        mel = [
            n
            for p in phrases
            if p.engine["section"] in names
            for n in p.notes
            if n.role == "melody"
        ]
        count = sum(4 for p in phrases if p.engine["section"] in names)
        return len(mel) / max(1, count), sum(n.duration >= 900 for n in mel) / max(1, len(mel))

    head_density, head_long = stats(("head", "head_b"))
    solo_density, solo_long = stats(("solo_horn",))
    assert head_density < solo_density * 0.75
    assert head_long > solo_long * 1.5
    head = next(p for p in phrases if p.engine["section"] == "head")
    assert head.melody_info["mode"] == "composed_head"


# --------------------------------------------------------------------------- jazz waltz / meters


def _jazz_meter(meter, seed=1, phrases=24, energy=0.6):
    profile = GENRES["jazz"]
    engine = JazzEngine()
    rng = random.Random(seed)
    out = []
    for index in range(phrases):
        out.append(
            plan_genre_phrase(
                genre=profile,
                key=KeyContext(Note.parse("F"), profile.modes[0][0]),
                meter=meter,
                quarter_bpm=150,
                measures=4,
                dims={"energy": energy, "rhythmic_density": 0.5},
                neutral=False,
                programs={r.role: r.programs[0] for r in profile.roles},
                rng=rng,
                humanize_seed=index,
                phrase_index=index,
                engine=engine,
            )
        )
    return out


@pytest.mark.parametrize("energy", [0.2, 0.5, 0.85])
def test_jazz_waltz_is_specialized_in_three(energy):
    waltz = GENRES["jazz"].meters[1][0]
    assert (waltz.numerator, waltz.denominator) == (3, 4)
    phrases = _jazz_meter(waltz, energy=energy)
    stats = Counter()
    for p in phrases:
        stats.update(p.line_stats)
        assert p.harmony_info["jazz_meter"] == "3/4"
    assert stats["jazz_meter_unsupported"] == 0
    feel = "one" if energy < 0.35 else "alternate" if energy < 0.65 else "walk"
    assert stats[f"waltz_bass_{feel}"] > 0
    drums_active = any(n.role == "drums" for p in phrases for n in p.notes)
    if not drums_active:
        return  # low energy: the formation may leave the kit out
    assert stats["waltz_ride_pattern"] > 0
    bar = waltz.bar_ticks
    rides = [n.tick % bar for p in phrases for n in p.notes if n.role == "drums" and n.pitch == 51]
    beats = Counter(round(t / 480) for t in rides)
    assert beats[0] and beats[2] and beats[4]  # 1, 2, 3 (eighth grid)
    hats = {
        round((n.tick % bar) / 960)
        for p in phrases
        for n in p.notes
        if n.role == "drums" and n.pitch == 44
    }
    assert 1 in hats  # foot on beat 2
    assert any(p.engine["section"] == "head" for p in phrases)


def test_unsupported_jazz_meter_is_reported_not_hidden():
    from hardware_pulse.music.genres.timing import Meter

    five = Meter(5, 4, (3, 2))
    phrases = _jazz_meter(five, phrases=3)
    assert all(p.harmony_info["jazz_meter"] == "unsupported" for p in phrases)
    assert sum(p.line_stats.get("jazz_meter_unsupported", 0) for p in phrases) > 0
    from hardware_pulse.music.engines.jazz import JAZZ_INFO

    assert any("5/4" in item or "3/4 e 4/4" in item for item in JAZZ_INFO.limitations)


# --------------------------------------------------------------------------- jazz reharmonization


def test_reharmonization_is_rule_based_melody_safe_and_smooth():
    from hardware_pulse.music.engines.jazz_harmony import (
        DEVICES,
        make_chart,
        melody_fits,
        reharmonize_chorus,
    )
    from hardware_pulse.music.engines.jazz_theme import HeadComposer

    seen = Counter()
    for seed in range(30):
        rng = random.Random(seed)
        chart = make_chart(rng, minor=seed % 4 == 0)
        head = HeadComposer(
            rng,
            chart,
            bar_ticks=3840,
            beat=960,
            middle=1920,
            register=(62, 79),
            minor=seed % 4 == 0,
        ).compose()
        keys = head.key_notes(3840, 960)
        for complexity in (0.2, 0.8):
            bars, decisions = reharmonize_chorus(
                chart.bars, rng, complexity=complexity, minor=seed % 4 == 0, melody=keys
            )
            for d in decisions:
                assert d["device"] in DEVICES and d["reason"] and d["source"]
                assert melody_fits(bars[d["bar"]], keys.get(d["bar"]))
                seen[d["device"]] += 1
            assert len(bars) == len(chart.bars)  # the form is kept
    assert len(seen) >= 9, seen
    # more complexity → more substitutions
    rng = random.Random(1)
    chart = make_chart(rng, minor=False)
    low = len(reharmonize_chorus(chart.bars, random.Random(2), complexity=0.1, minor=False)[1])
    high = len(reharmonize_chorus(chart.bars, random.Random(2), complexity=0.9, minor=False)[1])
    assert high > low


def test_head_choruses_keep_the_tunes_changes_and_solo_choruses_differ():
    engine, phrases = _jazz_run(5, phrases=80)
    for p in phrases:
        if p.engine["section"] in ("head", "head_b", "head_out"):
            assert p.harmony_info["jazz_reharmonized_bars"] == 0
    solo_sets = {
        c: frozenset((d["bar"], d["device"]) for d in decisions)
        for c, (_bars, decisions) in engine._reharm.items()
    }
    if len(solo_sets) >= 2:
        assert len(set(solo_sets.values())) >= 2  # consecutive choruses vary


# --------------------------------------------------------------------------- jazz improvisation


def test_solos_develop_ideas_across_phrases_and_use_enclosure_types():
    stats = Counter()
    for seed in range(3):
        _, phrases = _jazz_run(seed, phrases=60)
        for p in phrases:
            stats.update(p.line_stats)
    assert stats["jazz_developed_ideas"] > 0
    assert (
        sum(
            stats[f"solo_development_{op}"] > 0
            for op in ("inversion", "fragment", "augmentation", "diminution", "retrograde")
        )
        >= 4
    )
    assert stats["jazz_enclosure_2"] > 0 and stats["jazz_enclosure_3"] > 0


@pytest.mark.parametrize(("program", "name"), [(65, "sax"), (56, "trumpet"), (11, "vibes")])
def test_solo_phrasing_follows_the_instrument(program, name):
    from hardware_pulse.music.engines.jazz import INSTRUMENTS
    from hardware_pulse.music.genres.directive import PhraseDirective

    profile = GENRES["jazz"]
    engine = JazzEngine()
    rng = random.Random(7)
    notes, arts = [], Counter()
    for index in range(40):
        p = plan_genre_phrase(
            genre=profile,
            key=KeyContext(Note.parse("C"), profile.modes[0][0]),
            meter=profile.meters[0][0],
            quarter_bpm=140,
            measures=4,
            dims={"energy": 0.6},
            neutral=False,
            programs={r.role: r.programs[0] for r in profile.roles},
            rng=rng,
            humanize_seed=index,
            phrase_index=index,
            directive=PhraseDirective(program_overrides={"melody": program}),
            engine=engine,
        )
        if p.engine["section"] == "solo_horn":
            mel = [n for n in p.notes if n.role == "melody"]
            notes += mel
            arts.update(n.articulation for n in mel)
            assert p.line_stats.get(f"jazz_instrument_{name}", 0) == 1
    instrument = INSTRUMENTS[name]
    assert notes
    assert all(instrument.register[0] <= n.pitch <= instrument.register[1] for n in notes)
    if name == "vibes":
        assert arts["vibrato"] == 0 and arts["staccato"] > 0
    if name == "trumpet":
        assert arts["accent"] > 0


def test_coherence_metric_hears_the_last_comped_chord_and_anticipations():
    from hardware_pulse.music.engines.analysis import NoteView

    q = 960
    # a short Dm7 stab on beat 1, then silence; the melody's F on beat 3 is
    # still heard against Dm7 (implied harmony), not against the bass alone
    notes = [NoteView("bass", 0, 4 * q, 38, 80)]
    notes += [NoteView("harmony", 0, q // 2, p, 60) for p in (53, 57, 60)]  # F A C
    notes += [NoteView("harmony", 4 * q, q // 2, p, 60) for p in (58, 62, 65)]  # Bb D F (next bar)
    notes += [NoteView("bass", 4 * q, 4 * q, 46, 80)]
    notes += [
        NoteView("melody", 2 * q, q, 77, 90),  # F over implied Dm7: chord tone
        # Bb pushed: avoid over Dm7 (½ above A), chord tone of the next Bbmaj7
        NoteView("melody", 3 * q + q // 2, q + q // 2, 70, 90),
    ]
    prof = identity.coherence_profile(notes, 4 * q)
    assert prof["tone_chord"] == 0.5
    assert prof["tone_anticipation"] == 0.5
    assert prof["tone_unjustified"] == 0


def test_formation_change_keeps_the_composed_head():
    """Changing the melody instrument (formation/timbre change) changes the
    phrasing, never the tune: the head's pitch classes and rhythm are the same."""
    from hardware_pulse.music.genres.directive import PhraseDirective

    profile = GENRES["jazz"]
    heads = {}
    for program in (65, 56, 11):
        engine = JazzEngine()
        rng = random.Random(9)
        for index in range(12):
            p = plan_genre_phrase(
                genre=profile,
                key=KeyContext(Note.parse("C"), profile.modes[0][0]),
                meter=profile.meters[0][0],
                quarter_bpm=140,
                measures=4,
                dims={"energy": 0.6},
                neutral=False,
                programs={r.role: r.programs[0] for r in profile.roles},
                rng=rng,
                humanize_seed=index,
                phrase_index=index,
                directive=PhraseDirective(program_overrides={"melody": program}),
                engine=engine,
            )
            if p.engine["section"] == "head":
                heads[program] = sorted(
                    (round(n.tick / 240), n.pitch % 12) for n in p.notes if n.role == "melody"
                )
                break
    assert heads[65] and heads[65] == heads[56] == heads[11]


# ----------------------------------------------------------------------------- metal v0.3


def metal_song(seed, phrases=16, level=0.6, mode="phrygian", meter_text=None, grouping=None):
    from hardware_pulse.music.engines.metal import HeavyMetalEngine
    from hardware_pulse.music.genres.timing import Meter

    engine = HeavyMetalEngine()
    profile = GENRES["metal"]
    meter = Meter.parse(meter_text, grouping) if meter_text else profile.meters[0][0]
    out = []
    for i in range(phrases):
        p = plan_genre_phrase(
            genre=profile,
            key=KeyContext(Note.parse("E"), mode),
            meter=meter,
            quarter_bpm=150,
            measures=4,
            dims={d: level for d in DIMS},
            neutral=False,
            programs={r.role: r.programs[0] for r in profile.roles},
            rng=random.Random(seed * 100 + i),
            humanize_seed=i,
            phrase_index=i,
            engine=engine,
        )
        out.append((engine._section.name, p))
    return engine, out


def test_metal_song_follows_hudson_compound_form():
    for seed in range(6):
        engine, song = metal_song(seed)
        names = [s for s, _ in song]
        assert names[0] == "intro"
        first = names.index("bridge")
        assert "verse" in names[:first] and "chorus" in names[:first]
        assert "solo" in names[first:]


def test_metal_owns_modal_power_chord_progressions():
    from hardware_pulse.music.engines.metal import PROGRESSIONS

    allowed = {loop for loops in PROGRESSIONS.values() for loop in loops}
    for mode in ("phrygian", "aeolian"):
        _e, song = metal_song(3, mode=mode)
        for _s, p in song:
            assert p.harmony_info["metal_loop"] in allowed
            assert all(s.chord.spec == "power" for s in p.slots)
        modal = [p.harmony_info["metal_loop"] for s, p in song if s == "chorus"]
        if mode == "phrygian":
            assert all(1 in loop for loop in modal)  # the I–bII relation
        else:
            assert all(set(loop) & {8, 10} for loop in modal)


def test_metal_returning_sections_restate_riff_and_loop():
    for seed in range(4):
        engine, song = metal_song(seed, phrases=14)
        seen = {}
        for name, p in song:
            if name == "intro":
                seen = {}  # a new song
            if name in seen and name in ("verse", "chorus"):
                assert p.harmony_info["metal_loop_returned"]
                assert p.harmony_info["metal_loop"] == seen[name]
            seen.setdefault(name, p.harmony_info["metal_loop"])
        if "re_intro" in engine._section_riffs or "intro" in engine._section_riffs:
            assert "re_intro" not in engine._section_riffs  # restates the intro riff


def test_metal_feels_follow_sections():
    from hardware_pulse.music.engines.metal import SECTION_FEELS

    _e, song = metal_song(2, phrases=14, level=0.6)
    for name, p in song:
        used = {k[len("metal_feel_") :] for k in p.line_stats if k.startswith("metal_feel_")}
        if "drums" in {n.role for n in p.notes}:
            assert used and used <= set(SECTION_FEELS[name]), (name, used)


def test_metal_breakdown_is_half_time_and_buildup_is_marked():
    from hardware_pulse.music.engines.metal import HeavyMetalEngine

    e = HeavyMetalEngine()
    e.begin_phrase(0, {d: 0.6 for d in DIMS}, random.Random(1), director_section="contrast")
    assert e._section.name == "breakdown" and e._feel_hint == "half_time_heavy"
    e2 = HeavyMetalEngine()
    e2.begin_phrase(0, {d: 0.6 for d in DIMS}, random.Random(1))
    assert e2._section.name == "intro" and e2._buildup_end


def test_metal_blast_beat_alternates_kick_and_snare():
    from hardware_pulse.music.engines.metal import HeavyMetalEngine

    e = HeavyMetalEngine()
    e.begin_phrase(0, {d: 0.8 for d in DIMS}, random.Random(0), director_section="development")
    assert e._feel_hint == "blast"


def test_metal_solo_scale_colours_mode():
    from types import SimpleNamespace

    from hardware_pulse.music.engines.metal import metal_scale

    def frame(mode):
        key = KeyContext(Note.parse("E"), mode)
        return SimpleNamespace(section="solo", key=key, scale_pcs=lambda: key.scale.pitch_classes)

    chord = SimpleNamespace(structure=SimpleNamespace(pitch_classes=(4, 11)))
    phryg = metal_scale(frame("phrygian"), chord)
    assert 8 in phryg and 7 not in phryg  # E Phrygian dominant: G#
    aeol = metal_scale(frame("aeolian"), chord)
    assert 3 in aeol and 2 not in aeol  # E harmonic minor: D#


def test_metal_director_requests_are_logged_at_boundaries():
    from hardware_pulse.music.engines.metal import HeavyMetalEngine

    e = HeavyMetalEngine()
    for i, role in enumerate(("introduction", "exposition", "climax", "coda")):
        e.begin_phrase(i, {d: 0.6 for d in DIMS}, random.Random(i), director_section=role)
    assert [d["section"] for d in e.director_log] == ["intro", "verse", "solo", "outro"]


@pytest.mark.parametrize(
    "meter_text,grouping", [("4/4", None), ("7/8", (2, 2, 3)), ("5/4", (3, 2)), ("12/8", None)]
)
def test_metal_all_announced_meters_are_specialized(meter_text, grouping):
    _e, song = metal_song(1, phrases=6, meter_text=meter_text, grouping=grouping)
    for _s, p in song:
        assert p.harmony_info["metal_meter"] == meter_text


def test_metal_blast_pattern_in_drums():
    from hardware_pulse.music.engines.metal import HeavyMetalEngine

    engine = HeavyMetalEngine()
    engine._section = engine.form.section_named("bridge")
    original = engine.begin_phrase

    def forced(*a, **k):
        name = original(*a[:3], "development", **k)
        engine._feel_hint = "blast"
        engine._buildup_end = False
        return name

    engine.begin_phrase = forced
    p = metal_phrase(7, 0.95, engine=engine)
    assert p.line_stats.get("blast_bars", 0) >= 1
    drums = sorted(
        (n.tick, n.pitch) for n in p.notes if n.role == "drums" and n.pitch in (35, 36, 38)
    )
    kicks = [t for t, x in drums if x in (35, 36)]
    snares = [t for t, x in drums if x == 38]
    assert kicks and snares and len(snares) >= p.measures * 6


# ----------------------------------------------------------------- power-chord metric audit


def _power_bar(melody, *, harmony=((40, 47),), held=True, bass=True):
    """E5 power chord (E + B) for one 4/4 bar, plus the given melody notes."""
    from hardware_pulse.music.engines.analysis import NoteView

    q = 960
    notes = []
    for pcs in harmony:
        for p in pcs:
            notes.append(NoteView("harmony", 0, 4 * q if held else q // 4, p, 90))
    if bass:
        notes.append(NoteView("bass", 0, 4 * q, 28, 90))
    notes += [NoteView("melody", t, d, p, 90) for t, d, p in melody]
    return notes


def test_power_metric_reads_root_fifth_and_one_inferred_third():
    q = 960
    # E G B G over E5: root, minor third (inferred: the melody uses it), fifth
    prof = identity.coherence_profile(
        _power_bar([(0, q, 64), (q, q, 67), (2 * q, q, 71), (3 * q, q, 67)]), 3840
    )
    assert prof["tone_chord"] == 1.0 and prof["tone_unjustified"] == 0.0
    assert prof["power_root"] == 0.25 and prof["power_fifth"] == 0.25
    assert prof["power_inferred_third"] == 0.5


def test_power_metric_does_not_justify_the_other_third_or_arbitrary_notes():
    q = 960
    # the melody establishes G (minor third); a held G# leaping away is not a
    # chord tone just because a power chord has no third
    prof = identity.coherence_profile(
        _power_bar([(0, q, 67), (q, q, 67), (2 * q, q, 68), (3 * q, q, 76)]), 3840
    )
    assert prof["tone_unjustified"] > 0
    # b2 (F) over E5 held and left by leap: unjustified, not "contextual"
    prof = identity.coherence_profile(_power_bar([(0, 2 * q, 65), (2 * q, 2 * q, 59)]), 3840)
    assert prof["tone_unjustified"] == 0.5
    # the b2 resolving by step to E is an intentional dissonance, not a chord tone
    prof = identity.coherence_profile(_power_bar([(0, q, 65), (q, q, 64)]), 3840)
    assert prof["tone_chord"] == 0.5 and prof["tone_intentional_dissonance"] == 0.5


def test_lone_note_is_a_pedal_only_when_it_is_kept_as_a_basis():
    from hardware_pulse.music.engines.analysis import NoteView

    q = 960
    melody = [NoteView("melody", 0, 2 * q, 71, 90), NoteView("melody", 2 * q, 2 * q, 59, 90)]
    # one short E attack, no bass: not a pedal (B is still its implied fifth)
    single = [NoteView("harmony", 0, q, 40, 90)] + melody
    prof = identity.coherence_profile(single, 3840)
    assert prof["power_over_pedal"] == 0.0
    # repeated palm-muted E 16ths: a pedal; B is its fifth
    chug = [NoteView("harmony", i * 240, 200, 40, 90) for i in range(16)] + melody
    prof = identity.coherence_profile(chug, 3840)
    assert prof["power_over_pedal"] == 1.0 and prof["tone_chord"] == 1.0


def test_power_reading_never_applies_to_full_chords_of_other_genres():
    from hardware_pulse.music.engines.analysis import NoteView

    q = 960
    # C major triad held (pop/jazz/lofi comping): Eb is still a clash, and the
    # power-chord detail stays at zero
    notes = [NoteView("harmony", 0, 4 * q, p, 70) for p in (60, 64, 67)]
    notes += [NoteView("bass", 0, 4 * q, 36, 80)]
    notes += [NoteView("melody", 0, 2 * q, 75, 90), NoteView("melody", 2 * q, 2 * q, 84, 90)]
    prof = identity.coherence_profile(notes, 3840)
    assert prof["tone_unjustified"] == 0.5
    assert all(prof[f"power_{k}"] == 0.0 for k in identity.POWER_DETAIL)


# ----------------------------------------------------------------- metal riff development


def _riff_ops_fixture():
    from hardware_pulse.music.engines.metal import RiffEvent

    q = 960
    return (
        RiffEvent(0, 480, "pedal", 0),
        RiffEvent(480, 240, "pedal", 0),
        RiffEvent(720, 240, "pedal", 0),
        RiffEvent(q, 720, "stab", 3),
        RiffEvent(2 * q, 480, "pedal", 0),
        RiffEvent(2 * q + 480, 480, "stab", 6),
        RiffEvent(3 * q, 480, "pedal", 0),
        RiffEvent(3 * q + 480, 480, "stab", 1),
    )


def test_riff_operations_keep_identity_and_change_one_dimension():
    from hardware_pulse.music.engines import metal

    bar = 3840
    riff = _riff_ops_fixture()
    frag = metal.fragment(riff, bar, 1920)
    assert [(e.offset % 1920, e.kind, e.interval) for e in frag[: len(frag) // 2]] == [
        (e.offset % 1920, e.kind, e.interval) for e in frag[len(frag) // 2 :]
    ]
    disp = metal.displace(riff, bar)
    assert sorted(e.interval for e in disp) == sorted(e.interval for e in riff)
    assert {e.offset for e in disp} != {e.offset for e in riff}
    aug = metal.augment(riff, bar)
    assert all(a.offset == 2 * r.offset for a, r in zip(aug, riff))
    acc = metal.accelerate(riff, bar)
    assert all(e.length == 240 for e in acc if e.kind == "pedal")
    swap = metal.power_swap(riff, (0, 960, 1920, 2880))
    assert sum(e.kind == "stab" for e in swap) > sum(e.kind == "stab" for e in riff)
    ext = metal.extend(riff, bar, 2880)
    assert ext[-1].offset == 2880 and ext[-1].length == 960 and ext[-1].interval == 6
    assert all(e.octave == 1 for e in metal.register_up(riff))
    for events in (frag, disp, aug, acc, swap, ext):
        assert all(0 <= e.offset and e.offset + e.length <= bar for e in events)


def test_metal_sections_develop_riffs_and_keep_literal_returns():
    from collections import Counter

    ops = Counter()
    for seed in range(5):
        _e, song = metal_song(seed, phrases=14, level=0.7)
        plans = {}
        for name, p in song:
            if name == "intro" and plans:
                plans = {}
            plan = p.harmony_info["metal_riff_plan"]
            ops.update(plan)
            if name in plans:
                assert plan == plans[name]  # a returning section is not re-varied
            plans.setdefault(name, plan)
            if name == "re_intro":
                assert p.harmony_info["metal_riff_source"] == "intro"
                assert set(plan) == {"literal"}
            if name == "breakdown":
                assert "augment" in plan
    for op in ("fragment", "displace", "augment", "accelerate", "power_swap", "extend", "vary"):
        assert ops[op] > 0, op


def test_metal_secondary_riff_contrasts_the_main_riff():
    found = 0
    for seed in range(8):
        _e, song = metal_song(seed, phrases=8)
        found += sum(p.line_stats.get("secondary_riff_contrasted", 0) for _s, p in song)
    assert found > 0


def test_metal_guitars_answer_the_riff_in_tacet_sections():
    _e, song = metal_song(1, phrases=6, level=0.7)
    answers = [
        n
        for name, p in song
        if name in ("verse", "pre_verse")
        for n in p.notes
        if n.role == "counter"
    ]
    assert answers
    bar = song[0][1].meter.bar_ticks
    assert all((n.tick % bar) >= bar // 2 for n in answers)  # in the riff's gap, end of bar


def test_metal_bridge_lift_is_prepared_and_returns_home():
    lifted = 0
    for seed in range(30):
        engine, song = metal_song(seed, phrases=13, level=0.6, mode="aeolian")
        if not engine._modulation and not any(p.harmony_info["metal_modulation"] for _s, p in song):
            continue
        keys = [(s, p.harmony_info["metal_modulation"], p) for s, p in song]
        for i, (name, mod, p) in enumerate(keys):
            if name == "bridge" and mod:
                lifted += 1
                prev = keys[i - 1][2]
                assert prev.harmony_info["metal_modulation_prepared"] == "lift"
                last = prev.slots[-1].chord
                target = (4 + mod + 1) % 12  # a semitone above the new tonic (E + lift)
                assert last.root_pc == target
            if name in ("re_intro", "reprise") and i and keys[i - 1][1]:
                assert mod == 0  # home again
                assert keys[i - 1][2].harmony_info["metal_modulation_prepared"] == "return"
        if lifted >= 3:
            break
    assert lifted >= 3
    # it is a strategy, not an obligation
    plain = sum(
        1
        for seed in range(30)
        if not any(p.harmony_info["metal_modulation"] for _s, p in metal_song(seed, phrases=9)[1])
    )
    assert plain > 0


@pytest.mark.parametrize(
    "meter_text,grouping", [("4/4", None), ("7/8", (2, 2, 3)), ("5/4", (3, 2)), ("12/8", None)]
)
def test_metal_lift_works_in_every_specialized_meter(meter_text, grouping):
    for seed in range(40):
        engine, song = metal_song(seed, phrases=9, meter_text=meter_text, grouping=grouping)
        lifted = [p for s, p in song if p.harmony_info["metal_modulation"]]
        if lifted:
            p = lifted[0]
            tonic = p.slots[0].chord.root_pc
            bar = p.meter.bar_ticks
            guitar = [n for n in p.notes if n.role == "harmony" and n.tick < bar]
            assert guitar and min(n.pitch for n in guitar) % 12 == tonic  # riff in the new key
            return
    pytest.fail("no lifted bridge in 40 seeds")


def test_metal_director_defers_key_changes_inside_a_section():
    from hardware_pulse.music.engines.metal import HeavyMetalEngine

    e = HeavyMetalEngine()
    dims = {d: 0.6 for d in DIMS}
    e_key, a_key = KeyContext(Note.parse("E"), "aeolian"), KeyContext(Note.parse("A"), "aeolian")
    steps = [("exposition", e_key), ("exposition", a_key), ("climax", a_key)]
    got = []
    for i, (role, key) in enumerate(steps):
        e.begin_phrase(i, dims, random.Random(i), director_section=role, key=key)
        got.append(e.phrase_key(key, e._section.name, directed=True).tonic.name)
    assert got == ["E", "E", "A"]
    bounds = [d["boundary"] for d in e.director_log if "boundary" in d]
    assert bounds == ["composition", "phrase", "section"]
    assert {"key_change_deferred": "A"} in e.director_log
    assert {"key_change_applied": "A"} in e.director_log


def test_metal_technique_table_matches_what_the_pipeline_can_realize():
    from hardware_pulse.music.engines.metal import TECHNIQUES
    from hardware_pulse.music.genres.articulation import REALIZATION

    names = {t.technique for t in TECHNIQUES}
    assert {
        "palm_mute",
        "tremolo_picking",
        "gallop",
        "bend",
        "vibrato",
        "legato",
        "slide",
        "harmonized_guitars",
        "power_chords",
        "pedal_tones",
    } <= names
    for t in TECHNIQUES:
        if t.articulation is not None:
            assert t.articulation in REALIZATION, t  # every written articulation is realizable
        if not t.known:
            assert t.articulation is None  # nothing unknown is claimed in the events


def test_metal_solo_uses_bends_vibrato_and_legato_runs():
    from collections import Counter

    arts = Counter()
    for seed in range(8):
        _e, song = metal_song(seed, phrases=10, level=0.8)
        for name, p in song:
            if name == "solo":
                arts.update(n.articulation for n in p.notes if n.role == "melody")
    assert arts["bend_full"] > 0 and arts["vibrato"] > 0
    assert arts["legato"] > 0


def test_power_metric_pentatonic_colours_are_tensions_but_not_b2_b5_b6_maj7():
    q = 960
    # D (b7) and A (4) over E5, each held then left by leap: tensions
    for pitch in (74, 69):
        prof = identity.coherence_profile(_power_bar([(0, 2 * q, pitch), (2 * q, 2 * q, 64)]), 3840)
        assert prof["tone_tension"] == 0.5 and prof["tone_unjustified"] == 0.0, pitch
    # F (b2), Bb (b5), C (b6), D# (maj7): held then leapt away from = unjustified
    for pitch in (65, 70, 72, 75):
        prof = identity.coherence_profile(_power_bar([(0, 2 * q, pitch), (2 * q, 2 * q, 59)]), 3840)
        assert prof["tone_unjustified"] == 0.5, pitch
    # with a major third established by the melody, the 4th is no longer a tension
    prof = identity.coherence_profile(
        _power_bar([(0, q, 68), (q, q, 68), (2 * q, q, 69), (3 * q, q, 59)]), 3840
    )
    assert prof["tone_unjustified"] > 0


# ---------------------------------------------------------------- arpeggio reading
def _arp_case(melody_pitch, harmony):
    from hardware_pulse.music.engines import identity
    from hardware_pulse.music.engines.analysis import NoteView

    notes = [NoteView("harmony", t, 400, p, 70) for t, p in harmony]
    notes.append(NoteView("bass", 0, 3800, 36, 80))  # C
    notes.append(NoteView("melody", 1440, 480, melody_pitch, 90))
    return identity.coherence_profile(notes, 3840)


def test_arpeggio_is_heard_as_its_chord():
    # C–E–G broken chord, one note at a time: G over the sounding C is a chord tone
    prof = _arp_case(67 + 12, [(0, 60), (480, 64), (960, 67), (1440, 60)])
    assert prof["tone_chord"] == 1.0


def test_arpeggio_reading_does_not_accept_arbitrary_notes():
    # F (11 over a major triad: an avoid note) over the same broken C chord is
    # still unjustified — the union adds only the notes actually played
    prof = _arp_case(65 + 12, [(0, 60), (480, 64), (960, 67), (1440, 60)])
    assert prof["tone_unjustified"] == 1.0


def test_block_chords_are_not_merged_as_arpeggios():
    # two block dyads in the half bar: no arpeggio union (C–E then G–B); the
    # melody A over the sounding G–B dyad + C bass is not a chord tone
    from hardware_pulse.music.engines import identity
    from hardware_pulse.music.engines.analysis import NoteView

    notes = [
        NoteView("harmony", 0, 400, 60, 70),
        NoteView("harmony", 0, 400, 64, 70),
        NoteView("harmony", 1440, 400, 67, 70),
        NoteView("harmony", 1440, 400, 71, 70),
        NoteView("bass", 0, 3800, 36, 80),
        NoteView("melody", 1440, 480, 76, 90),  # E: only in the first dyad
    ]
    prof = identity.coherence_profile(notes, 3840)
    assert prof["tone_chord"] == 0.0


def test_boogie_dyads_over_one_root_are_heard_as_the_chord():
    from hardware_pulse.music.engines import identity
    from hardware_pulse.music.engines.analysis import NoteView

    notes = []
    for k, upper in enumerate((67, 67, 69, 69)):  # C–G, C–G, C–A, C–A eighths
        notes += [
            NoteView("harmony", k * 480, 430, 48, 70),
            NoteView("harmony", k * 480, 430, upper - 12, 70),
        ]
    notes += [NoteView("bass", k * 960, 900, p, 80) for k, p in enumerate((36, 40))]  # C, E
    melody = NoteView("melody", 1440, 400, 79, 90)  # G: sounds in the dyad earlier
    prof = identity.coherence_profile(notes + [melody], 3840)
    assert prof["tone_chord"] == 1.0
    avoid = NoteView("melody", 1440, 400, 77, 90)  # F over C–E–G–A: still an avoid note
    prof = identity.coherence_profile(notes + [avoid], 3840)
    assert prof["tone_unjustified"] == 1.0
