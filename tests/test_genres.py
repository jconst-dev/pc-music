"""Genres, harmony, meters/tempo, lines, counterpoint, articulation, runtime."""

from __future__ import annotations

import asyncio
import random
import threading
import time
from collections import Counter
from fractions import Fraction

import pytest

from hardware_pulse.api.server import create_app
from hardware_pulse.config import (
    AppConfig,
    CompositionConfig,
    ConfigurationError,
    GenreConfig,
    MusicConfig,
    OrchestrationConfig,
)
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.genres import GENRE_NAMES, GENRES, Meter
from hardware_pulse.music.genres.articulation import REALIZATION, RenderedNote, enforce_limits
from hardware_pulse.music.genres.engine import GenreComposerEngine
from hardware_pulse.music.genres.formation import decide_formation
from hardware_pulse.music.genres.harmony import (
    QUALITY_SPECS,
    HarmonySlot,
    apply_pedal,
    build_quality,
    make_choice,
    melodic_compatibility,
    reharmonize,
)
from hardware_pulse.music.genres.lines import PhraseFrame, compose_drums
from hardware_pulse.music.genres.planner import plan_genre_phrase
from hardware_pulse.music.genres.selection import GenreSelector
from hardware_pulse.music.genres.timing import (
    ALLOWED_GROUPINGS,
    DISPATCH_STEP_TICKS,
    SUPPORTED_SIGNATURES,
    TICKS_PER_QUARTER,
    polyrhythm,
    swing_tick,
    ticks_to_seconds,
    tuplet_onsets,
)
from hardware_pulse.music.scheduler import MusicalScheduler
from hardware_pulse.music.sequencer import CompositionSequencer
from hardware_pulse.music.theory import KeyContext, MotionType, Note, motion_type
from test_api import StubMonitor, make_api_request

DIMENSIONS = (
    "energy",
    "tension",
    "rhythmic_density",
    "melodic_activity",
    "harmonic_complexity",
    "texture_density",
    "dynamics",
    "syncopation",
    "stability",
    "novelty",
    "brightness",
)


def dims(level: float, **overrides: float) -> dict[str, float]:
    values = {name: level for name in DIMENSIONS}
    values.update(overrides)
    return values


def plan(
    genre: str,
    *,
    engine=None,
    seed: int = 1,
    level: float = 0.6,
    meter: Meter | None = None,
    neutral: bool = False,
    index: int = 1,
    measures: int = 4,
    **overrides: float,
):
    profile = GENRES[genre]
    return plan_genre_phrase(
        genre=profile,
        key=KeyContext(Note.parse("C"), profile.modes[0][0]),
        meter=meter or profile.meters[0][0],
        quarter_bpm=100,
        measures=measures,
        dims={} if neutral else dims(level, **overrides),
        neutral=neutral,
        programs={role.role: role.programs[0] for role in profile.roles},
        rng=random.Random(seed),
        humanize_seed=seed * 31 + index,
        phrase_index=index,
        **({"engine": engine} if engine is not None else {}),
    )


# --------------------------------------------------------------------------- meters and time


def test_all_eight_meters_and_groupings_have_exact_bar_lengths() -> None:
    assert len(SUPPORTED_SIGNATURES) == 8
    expected = {
        (2, 4): 1920,
        (3, 4): 2880,
        (4, 4): 3840,
        (5, 4): 4800,
        (7, 8): 3360,
        (6, 8): 2880,
        (9, 8): 4320,
        (12, 8): 5760,
    }
    for signature, groupings in ALLOWED_GROUPINGS.items():
        for grouping in groupings:
            meter = Meter(signature[0], signature[1], grouping)
            assert meter.bar_ticks == expected[signature]
            assert meter.bar_ticks % DISPATCH_STEP_TICKS == 0
            assert sum(grouping) == signature[0]
    assert {g for g in ALLOWED_GROUPINGS[(7, 8)]} == {(2, 2, 3), (2, 3, 2), (3, 2, 2)}
    assert set(ALLOWED_GROUPINGS[(5, 4)]) == {(3, 2), (2, 3)}
    with pytest.raises(ValueError):
        Meter(7, 8, (4, 3))
    with pytest.raises(ValueError):
        Meter.parse("11/8")


