"""Universal music-theory core (generation + analysis)."""

from __future__ import annotations

import random

import pytest

from hardware_pulse.music.theory.chords import build_chord
from hardware_pulse.music.theory.counterpoint import consonance_by_midi
from hardware_pulse.music.theory.counterpoint_gen import (
    CHORALE,
    POP,
    counter_melody,
    first_species,
    imitation,
    second_species,
)
from hardware_pulse.music.theory.expression import (
    ARTICULATIONS,
    articulate,
    hairpin,
    nearest_dynamic,
    phrase_dynamics,
)
from hardware_pulse.music.theory.forms import BLUES_12, FORMS, degree_root
from hardware_pulse.music.theory.key_finding import estimate_key, recognize_chord
from hardware_pulse.music.theory.melody import (
    DEVELOPMENTS,
    ORNAMENTS,
    PHRASE_KINDS,
    Tone,
    classify_contour,
    classify_non_chord_tone,
    contour_targets,
    degree_distance,
    develop,
    leap_recovery_ratio,
    ornament,
    phrase_plan,
    scale_step,
)
from hardware_pulse.music.theory.progressions import (
    CADENCES,
    MODAL_CHARACTERISTIC,
    MODULATIONS,
    ChordSymbol,
    Reharmonizer,
    augmented_sixth,
    cadence,
    chromatic_mediants,
    common_tone_diminished,
    degrees_to_chords,
    diatonic_chords,
    modal_mixture,
    modal_progression,
    modulation_plan,
    neapolitan,
    neo_riemannian,
)
from hardware_pulse.music.theory.scales import (
    MODE_OF,
    SCALE_FORMULAS,
    build_scale,
    mode,
    rotate_formula,
)
from hardware_pulse.music.theory.timing import (
    FEELS,
    TIMELINES,
    apply_swing,
    apply_tempo_curve,
    euclidean,
    hemiola,
    polymeter,
    polyrhythm,
    rubato_curve,
    swing_offset,
    swing_ratio_for_tempo,
    syncopation_index,
    timeline_ticks,
)
from hardware_pulse.music.theory.voice_leading import (
    STYLE_WEIGHTS,
    parallel_perfect_pairs,
    score_voice_leading,
)
from hardware_pulse.music.theory.voicings import (
    close_position,
    drop2,
    drop3,
    guide_tones,
    open_spread,
    power,
    quartal,
    rootless,
    shell,
    upper_structure,
)

C_MAJOR = SCALE_FORMULAS["major"]

# ----------------------------------------------------------------------------- scales


@pytest.mark.parametrize("name", tuple(MODE_OF))
def test_every_mode_is_the_rotation_of_its_parent(name):
    parent, number = MODE_OF[name]
    assert rotate_formula(SCALE_FORMULAS[parent], number) == SCALE_FORMULAS[name]
    assert mode("D", name).intervals == SCALE_FORMULAS[name]


def test_altered_and_bebop_scales_have_expected_content():
    assert build_scale("G", "altered").pitch_classes == (7, 8, 10, 11, 1, 3, 5)
    bebop = build_scale("C", "bebop_dominant")
    assert len(bebop.notes) == 8 and {10, 11} <= set(bebop.pitch_classes)
    # spelled with one letter per degree for heptatonic exotic scales
    assert len({n.letter for n in build_scale("E", "phrygian_dominant").notes}) == 7


# ----------------------------------------------------------------------------- voicings


def test_drop_voicings_and_rootless_forms():
    cmaj7 = build_chord("C", "maj7")
    assert close_position(cmaj7, 60) == (60, 64, 67, 71)
    assert drop2(cmaj7, 72) == (55, 60, 64, 71)
    assert drop3(cmaj7, 72) == (52, 60, 67, 71)
    dm9 = build_chord("D", "m7", extensions=(9,))
    assert rootless(dm9, 50, "A") == (53, 57, 60, 64)  # F A C E
    g13 = build_chord("G", "dominant7", extensions=(9, 13))
    assert rootless(g13, 50, "B") == (53, 57, 59, 64)  # F A B E: 13th replaces 5th
    assert set(guide_tones(g13)) == {11, 5}
    assert 7 not in {p % 12 for p in rootless(g13, 50, "A")}  # no root


