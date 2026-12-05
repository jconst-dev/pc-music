"""Tonal contexts and conventional key-signature relationships."""

from __future__ import annotations

from dataclasses import dataclass

from hardware_pulse.music.theory.notes import Note
from hardware_pulse.music.theory.scales import Scale, build_scale

_MAJOR_SIGNATURES = {
    "Cb": -7,
    "Gb": -6,
    "Db": -5,
    "Ab": -4,
    "Eb": -3,
    "Bb": -2,
    "F": -1,
    "C": 0,
    "G": 1,
    "D": 2,
    "A": 3,
    "E": 4,
    "B": 5,
    "F#": 6,
    "C#": 7,
}
_MINOR_SIGNATURES = {
    "Ab": -7,
    "Eb": -6,
    "Bb": -5,
    "F": -4,
    "C": -3,
    "G": -2,
    "D": -1,
    "A": 0,
    "E": 1,
    "B": 2,
    "F#": 3,
    "C#": 4,
    "G#": 5,
    "D#": 6,
    "A#": 7,
}
_SHARP_ORDER = ("F", "C", "G", "D", "A", "E", "B")
_FLAT_ORDER = ("B", "E", "A", "D", "G", "C", "F")
_CIRCLE_PITCH_CLASSES = (0, 7, 2, 9, 4, 11, 6, 1, 8, 3, 10, 5)


@dataclass(frozen=True, slots=True)
class KeySignature:
    accidental_count: int
    altered_notes: tuple[Note, ...]


@dataclass(frozen=True, slots=True)
class KeyContext:
    """A tonal center plus a named scale mode; it is not just a pitch collection."""

    tonic: Note
    mode_name: str = "major"

    def __post_init__(self) -> None:
        if not isinstance(self.tonic, Note) or not isinstance(self.mode_name, str):
            raise TypeError("KeyContext exige tônica Note e nome de modo em texto.")
        if self.tonic.octave is not None:
            object.__setattr__(self, "tonic", Note(self.tonic.letter, self.tonic.accidental))
        normalized = self.mode_name.lower().replace(" ", "_")
        aliases = {"minor": "natural_minor", "aeolian": "natural_minor", "ionian": "major"}
        normalized = aliases.get(normalized, normalized)
        if normalized not in {
            "major",
            "natural_minor",
            "harmonic_minor",
            "melodic_minor",
            "dorian",
            "phrygian",
            "lydian",
            "mixolydian",
            "locrian",
        }:
            raise ValueError(f"Modo tonal não suportado: {self.mode_name!r}.")
        object.__setattr__(self, "mode_name", normalized)

    @property
    def scale(self) -> Scale:
        return build_scale(self.tonic, self.mode_name)

    @property
    def degrees(self) -> tuple[Note, ...]:
        return self.scale.notes

    @property
    def key_signature(self) -> KeySignature | None:
        if self.mode_name == "major":
            count = _MAJOR_SIGNATURES.get(self.tonic.name)
        elif self.mode_name == "natural_minor":
            count = _MINOR_SIGNATURES.get(self.tonic.name)
        else:
            return None
        if count is None:
            return None
        order = _SHARP_ORDER if count >= 0 else _FLAT_ORDER
        alteration = 1 if count >= 0 else -1
        altered = tuple(Note(name, alteration) for name in order[: abs(count)])
        return KeySignature(count, altered)

    @property
    def circle_position(self) -> int:
        try:
            return _CIRCLE_PITCH_CLASSES.index(self.tonic.pitch_class)
        except ValueError:  # pragma: no cover - tuple contains every pitch class
            raise AssertionError("Pitch class missing from circle of fifths.")

    def degree(self, note: Note | int) -> int | None:
        return self.scale.degree(note)

    def parallel(self) -> KeyContext:
        if self.mode_name == "major":
            return KeyContext(self.tonic, "natural_minor")
        if self.mode_name == "natural_minor":
            return KeyContext(self.tonic, "major")
        raise ValueError("Relação paralela de armadura só está definida para maior/menor natural.")

    def relative(self) -> KeyContext:
        if self.mode_name == "major":
            tonic = self.tonic.transpose_semitones(-3, prefer_flats=self.tonic.accidental < 0)
            return KeyContext(Note(tonic.letter, tonic.accidental), "natural_minor")
        if self.mode_name == "natural_minor":
            tonic = self.tonic.transpose_semitones(3, prefer_flats=self.tonic.accidental < 0)
            return KeyContext(Note(tonic.letter, tonic.accidental), "major")
        raise ValueError("Tonalidade relativa só está definida para maior/menor natural.")

    def circle_distance(self, other: KeyContext) -> int:
        if not isinstance(other, KeyContext):
            raise TypeError("A comparação exige outro KeyContext.")
        distance = abs(self.circle_position - other.circle_position)
        return min(distance, 12 - distance)