def test_six_eight_is_not_three_four() -> None:
    six_eight, three_four = Meter.parse("6/8"), Meter.parse("3/4")
    assert six_eight.bar_ticks == three_four.bar_ticks
    assert six_eight.group_starts == (0, 1440)
    assert three_four.pulse_starts == (0, 960, 1920)
    assert six_eight.accent_weight(1440) > six_eight.accent_weight(960)
    assert three_four.accent_weight(960) > three_four.accent_weight(1440)
    assert six_eight.subdivision == "ternary" and three_four.subdivision == "binary"
    assert six_eight.tempo_unit_ticks == 1440 and three_four.tempo_unit_ticks == 960
    assert six_eight.quarter_bpm(60) == 90 and three_four.quarter_bpm(60) == 60


def test_asymmetric_groupings_change_accents() -> None:
    first, second = Meter(7, 8, (2, 2, 3)), Meter(7, 8, (3, 2, 2))
    assert first.group_starts == (0, 960, 1920)
    assert second.group_starts == (0, 1440, 2400)
    assert first.accent_weight(1920) > second.accent_weight(1920)
    assert Meter.parse("7/8").quarter_bpm(200) == 100  # BPM unit is the eighth


def test_tick_conversions_do_not_drift() -> None:
    meter = Meter.parse("7/8")
    bpm = Fraction(97)
    total = Fraction(0)
    for _ in range(10_000):
        total += ticks_to_seconds(meter.bar_ticks, bpm)
    assert total == ticks_to_seconds(meter.bar_ticks * 10_000, bpm)
    absolute = meter.bar_ticks * 123_457 + 7
    assert Fraction(absolute, TICKS_PER_QUARTER) * TICKS_PER_QUARTER == absolute


def test_swing_triplets_and_polyrhythms_are_exact() -> None:
    assert swing_tick(480, Fraction(2, 3), 480) == 640
    assert swing_tick(0, Fraction(2, 3), 480) == 0
    assert swing_tick(960, Fraction(2, 3), 480) == 960
    assert tuplet_onsets(0, 960, 3) == (0, 320, 640)
    three, two = polyrhythm(3, 2, 1920)
    assert three == (0, 640, 1280) and two == (0, 960)
    four, three = polyrhythm(4, 3, 2880)
    assert four == (0, 720, 1440, 2160) and three == (0, 960, 1920)
    assert set(four) & set(three) == {0}
    with pytest.raises(ValueError):
        tuplet_onsets(0, 1000, 3)


# --------------------------------------------------------------------------- harmony


@pytest.mark.parametrize("spec", sorted(QUALITY_SPECS))
def test_every_quality_spec_builds_through_theory_engine(spec: str) -> None:
    chord = build_quality(0, spec)
    assert 0 in chord.pitch_classes


def test_quality_intervals_and_spelling() -> None:
    assert build_quality(0, "69").interval_classes == (0, 2, 4, 7, 9)
    thirteen = build_quality(7, "13")
    assert "11" not in {tone.label for tone in thirteen.tones}
    assert {(7 + s) % 12 for s in (4, 10, 21)} <= thirteen.pitch_classes
    assert build_quality(0, "power").pitch_classes == frozenset({0, 7})
    assert build_quality(7, "7alt").pitch_classes == frozenset({7, 11, 3, 5, 8})
    key = KeyContext(Note.parse("C"), "major")
    approach = make_choice(key, 3, "7", degree=None, function="D-sub", device="x")
    assert approach.symbol == "Eb7"
    slash = make_choice(key, 5, "maj7", degree=4, function="PD", device=None, bass_pc=0)
    assert slash.symbol == "Fmaj7/C"


def test_reharmonization_rejects_devices_that_clash_with_melody() -> None:
    key = KeyContext(Note.parse("C"), "major")
    base = make_choice(key, 2, "m7", degree=2, function="PD", device="diatonic")
    clash = make_choice(key, 1, "7", degree=None, function="D-sub", device="tritone_substitution")
    # C (major seventh over Db7) on strong beats is an avoid note; E is #9.
    melody = ((0, 60, 1.0), (960, 64, 0.5), (1920, 60, 0.72), (2880, 64, 0.5))
    assert melodic_compatibility(base, melody) > 0.8
    assert melodic_compatibility(clash, melody) < 0.55
    slot = HarmonySlot(0, 3840, base, alternatives=(clash,))
    language = GENRES["jazz"].harmony
    for seed in range(20):
        final, decisions, _ = reharmonize(
            (slot, slot), melody, language, complexity=1.0, rng=random.Random(seed)
        )
        assert all(item.chord.device != "tritone_substitution" for item in final)
        assert decisions[1]["rejected_for_melody"] >= 1 or decisions[1]["options"] == 1