def test_shell_quartal_power_spread_upper_structure():
    g7 = build_chord("G", "dominant7")
    assert shell(g7, 43) == (43, 47, 53)
    assert shell(g7, 43, seventh_below=True) == (43, 53, 59)
    q = quartal(C_MAJOR, 62, 4)
    assert all(5 <= b - a <= 6 for a, b in zip(q, q[1:]))
    assert power(40) == (40, 47, 52)
    spread = open_spread(build_chord("D", "m7"), 38)
    assert spread[0] % 12 == 2 and spread[1] - spread[0] == 7
    us = upper_structure(43, "II")  # A major over G7: 9, #11, 13
    assert {p % 12 for p in us} == {11, 5, 9, 1, 4}


# ----------------------------------------------------------------------------- harmony


def test_diatonic_sevenths_and_cadences():
    q = [c.quality for c in diatonic_chords(0, "major", sevenths=True)]
    assert q == ["maj7", "m7", "m7", "maj7", "dominant7", "m7", "half_diminished7"]
    for kind in CADENCES:
        chords = cadence(kind, 2, minor=kind in ("phrygian_half", "picardy"))
        assert chords and all(isinstance(c, ChordSymbol) for c in chords)
        for c in chords:
            c.structure()
    assert [c.root for c in cadence("authentic", 0)][-2:] == [7, 0]
    assert cadence("deceptive", 0)[-1].root == 9
    assert cadence("phrygian_half", 9, minor=True)[0].bass == 5  # iv6: F in bass in A minor
    assert degrees_to_chords(9, "natural_minor", (5,))[0].quality == "major"  # raised leading tone


@pytest.mark.parametrize("name", tuple(MODAL_CHARACTERISTIC))
def test_modal_progressions_feature_the_characteristic_degree(name):
    rng = random.Random(3)
    tonic = 2
    char = (tonic + MODAL_CHARACTERISTIC[name]) % 12
    prog = modal_progression(tonic, name, rng, 8)
    assert prog[0].root == tonic
    colour = [c for c in prog[1::2]]
    if name != "locrian":
        assert all(char in c.pitch_classes for c in colour)


def test_chromatic_chords():
    n6 = neapolitan(0)
    assert n6.root == 1 and n6.bass == 5
    assert set(augmented_sixth(0, "german")) == {8, 0, 3, 6}
    assert set(augmented_sixth(0, "french")) == {8, 0, 2, 6}
    assert set(augmented_sixth(0, "italian")) == {8, 0, 6}
    c = ChordSymbol(0, "major")
    assert neo_riemannian(c, "P").quality == "minor"
    assert neo_riemannian(c, "R").root == 9 and neo_riemannian(c, "L").root == 4
    for m in chromatic_mediants(0):
        assert len(c.pitch_classes & m.pitch_classes) == 1
    assert 0 in common_tone_diminished(0).pitch_classes
    assert modal_mixture(0, "bVI").root == 8


def test_reharmonizer_respects_preconditions():
    rng = random.Random(5)
    base = degrees_to_chords(0, "major", (1, 6, 2, 5, 1), sevenths=True)
    rh = Reharmonizer(rng)
    out = rh.tritone_substitution(base, 1.0)
    # only the V7 that resolves down a fifth is substituted
    assert out[3].root == 1 and out[3].function == "subV"
    dim_target = [ChordSymbol(0, "major"), ChordSymbol(11, "diminished")]
    assert rh.secondary_dominants(dim_target, 1.0)[0].root == 0  # no V/vii°
    passing = rh.passing_diminished([ChordSymbol(0, "major"), ChordSymbol(2, "minor")], 1.0)
    assert [c.root for c in passing] == [0, 1, 2]


@pytest.mark.parametrize("kind", MODULATIONS)
@pytest.mark.parametrize("target", (2, 5, 7, 9, 3))
def test_modulation_plans_cadence_in_the_target(kind, target):
    plan = modulation_plan(0, target, kind)
    assert plan[-1].root == target
    if kind != "truck":
        assert plan[-2].root == (target + 7) % 12 and plan[-2].quality == "dominant7"


# ----------------------------------------------------------------------------- melody


def test_scale_steps_and_degree_distance():
    assert scale_step(64, 1, C_MAJOR) == 65 and scale_step(60, -1, C_MAJOR) == 59
    assert degree_distance(60, 67, C_MAJOR) == 4
    assert degree_distance(67, 60, C_MAJOR) == -4


