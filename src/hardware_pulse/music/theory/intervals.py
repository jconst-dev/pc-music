"""Spelling-aware diatonic and chromatic intervals."""

from __future__ import annotations

from dataclasses import dataclass

from hardware_pulse.music.theory.notes import LETTERS, NATURAL_PITCH_CLASSES, Note

_PERFECT_BASE = {1: 0, 4: 5, 5: 7}
_MAJOR_BASE = {2: 2, 3: 4, 6: 9, 7: 11}


@dataclass(frozen=True, slots=True)
class Interval:
    """A spelled interval with a positive generic number and direction."""

    number: int
    quality: str
    direction: int = 1

    def __post_init__(self) -> None:
        if isinstance(self.number, bool) or not isinstance(self.number, int) or self.number < 1:
            raise ValueError("O número do intervalo deve ser um inteiro positivo.")
        if not isinstance(self.quality, str) or self.quality not in {"P", "M", "m", "A", "d"}:
            raise ValueError("Qualidade deve ser P, M, m, A ou d.")
        if (
            isinstance(self.direction, bool)
            or not isinstance(self.direction, int)
            or self.direction not in {-1, 1}
        ):
            raise ValueError("A direção do intervalo deve ser 1 ou -1.")
        family = self.family
        if family == "perfect" and self.quality in {"M", "m"}:
            raise ValueError("Uníssonos, quartas, quintas e oitavas não usam M/m.")
        if family == "major" and self.quality == "P":
            raise ValueError("Segundas, terças, sextas e sétimas não usam qualidade P.")

    @property
    def simple_number(self) -> int:
        return (self.number - 1) % 7 + 1

    @property
    def octaves(self) -> int:
        return (self.number - 1) // 7

    @property
    def family(self) -> str:
        return "perfect" if self.simple_number in {1, 4, 5} else "major"

    @property
    def semitones(self) -> int:
        base = _PERFECT_BASE.get(self.simple_number, _MAJOR_BASE.get(self.simple_number, 0))
        base += 12 * self.octaves
        if self.quality == "P":
            offset = 0
        elif self.quality == "M":
            offset = 0
        elif self.quality == "m":
            offset = -1
        elif self.quality == "A":
            offset = 1
        else:  # diminished
            offset = -2 if self.family == "major" else -1
        return base + offset

    @property
    def directed_semitones(self) -> int:
        return self.direction * self.semitones

    def inverted(self) -> Interval:
        simple = self.simple_number
        inverted_number = 9 - simple
        quality = {"P": "P", "M": "m", "m": "M", "A": "d", "d": "A"}[self.quality]
        return Interval(inverted_number, quality, self.direction)

    def transpose(self, note: Note) -> Note:
        return transpose_by_interval(note, self)


def interval_between(first: Note, second: Note) -> Interval:
    """Name the interval by letter spelling first, then chromatic distance."""
    if first.octave is None or second.octave is None:
        raise ValueError("O cálculo de intervalo exige oitavas nas duas notas.")
    first_diatonic = first.octave * 7 + LETTERS.index(first.letter)
    second_diatonic = second.octave * 7 + LETTERS.index(second.letter)
    raw_steps = second_diatonic - first_diatonic
    chromatic_steps = second.midi - first.midi
    direction = -1 if raw_steps < 0 or (raw_steps == 0 and chromatic_steps < 0) else 1
    number = abs(raw_steps) + 1
    semitone_distance = abs(chromatic_steps)
    simple_number = (number - 1) % 7 + 1
    octave_count = (number - 1) // 7
    reduced_semitones = semitone_distance - 12 * octave_count
    base = _PERFECT_BASE.get(simple_number, _MAJOR_BASE.get(simple_number, 0))
    delta = reduced_semitones - base
    family = "perfect" if simple_number in {1, 4, 5} else "major"
    if family == "perfect":
        if delta == 0:
            quality = "P"
        elif delta == 1:
            quality = "A"
        elif delta == -1:
            quality = "d"
        else:
            raise ValueError("Intervalo requer qualidade dupla não suportada.")
    else:
        if delta == 0:
            quality = "M"
        elif delta == -1:
            quality = "m"
        elif delta == 1:
            quality = "A"
        elif delta == -2:
            quality = "d"
        else:
            raise ValueError("Intervalo requer qualidade dupla não suportada.")
    return Interval(number, quality, direction)


def transpose_by_interval(note: Note, interval: Interval) -> Note:
    """Transpose diatonically by letter and chromatically by interval quality."""
    if note.octave is None:
        raise ValueError("A transposição intervalar exige que a nota tenha oitava.")
    start_index = note.octave * 7 + LETTERS.index(note.letter)
    signed_steps = interval.direction * (interval.number - 1)
    target_index = start_index + signed_steps
    target_octave, target_letter_index = divmod(target_index, 7)
    target_letter = LETTERS[target_letter_index]
    target_midi = note.midi + interval.directed_semitones
    natural_midi = 12 * (target_octave + 1) + NATURAL_PITCH_CLASSES[target_letter]
    accidental = target_midi - natural_midi
    if not -2 <= accidental <= 2 or not 0 <= target_midi <= 127:
        raise ValueError("A grafia transposta excede acidente duplo ou alcance MIDI.")
    return type(note)(target_letter, accidental, target_octave)