def test_pedal_creates_slash_chords_without_changing_roots() -> None:
    key = KeyContext(Note.parse("C"), "major")
    chord = make_choice(key, 5, "maj", degree=4, function="PD", device="diatonic")
    pedalled = apply_pedal(key, (HarmonySlot(0, 3840, chord),), 0)
    assert pedalled[0].chord.root_pc == 5 and pedalled[0].chord.bass_pc == 0
    assert pedalled[0].chord.symbol == "F/C"


def test_advanced_harmony_devices_are_executed_in_jazz_and_bounded() -> None:
    devices: Counter[str] = Counter()
    extensions = 0
    # the generic reharmonizer (the jazz engine owns a chart, so its own
    # reharmonization is tested in test_genre_engines)
    from hardware_pulse.music.engines.sampling import legacy_engine

    for seed in range(12):
        phrase = plan("jazz", seed=seed, level=0.85, engine=legacy_engine("jazz"))
        for decision in phrase.reharmonization:
            devices[decision["device"]] += 1
        extensions += sum(bool(slot.chord.extensions) for slot in phrase.slots)
        chromatic = sum(decision["device"] != "diatonic" for decision in phrase.reharmonization)
        assert chromatic <= max(1, round(len(phrase.reharmonization) * 0.45))
        # Phrase-level tonicization never changes the phrase key.
        assert phrase.key.tonic.name == "C"
    executed = {name for name in devices if name != "diatonic"}
    assert len(executed) >= 3, devices
    assert extensions > 0


# --------------------------------------------------------------------------- genre differences


def test_eight_typed_genres_differ_beyond_bpm_and_timbre() -> None:
    from hardware_pulse.music.genres.profiles import AUTO_GENRES

    # Specialized-engine styles (hard_rock, ...) are manual-only; the automatic set is unchanged
    assert set(GENRE_NAMES) >= set(AUTO_GENRES) and "hard_rock" in GENRE_NAMES
    assert "hard_rock" not in AUTO_GENRES
    assert set(AUTO_GENRES) == {
        "lofi",
        "jazz",
        "ambient",
        "rock",
        "metal",
        "electronic",
        "classical",
        "orchestral",
    }
    signatures = {
        name: (
            profile.melody.strategy,
            profile.rhythm.drum_style,
            next((r.strategy for r in profile.roles if r.role == "bass"), None),
            next((r.strategy for r in profile.roles if r.role == "harmony"), None),
            profile.rhythm.swing,
            tuple(sorted(profile.harmony.devices)),
        )
        for name, profile in GENRES.items()
        if name in AUTO_GENRES
    }
    assert len(set(signatures.values())) == 8


def _onsets(phrase, role):
    return sorted({note.tick for note in phrase.notes if note.role == role})


def test_structural_genre_behaviours_are_executed() -> None:
    jazz = plan("jazz", level=0.7)
    walking = [n for n in jazz.notes if n.role == "bass"]
    assert len(walking) >= jazz.measures * 3  # roughly one note per beat
    assert jazz.line_stats.get("bass_chromatic_approaches", 0) > 0

    metal = plan("metal", level=0.7)
    assert metal.articulations.get("palm_mute:duration_velocity", 0) > 0

    electronic = plan("electronic", level=0.7)
    kicks = [n for n in electronic.notes if n.role == "drums" and n.pitch == 36]
    assert len(kicks) >= electronic.measures * 4  # four on the floor

    classical = plan("classical", level=0.7)
    assert not [n for n in classical.notes if n.role == "drums"]

    ambient = plan("ambient", level=0.3)
    rock = plan("rock", level=0.7)
    assert len(ambient.notes) * 3 < len(rock.notes)
    assert any(slot.chord.spec == "power" for slot in rock.slots)
    rock_quality = {slot.chord.spec for slot in rock.slots}
    lofi_quality = {slot.chord.spec for slot in plan("lofi", level=0.7).slots}
    assert rock_quality.isdisjoint({"m9", "maj9", "m11", "69"})
    assert lofi_quality & {"maj7", "m7", "m9", "maj9", "69", "m11", "9", "13"}


def test_lofi_hats_are_swung_before_humanization() -> None:
    profile = GENRES["lofi"]
    meter = Meter.parse("4/4")
    key = KeyContext(Note.parse("C"), "major")
    chord = make_choice(key, 0, "maj7", degree=1, function="T", device="diatonic")
    frame = PhraseFrame(
        profile,
        key,
        meter,
        1,
        (HarmonySlot(0, meter.bar_ticks, chord),),
        dims(0.5),
        random.Random(1),
    )
    notes, _ = compose_drums(frame, profile.role("drums"))
    hats = sorted(n.tick for n in notes if n.pitch == 42)
    assert 480 + 96 in hats  # 3/5 swing on eighth off-beats
    assert 480 not in hats