def test_motif_developments_preserve_identity_properties():
    rng = random.Random(1)
    m = [Tone(60, 0, 480), Tone(62, 480, 480), Tone(64, 960, 960), Tone(67, 1920, 480)]
    for op in DEVELOPMENTS:
        out = develop(m, op, C_MAJOR, rng)
        assert out and all(0 <= t.pitch <= 127 for t in out)
    seq = develop(m, "sequence", C_MAJOR, rng, steps=2)
    assert [t.start for t in seq] == [t.start for t in m]
    inv = develop(m, "inversion", C_MAJOR, rng)
    assert [degree_distance(60, t.pitch, C_MAJOR) for t in inv] == [0, -1, -2, -4]
    aug = develop(m, "augmentation", C_MAJOR, rng)
    assert aug[-1].start == 3840 and aug[0].duration == 960
    ret = develop(m, "retrograde", C_MAJOR, rng)
    assert [t.pitch for t in ret] == [67, 64, 62, 60]


@pytest.mark.parametrize("kind", ORNAMENTS)
def test_ornaments_are_real_notes_inside_the_span(kind):
    t = Tone(64, 960, 960)
    out = ornament(t, kind, C_MAJOR)
    assert len(out) > 1
    assert out[0].start == 960
    assert max(o.start + o.duration for o in out) <= 960 + 960
    assert out[-1].pitch == 64
    assert any(o.label.startswith("ornament:") for o in out)


def test_short_notes_are_not_ornamented():
    assert ornament(Tone(64, 0, 120), "trill", C_MAJOR) == [Tone(64, 0, 120)]


def test_non_chord_tone_taxonomy():
    chord = {0, 4, 7}
    assert classify_non_chord_tone(60, 62, 64, chord) == "passing"
    assert classify_non_chord_tone(64, 65, 64, chord) == "neighbor"
    assert classify_non_chord_tone(65, 65, 64, chord, held_from_prev=True) == "suspension"
    assert classify_non_chord_tone(67, 69, 67, chord) == "neighbor"
    assert classify_non_chord_tone(60, 65, 64, chord, accented=True) == "appoggiatura"
    assert classify_non_chord_tone(62, 64, 60, chord) == "chord"


def test_contours_and_phrase_plans():
    assert classify_contour(contour_targets("arch", 7, 70, 12)) == "arch"
    assert classify_contour(contour_targets("descending", 5, 70, 12)) == "descending"
    for kind in PHRASE_KINDS:
        plan = phrase_plan(kind, 8)
        assert plan.bars == 8 and plan.cadences
    assert phrase_plan("period").cadences == ((0, "half"), (1, "authentic"))
    assert leap_recovery_ratio([60, 67, 65, 64]) == 1.0


# ----------------------------------------------------------------------------- counterpoint

FUX_CF = [62, 65, 64, 62, 67, 65, 69, 67, 65, 64, 62]


@pytest.mark.parametrize("above", (True, False))
def test_first_species_follows_fux_rules(above):
    low, high = (62, 81) if above else (43, 62)
    cp = first_species(FUX_CF, C_MAJOR, above=above, low=low, high=high, rng=random.Random(2))
    assert len(cp) == len(FUX_CF)
    assert all(consonance_by_midi(a, b) for a, b in zip(cp, FUX_CF))
    assert abs(cp[0] - FUX_CF[0]) % 12 in ((0, 7) if above else (0,))
    assert abs(cp[-1] - FUX_CF[-1]) % 12 == 0 or (above and abs(cp[-1] - FUX_CF[-1]) % 12 == 7)
    assert parallel_perfect_pairs_line(cp, FUX_CF) == 0


def parallel_perfect_pairs_line(a, b):
    return sum(
        parallel_perfect_pairs((x0, y0), (x1, y1))
        for (x0, y0), (x1, y1) in zip(zip(a, b), zip(a[1:], b[1:]))
    )


def test_pop_style_may_move_in_parallel_but_chorale_may_not():
    assert CHORALE.forbid_parallel_perfects and not POP.forbid_parallel_perfects


def test_second_species_and_imitation():
    pairs = second_species(FUX_CF, C_MAJOR, low=62, high=81)
    assert len(pairs) == len(FUX_CF)
    for (strong, weak), cf in zip(pairs, FUX_CF):
        assert consonance_by_midi(strong, cf)
        assert consonance_by_midi(weak, cf) or abs(weak - strong) <= 2
    lead = [(60, 0, 480), (64, 480, 480)]
    assert imitation(lead, 4, 960, C_MAJOR) == [(67, 960, 480), (71, 1440, 480)]


