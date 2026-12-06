import pytest

from hardware_pulse.music.theory import (
    CadenceType,
    HarmonicFunction,
    KeyContext,
    Note,
    add_chord,
    analyze_chord,
    borrowed_chords,
    build_chord,
    dominant_tendency_resolutions,
    harmonic_minor,
    harmonize_scale,
    identify_cadence,
    natural_minor,
    secondary_dominant,
    tritone_substitute,
)


@pytest.mark.parametrize(
    ("quality", "expected"),
    [
        ("major", (0, 4, 7)),
        ("minor", (0, 3, 7)),
        ("diminished", (0, 3, 6)),
        ("augmented", (0, 4, 8)),
        ("maj7", (0, 4, 7, 11)),
        ("dominant7", (0, 4, 7, 10)),
        ("m7", (0, 3, 7, 10)),
        ("mMaj7", (0, 3, 7, 11)),
        ("half_diminished7", (0, 3, 6, 10)),
        ("diminished7", (0, 3, 6, 9)),
        ("augmented7", (0, 4, 8, 10)),
        ("sus2", (0, 2, 7)),
        ("sus4", (0, 5, 7)),
    ],
)
def test_chord_quality_formulas_are_algorithmic(quality: str, expected: tuple[int, ...]) -> None:
    chord = build_chord("C", quality)
    assert chord.interval_classes == expected


def test_extensions_add9_alterations_omissions_and_suspensions_are_distinct() -> None:
    add9_chord = add_chord("C", "major", 9)
    ninth_chord = build_chord("C", "maj7", extensions=(9,))
    thirteenth = build_chord("G", "dominant7", extensions=(13,))
    altered = build_chord("C", "dominant7", alterations=("b9", "#9", "#11", "b13"))

    assert add9_chord.interval_classes == (0, 2, 4, 7)
    assert ninth_chord.interval_classes == (0, 2, 4, 7, 11)
    assert set(thirteenth.interval_classes) == {0, 2, 4, 5, 7, 9, 10}
    assert {0, 1, 3, 4, 6, 8, 10} <= set(altered.interval_classes)
    assert build_chord("C", "major", omissions=(5,)).interval_classes == (0, 4)
    with pytest.raises(ValueError, match="quinta"):
        build_chord("C", "dominant7", alterations=("b5", "#5"))
    with pytest.raises(ValueError, match="omissão"):
        build_chord("C", "major", omissions=(13,))


def test_chord_inversions_slash_bass_doubling_and_midi_validation() -> None:
    triad = build_chord("C", "major")
    root_position = triad.realize(60)
    first_inversion = triad.realize(60, inversion=1)
    slash_chord = build_chord("C", "major", bass="E").realize(60)
    doubled = triad.realize(60, doublings=("1",))
    extended = build_chord("C", "maj7", extensions=(9,))

    assert {pitch % 12 for pitch in root_position.pitches} == {0, 4, 7}
    assert first_inversion.pitches[0] % 12 == 4
    assert slash_chord.pitches[0] % 12 == 4
    assert len(doubled.pitches) == 4
    with pytest.raises(ValueError, match="fundamental"):
        triad.realize(61)
    with pytest.raises(ValueError, match="MIDI"):
        extended.realize(120)


def test_transposed_chord_keeps_its_interval_structure_and_spelling() -> None:
    c_major_ninth = build_chord("C", "maj7", extensions=(9,))
    f_sharp_major_ninth = c_major_ninth.transpose(6)

    assert f_sharp_major_ninth.root.name == "F#"
    assert f_sharp_major_ninth.interval_classes == c_major_ninth.interval_classes
    assert tuple(tone.spelling.name for tone in f_sharp_major_ninth.tones) == (
        "F#",
        "A#",
        "C#",
        "E#",
        "G#",
    )