def test_polyrhythm_is_aligned_in_phrases() -> None:
    found = False
    for seed in range(20):
        phrase = plan("ambient", seed=seed, level=0.8)
        tones = {n.tone for n in phrase.notes if n.role in {"arpeggio", "drums"}}
        if any(tone.startswith("poly_") for tone in tones):
            found = True
            assert phrase.polyrhythm in {(3, 2), (4, 3)}
    assert found


def test_every_meter_plans_valid_bounded_phrases() -> None:
    profile_for = {
        "2/4": "classical",
        "3/4": "jazz",
        "4/4": "rock",
        "5/4": "metal",
        "7/8": "metal",
        "6/8": "classical",
        "9/8": "orchestral",
        "12/8": "rock",
    }
    for text, genre in profile_for.items():
        for grouping in ALLOWED_GROUPINGS[tuple(map(int, text.split("/")))]:
            meter = Meter.parse(text, grouping)
            phrase = plan(genre, meter=meter, level=0.6)
            assert phrase.total_ticks == 4 * meter.bar_ticks
            assert phrase.notes
            for note in phrase.notes:
                assert 0 <= note.tick and note.tick + note.duration <= phrase.total_ticks


# --------------------------------------------------------------------------- formation


def test_low_texture_gives_sparse_accompaniment_not_solo() -> None:
    for genre in ("lofi", "jazz", "rock", "classical", "orchestral", "electronic", "metal"):
        decision = decide_formation(
            GENRES[genre], dims(0.05), neutral=False, previous_count=None, rng=random.Random(0)
        )
        assert len(decision.active_roles) >= 2
        assert decision.sparse and not decision.solo
    for genre in ("lofi", "jazz", "ambient", "classical", "orchestral"):
        calm_decision = decide_formation(
            GENRES[genre], dims(0.05), neutral=False, previous_count=None, rng=random.Random(0)
        )
        assert "melody" in calm_decision.active_roles  # calm ≠ no melody, ≠ solo
    calm = plan("lofi", level=0.1)
    roles = Counter(n.role for n in calm.notes)
    assert len(roles) >= 2
    assert roles.get("harmony", 0) <= 4 * 6


def test_formation_grows_with_texture_and_changes_gradually() -> None:
    profile = GENRES["orchestral"]
    low = decide_formation(
        profile, dims(0.1), neutral=False, previous_count=None, rng=random.Random(1)
    )
    high = decide_formation(
        profile, dims(0.95), neutral=False, previous_count=None, rng=random.Random(1)
    )
    assert len(high.active_roles) > len(low.active_roles)
    limited = decide_formation(
        profile,
        dims(0.95),
        neutral=False,
        previous_count=len(low.active_roles),
        rng=random.Random(1),
    )
    assert len(limited.active_roles) <= len(low.active_roles) + 2


def test_intentional_solo_is_rare_and_labelled() -> None:
    solos = []
    for seed in range(400):
        decision = decide_formation(
            GENRES["jazz"],
            dims(0.7, melodic_activity=0.9),
            neutral=False,
            previous_count=None,
            rng=random.Random(seed),
        )
        if decision.solo:
            solos.append(decision)
    assert 0 < len(solos) < 120
    assert all("solo intencional" in " ".join(item.reasons) for item in solos)
    assert all(set(item.active_roles) <= {"melody", "bass", "drums"} for item in solos)


def test_missing_telemetry_uses_explicit_neutral_policy() -> None:
    phrase = plan("rock", neutral=True)
    assert len(phrase.formation.active_roles) == GENRES["rock"].formation[1]
    assert "sem dimensões elegíveis" in phrase.formation.reasons[0]


# --------------------------------------------------------------------------- lines and counterpoint


