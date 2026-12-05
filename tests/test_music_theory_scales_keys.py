import pytest

from hardware_pulse.music.theory import (
    SCALE_FORMULAS,
    KeyContext,
    Note,
    build_scale,
    harmonic_minor,
    major,
    melodic_minor,
    mode,
    natural_minor,
)

TONICS = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


@pytest.mark.parametrize("tonic", TONICS)
def test_major_and_natural_minor_formulas_build_in_all_twelve_pitch_classes(tonic: str) -> None:
    assert major(tonic).intervals == SCALE_FORMULAS["major"]
    assert natural_minor(tonic).intervals == SCALE_FORMULAS["natural_minor"]
    assert len(set(major(tonic).pitch_classes)) == 7
    assert len(set(natural_minor(tonic).pitch_classes)) == 7


@pytest.mark.parametrize("scale_name", tuple(SCALE_FORMULAS))
def test_scale_transposition_preserves_interval_structure(scale_name: str) -> None:
    original = build_scale("Eb", scale_name)
    transposed = original.transpose(5)
    assert transposed.intervals == original.intervals
    assert transposed.step_pattern == original.step_pattern
    assert transposed.tonic.pitch_class == (original.tonic.pitch_class + 5) % 12


def test_f_sharp_phrygian_has_expected_spelling_and_scale_degrees() -> None:
    scale = mode("F#", "phrygian")
    assert tuple(note.name for note in scale.notes) == ("F#", "G", "A", "B", "C#", "D", "E")
    assert scale.intervals == (0, 1, 3, 5, 7, 8, 10)
    assert scale.degree(Note.parse("C#")) == 5
    assert scale.contains(Note.parse("G3"))
    assert not scale.contains(Note.parse("G#3"))


def test_scale_range_generation_returns_only_valid_midi_members() -> None:
    scale = major("Db")
    pitches = scale.notes_between(48, 72)
    assert pitches == tuple(sorted(pitches, key=lambda note: note.midi))
    assert all(48 <= note.midi <= 72 and scale.contains(note) for note in pitches)
    with pytest.raises(ValueError):
        scale.notes_between(-1, 72)


def test_minor_conventions_and_key_signature_relationships() -> None:
    assert harmonic_minor("A").intervals == (0, 2, 3, 5, 7, 8, 11)
    assert melodic_minor("A", convention="jazz").intervals == (0, 2, 3, 5, 7, 9, 11)
    assert (
        melodic_minor("A", convention="classical", ascending=False).pitch_classes
        == natural_minor("A").pitch_classes
    )

    c_major = KeyContext(Note.parse("C"), "major")
    assert c_major.relative().tonic.name == "A"
    assert c_major.parallel().mode_name == "natural_minor"
    assert c_major.key_signature is not None
    assert c_major.key_signature.accidental_count == 0
    assert KeyContext(Note.parse("F#"), "major").key_signature.accidental_count == 6
    assert c_major.circle_distance(KeyContext(Note.parse("G"), "major")) == 1
    assert c_major.circle_distance(KeyContext(Note.parse("F"), "major")) == 1


def test_key_and_non_diatonic_scale_are_distinct_context_types() -> None:
    whole_tone = build_scale("C", "whole_tone")
    assert len(whole_tone.pitch_classes) == 6
    with pytest.raises(ValueError, match="heptatônica"):
        from hardware_pulse.music.theory import build_diatonic_chord

        build_diatonic_chord(whole_tone, 1)
