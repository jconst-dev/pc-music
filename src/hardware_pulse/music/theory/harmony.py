"""Diatonic chord analysis and context-sensitive functional possibilities."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from hardware_pulse.music.theory.chords import (
    ChordStructure,
    build_chord,
    build_diatonic_chord,
)
from hardware_pulse.music.theory.intervals import Interval, transpose_by_interval
from hardware_pulse.music.theory.keys import KeyContext
from hardware_pulse.music.theory.notes import Note
from hardware_pulse.music.theory.scales import Scale


class HarmonicFunction(str, Enum):
    TONIC = "tonic"
    PREDOMINANT = "predominant"
    DOMINANT = "dominant"
    PROLONGATION = "prolongation"
    AMBIGUOUS = "ambiguous_or_contextual"


@dataclass(frozen=True, slots=True)
class ChordAnalysis:
    chord: ChordStructure
    key: KeyContext
    degree: int | None
    roman_numeral: str
    function: HarmonicFunction
    explanation: str


@dataclass(frozen=True, slots=True)
class FunctionalPossibility:
    source_function: HarmonicFunction
    destination_degrees: tuple[int, ...]
    explanation: str


@dataclass(frozen=True, slots=True)
class TendencyResolution:
    source_pitch_class: int
    target_pitch_class: int
    explanation: str


def harmonize_scale(scale: Scale, *, voices: int = 3) -> tuple[ChordStructure, ...]:
    """Return tertian chords by degree for a heptatonic scale."""
    if not scale.is_heptatonic:
        raise ValueError("Harmonização por terças exige escala heptatônica.")
    return tuple(build_diatonic_chord(scale, degree, voices=voices) for degree in range(1, 8))


def _quality_for_roman(chord: ChordStructure) -> str:
    intervals = set(chord.interval_classes)
    if {0, 3, 7, 11} <= intervals:
        return "mMaj7"
    if {0, 4, 8, 10} <= intervals:
        return "augmented7"
    if {0, 4, 11} <= intervals:
        return "maj7"
    if {0, 4, 10} <= intervals:
        return "dominant7"
    if {0, 3, 10} <= intervals:
        return "m7"
    if {0, 3, 6, 10} <= intervals:
        return "half_diminished7"
    if {0, 3, 6, 9} <= intervals:
        return "diminished7"
    if {0, 4, 8} <= intervals:
        return "augmented"
    if {0, 3, 6} <= intervals:
        return "diminished"
    if {0, 3, 7} <= intervals:
        return "minor"
    if {0, 2, 7} <= intervals:
        return "sus2"
    if {0, 5, 7} <= intervals:
        return "sus4"
    return "major"


_ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII")


def analyze_chord(chord: ChordStructure, key: KeyContext) -> ChordAnalysis:
    scale = key.scale
    degree = next(
        (
            index + 1
            for index, note in enumerate(scale.notes)
            if note.pitch_class == chord.root.pitch_class
        ),
        None,
    )
    quality = _quality_for_roman(chord)
    if degree is None:
        numeral = "chromatic"
        function = HarmonicFunction.AMBIGUOUS
        explanation = "A fundamental não pertence à coleção da tonalidade informada."
        return ChordAnalysis(chord, key, degree, numeral, function, explanation)

    numeral_root = _ROMAN[degree - 1]
    scale_spelling = scale.notes[degree - 1]
    if scale_spelling.letter != chord.root.letter:
        chromatic_difference = (chord.root.pitch_class - scale_spelling.pitch_class + 6) % 12 - 6
        accidental = "#" if chromatic_difference > 0 else "b" if chromatic_difference < 0 else ""
        numeral_root = accidental + numeral_root
    if quality in {"minor", "m7", "mMaj7"}:
        numeral_root = numeral_root.lower()
    elif quality in {"diminished", "half_diminished7", "diminished7"}:
        numeral_root = numeral_root.lower()
    suffix = {
        "maj7": "maj7",
        "dominant7": "7",
        "m7": "7",
        "half_diminished7": "ø7",
        "diminished7": "°7",
        "diminished": "°",
        "augmented": "+",
        "augmented7": "+7",
        "mMaj7": "Maj7",
        "minor": "",
        "major": "",
        "sus2": "sus2",
        "sus4": "sus4",
    }[quality]
    numeral = numeral_root + suffix

    tonal_context = key.mode_name in {"major", "natural_minor", "harmonic_minor", "melodic_minor"}
    if not tonal_context:
        function = HarmonicFunction.AMBIGUOUS
        explanation = f"{key.mode_name} é contexto modal; função tonal não presumida."
        return ChordAnalysis(chord, key, degree, numeral, function, explanation)

    minor_context = key.mode_name in {"natural_minor", "harmonic_minor", "melodic_minor"}
    if minor_context:
        if degree in {1, 3, 6}:
            function = HarmonicFunction.TONIC
        elif degree in {2, 4}:
            function = HarmonicFunction.PREDOMINANT
        elif degree == 5 and quality in {"major", "dominant7", "maj7"}:
            function = HarmonicFunction.DOMINANT
        elif degree == 7 and quality in {"diminished", "diminished7", "half_diminished7"}:
            function = HarmonicFunction.DOMINANT
        elif degree == 7:
            function = HarmonicFunction.AMBIGUOUS
        else:
            function = HarmonicFunction.PROLONGATION
    else:
        if degree in {1, 6}:
            function = HarmonicFunction.TONIC
        elif degree in {2, 4}:
            function = HarmonicFunction.PREDOMINANT
        elif degree == 5:
            function = HarmonicFunction.DOMINANT
        elif degree == 7 and quality in {"diminished", "diminished7", "half_diminished7"}:
            function = HarmonicFunction.DOMINANT
        elif degree == 3:
            function = HarmonicFunction.PROLONGATION
        else:
            function = HarmonicFunction.AMBIGUOUS
    explanation = (
        f"Grau {degree} em {key.tonic.name} {key.mode_name}; função introdutória "
        f"{function.value}, sujeita ao encadeamento e ao estilo."
    )
    return ChordAnalysis(chord, key, degree, numeral, function, explanation)


def functional_possibilities(function: HarmonicFunction) -> FunctionalPossibility:
    """Describe common-practice next-function options without selecting one."""
    options = {
        HarmonicFunction.TONIC: (
            HarmonicFunction.PREDOMINANT,
            HarmonicFunction.DOMINANT,
            HarmonicFunction.TONIC,
        ),
        HarmonicFunction.PREDOMINANT: (HarmonicFunction.DOMINANT,),
        HarmonicFunction.DOMINANT: (HarmonicFunction.TONIC,),
        HarmonicFunction.PROLONGATION: (
            HarmonicFunction.TONIC,
            HarmonicFunction.PREDOMINANT,
            HarmonicFunction.DOMINANT,
        ),
        HarmonicFunction.AMBIGUOUS: tuple(HarmonicFunction),
    }
    degrees = {
        HarmonicFunction.TONIC: (1, 3, 6),
        HarmonicFunction.PREDOMINANT: (2, 4),
        HarmonicFunction.DOMINANT: (5, 7),
    }
    destinations = tuple(
        dict.fromkeys(degree for target in options[function] for degree in degrees.get(target, ()))
    )
    return FunctionalPossibility(
        function,
        destinations,
        "Possibilidades comuns de harmonia tonal; não são regra universal nem decisão automática.",
    )


def secondary_dominant(
    key: KeyContext, target_degree: int, *, seventh: bool = True
) -> ChordStructure:
    if (
        isinstance(target_degree, bool)
        or not isinstance(target_degree, int)
        or not 1 <= target_degree <= 7
    ):
        raise ValueError("target_degree deve estar entre 1 e 7.")
    target = key.scale.notes[target_degree - 1]
    target_in_register = Note(target.letter, target.accidental, 4)
    dominant_root_with_octave = transpose_by_interval(target_in_register, Interval(4, "P", -1))
    dominant_root = Note(dominant_root_with_octave.letter, dominant_root_with_octave.accidental)
    return build_chord(dominant_root, "dominant7" if seventh else "major")


def tritone_substitute(chord: ChordStructure) -> ChordStructure:
    if chord.quality not in {"dominant7", "augmented7"}:
        raise ValueError("Substituição por trítono requer acorde de sétima dominante.")
    root_in_register = Note(chord.root.letter, chord.root.accidental, 4)
    substitute_root_with_octave = transpose_by_interval(root_in_register, Interval(5, "d"))
    substitute_root = Note(
        substitute_root_with_octave.letter,
        substitute_root_with_octave.accidental,
    )
    return build_chord(substitute_root, "dominant7")


def dominant_tendency_resolutions(
    chord: ChordStructure,
    key: KeyContext,
) -> tuple[TendencyResolution, ...]:
    """Return common-practice leading-tone and chordal-seventh destinations."""
    if key.mode_name not in {"major", "natural_minor", "harmonic_minor", "melodic_minor"}:
        return ()
    if analyze_chord(chord, key).function != HarmonicFunction.DOMINANT:
        return ()
    scale = key.scale
    resolutions: list[TendencyResolution] = []
    leading_tone = scale.notes[6].pitch_class
    if leading_tone in chord.pitch_classes:
        resolutions.append(
            TendencyResolution(
                leading_tone,
                scale.notes[0].pitch_class,
                "A sensível tende à tônica em uma resolução tonal comum.",
            )
        )
    chordal_seventh = next((tone for tone in chord.tones if tone.degree == 7), None)
    if chordal_seventh is not None:
        seventh_pc = chordal_seventh.spelling.pitch_class
        if seventh_pc in chord.pitch_classes and seventh_pc != leading_tone:
            resolutions.append(
                TendencyResolution(
                    seventh_pc,
                    scale.notes[2].pitch_class,
                    "A sétima do dominante pode descer por grau conjunto à terça da tônica.",
                )
            )
    return tuple(resolutions)


def borrowed_chords(key: KeyContext, *, voices: int = 3) -> tuple[ChordAnalysis, ...]:
    """Return parallel major/minor tertian chords whose tones are not diatonic here."""
    if key.mode_name not in {"major", "natural_minor"}:
        raise ValueError(
            "Empréstimos básicos são comparados entre tonalidades paralelas maior/menor."
        )
    parallel = key.parallel()
    current_pitch_sets = {
        chord.pitch_classes for chord in harmonize_scale(key.scale, voices=voices)
    }
    candidates = harmonize_scale(parallel.scale, voices=voices)
    return tuple(
        analyze_chord(chord, key)
        for chord in candidates
        if chord.pitch_classes not in current_pitch_sets
    )