def test_counterline_is_independent_and_avoids_parallel_perfects() -> None:
    contrary = 0
    similar = 0
    for seed in range(10):
        phrase = plan("classical", seed=seed, level=0.8)
        melody = sorted((n for n in phrase.notes if n.role == "melody"), key=lambda n: n.tick)
        counter = sorted((n for n in phrase.notes if n.role == "counter"), key=lambda n: n.tick)
        if not counter or not melody:
            continue
        assert {n.tick for n in counter} != {n.tick for n in melody}
        pairs = []
        for note in counter:
            sounding = [m for m in melody if m.tick <= note.tick < m.tick + m.duration]
            if sounding:
                pairs.append((sounding[-1].pitch, note.pitch))
        doubled = sum((a - b) % 12 == 0 for a, b in pairs)
        assert doubled <= len(pairs) // 2
        for (m1, c1), (m2, c2) in zip(pairs, pairs[1:]):
            motion = motion_type(m1, c1, m2, c2)
            if motion == MotionType.PARALLEL:
                assert abs(m2 - c2) % 12 not in {0, 7}
        stats = phrase.line_stats
        contrary += stats.get("counter_motion_contrary", 0) + stats.get("counter_motion_oblique", 0)
        similar += stats.get("counter_motion_similar", 0) + stats.get("counter_motion_parallel", 0)
    assert contrary > similar


def test_melody_uses_classified_non_chord_tones_and_bounded_repetition() -> None:
    tones: Counter[str] = Counter()
    for seed in range(10):
        phrase = plan("jazz", seed=seed, level=0.8)
        for name, value in phrase.line_stats.items():
            if name.startswith("melody_tone_"):
                tones[name.removeprefix("melody_tone_")] += value
        melody = sorted((n for n in phrase.notes if n.role == "melody"), key=lambda n: n.tick)
        run = longest = 1
        for a, b in zip(melody, melody[1:]):
            run = run + 1 if a.pitch == b.pitch else 1
            longest = max(longest, run)
        assert longest <= GENRES["jazz"].melody.repetition_limit + 2  # ornaments may repeat
    assert tones["chord"] > 0
    assert len({"passing", "chromatic_approach", "anticipation", "neighbor"} & set(tones)) >= 2


def test_riff_repetition_is_legitimate_and_counted() -> None:
    # The rock melody comes from the engine's song form, so the
    # (legitimate) restatement of hooks is measured across a song.
    from hardware_pulse.music.engines.rock import ClassicRockEngine

    engine = ClassicRockEngine()
    repeated = 0
    for index in range(10):
        profile = GENRES["rock"]
        phrase = plan_genre_phrase(
            genre=profile,
            key=KeyContext(Note.parse("C"), profile.modes[0][0]),
            meter=profile.meters[0][0],
            quarter_bpm=100,
            measures=4,
            dims=dims(0.8),
            neutral=False,
            programs={role.role: role.programs[0] for role in profile.roles},
            rng=random.Random(index),
            humanize_seed=index,
            phrase_index=index,
            engine=engine,
        )
        repeated += phrase.line_stats.get("melody_repeated_bars", 0)
    assert repeated >= 1


# --------------------------------------------------------------------------- articulation


