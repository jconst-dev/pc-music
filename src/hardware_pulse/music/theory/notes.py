"""Spelled pitches and equal-tempered MIDI conversion helpers."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

LETTERS = ("C", "D", "E", "F", "G", "A", "B")
NATURAL_PITCH_CLASSES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_PITCH_RE = re.compile(r"^([A-Ga-g])([#b♯♭x𝄪𝄫]*)(-?\d+)?$")


@dataclass(frozen=True, slots=True)
class Note:
    """A note spelling; octave may be omitted for a pitch-class spelling.

    MIDI uses C4=60 in this package. Equality compares spelling and octave;
    use :meth:`same_pitch_class` or :meth:`same_sound` for enharmonic equality.
    """

    letter: str
    accidental: int = 0
    octave: int | None = None

    def __post_init__(self) -> None:
        letter = self.letter.upper() if isinstance(self.letter, str) else self.letter
        if letter not in LETTERS:
            raise ValueError("A letra da nota deve ser A, B, C, D, E, F ou G.")
        if isinstance(self.accidental, bool) or not isinstance(self.accidental, int):
            raise ValueError("O acidente deve ser um inteiro entre -2 e 2.")
        if not -2 <= self.accidental <= 2:
            raise ValueError("O acidente deve estar entre duplo bemol e duplo sustenido.")
        if self.octave is not None and (
            isinstance(self.octave, bool) or not isinstance(self.octave, int)
        ):
            raise ValueError("A oitava deve ser um inteiro ou None.")
        object.__setattr__(self, "letter", letter)

    @classmethod
    def parse(cls, text: str) -> Note:
        """Parse spellings such as ``F#4``, ``Bb3``, ``C𝄫`` or ``Gx5``."""
        if not isinstance(text, str):
            raise TypeError("A nota deve ser informada como texto.")
        match = _PITCH_RE.fullmatch(text.strip())
        if match is None:
            raise ValueError(f"Grafia de nota inválida: {text!r}.")
        letter, accidental_text, octave_text = match.groups()
        accidental_value = 0
        normalized = accidental_text.replace("♯", "#").replace("♭", "b")
        normalized = normalized.replace("𝄪", "##").replace("𝄫", "bb")
        index = 0
        while index < len(normalized):
            if normalized[index] == "x":
                accidental_value += 2
                index += 1
            elif normalized[index] == "#":
                accidental_value += 1
                index += 1
            elif normalized[index] == "b":
                accidental_value -= 1
                index += 1
            else:  # pragma: no cover - guarded by the expression above
                raise ValueError("Acidente inválido.")
        octave = None if octave_text is None else int(octave_text)
        return cls(letter.upper(), accidental_value, octave)

    @property
    def pitch_class(self) -> int:
        return (NATURAL_PITCH_CLASSES[self.letter] + self.accidental) % 12

    @property
    def midi(self) -> int:
        if self.octave is None:
            raise ValueError("A conversão MIDI exige que a nota tenha oitava.")
        result = 12 * (self.octave + 1) + NATURAL_PITCH_CLASSES[self.letter] + self.accidental
        if not 0 <= result <= 127:
            raise ValueError("A nota grafada está fora do alcance MIDI 0–127.")
        return result

    @property
    def name(self) -> str:
        symbols = {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"}
        return f"{self.letter}{symbols[self.accidental]}"

    @property
    def scientific_name(self) -> str:
        if self.octave is None:
            return self.name
        return f"{self.name}{self.octave}"

    def same_pitch_class(self, other: Note) -> bool:
        return isinstance(other, Note) and self.pitch_class == other.pitch_class

    def same_sound(self, other: Note) -> bool:
        if not isinstance(other, Note):
            return False
        if self.octave is None or other.octave is None:
            return self.same_pitch_class(other)
        return self.midi == other.midi

    def frequency(self, a4_hz: float = 440.0) -> float:
        return midi_to_frequency(self.midi, a4_hz=a4_hz)

    def transpose_semitones(self, semitones: int, *, prefer_flats: bool = False) -> Note:
        if isinstance(semitones, bool) or not isinstance(semitones, int):
            raise ValueError("A transposição deve ser um número inteiro de semitons.")
        if semitones % 12 == 0:
            octave = None if self.octave is None else self.octave + semitones // 12
            result = Note(self.letter, self.accidental, octave)
            if octave is not None:
                _ = result.midi
            return result
        target_pc = (self.pitch_class + semitones) % 12
        if self.octave is None:
            return spell_pitch_class(target_pc, prefer_flats=prefer_flats)
        target_midi = self.midi + semitones
        if not 0 <= target_midi <= 127:
            raise ValueError("A transposição resultaria em nota fora do alcance MIDI.")
        return note_from_midi(target_midi, prefer_flats=prefer_flats)


def spell_pitch_class(pitch_class: int, *, prefer_flats: bool = False) -> Note:
    """Return a conventional enharmonic spelling for a pitch class."""
    if isinstance(pitch_class, bool) or not isinstance(pitch_class, int):
        raise ValueError("A classe de altura deve ser um inteiro.")
    pc = pitch_class % 12
    sharp_names = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
    flat_names = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
    return Note.parse((flat_names if prefer_flats else sharp_names)[pc])


def note_from_midi(midi: int, *, prefer_flats: bool = False) -> Note:
    """Convert a MIDI key number (C4=60) to a conventional spelling."""
    if isinstance(midi, bool) or not isinstance(midi, int) or not 0 <= midi <= 127:
        raise ValueError("MIDI deve ser um inteiro entre 0 e 127.")
    pitch_class = midi % 12
    spelling = spell_pitch_class(pitch_class, prefer_flats=prefer_flats)
    octave = midi // 12 - 1
    return Note(spelling.letter, spelling.accidental, octave)


def midi_to_frequency(midi: int, *, a4_hz: float = 440.0) -> float:
    """Convert MIDI pitch to 12-TET frequency with a configurable A4 reference."""
    if isinstance(midi, bool) or not isinstance(midi, int) or not 0 <= midi <= 127:
        raise ValueError("MIDI deve ser um inteiro entre 0 e 127.")
    if isinstance(a4_hz, bool) or not isinstance(a4_hz, (int, float)):
        raise ValueError("A frequência A4 deve ser positiva e finita.")
    if not math.isfinite(a4_hz) or a4_hz <= 0:
        raise ValueError("A frequência A4 deve ser positiva e finita.")
    return float(a4_hz) * 2.0 ** ((midi - 69) / 12.0)
