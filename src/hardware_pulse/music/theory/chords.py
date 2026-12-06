"""Algorithmic chord formulas kept separate from MIDI voicing choices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from hardware_pulse.music.theory.notes import (
    LETTERS,
    NATURAL_PITCH_CLASSES,
    Note,
)
from hardware_pulse.music.theory.scales import Scale

QUALITY_FORMULAS: dict[str, tuple[tuple[int, int], ...]] = {
    "major": ((1, 0), (3, 4), (5, 7)),
    "minor": ((1, 0), (3, 3), (5, 7)),
    "diminished": ((1, 0), (3, 3), (5, 6)),
    "augmented": ((1, 0), (3, 4), (5, 8)),
    "sus2": ((1, 0), (2, 2), (5, 7)),
    "sus4": ((1, 0), (4, 5), (5, 7)),
    "maj7": ((1, 0), (3, 4), (5, 7), (7, 11)),
    "dominant7": ((1, 0), (3, 4), (5, 7), (7, 10)),
    "m7": ((1, 0), (3, 3), (5, 7), (7, 10)),
    "mMaj7": ((1, 0), (3, 3), (5, 7), (7, 11)),
    "half_diminished7": ((1, 0), (3, 3), (5, 6), (7, 10)),
    "diminished7": ((1, 0), (3, 3), (5, 6), (7, 9)),
    "augmented7": ((1, 0), (3, 4), (5, 8), (7, 10)),
}
EXTENSION_SEMITONES = {6: 9, 9: 14, 11: 17, 13: 21}
ALTERATIONS = {
    "b5": (5, 6),
    "#5": (5, 8),
    "b9": (9, 13),
    "#9": (9, 15),
    "#11": (11, 18),
    "b13": (13, 20),
}
QUALITY_ALIASES = {
    "major7": "maj7",
    "minor7": "m7",
    "minor_major7": "mMaj7",
    "m7b5": "half_diminished7",
    "dim7": "diminished7",
    "aug7": "augmented7",
    "7": "dominant7",
}


@dataclass(frozen=True, slots=True)
class ChordTone:
    degree: int
    semitones: int
    spelling: Note
    label: str

    def __post_init__(self) -> None:
        if isinstance(self.degree, bool) or not isinstance(self.degree, int) or self.degree < 1:
            raise ValueError("Grau do acorde deve ser um inteiro positivo.")
        if (
            isinstance(self.semitones, bool)
            or not isinstance(self.semitones, int)
            or self.semitones < 0
        ):
            raise ValueError("Distância da fundamental deve ser um inteiro não negativo.")
        if not isinstance(self.spelling, Note) or self.spelling.octave is not None:
            raise ValueError("Grafia abstrata do acorde deve ser Note sem oitava.")
        if not isinstance(self.label, str) or not self.label:
            raise ValueError("Rótulo do grau não pode ser vazio.")


@dataclass(frozen=True, slots=True)
class ChordVoicing:
    pitches: tuple[int, ...]
    root_pitch_class: int
    chord_pitch_classes: frozenset[int]
    bass_pitch_class: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "pitches", tuple(self.pitches))
        object.__setattr__(self, "chord_pitch_classes", frozenset(self.chord_pitch_classes))
        if (
            isinstance(self.root_pitch_class, bool)
            or not isinstance(self.root_pitch_class, int)
            or not 0 <= self.root_pitch_class < 12
            or any(
                isinstance(pitch_class, bool)
                or not isinstance(pitch_class, int)
                or not 0 <= pitch_class < 12
                for pitch_class in self.chord_pitch_classes
            )
        ):
            raise ValueError("Classes de altura do voicing devem estar entre 0 e 11.")
        if self.bass_pitch_class is not None and (
            isinstance(self.bass_pitch_class, bool)
            or not isinstance(self.bass_pitch_class, int)
            or not 0 <= self.bass_pitch_class < 12
        ):
            raise ValueError("Classe de altura do baixo deve estar entre 0 e 11.")
        if not self.pitches or any(
            isinstance(pitch, bool) or not isinstance(pitch, int) or not 0 <= pitch <= 127
            for pitch in self.pitches
        ):
            raise ValueError("Voicing deve conter notas MIDI entre 0 e 127.")
        if tuple(sorted(self.pitches)) != self.pitches:
            raise ValueError("As notas do voicing devem estar ordenadas do grave ao agudo.")
        allowed = self.chord_pitch_classes | (
            frozenset() if self.bass_pitch_class is None else frozenset((self.bass_pitch_class,))
        )
        if any(pitch % 12 not in allowed for pitch in self.pitches):
            raise ValueError("O voicing contém classe de altura que não pertence ao acorde/baixo.")


@dataclass(frozen=True, slots=True)
class ChordStructure:
    root: Note
    quality: str
    tones: tuple[ChordTone, ...]
    extensions: tuple[int, ...] = ()
    alterations: tuple[str, ...] = ()
    omissions: tuple[str, ...] = ()
    bass: Note | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "tones", tuple(self.tones))
        object.__setattr__(self, "extensions", tuple(self.extensions))
        object.__setattr__(self, "alterations", tuple(self.alterations))
        object.__setattr__(self, "omissions", tuple(self.omissions))
        if not isinstance(self.root, Note) or self.root.octave is not None:
            raise ValueError("Fundamental abstrata deve ser Note sem oitava.")
        if not isinstance(self.quality, str) or not self.quality:
            raise ValueError("Qualidade do acorde não pode ser vazia.")
        if not self.tones or any(not isinstance(tone, ChordTone) for tone in self.tones):
            raise ValueError("Estrutura de acorde deve conter ChordTone válidos.")
        if not any(
            tone.degree == 1 and tone.spelling.pitch_class == self.root.pitch_class
            for tone in self.tones
        ):
            raise ValueError("A estrutura deve preservar a fundamental como grau 1.")
        if self.bass is not None and (
            not isinstance(self.bass, Note) or self.bass.octave is not None
        ):
            raise ValueError("Baixo especificado deve ser uma grafia Note sem oitava.")

    @property
    def pitch_classes(self) -> frozenset[int]:
        return frozenset(tone.spelling.pitch_class for tone in self.tones)

    @property
    def interval_classes(self) -> tuple[int, ...]:
        return tuple(sorted({tone.semitones % 12 for tone in self.tones}))

    def transpose(self, semitones: int, *, prefer_flats: bool = False) -> ChordStructure:
        root = self.root.transpose_semitones(semitones, prefer_flats=prefer_flats)
        bass = (
            None
            if self.bass is None
            else self.bass.transpose_semitones(semitones, prefer_flats=prefer_flats)
        )
        tones = tuple(
            ChordTone(
                tone.degree,
                tone.semitones,
                _spell_chord_degree(root, tone.degree, tone.semitones),
                tone.label,
            )
            for tone in self.tones
        )
        return ChordStructure(
            root,
            self.quality,
            tones,
            self.extensions,
            self.alterations,
            self.omissions,
            bass,
        )

    def realize(
        self,
        root_midi: int,
        *,
        inversion: int = 0,
        bass_midi: int | None = None,
        doublings: Iterable[str] = (),
    ) -> ChordVoicing:
        if (
            isinstance(root_midi, bool)
            or not isinstance(root_midi, int)
            or not 0 <= root_midi <= 127
        ):
            raise ValueError("root_midi deve estar entre 0 e 127.")
        if (
            isinstance(inversion, bool)
            or not isinstance(inversion, int)
            or not 0 <= inversion < len(self.tones)
        ):
            raise ValueError("A inversão deve identificar uma nota presente no acorde.")
        pitches = [root_midi + tone.semitones for tone in self.tones]
        if root_midi % 12 != self.root.pitch_class:
            raise ValueError("root_midi deve corresponder à classe de altura da fundamental.")
        if any(pitch > 127 for pitch in pitches):
            raise ValueError("A realização do acorde ultrapassa o limite MIDI 127.")
        for _ in range(inversion):
            pitches[0] += 12
            pitches.sort()
        for label in doublings:
            matches = [tone for tone in self.tones if tone.label == label]
            if not matches:
                raise ValueError(f"Não é possível duplicar grau ausente: {label}.")
            pitches.append(root_midi + matches[0].semitones + 12)
        explicit_bass_pc = self.bass.pitch_class if self.bass is not None else None
        if bass_midi is not None:
            if (
                isinstance(bass_midi, bool)
                or not isinstance(bass_midi, int)
                or not 0 <= bass_midi <= 127
            ):
                raise ValueError("bass_midi deve estar entre 0 e 127.")
            explicit_bass_pc = (
                self.bass.pitch_class if self.bass is not None else self.root.pitch_class
            )
            if bass_midi % 12 != explicit_bass_pc:
                raise ValueError(
                    "bass_midi não corresponde à classe de altura do baixo especificado."
                )
        if explicit_bass_pc is not None:
            if bass_midi is None:
                available_bass_notes = [
                    candidate
                    for candidate in range(0, min(pitches) + 1)
                    if candidate % 12 == explicit_bass_pc
                ]
                bass_pitch = max(available_bass_notes) if available_bass_notes else None
                if bass_pitch is None:
                    raise ValueError("Não há registro MIDI disponível para o baixo solicitado.")
            else:
                bass_pitch = bass_midi
            pitches = [pitch for pitch in pitches if pitch != bass_pitch] + [bass_pitch]
        pitches.sort()
        return ChordVoicing(
            tuple(pitches), self.root.pitch_class, self.pitch_classes, explicit_bass_pc
        )


def _root_pitch_class(root: Note | str) -> Note:
    note = Note.parse(root) if isinstance(root, str) else root
    if not isinstance(note, Note):
        raise TypeError("A fundamental deve ser Note ou texto.")
    return Note(note.letter, note.accidental)


def _spell_chord_degree(root: Note, degree: int, semitones: int) -> Note:
    target_letter = LETTERS[(LETTERS.index(root.letter) + degree - 1) % 7]
    target_pc = (root.pitch_class + semitones) % 12
    accidental = (target_pc - NATURAL_PITCH_CLASSES[target_letter] + 6) % 12 - 6
    if not -2 <= accidental <= 2:
        raise ValueError(f"A fórmula do acorde exige grafia não suportada no grau {degree}.")
    return Note(target_letter, accidental)


def build_chord(
    root: Note | str,
    quality: str,
    *,
    extensions: Iterable[int] = (),
    alterations: Iterable[str] = (),
    omissions: Iterable[int | str] = (),
    bass: Note | str | None = None,
) -> ChordStructure:
    """Construct an abstract chord formula, then optionally realize it as MIDI.

    Extensions 9/11/13 add the intervening tertian extensions and a seventh.
    ``add9`` is represented as a separate added tone through :func:`add_chord`.
    """
    root_note = _root_pitch_class(root)
    quality = QUALITY_ALIASES.get(quality, quality)
    try:
        base_formula = QUALITY_FORMULAS[quality]
    except KeyError as exc:
        raise ValueError(f"Qualidade de acorde desconhecida: {quality!r}.") from exc
    requested_extensions = tuple(extensions)
    if any(
        isinstance(extension, bool)
        or not isinstance(extension, int)
        or extension not in EXTENSION_SEMITONES
        for extension in requested_extensions
    ):
        raise ValueError("Extensões suportadas: 6, 9, 11 e 13.")
    if len(set(requested_extensions)) != len(requested_extensions):
        raise ValueError("Extensões duplicadas não são permitidas.")
    requested_alterations = tuple(alterations)
    if any(item not in ALTERATIONS for item in requested_alterations):
        raise ValueError("Alteração de acorde desconhecida.")
    if len(set(requested_alterations)) != len(requested_alterations):
        raise ValueError("Alterações duplicadas não são permitidas.")
    if "b5" in requested_alterations and "#5" in requested_alterations:
        raise ValueError("b5 e #5 não podem alterar simultaneamente a mesma quinta.")

    formula = [(degree, semitones, str(degree)) for degree, semitones in base_formula]
    highest_extension = max(
        (extension for extension in requested_extensions if extension >= 9), default=0
    )
    if highest_extension:
        has_seventh = any(degree == 7 for degree, _, _ in formula)
        if not has_seventh:
            if quality == "major":
                formula.append((7, 11, "7"))
            elif quality == "minor":
                formula.append((7, 10, "7"))
            else:
                raise ValueError("Extensões 9/11/13 exigem uma qualidade com sétima explícita.")
        if highest_extension >= 9:
            formula.append((9, 14, "9"))
        if highest_extension >= 11:
            formula.append((11, 17, "11"))
        if highest_extension >= 13:
            formula.append((13, 21, "13"))
    if 6 in requested_extensions:
        formula.append((6, 9, "6"))

    for alteration in requested_alterations:
        degree, semitones = ALTERATIONS[alteration]
        if degree == 5:
            formula = [item for item in formula if item[0] != 5]
        elif degree in {9, 11, 13}:
            formula = [item for item in formula if item[2] != str(degree)]
        formula.append((degree, semitones, alteration))

    omission_labels = tuple(str(item) for item in omissions)
    if len(set(omission_labels)) != len(omission_labels):
        raise ValueError("Omissões duplicadas não são permitidas.")
    available_labels = {label for _, _, label in formula} | {
        str(degree) for degree, _, _ in formula
    }
    if any(label not in available_labels for label in omission_labels):
        raise ValueError("A omissão deve identificar um grau presente na fórmula do acorde.")
    tones: list[ChordTone] = []
    for degree, semitones, label in formula:
        if label in omission_labels or str(degree) in omission_labels:
            continue
        spelling = _spell_chord_degree(root_note, degree, semitones)
        tones.append(ChordTone(degree, semitones, spelling, label))
    tones.sort(key=lambda tone: (tone.semitones, tone.degree, tone.label))
    if not tones or not any(tone.degree == 1 for tone in tones):
        raise ValueError("Omissões não podem remover a fundamental nem todas as notas.")
    bass_note = None if bass is None else _root_pitch_class(bass)
    return ChordStructure(
        root_note,
        quality,
        tuple(tones),
        tuple(sorted(requested_extensions)),
        tuple(sorted(requested_alterations)),
        omission_labels,
        bass_note,
    )


def add_chord(root: Note | str, quality: str, extension: int = 9, **kwargs) -> ChordStructure:
    """Build an add-note chord without implying a seventh chord extension."""
    if extension not in {6, 9, 11, 13}:
        raise ValueError("A extensão add suportada deve ser 6, 9, 11 ou 13.")
    chord = build_chord(root, quality, **kwargs)
    degree, semitones = extension, EXTENSION_SEMITONES[extension]
    tone = ChordTone(
        degree,
        semitones,
        _spell_chord_degree(chord.root, degree, semitones),
        f"add{extension}",
    )
    return ChordStructure(
        chord.root,
        chord.quality,
        tuple(sorted((*chord.tones, tone), key=lambda item: (item.semitones, item.degree))),
        (),
        chord.alterations,
        chord.omissions,
        chord.bass,
    )


def build_diatonic_chord(scale: Scale, degree: int, *, voices: int = 3) -> ChordStructure:
    """Stack every other scale degree; only heptatonic scales are accepted."""
    if not scale.is_heptatonic:
        raise ValueError("Empilhamento de terças exige uma escala heptatônica.")
    if isinstance(degree, bool) or not isinstance(degree, int) or not 1 <= degree <= 7:
        raise ValueError("degree deve estar entre 1 e 7.")
    if isinstance(voices, bool) or not isinstance(voices, int) or not 3 <= voices <= 7:
        raise ValueError("voices deve estar entre 3 e 7.")
    root_index = degree - 1
    root_note = scale.notes[root_index]
    tones = []
    for chord_index in range(voices):
        scale_index = (root_index + chord_index * 2) % 7
        note = scale.notes[scale_index]
        octave_add = (root_index + chord_index * 2) // 7 - root_index // 7
        semitones = scale.intervals[scale_index] + 12 * octave_add - scale.intervals[root_index]
        # The root itself is degree 1; subsequent stacked tones are scale thirds.
        degree_number = 1 + 2 * chord_index
        spelled = Note(note.letter, note.accidental)
        tones.append(ChordTone(degree_number, semitones, spelled, str(degree_number)))
    tones.sort(key=lambda tone: tone.semitones)
    return ChordStructure(
        Note(root_note.letter, root_note.accidental), f"diatonic-{voices}", tuple(tones)
    )