def test_articulation_realizations_use_typed_midi_controls() -> None:
    assert REALIZATION["vibrato"][0] == "control_change"
    assert REALIZATION["portamento"][0] == "control_change"
    assert REALIZATION["sustain"][0] == "control_change"
    assert REALIZATION["bend"][0] == "pitch_bend"
    assert REALIZATION["pizzicato"][0] == "preset"
    assert REALIZATION["expression"][0] == "control_change"
    orchestral = plan("orchestral", level=0.9)
    assert orchestral.articulations.get("tremolo:note_pattern", 0) > 0
    pizz = plan("orchestral", level=0.2, rhythmic_density=0.5)
    if any(note.articulation == "pizzicato" for note in pizz.notes):
        assert pizz.programs["harmony"] == 45
    vibrato = [
        note
        for genre in ("classical", "orchestral")
        for seed in range(6)
        for note in plan(genre, seed=seed, level=0.7).notes
        if note.articulation == "vibrato"
    ]
    assert vibrato
    for note in vibrato:
        if note.duration >= 240:
            assert [c[3] for c in note.controls] == [1, 1, 1, 1]
            assert all(note.duration // 2 <= c[0] < note.duration for c in note.controls)


def test_control_point_gestures_per_articulation() -> None:
    from hardware_pulse.music.controls import SEMITONE_BEND
    from hardware_pulse.music.genres.articulation import control_points

    assert control_points("portamento", 480) == ((0, "cc", 40, 5), (0, "cc", 127, 65))
    assert control_points("sustain", 480) == ((0, "cc", 127, 64),)
    bend = control_points("bend", 480)
    assert bend[0] == (0, "pitch_bend", -SEMITONE_BEND, None)
    assert bend[-1][2] == 0 and bend[-1][0] < 480
    assert control_points("vibrato", 100) == ()
    assert control_points("staccato", 480) == ()


def test_genre_engine_events_carry_controls_in_beats() -> None:
    from hardware_pulse.music.genres.articulation import RenderedNote
    from hardware_pulse.music.genres.engine import _note_controls

    note = RenderedNote(
        "melody",
        0,
        480,
        60,
        90,
        "sustain",
        "chord",
        controls=((0, "cc", 127, 64), (480, "cc", 0, 1)),
    )
    points = _note_controls(note)
    assert len(points) == 1  # the point at/after the note end is dropped
    assert points[0].offset_beats == 0 and points[0].controller == 64


def test_humanization_is_deterministic_and_bounded() -> None:
    first = plan("lofi", seed=9)
    second = plan("lofi", seed=9)
    assert first.notes == second.notes
    assert plan("lofi", seed=10).notes != first.notes
    for note in first.notes:
        assert 0 <= note.tick < first.total_ticks
        assert note.tick + note.duration <= first.total_ticks
        assert 1 <= note.velocity <= 127


def test_limits_remove_collisions_and_cap_polyphony() -> None:
    notes = [RenderedNote("harmony", 0, 500, 60, 80, "normal", "x") for _ in range(3)]
    notes += [RenderedNote("harmony", 100, 300, 60, 80, "normal", "x")]
    notes += [RenderedNote("pad", 0, 960, 48 + i, 60, "normal", "x") for i in range(10)]
    final, counts = enforce_limits(
        notes,
        total_ticks=960,
        channels={"harmony": 0, "pad": 1},
        registers={"harmony": (40, 80), "pad": (40, 80)},
        percussion_roles=frozenset(),
        maximum_polyphony=6,
        role_voice_limits={"harmony": 4, "pad": 4},
        role_priority={"harmony": 0, "pad": 2},
    )
    assert counts["duplicate_channel_pitch"] == 2
    assert counts.get("overlap_trimmed", 0) + counts.get("overlap_same_channel_pitch", 0) >= 1
    keys = [(n.role, n.pitch) for n in final]
    for role, pitch in set(keys):
        spans = sorted(
            (n.tick, n.tick + n.duration) for n in final if (n.role, n.pitch) == (role, pitch)
        )
        assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))
    for tick in range(0, 960, 10):
        assert sum(n.tick <= tick < n.tick + n.duration for n in final) <= 6


def test_all_genre_phrases_produce_valid_events_within_limits() -> None:
    for genre in GENRE_NAMES:
        for level in (0.1, 0.5, 0.95):
            phrase = plan(genre, level=level)
            channels = {role.role: role.channel for role in GENRES[genre].roles}
            active: Counter[tuple[int, int]] = Counter()
            for note in phrase.notes:
                MusicalEvent(
                    "x",
                    "keys",
                    note.pitch,
                    note.velocity,
                    note.tick / 960,
                    note.duration / 960,
                    channel=channels[note.role],
                )
            for tick in range(0, phrase.total_ticks, 120):
                sounding = [n for n in phrase.notes if n.tick <= tick < n.tick + n.duration]
                assert len(sounding) <= 32
                active.clear()
                for n in sounding:
                    active[(channels[n.role], n.pitch)] += 1
                assert max(active.values(), default=0) <= 1


# --------------------------------------------------------------------------- selection


def test_selector_manual_auto_hysteresis_and_dwell() -> None:
    manual = GenreSelector(mode="manual", genre="jazz")
    assert manual.decide(dims(0.95), neutral=False).genre == "jazz"
    auto = GenreSelector(mode="auto", genre="ambient", minimum_dwell_phrases=3, hysteresis=0.05)
    metal_like = dict(GENRES["metal"].affinity)
    decisions = [auto.decide(metal_like, neutral=False) for _ in range(4)]
    assert [d.genre for d in decisions[:2]] == ["ambient", "ambient"]
    assert decisions[2].genre == "metal" and decisions[2].changed
    assert auto.decide({}, neutral=True).genre == "metal"
    sticky = GenreSelector(mode="auto", genre="lofi", minimum_dwell_phrases=1, hysteresis=0.9)
    assert sticky.decide(metal_like, neutral=False).genre == "lofi"
    restricted = GenreSelector(
        mode="auto", genre="lofi", allowed=("lofi", "jazz"), minimum_dwell_phrases=1, hysteresis=0.0
    )
    assert restricted.decide(metal_like, neutral=False).genre in {"lofi", "jazz"}
    assert len(restricted.history) <= 16


# --------------------------------------------------------------------------- runtime engine


