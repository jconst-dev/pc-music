"""Formula-based scales and modes, with pitch-class and spelled-note views."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from hardware_pulse.music.theory.notes import (
    LETTERS,
    NATURAL_PITCH_CLASSES,
    Note,
    spell_pitch_class,
)

SCALE_FORMULAS: dict[str, tuple[int, ...]] = {
    "major": (0, 2, 4, 5, 7, 9, 11),
    "natural_minor": (0, 2, 3, 5, 7, 8, 10),
    "harmonic_minor": (0, 2, 3, 5, 7, 8, 11),
    "melodic_minor": (0, 2, 3, 5, 7, 9, 11),
    "pentatonic_major": (0, 2, 4, 7, 9),
    "pentatonic_minor": (0, 3, 5, 7, 10),
    "blues": (0, 3, 5, 6, 7, 10),
    "chromatic": tuple(range(12)),
    "whole_tone": (0, 2, 4, 6, 8, 10),
    "octatonic_half_whole": (0, 1, 3, 4, 6, 7, 9, 10),
    "octatonic_whole_half": (0, 2, 3, 5, 6, 8, 9, 11),
    "ionian": (0, 2, 4, 5, 7, 9, 11),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
    "mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "aeolian": (0, 2, 3, 5, 7, 8, 10),
    "locrian": (0, 1, 3, 5, 6, 8, 10),
}

_LETTER_STEPS: dict[str, tuple[int, ...]] = {
    "major": (0, 1, 2, 3, 4, 5, 6),
    "natural_minor": (0, 1, 2, 3, 4, 5, 6),
    "harmonic_minor": (0, 1, 2, 3, 4, 5, 6),
    "melodic_minor": (0, 1, 2, 3, 4, 5, 6),
    "pentatonic_major": (0, 1, 2, 4, 5),
    "pentatonic_minor": (0, 2, 3, 4, 6),
    "blues": (0, 2, 3, 3, 4, 6),
    "ionian": (0, 1, 2, 3, 4, 5, 6),
    "dorian": (0, 1, 2, 3, 4, 5, 6),
    "phrygian": (0, 1, 2, 3, 4, 5, 6),
    "lydian": (0, 1, 2, 3, 4, 5, 6),
    "mixolydian": (0, 1, 2, 3, 4, 5, 6),
    "aeolian": (0, 1, 2, 3, 4, 5, 6),
    "locrian": (0, 1, 2, 3, 4, 5, 6),
}


@dataclass(frozen=True, slots=True)
class Scale:
    tonic: Note
    name: str
    intervals: tuple[int, ...]
    notes: tuple[Note, ...]
    degree_steps: tuple[int, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "intervals", tuple(self.intervals))
        object.__setattr__(self, "notes", tuple(self.notes))
        object.__setattr__(self, "degree_steps", tuple(self.degree_steps))
        if not isinstance(self.tonic, Note) or not isinstance(self.name, str) or not self.name:
            raise ValueError("Escala exige uma tônica Note e nome não vazio.")
        if not self.intervals or self.intervals[0] != 0:
            raise ValueError("Uma escala deve iniciar no intervalo zero da tônica.")
        if len(self.intervals) != len(self.notes) or len(self.notes) != len(self.degree_steps):
            raise ValueError("Fórmula, notas e graus devem possuir a mesma quantidade de itens.")
        if tuple(sorted(set(self.intervals))) != self.intervals:
            raise ValueError("Os intervalos da escala devem ser crescentes e únicos.")
        if any(not 0 <= value < 12 for value in self.intervals):
            raise ValueError("Os intervalos de uma oitava devem estar entre 0 e 11.")
        if any(not isinstance(note, Note) for note in self.notes):
            raise ValueError("Escala deve conter grafias Note válidas.")
        if any(
            (note.pitch_class - self.tonic.pitch_class) % 12 != interval
            for note, interval in zip(self.notes, self.intervals, strict=True)
        ):
            raise ValueError("Grafias da escala não correspondem à fórmula intervalar.")
        if (
            not self.degree_steps
            or self.degree_steps[0] != 0
            or tuple(sorted(self.degree_steps)) != self.degree_steps
            or any(
                isinstance(step, bool) or not isinstance(step, int) or step < 0
                for step in self.degree_steps
            )
        ):
            raise ValueError("Graus diatônicos da escala devem começar em zero e não decrescer.")

    @property
    def pitch_classes(self) -> tuple[int, ...]:
        return tuple(note.pitch_class for note in self.notes)

    @property
    def step_pattern(self) -> tuple[int, ...]:
        return tuple(
            (self.intervals[(index + 1) % len(self.intervals)] - value) % 12
            for index, value in enumerate(self.intervals)
        )

    @property
    def is_heptatonic(self) -> bool:
        return len(self.notes) == 7

    def contains(self, note: Note | int) -> bool:
        if isinstance(note, Note):
            pitch_class = note.pitch_class
        elif isinstance(note, int) and not isinstance(note, bool):
            pitch_class = note % 12
        else:
            raise TypeError("A consulta de pertencimento exige Note ou classe de altura inteira.")
        return pitch_class in self.pitch_classes

    def degree(self, note: Note | int) -> int | None:
        if isinstance(note, Note):
            pitch_class = note.pitch_class
        elif isinstance(note, int) and not isinstance(note, bool):
            pitch_class = note % 12
        else:
            raise TypeError("A consulta de grau exige Note ou classe de altura inteira.")
        try:
            return self.pitch_classes.index(pitch_class) + 1
        except ValueError:
            return None

    def notes_between(self, lowest_midi: int, highest_midi: int) -> tuple[Note, ...]:
        if (
            isinstance(lowest_midi, bool)
            or isinstance(highest_midi, bool)
            or not isinstance(lowest_midi, int)
            or not isinstance(highest_midi, int)
            or not 0 <= lowest_midi <= highest_midi <= 127
        ):
            raise ValueError("A faixa MIDI deve ser válida e estar entre 0 e 127.")
        result: list[Note] = []
        for midi in range(lowest_midi, highest_midi + 1):
            for spelled in self.notes:
                if midi % 12 == spelled.pitch_class:
                    octave = (
                        midi - NATURAL_PITCH_CLASSES[spelled.letter] - spelled.accidental
                    ) // 12 - 1
                    result.append(Note(spelled.letter, spelled.accidental, octave))
                    break
        return tuple(result)

    def transpose(self, semitones: int, *, prefer_flats: bool | None = None) -> Scale:
        new_tonic = self.tonic.transpose_semitones(
            semitones,
            prefer_flats=(self.tonic.accidental < 0 if prefer_flats is None else prefer_flats),
        )
        return build_scale(
            new_tonic, self.intervals, name=self.name, degree_steps=self.degree_steps
        )


def build_scale(
    tonic: Note | str,
    formula: str | Iterable[int],
    *,
    name: str | None = None,
    degree_steps: Iterable[int] | None = None,
    prefer_flats: bool | None = None,
) -> Scale:
    """Build a scale from semitone offsets, spelling degrees from the tonic.

    Formula values are offsets from 0 through 11; octave repetition is implicit.
    """
    root = Note.parse(tonic) if isinstance(tonic, str) else tonic
    if not isinstance(root, Note):
        raise TypeError("A tônica deve ser Note ou texto com grafia musical.")
    if isinstance(formula, str):
        try:
            scale_name = formula.lower().replace(" ", "_")
            intervals = SCALE_FORMULAS[scale_name]
        except KeyError as exc:
            raise ValueError(f"Fórmula de escala desconhecida: {formula!r}.") from exc
        requested_name = name or scale_name
    else:
        intervals = tuple(formula)
        requested_name = name or "custom"
    if not intervals or intervals[0] != 0:
        raise ValueError("A fórmula deve iniciar em 0 semitons.")
    if any(isinstance(item, bool) or not isinstance(item, int) for item in intervals):
        raise ValueError("A fórmula deve conter semitons inteiros.")
    if tuple(sorted(set(intervals))) != intervals or any(not 0 <= item < 12 for item in intervals):
        raise ValueError("A fórmula deve conter offsets únicos e crescentes entre 0 e 11.")
    if degree_steps is None:
        steps = _LETTER_STEPS.get(scale_name if isinstance(formula, str) else "", ())
        if not steps:
            if len(intervals) == 7:
                steps = tuple(range(7))
            else:
                steps = tuple(round(index * 7 / len(intervals)) for index in range(len(intervals)))
    else:
        steps = tuple(degree_steps)
    if (
        len(steps) != len(intervals)
        or steps[0] != 0
        or any(isinstance(step, bool) or not isinstance(step, int) or step < 0 for step in steps)
        or tuple(sorted(steps)) != steps
    ):
        raise ValueError("degree_steps deve alinhar um deslocamento diatônico por nota.")

    flats = root.accidental < 0 if prefer_flats is None else prefer_flats
    spelled: list[Note] = []
    root_midi = root.midi if root.octave is not None else None
    root_letter = LETTERS.index(root.letter)
    for offset, diatonic_step in zip(intervals, steps, strict=True):
        target_pc = (root.pitch_class + offset) % 12
        target_letter = LETTERS[(root_letter + diatonic_step) % 7]
        accidental = (target_pc - NATURAL_PITCH_CLASSES[target_letter] + 6) % 12 - 6
        if not -2 <= accidental <= 2:
            conventional = spell_pitch_class(target_pc, prefer_flats=flats)
            target_letter, accidental = conventional.letter, conventional.accidental
        target_octave: int | None = None
        if root_midi is not None:
            target_midi = root_midi + offset
            if target_midi > 127:
                raise ValueError("A escala ultrapassa o limite de altura MIDI.")
            target_octave = (
                target_midi - NATURAL_PITCH_CLASSES[target_letter] - accidental
            ) // 12 - 1
        spelled.append(Note(target_letter, accidental, target_octave))
    return Scale(root, requested_name, tuple(intervals), tuple(spelled), tuple(steps))


def major(tonic: Note | str) -> Scale:
    return build_scale(tonic, "major")


def natural_minor(tonic: Note | str) -> Scale:
    return build_scale(tonic, "natural_minor")


def harmonic_minor(tonic: Note | str) -> Scale:
    return build_scale(tonic, "harmonic_minor")


def melodic_minor(tonic: Note | str, *, convention: str = "jazz", ascending: bool = True) -> Scale:
    if convention not in {"jazz", "classical"}:
        raise ValueError("A convenção deve ser 'jazz' ou 'classical'.")
    if convention == "classical" and not ascending:
        return natural_minor(tonic)
    return build_scale(tonic, "melodic_minor")


def mode(tonic: Note | str, name: str) -> Scale:
    normalized = name.lower().replace(" ", "_")
    if normalized not in {
        "ionian",
        "dorian",
        "phrygian",
        "lydian",
        "mixolydian",
        "aeolian",
        "locrian",
    }:
        raise ValueError(f"Modo diatônico desconhecido: {name!r}.")
    return build_scale(tonic, normalized)
