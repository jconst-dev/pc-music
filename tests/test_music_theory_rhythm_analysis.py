from fractions import Fraction

import pytest

from hardware_pulse.music.theory import (
    AnalysisWeights,
    Beat,
    Duration,
    KeyContext,
    MetricAccent,
    Note,
    RhythmicEvent,
    RhythmicPattern,
    Swing,
    TimeSignature,
    Tuplet,
    analyze_chord,
    analyze_scale_membership,
    build_chord,
    chord_compatibility,
    dissonant_pitch_pairs,
    evaluate_transition,
    structural_complexity,
)


@pytest.mark.parametrize(
    ("signature", "kind", "beats"),
    [
        ((2, 4), "simple", Fraction(2)),
        ((3, 4), "simple", Fraction(3)),
        ((4, 4), "simple", Fraction(4)),
        ((6, 8), "compound", Fraction(3)),
        ((9, 8), "compound", Fraction(9, 2)),
        ((12, 8), "compound", Fraction(6)),
        ((5, 4), "asymmetric", Fraction(5)),
        ((7, 8), "asymmetric", Fraction(7, 2)),
    ],
)
def test_meter_examples_preserve_quarter_note_beat_convention(signature, kind, beats) -> None:
    meter = TimeSignature(*signature)
    assert meter.kind.value == kind
    assert meter.measure_beats == beats


def test_asymmetric_grouping_accent_swing_tuplet_and_syncopation() -> None:
    meter = TimeSignature(7, 8, grouping=(2, 2, 3))
    assert meter.accent_at(Beat(0)) == MetricAccent.STRONG
    assert meter.accent_at(Fraction(1)) == MetricAccent.MEDIUM
    assert meter.accent_at(Fraction(1, 2)) == MetricAccent.WEAK
    assert Swing(Fraction(2, 3)).offset_second_subdivision(Duration(1)).position == Fraction(2, 3)
    assert Tuplet(3, 2).duration(Duration(Fraction(1, 2))).beats == Fraction(1, 3)

    four_four = TimeSignature(4, 4)
    pattern = RhythmicPattern(
        four_four,
        (RhythmicEvent(Beat(Fraction(1, 2)), Duration(Fraction(1, 2))),),
    )
    assert pattern.syncopated_events == pattern.events
    with pytest.raises(ValueError, match="ultrapassa"):
        RhythmicPattern(four_four, (RhythmicEvent(Beat(3), Duration(2)),))


def test_rhythm_contracts_reject_inexact_or_boolean_fraction_inputs() -> None:
    with pytest.raises(ValueError, match="exato"):
        Beat(0.5)
    with pytest.raises(ValueError, match="exato"):
        Duration(True)


def test_scale_harmony_objective_counts_and_explainable_heuristic_are_separate() -> None:
    key = KeyContext(Note.parse("D"), "major")
    first = analyze_chord(build_chord("D", "maj7"), key)
    second = analyze_chord(build_chord("A", "dominant7"), key)
    membership = analyze_scale_membership(
        (Note.parse("D"), Note.parse("F#"), Note.parse("F")), key.scale
    )
    compatibility = chord_compatibility(second.chord, key.scale)
    evaluation = evaluate_transition(
        first,
        second,
        previous_voicing=(50, 57, 62, 66),
        current_voicing=(45, 57, 64, 67),
    )

    assert len(membership.member_notes) == 2
    assert membership.outside_notes == (Note.parse("F"),)
    assert compatibility.coverage == 1.0
    assert evaluation.tension_heuristic == pytest.approx(1 - evaluation.stability_heuristic)
    assert evaluation.contributions
    assert "não mede percepção humana" in evaluation.disclaimer
    assert dissonant_pitch_pairs((60, 66)) == ((60, 66),)
    assert structural_complexity((first.chord, second.chord)).chord_count == 2
    with pytest.raises(ValueError):
        AnalysisWeights(common_tone=-1)