class Sink:
    def __init__(self) -> None:
        self.on: list[MusicalEvent] = []
        self.active: set[tuple[int, int]] = set()
        self.lock = threading.Lock()

    def update_effects(self, *_):
        pass

    def play_note(self, *_):
        pass

    def stop_note(self, *_):
        pass

    def play_musical_event_at(self, event, *_):
        with self.lock:
            self.on.append(event)
            self.active.add((event.channel, event.pitch))

    def stop_musical_event_at(self, event, *_):
        with self.lock:
            self.active.discard((event.channel, event.pitch))

    def all_notes_off(self):
        self.active.clear()

    def shutdown(self):
        pass


def step_until(engine: GenreComposerEngine, steps: int) -> list[MusicalEvent]:
    """Advance like the sequencer, waiting for the planner thread as real time would."""
    events: list[MusicalEvent] = []
    for step in range(steps):
        deadline = time.monotonic() + 5
        while engine._planned_until_step <= step and time.monotonic() < deadline:
            time.sleep(0.005)
        events.extend(engine.get_next_step(step % 16))
    return events


def make_engine(**genre_kwargs) -> GenreComposerEngine:
    return GenreComposerEngine(
        MusicConfig(),
        CompositionConfig(mode="autonomous", seed=5),
        GenreConfig(enabled=True, **genre_kwargs),
    )