def test_diatonic_harmonization_and_roman_analysis_in_major_and_minor() -> None:
    c_major = KeyContext(Note.parse("C"), "major")
    major_triads = harmonize_scale(c_major.scale)
    major_sevenths = harmonize_scale(c_major.scale, voices=4)
    minor_natural = harmonize_scale(natural_minor("A"))
    minor_harmonic = harmonize_scale(harmonic_minor("A"))

    assert tuple(chord.interval_classes for chord in major_triads) == (
        (0, 4, 7),
        (0, 3, 7),
        (0, 3, 7),
        (0, 4, 7),
        (0, 4, 7),
        (0, 3, 7),
        (0, 3, 6),
    )
    assert major_sevenths[1].interval_classes == (0, 3, 7, 10)
    assert analyze_chord(major_triads[0], c_major).roman_numeral == "I"
    assert analyze_chord(major_triads[1], c_major).function == HarmonicFunction.PREDOMINANT
    assert analyze_chord(major_triads[4], c_major).function == HarmonicFunction.DOMINANT
    assert minor_natural[4].interval_classes == (0, 3, 7)
    assert minor_harmonic[4].interval_classes == (0, 4, 7)


def test_secondary_dominant_modal_borrowing_and_tritone_substitution() -> None:
    c_major = KeyContext(Note.parse("C"), "major")
    applied = secondary_dominant(c_major, 2)
    substitute = tritone_substitute(applied)
    borrowed = borrowed_chords(c_major)

    assert applied.root.name == "A"
    assert substitute.root.name == "Eb"
    assert any(
        chord.chord.root.name == "F" and chord.chord.interval_classes == (0, 3, 7)
        for chord in borrowed
    )
    with pytest.raises(ValueError, match="dominante"):
        tritone_substitute(build_chord("C", "major"))

    d_major = KeyContext(Note.parse("D"), "major")
    dominant = build_chord("A", "dominant7")
    resolutions = dominant_tendency_resolutions(dominant, d_major)
    assert {(item.source_pitch_class, item.target_pitch_class) for item in resolutions} == {
        (1, 2),
        (7, 6),
    }


def test_cadence_candidates_distinguish_local_resolution_from_formal_closure() -> None:
    key = KeyContext(Note.parse("C"), "major")
    ii = analyze_chord(build_chord("D", "minor"), key)
    v7 = analyze_chord(build_chord("G", "dominant7"), key)
    tonic = analyze_chord(build_chord("C", "maj7"), key)
    vi = analyze_chord(build_chord("A", "minor"), key)

    two_chord = identify_cadence((v7, tonic))
    authentic = identify_cadence((ii, v7, tonic), phrase_end=True)
    deceptive = identify_cadence((ii, v7, vi), phrase_end=True)

    assert two_chord.kind == CadenceType.AUTHENTIC
    assert two_chord.local_resolution and not two_chord.context_sufficient
    assert authentic.kind == CadenceType.II_V_I and authentic.context_sufficient
    assert deceptive.kind == CadenceType.DECEPTIVE

    different_key = analyze_chord(build_chord("D", "major"), KeyContext(Note.parse("D"), "major"))
    mixed_context = identify_cadence((v7, different_key, tonic), phrase_end=True)
    assert mixed_context.kind is None
    assert not mixed_context.local_resolution and not mixed_context.context_sufficient


def test_modal_function_is_contextual_and_minor_cadence_variants_are_supported() -> None:
    dorian = KeyContext(Note.parse("D"), "dorian")
    modal_chord = analyze_chord(build_chord("D", "minor"), dorian)
    minor_key = KeyContext(Note.parse("A"), "natural_minor")
    ii = analyze_chord(build_chord("B", "half_diminished7"), minor_key)
    v = analyze_chord(build_chord("E", "dominant7"), minor_key)
    tonic = analyze_chord(build_chord("A", "minor"), minor_key)
    plagal = analyze_chord(build_chord("D", "minor"), minor_key)

    assert modal_chord.function == HarmonicFunction.AMBIGUOUS
    assert identify_cadence((ii, v, tonic), phrase_end=True).kind == CadenceType.II_V_I
    assert identify_cadence((plagal, tonic), phrase_end=True).kind == CadenceType.PLAGAL
