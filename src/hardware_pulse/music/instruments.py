"""Instrument engines: playable range and idiomatic techniques per GM program.

The genre engines write lines for *roles* (melody, bass, harmony...). When the
user chooses the instrument of a role (custom instrumentation), the line must
still be playable by that instrument: notes outside its practical range move by
octaves into it, and articulations the instrument cannot perform become their
nearest idiomatic equivalent (a palm mute on a flute is a short note; a guitar
bend on a piano is a plain note). In automatic instrumentation the genre's own
programs are used and the lines are left untouched.

Ranges are the practical written ranges of standard orchestration references
(sounding pitch, MIDI numbers), widened slightly for the synth families whose
range is not physically bounded.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from hardware_pulse.music.orchestration.catalog import InstrumentFamily, get_program

F = InstrumentFamily

FAMILY_RANGES: dict[InstrumentFamily, tuple[int, int]] = {
    F.PIANO: (21, 108),
    F.CHROMATIC_PERCUSSION: (53, 96),
    F.ORGAN: (36, 96),
    F.GUITAR: (40, 88),
    F.BASS: (28, 67),
    F.STRINGS: (36, 100),
    F.ENSEMBLE: (36, 96),
    F.BRASS: (40, 84),
    F.REED: (49, 91),
    F.PIPE: (60, 96),
    F.SYNTH_LEAD: (36, 96),
    F.SYNTH_PAD: (36, 96),
    F.SYNTH_EFFECTS: (36, 96),
    F.ETHNIC: (48, 88),
    F.PERCUSSIVE: (48, 84),
    F.SOUND_EFFECTS: (36, 96),
}
PROGRAM_RANGES: dict[int, tuple[int, int]] = {
    40: (55, 103),  # violin
    41: (48, 88),  # viola
    42: (36, 76),  # cello
    43: (28, 67),  # contrabass
    45: (36, 96),  # pizzicato strings
    46: (23, 103),  # harp
    47: (36, 57),  # timpani
    52: (48, 81),  # choir aahs
    53: (48, 84),  # voice oohs
    56: (54, 84),  # trumpet
    57: (40, 72),  # trombone
    58: (28, 58),  # tuba
    60: (34, 77),  # french horn
    64: (56, 87),  # soprano sax
    65: (49, 81),  # alto sax
    66: (44, 76),  # tenor sax
    67: (36, 69),  # baritone sax
    68: (58, 91),  # oboe
    69: (52, 81),  # english horn
    70: (34, 75),  # bassoon
    71: (50, 91),  # clarinet
    72: (74, 108),  # piccolo
    73: (60, 96),  # flute
}

COMMON = frozenset({"normal", "legato", "staccato", "tenuto", "marcato", "accent", "expression"})
FAMILY_TECHNIQUES: dict[InstrumentFamily, frozenset[str]] = {
    F.PIANO: COMMON | {"sustain", "tremolo", "trill", "glissando", "ornament"},
    F.CHROMATIC_PERCUSSION: COMMON | {"sustain", "tremolo", "trill", "glissando"},
    F.ORGAN: COMMON | {"vibrato", "trill", "glissando", "ornament"},
    F.GUITAR: COMMON
    | {"palm_mute", "strum", "bend", "bend_full", "vibrato", "tremolo", "trill", "glissando"},
    F.BASS: COMMON | {"palm_mute", "bend", "vibrato", "glissando"},
    F.STRINGS: COMMON
    | {"vibrato", "tremolo", "trill", "glissando", "ornament", "pizzicato", "portamento"},
    F.ENSEMBLE: COMMON | {"vibrato", "tremolo", "portamento"},
    F.BRASS: COMMON | {"vibrato", "trill", "glissando", "ornament", "bend"},
    F.REED: COMMON | {"vibrato", "trill", "glissando", "ornament", "bend"},
    F.PIPE: COMMON | {"vibrato", "trill", "ornament"},
    F.SYNTH_LEAD: COMMON | {"vibrato", "bend", "bend_full", "portamento", "trill", "glissando"},
    F.SYNTH_PAD: COMMON | {"vibrato", "sustain"},
    F.SYNTH_EFFECTS: COMMON,
    F.ETHNIC: COMMON | {"strum", "tremolo", "trill", "bend", "vibrato"},
    F.PERCUSSIVE: COMMON,
    F.SOUND_EFFECTS: COMMON,
}
# The idiomatic substitute of a technique an instrument does not have.
FALLBACK = {
    "palm_mute": "staccato",
    "pizzicato": "staccato",
    "strum": "normal",
    "bend": "normal",
    "bend_full": "normal",
    "vibrato": "normal",
    "portamento": "legato",
    "sustain": "tenuto",
    "tremolo": "normal",
    "trill": "normal",
    "glissando": "normal",
    "ornament": "normal",
}


@dataclass(frozen=True, slots=True)
class Instrument:
    program: int
    name: str
    family: InstrumentFamily
    low: int
    high: int
    techniques: frozenset[str]

    def supports(self, articulation: str) -> bool:
        return articulation in self.techniques

    def as_dict(self) -> dict[str, object]:
        return {
            "program": self.program,
            "name": self.name,
            "family": self.family.value,
            "range": [self.low, self.high],
            "techniques": sorted(self.techniques),
        }


def instrument(program: int) -> Instrument:
    if isinstance(program, bool) or not isinstance(program, int) or not 0 <= program <= 127:
        raise ValueError("Programa GM deve ser inteiro entre 0 e 127.")
    gm = get_program(program)
    low, high = PROGRAM_RANGES.get(program, FAMILY_RANGES[gm.family])
    return Instrument(program, gm.name, gm.family, low, high, FAMILY_TECHNIQUES[gm.family])


def catalog() -> tuple[Instrument, ...]:
    return tuple(instrument(index) for index in range(128))


def fit_pitch(pitch: int, low: int, high: int) -> int:
    """Move ``pitch`` by octaves into [low, high] (keeps the pitch class)."""
    while pitch < low:
        pitch += 12
    while pitch > high:
        pitch -= 12
    return pitch


def adapt_line(notes: Iterable, program: int):
    """Return (notes, report) with ``notes`` playable by ``program``.

    Works on any note dataclass with ``pitch`` and ``articulation`` fields."""
    inst = instrument(program)
    out = []
    moved = substituted = 0
    for note in notes:
        pitch = fit_pitch(note.pitch, inst.low, inst.high)
        articulation = note.articulation
        if not inst.supports(articulation):
            articulation = FALLBACK.get(articulation, "normal")
            substituted += 1
        if pitch != note.pitch:
            moved += 1
        if pitch != note.pitch or articulation != note.articulation:
            note = replace(note, pitch=pitch, articulation=articulation)
        out.append(note)
    return out, {"octave_moves": moved, "technique_substitutions": substituted}