def test_engine_serves_meter_aware_steps_and_preserves_phrase_boundaries() -> None:
    engine = make_engine(genre="metal", meter="7/8", grouping=(3, 2, 2), pulse_bpm=180)
    engine.start()
    try:
        assert engine.bpm == 90
        events = step_until(engine, 3 * 56)
        snapshot = engine.get_genre_snapshot()
        assert snapshot["phrase"]["meter"] == "7/8"
        assert snapshot["phrase"]["grouping"] == "3+2+2"
        assert snapshot["phrase"]["tempo_unit"] == "colcheia"
        phrase_beats = 4 * 3.5
        for event in events:
            phrase_start = (event.start_beat // phrase_beats) * phrase_beats
            assert event.end_beat <= phrase_start + phrase_beats + 1e-9
        assert len({e.event_id for e in events}) == len(events)
        programs: dict[tuple[int, int], set[int]] = {}
        for event in events:
            if event.program_index_0_based is not None:
                key = (int(event.start_beat // phrase_beats), event.channel)
                programs.setdefault(key, set()).add(event.program_index_0_based)
        assert all(len(values) == 1 for values in programs.values())
    finally:
        engine.stop()
    assert engine.state == "STOPPED"


def test_engine_is_deterministic_for_equal_seed_and_inputs() -> None:
    def collect() -> list[tuple]:
        engine = make_engine(genre="jazz")
        engine.start()
        try:
            return [(e.pitch, e.start_beat, e.channel, e.velocity) for e in step_until(engine, 400)]
        finally:
            engine.stop()

    assert collect() == collect()


def test_engine_manual_change_applies_at_a_later_phrase_boundary() -> None:
    engine = make_engine(genre="lofi")
    engine.start()
    try:
        result = engine.set_genre_mode("manual", genre="classical")
        boundary = result["applies_from_step"]
        assert boundary > 0
        step_until(engine, boundary + 200)
        assert engine.get_genre_snapshot()["phrase"]["genre"] == "classical"
        with pytest.raises(ValueError):
            engine.set_genre_mode("manual", genre="polka")
    finally:
        engine.stop()


def test_engine_runs_with_real_sequencer_and_scheduler_without_stuck_notes() -> None:
    engine = make_engine(genre="electronic", pulse_bpm=240)
    sink = Sink()
    engine.start()
    scheduler = MusicalScheduler(sink, engine.bpm)
    scheduler.start()
    sequencer = CompositionSequencer(engine, scheduler)
    stop = threading.Event()
    worker = threading.Thread(target=sequencer.run, args=(stop,))
    worker.start()
    time.sleep(2.5)
    stop.set()
    worker.join()
    snapshot = engine.get_genre_snapshot()
    engine.stop()
    scheduler.stop()
    assert sink.on, "nenhum evento despachado"
    assert sink.active == set()
    assert snapshot["failures"] == 0
    assert scheduler.snapshot().duplicate_event_ids_rejected == 0


# --------------------------------------------------------------------------- config and API


def test_genre_configuration_is_opt_in_validated_and_exclusive() -> None:
    assert AppConfig().genres.enabled is False
    loaded = AppConfig.from_env(
        {
            "PC_MUSIC_COMPOSER_MODE": "autonomous",
            "PC_MUSIC_GENRES_ENABLED": "true",
            "PC_MUSIC_GENRE_MODE": "auto",
            "PC_MUSIC_GENRE_ALLOWED": "jazz, lofi",
            "PC_MUSIC_GENRE_METER": "5/4",
            "PC_MUSIC_GENRE_GROUPING": "2+3",
        }
    )
    assert loaded.genres.allowed == ("jazz", "lofi") and loaded.genres.grouping == (2, 3)
    with pytest.raises(ConfigurationError):
        AppConfig(genres=GenreConfig(enabled=True))
    with pytest.raises(ConfigurationError):
        AppConfig(
            composition=CompositionConfig(mode="autonomous"),
            orchestration=OrchestrationConfig(enabled=True),
            genres=GenreConfig(enabled=True),
        )
    for bad in (
        {"genre": "polka"},
        {"meter": "11/8"},
        {"meter": "7/8", "grouping": (4, 3)},
        {"grouping": (2, 3)},
        {"mode": "random"},
    ):
        with pytest.raises(ConfigurationError):
            GenreConfig(enabled=True, **bad)


def test_genre_api_exposes_state_and_local_controls() -> None:
    engine = make_engine(genre="jazz")
    engine.start()
    try:
        config = AppConfig(
            composition=CompositionConfig(mode="autonomous"), genres=GenreConfig(enabled=True)
        )
        app = create_app(composer=engine, monitor=StubMonitor(), config=config)
        routes = {getattr(route, "path", None): route for route in app.routes}
        get_route = next(
            r.endpoint
            for r in app.routes
            if getattr(r, "path", None) == "/api/genre" and "GET" in r.methods
        )
        put_route = next(
            r.endpoint
            for r in app.routes
            if getattr(r, "path", None) == "/api/genre" and "PUT" in r.methods
        )
        assert "/api/genre" in routes
        state = asyncio.run(get_route(make_api_request("GET", "/api/genre")))
        assert state["selected_genre"] == "jazz"
        assert state["phrase"]["formation"]["active_roles"]
        assert all(role["program_verified"] is None for role in state["phrase"]["roles"])
        changed = asyncio.run(
            put_route(
                make_api_request("PUT", "/api/genre", {"mode": "auto", "allowed": ["lofi", "jazz"]})
            )
        )
        assert changed["mode"] == "auto" and changed["allowed"] == ["lofi", "jazz"]
        from fastapi import HTTPException

        with pytest.raises(HTTPException):
            asyncio.run(put_route(make_api_request("PUT", "/api/genre", {"mode": "x"})))
        with pytest.raises(HTTPException):
            asyncio.run(
                put_route(
                    make_api_request("PUT", "/api/genre", {"mode": "auto"}, client=("10.0.0.5", 9))
                )
            )
        stats = next(r.endpoint for r in app.routes if getattr(r, "path", None) == "/api/stats")
        assert asyncio.run(stats())["genre"]["selected_genre"] == "jazz"
    finally:
        engine.stop()


def test_genre_routes_absent_when_disabled() -> None:
    app = create_app(monitor=StubMonitor(), config=AppConfig())
    assert "/api/genre" not in {getattr(route, "path", None) for route in app.routes}


def test_glissando_approach_notes_are_distinct_scale_steps() -> None:
    found = False
    for seed in range(12):
        phrase = plan("rock", seed=seed, level=0.6)
        melody = sorted((n for n in phrase.notes if n.role == "melody"), key=lambda n: n.tick)
        runs = [n for n in melody if n.tone == "glissando"]
        if runs:
            found = True
            scale = set(phrase.key.scale.pitch_classes)
            assert all(n.pitch % 12 in scale for n in runs)
            assert len({n.pitch for n in runs}) > 1
    assert found


def test_agogic_micro_timing_is_bounded_and_keeps_the_grid() -> None:
    from hardware_pulse.music.genres.articulation import AGOGIC_MAX_TICKS

    shaped = 0
    for seed in range(1, 9):
        phrase = plan("classical", seed=seed)
        shaped += phrase.line_stats.get("agogic_offsets", 0)
        melody = sorted((n for n in phrase.notes if n.role == "melody"), key=lambda n: n.tick)
        for a, b in zip(melody, melody[1:]):
            assert a.tick <= b.tick  # order preserved, no crossing
        for note in phrase.notes:
            assert 0 <= note.tick and note.tick + note.duration <= phrase.total_ticks
    assert shaped > 0
    # Non-expressive genre: unchanged grid behaviour.
    assert plan("metal", seed=3).line_stats.get("agogic_offsets", 0) == 0
    assert AGOGIC_MAX_TICKS <= 960 // 24
