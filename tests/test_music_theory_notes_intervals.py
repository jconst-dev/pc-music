import math

import pytest

from hardware_pulse.music.theory import (
    Interval,
    Note,
    interval_between,
    midi_to_frequency,
    note_from_midi,
    transpose_by_interval,
)


def test_all_midi_notes_round_trip_with_both_conventional_spellings() -> None:
    for midi in range(128):
        assert note_from_midi(midi).midi == midi
        assert note_from_midi(midi, prefer_flats=True).midi == midi


def test_a4_and_equal_temperament_frequency_reference() -> None:
    assert Note.parse("A4").midi == 69
    assert Note.parse("A4").frequency() == 440.0
    assert midi_to_frequency(60) == pytest.approx(261.6255653005986)
    assert midi_to_frequency(69, a4_hz=442) == 442


def test_enharmonic_sound_equivalence_does_not_erase_spelling() -> None:
    c_sharp = Note.parse("C#4")
    d_flat = Note.parse("Db4")

    assert c_sharp != d_flat
    assert c_sharp.same_sound(d_flat)
    assert c_sharp.same_pitch_class(d_flat)
    assert c_sharp.name == "C#"
    assert d_flat.name == "Db"


def test_parser_supports_double_accidentals_and_rejects_more_than_two() -> None:
    assert Note.parse("F##4").midi == Note.parse("G4").midi
    assert Note.parse("C𝄫4").midi == Note.parse("Bb3").midi
    with pytest.raises(ValueError, match="duplo"):
        Note.parse("C###4")
    with pytest.raises(ValueError):
        Note.parse("H4")


@pytest.mark.parametrize("midi", range(116))
def test_octave_transposition_preserves_pitch_class_and_spelling(midi: int) -> None:
    note = note_from_midi(midi)
    transposed = note.transpose_semitones(12)
    assert transposed.midi == midi + 12
    assert transposed.pitch_class == note.pitch_class
    assert transposed.letter == note.letter
    assert transposed.accidental == note.accidental


def test_transposition_checks_input_and_midi_limits() -> None:
    with pytest.raises(ValueError):
        midi_to_frequency(128)
    with pytest.raises(ValueError):
        midi_to_frequency(60, a4_hz=math.inf)
    with pytest.raises(ValueError):
        Note.parse("C-1").transpose_semitones(-1)


def test_interval_quality_depends_on_spelling_not_only_semitones() -> None:
    diminished_fifth = interval_between(Note.parse("F#4"), Note.parse("C5"))
    augmented_fourth = interval_between(Note.parse("C4"), Note.parse("F#4"))
    diminished_second = interval_between(Note.parse("C#4"), Note.parse("Db4"))

    assert (diminished_fifth.number, diminished_fifth.quality, diminished_fifth.semitones) == (
        5,
        "d",
        6,
    )
    assert (augmented_fourth.number, augmented_fourth.quality, augmented_fourth.semitones) == (
        4,
        "A",
        6,
    )
    assert (diminished_second.number, diminished_second.quality, diminished_second.semitones) == (
        2,
        "d",
        0,
    )


def test_simple_compound_descending_inversion_and_interval_transposition() -> None:
    compound_ninth = interval_between(Note.parse("C4"), Note.parse("D5"))
    descending_minor_third = interval_between(Note.parse("C5"), Note.parse("A4"))

    assert (compound_ninth.number, compound_ninth.quality, compound_ninth.semitones) == (9, "M", 14)
    assert (descending_minor_third.direction, descending_minor_third.semitones) == (-1, 3)
    assert compound_ninth.inverted() == Interval(7, "m")
    assert transpose_by_interval(Note.parse("C4"), Interval(3, "m")) == Note.parse("Eb4")
    assert transpose_by_interval(Note.parse("D4"), Interval(4, "P", -1)) == Note.parse("A3")


def test_interval_rejects_boolean_direction() -> None:
    with pytest.raises(ValueError, match="direção"):
        Interval(3, "M", True)