def test_counter_melody_moves_when_melody_holds():
    melody = [(72, 0, 1920), (74, 1920, 480), (76, 2400, 480)]
    out = counter_melody(
        melody, lambda t: {0, 4, 7}, C_MAJOR, low=55, high=70, rng=random.Random(1)
    )
    assert sum(1 for _, s, _ in out if 0 < s < 1920) >= 2  # fills the held note
    assert all(p < 72 for p, _, _ in out)


# ----------------------------------------------------------------------------- rhythm & timing


def test_timelines_and_euclidean():
    assert TIMELINES["son_clave_3_2"] == (16, (0, 3, 6, 10, 12))
    assert TIMELINES["tresillo"] == (8, (0, 3, 6))
    assert len(euclidean(5, 16)) == 5 and len(euclidean(3, 8)) == 3
    # E(3,8) is the tresillo up to rotation
    rot = euclidean(3, 8)
    assert any(tuple(sorted((x + r) % 8 for x in rot)) == (0, 3, 6) for r in range(8))
    assert timeline_ticks("tresillo", 3840) == [0, 720, 1440, 1920, 2640, 3360]


def test_polyrhythm_polymeter_hemiola():
    threes, twos = polyrhythm(3, 2, 1920)
    assert threes == [0, 640, 1280] and twos == [0, 960]
    a, b = polymeter(3, 4, 240, 12)
    assert a == [0, 720, 1440, 2160] and b == [0, 960, 1920]
    assert hemiola(2880) == [0, 1920, 3840]


def test_syncopation_index_orders_rhythms():
    straight = [0, 960, 1920, 2880]
    tresillo = timeline_ticks("tresillo", 3840)
    assert syncopation_index(tresillo, 3840, (1, 1, 1, 1), 960, 240) > syncopation_index(
        straight, 3840, (1, 1, 1, 1), 960, 240
    )


def test_swing_and_feel():
    assert swing_ratio_for_tempo(80) > swing_ratio_for_tempo(240) >= 1.1
    assert (
        swing_offset(2.0) == 640 and apply_swing(480, 2.0) == 640 and apply_swing(960, 2.0) == 960
    )
    assert FEELS["jazz_laid_back"].offsets["melody"] > 0


def test_rubato_preserves_total_duration():
    curve = rubato_curve(8)
    assert abs(sum(curve) / len(curve) - 1.0) < 1e-9
    mapped = apply_tempo_curve([0, 7680], curve)
    assert mapped[0] == 0 and abs(mapped[1] - 7680) < 120


# ----------------------------------------------------------------------------- expression


def test_dynamics_and_articulations():
    assert hairpin("p", "f", 5)[0] < hairpin("p", "f", 5)[-1]
    assert nearest_dynamic(82) == "mf"
    arch = phrase_dynamics(9, 80)
    assert max(arch) == arch[max(range(9), key=lambda i: arch[i])] and arch[-1] < max(arch)
    d, v = articulate(480, 80, "staccato")
    assert d == 240 and v > 80
    d, _ = articulate(480, 80, "legato", gap_to_next=480)
    assert d == 500
    assert set(ARTICULATIONS) >= {"legato", "staccato", "marcato", "ghost", "tenuto"}


# ----------------------------------------------------------------------------- forms & analysis


def test_form_catalog():
    assert FORMS["aaba_32"].bars == 32 and FORMS["blues_12"].bars == 12
    assert FORMS["sonata"].labels()[0] == "exposition_p"
    assert all(len(v) == 12 for v in BLUES_12.values())
    assert degree_root("IV", 7) == 0


def test_key_finding_and_chord_recognition():
    c = [(60, 4), (62, 1), (64, 2), (65, 1), (67, 3), (69, 1), (71, 1), (72, 2)]
    assert estimate_key(c)[:2] == (0, "major")
    a = [(57, 4), (59, 1), (60, 2), (62, 1), (64, 3), (65, 1), (68, 1)]
    assert estimate_key(a)[:2] == (9, "minor")
    assert recognize_chord({7, 11, 2, 5}, bass=7)[:2] == (7, "dominant7")
    assert recognize_chord({0, 7})[:2] == (0, "power")


def test_voice_leading_style_presets_penalize_parallels_only_where_forbidden():
    prev, cur = (48, 55, 64), (50, 57, 65)  # C–G fifth moves to D–A: parallel fifths
    assert parallel_perfect_pairs(prev, cur) == 1
    chorale = score_voice_leading(prev, cur, weights=STYLE_WEIGHTS["chorale"]).total
    power_c = score_voice_leading(prev, cur, weights=STYLE_WEIGHTS["power_chords"]).total
    assert chorale > power_c
