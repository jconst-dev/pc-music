"""SoundFont-independent General MIDI 1 program and percussion names.

The catalog describes MIDI identifiers only. It does not imply that a loaded
SoundFont contains any particular preset or drum kit.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class InstrumentFamily(StrEnum):
    PIANO = "Piano"
    CHROMATIC_PERCUSSION = "Chromatic Percussion"
    ORGAN = "Organ"
    GUITAR = "Guitar"
    BASS = "Bass"
    STRINGS = "Strings"
    ENSEMBLE = "Ensemble"
    BRASS = "Brass"
    REED = "Reed"
    PIPE = "Pipe"
    SYNTH_LEAD = "Synth Lead"
    SYNTH_PAD = "Synth Pad"
    SYNTH_EFFECTS = "Synth Effects"
    ETHNIC = "Ethnic"
    PERCUSSIVE = "Percussive"
    SOUND_EFFECTS = "Sound Effects"


FAMILY_ORDER = tuple(InstrumentFamily)

_PROGRAM_NAMES = (
    "Acoustic Grand Piano",
    "Bright Acoustic Piano",
    "Electric Grand Piano",
    "Honky-tonk Piano",
    "Electric Piano 1",
    "Electric Piano 2",
    "Harpsichord",
    "Clavinet",
    "Celesta",
    "Glockenspiel",
    "Music Box",
    "Vibraphone",
    "Marimba",
    "Xylophone",
    "Tubular Bells",
    "Dulcimer",
    "Drawbar Organ",
    "Percussive Organ",
    "Rock Organ",
    "Church Organ",
    "Reed Organ",
    "Accordion",
    "Harmonica",
    "Tango Accordion",
    "Acoustic Guitar (nylon)",
    "Acoustic Guitar (steel)",
    "Electric Guitar (jazz)",
    "Electric Guitar (clean)",
    "Electric Guitar (muted)",
    "Overdriven Guitar",
    "Distortion Guitar",
    "Guitar Harmonics",
    "Acoustic Bass",
    "Electric Bass (finger)",
    "Electric Bass (pick)",
    "Fretless Bass",
    "Slap Bass 1",
    "Slap Bass 2",
    "Synth Bass 1",
    "Synth Bass 2",
    "Violin",
    "Viola",
    "Cello",
    "Contrabass",
    "Tremolo Strings",
    "Pizzicato Strings",
    "Orchestral Harp",
    "Timpani",
    "String Ensemble 1",
    "String Ensemble 2",
    "SynthStrings 1",
    "SynthStrings 2",
    "Choir Aahs",
    "Voice Oohs",
    "Synth Voice",
    "Orchestra Hit",
    "Trumpet",
    "Trombone",
    "Tuba",
    "Muted Trumpet",
    "French Horn",
    "Brass Section",
    "SynthBrass 1",
    "SynthBrass 2",
    "Soprano Sax",
    "Alto Sax",
    "Tenor Sax",
    "Baritone Sax",
    "Oboe",
    "English Horn",
    "Bassoon",
    "Clarinet",
    "Piccolo",
    "Flute",
    "Recorder",
    "Pan Flute",
    "Blown Bottle",
    "Shakuhachi",
    "Whistle",
    "Ocarina",
    "Lead 1 (square)",
    "Lead 2 (sawtooth)",
    "Lead 3 (calliope)",
    "Lead 4 (chiff)",
    "Lead 5 (charang)",
    "Lead 6 (voice)",
    "Lead 7 (fifths)",
    "Lead 8 (bass + lead)",
    "Pad 1 (new age)",
    "Pad 2 (warm)",
    "Pad 3 (polysynth)",
    "Pad 4 (choir)",
    "Pad 5 (bowed)",
    "Pad 6 (metallic)",
    "Pad 7 (halo)",
    "Pad 8 (sweep)",
    "FX 1 (rain)",
    "FX 2 (soundtrack)",
    "FX 3 (crystal)",
    "FX 4 (atmosphere)",
    "FX 5 (brightness)",
    "FX 6 (goblins)",
    "FX 7 (echoes)",
    "FX 8 (sci-fi)",
    "Sitar",
    "Banjo",
    "Shamisen",
    "Koto",
    "Kalimba",
    "Bag pipe",
    "Fiddle",
    "Shanai",
    "Tinkle Bell",
    "Agogo",
    "Steel Drums",
    "Woodblock",
    "Taiko Drum",
    "Melodic Tom",
    "Synth Drum",
    "Reverse Cymbal",
    "Guitar Fret Noise",
    "Breath Noise",
    "Seashore",
    "Bird Tweet",
    "Telephone Ring",
    "Helicopter",
    "Applause",
    "Gunshot",
)


@dataclass(frozen=True, slots=True)
class GMProgram:
    """One GM1 name and its two commonly displayed program numberings."""

    index_0_based: int
    number_1_based: int
    name: str
    family: InstrumentFamily
    bank_midi: int = 0


if len(_PROGRAM_NAMES) != 128:  # fail at import if a hand-edited table loses an entry
    raise RuntimeError(f"O catálogo GM precisa conter 128 nomes, recebeu {len(_PROGRAM_NAMES)}.")

GM_PROGRAMS = tuple(
    GMProgram(index, index + 1, name, FAMILY_ORDER[index // 8])
    for index, name in enumerate(_PROGRAM_NAMES)
)
GM_PROGRAM_BY_INDEX = {item.index_0_based: item for item in GM_PROGRAMS}


def get_program(index_0_based: int) -> GMProgram:
    if isinstance(index_0_based, bool) or not isinstance(index_0_based, int):
        raise ValueError("O índice de programa MIDI deve ser um inteiro entre 0 e 127.")
    try:
        return GM_PROGRAM_BY_INDEX[index_0_based]
    except KeyError as exc:
        raise ValueError("O índice de programa MIDI deve estar entre 0 e 127.") from exc


class PercussionFunction(StrEnum):
    KICK = "kick"
    SNARE = "snare"
    HI_HAT = "hi_hat"
    CYMBAL = "cymbal"
    TOM = "tom"
    AUXILIARY = "auxiliary"
    HAND = "hand_percussion"
    EFFECT = "percussive_effect"


@dataclass(frozen=True, slots=True)
class GMPercussionNote:
    pitch: int
    name: str
    function: PercussionFunction
    choke_group: str | None = None
    choke_group_source: str = "SoundFont-dependent; GM1 does not mandate choke groups"


_PERCUSSION_ROWS = (
    (35, "Acoustic Bass Drum", PercussionFunction.KICK),
    (36, "Bass Drum 1", PercussionFunction.KICK),
    (37, "Side Stick", PercussionFunction.SNARE),
    (38, "Acoustic Snare", PercussionFunction.SNARE),
    (39, "Hand Clap", PercussionFunction.HAND),
    (40, "Electric Snare", PercussionFunction.SNARE),
    (41, "Low Floor Tom", PercussionFunction.TOM),
    (42, "Closed Hi-hat", PercussionFunction.HI_HAT),
    (43, "High Floor Tom", PercussionFunction.TOM),
    (44, "Pedal Hi-hat", PercussionFunction.HI_HAT),
    (45, "Low Tom", PercussionFunction.TOM),
    (46, "Open Hi-hat", PercussionFunction.HI_HAT),
    (47, "Low-mid Tom", PercussionFunction.TOM),
    (48, "High-mid Tom", PercussionFunction.TOM),
    (49, "Crash Cymbal 1", PercussionFunction.CYMBAL),
    (50, "High Tom", PercussionFunction.TOM),
    (51, "Ride Cymbal 1", PercussionFunction.CYMBAL),
    (52, "Chinese Cymbal", PercussionFunction.CYMBAL),
    (53, "Ride Bell", PercussionFunction.CYMBAL),
    (54, "Tambourine", PercussionFunction.HAND),
    (55, "Splash Cymbal", PercussionFunction.CYMBAL),
    (56, "Cowbell", PercussionFunction.AUXILIARY),
    (57, "Crash Cymbal 2", PercussionFunction.CYMBAL),
    (58, "Vibraslap", PercussionFunction.AUXILIARY),
    (59, "Ride Cymbal 2", PercussionFunction.CYMBAL),
    (60, "High Bongo", PercussionFunction.HAND),
    (61, "Low Bongo", PercussionFunction.HAND),
    (62, "Mute High Conga", PercussionFunction.HAND),
    (63, "Open High Conga", PercussionFunction.HAND),
    (64, "Low Conga", PercussionFunction.HAND),
    (65, "High Timbale", PercussionFunction.HAND),
    (66, "Low Timbale", PercussionFunction.HAND),
    (67, "High Agogo", PercussionFunction.HAND),
    (68, "Low Agogo", PercussionFunction.HAND),
    (69, "Cabasa", PercussionFunction.HAND),
    (70, "Maracas", PercussionFunction.HAND),
    (71, "Short Whistle", PercussionFunction.EFFECT),
    (72, "Long Whistle", PercussionFunction.EFFECT),
    (73, "Short Guiro", PercussionFunction.HAND),
    (74, "Long Guiro", PercussionFunction.HAND),
    (75, "Claves", PercussionFunction.HAND),
    (76, "High Wood Block", PercussionFunction.HAND),
    (77, "Low Wood Block", PercussionFunction.HAND),
    (78, "Mute Cuica", PercussionFunction.EFFECT),
    (79, "Open Cuica", PercussionFunction.EFFECT),
    (80, "Mute Triangle", PercussionFunction.AUXILIARY),
    (81, "Open Triangle", PercussionFunction.AUXILIARY),
)

# These groups are a conventional sequencing hint only. Actual choke behavior is
# determined by the loaded kit and is reported as unverified until queried.
GM_PERCUSSION_NOTES = tuple(
    GMPercussionNote(
        pitch,
        name,
        function,
        "gm-hi-hat" if pitch in {42, 44, 46} else None,
        "sequencing hint; confirm against the loaded SoundFont kit",
    )
    for pitch, name, function in _PERCUSSION_ROWS
)
GM_PERCUSSION_BY_PITCH = {item.pitch: item for item in GM_PERCUSSION_NOTES}

if tuple(GM_PERCUSSION_BY_PITCH) != tuple(range(35, 82)):
    raise RuntimeError("O catálogo de percussão GM precisa cobrir os pitches 35–81.")
