"""Eight typed, extensible genre profiles.

Each profile is consumed by the planner: harmonic grammar and vocabulary,
meters and groupings, tempo unit, rhythmic language (grid, swing, triplets,
polyrhythm, drum style), melodic strategy, role/line strategies with programs and
registers, formation bounds, articulation preferences, dynamics and humanization.
Programs are GM catalogue indexes; whether the loaded SoundFont realises them is
a native-validation question (see ``docs/roadmap.md``). Values are
compositional heuristics, not measurements.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from hardware_pulse.music.genres.harmony import HarmonicLanguage
from hardware_pulse.music.genres.timing import Meter

# Melody/harmony/pad/bass/drums keep the legacy channels and instrument names
# (lead=3, keys=0, pad=1, bass=2, drums=9) so diagnostic per-role mute, Lead capture
# and diagnostics keep addressing the same sources. New lines get their own channels.
ROLE_CHANNELS = {
    "harmony": 0,
    "pad": 1,
    "bass": 2,
    "melody": 3,
    "counter": 4,
    "arpeggio": 5,
    "reinforcement": 6,
    "timpani": 7,
    "drums": 9,
}
ROLE_INSTRUMENTS = {"melody": "lead", "harmony": "keys"}


@dataclass(frozen=True, slots=True)
class RoleSpec:
    role: str
    function: str  # orchestration MusicalRole value
    strategy: str
    programs: tuple[int, ...]
    register: tuple[int, int]
    priority: int  # 0 = essential, higher = added later as texture grows
    density: float = 1.0
    articulations: tuple[str, ...] = ()
    percussion: bool = False

    @property
    def channel(self) -> int:
        return ROLE_CHANNELS[self.role]

    @property
    def instrument(self) -> str:
        return ROLE_INSTRUMENTS.get(self.role, self.role)

    @property
    def essential(self) -> bool:
        return self.priority == 0


@dataclass(frozen=True, slots=True)
class RhythmicLanguage:
    melody_grid: int  # ticks of the finest melodic subdivision
    swing: Fraction
    swing_unit: int
    triplet_probability: float
    syncopation: float
    polyrhythms: tuple[tuple[int, int], ...]
    anticipation_probability: float
    drum_style: str


@dataclass(frozen=True, slots=True)
class MelodicLanguage:
    strategy: str
    step_preference: float
    max_leap: int
    chromatic_approach: float
    rest_probability: float
    non_chord_tones: tuple[str, ...]
    repetition_limit: int
    motif_reuse: float
    contour: str
    register: tuple[int, int]
    notes_per_bar: tuple[float, float]  # (sparse, dense) at melodic_activity 0 and 1


@dataclass(frozen=True, slots=True)
class GenreProfile:
    name: str
    label: str
    description: str
    tempo_range: tuple[int, int]  # pulse BPM in the meter's tempo unit
    meters: tuple[tuple[Meter, float], ...]
    modes: tuple[tuple[str, float], ...]
    harmony: HarmonicLanguage
    rhythm: RhythmicLanguage
    melody: MelodicLanguage
    roles: tuple[RoleSpec, ...]
    formation: tuple[int, int, int]  # minimum, preferred, maximum active roles
    dynamics: tuple[int, int]
    humanize_ticks: int
    humanize_velocity: int
    laid_back_ticks: int
    affinity: dict[str, float] = field(default_factory=dict)
    phrase_measures: tuple[int, ...] = (4,)
    solo_break_probability: float = 0.0
    entry_order: tuple[str, ...] = ()  # line entry order as texture grows

    def ordered_roles(self) -> tuple[RoleSpec, ...]:
        if not self.entry_order:
            return tuple(sorted(self.roles, key=lambda role: role.priority))
        rank = {name: index for index, name in enumerate(self.entry_order)}
        return tuple(sorted(self.roles, key=lambda role: rank.get(role.role, len(rank))))

    def role(self, name: str) -> RoleSpec | None:
        return next((item for item in self.roles if item.role == name), None)


_FUNCTIONAL = {
    1: ((4, 1.0), (6, 0.8), (2, 0.7), (5, 0.6), (3, 0.3)),
    2: ((5, 1.4), (7, 0.3), (4, 0.3)),
    3: ((6, 1.0), (4, 0.8), (2, 0.4)),
    4: ((5, 1.0), (2, 0.6), (1, 0.4), (7, 0.3)),
    5: ((1, 1.2), (6, 0.5), (4, 0.2)),
    6: ((2, 1.0), (4, 1.0), (5, 0.4), (3, 0.2)),
    7: ((1, 1.0), (3, 0.3)),
}
_JAZZ = {
    1: ((6, 1.0), (2, 1.0), (4, 0.6), (3, 0.6)),
    2: ((5, 1.8), (7, 0.2)),
    3: ((6, 1.2), (2, 0.4)),
    4: ((5, 0.6), (7, 0.6), (2, 0.4), (3, 0.4)),
    5: ((1, 1.4), (3, 0.3), (6, 0.3)),
    6: ((2, 1.6), (5, 0.3)),
    7: ((3, 0.8), (1, 0.6)),
}
_MODAL_ROCK = {
    1: ((7, 1.0), (4, 1.0), (6, 0.8), (5, 0.6)),
    4: ((1, 1.0), (5, 0.6), (7, 0.4)),
    5: ((6, 0.8), (4, 0.8), (1, 0.6)),
    6: ((7, 1.0), (4, 0.8), (3, 0.4)),
    7: ((1, 1.0), (4, 0.8)),
    3: ((6, 0.6), (7, 0.6), (4, 0.4)),
    2: ((5, 0.8), (4, 0.4)),
}
_METAL = {
    1: ((2, 0.8), (6, 1.0), (7, 0.9), (1, 0.5), (5, 0.3)),
    2: ((1, 1.2), (3, 0.3)),
    6: ((7, 1.0), (1, 0.6), (2, 0.4)),
    7: ((1, 1.0), (6, 0.5)),
    5: ((1, 0.8), (6, 0.5)),
    3: ((2, 0.5), (7, 0.5)),
    4: ((5, 0.5), (1, 0.5)),
}
_AMBIENT = {
    # Lydian/dorian colour: favour II (lydian) or IV (dorian) over the #ivø.
    1: ((2, 1.0), (5, 0.6), (6, 0.6), (3, 0.4), (4, 0.25)),
    2: ((1, 1.0), (6, 0.4), (5, 0.3)),
    3: ((6, 0.8), (2, 0.5)),
    4: ((1, 0.6), (5, 0.5)),
    5: ((1, 0.8), (2, 0.4), (6, 0.4)),
    6: ((2, 0.8), (5, 0.6), (1, 0.6)),
    7: ((1, 0.8),),
}
_ELECTRONIC = {
    6: ((4, 1.2), (1, 0.5), (5, 0.4)),
    4: ((1, 1.0), (5, 0.8), (6, 0.4)),
    1: ((5, 1.0), (6, 0.8), (4, 0.6), (3, 0.3)),
    5: ((6, 1.0), (1, 0.6), (4, 0.4)),
    3: ((6, 0.6), (4, 0.6)),
    2: ((5, 0.8), (4, 0.4)),
    7: ((1, 0.8), (6, 0.4)),
}


def _meter(text: str, grouping: tuple[int, ...] | None = None) -> Meter:
    return Meter.parse(text, grouping)


LOFI = GenreProfile(
    name="lofi",
    label="Lo-Fi",
    description="Acordes maj7/m7/9, swing moderado, batida suave e baixo econômico.",
    tempo_range=(68, 88),
    meters=((_meter("4/4"), 1.0),),
    modes=(("major", 0.5), ("dorian", 0.3), ("natural_minor", 0.2)),
    harmony=HarmonicLanguage(
        transitions=_JAZZ,
        start_degrees=((2, 1.0), (4, 0.8), (1, 0.7), (6, 0.5)),
        cadences=(("authentic", 0.5), ("plagal", 0.3), ("open", 0.3), ("deceptive", 0.2)),
        qualities={
            "major": ("maj7", "69", "maj9"),
            "minor": ("m7", "m9", "m11"),
            "dominant": ("9", "13", "7b9"),
            "half_diminished": ("m7b5",),
            "diminished": ("dim7",),
        },
        chords_per_bar=((1, 0.8), (2, 0.2)),
        devices={
            "secondary_dominant": 0.5,
            "modal_borrowing": 0.6,
            "chromatic_approach": 0.4,
            "tritone_substitution": 0.3,
            "deceptive_cadence": 0.4,
        },
        pedal_probability=0.05,
        repetition_tolerance=0.7,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(3, 5),
        swing_unit=480,
        triplet_probability=0.1,
        syncopation=0.45,
        polyrhythms=(),
        anticipation_probability=0.35,
        drum_style="lofi",
    ),
    melody=MelodicLanguage(
        strategy="relaxed",
        step_preference=0.7,
        max_leap=7,
        chromatic_approach=0.15,
        rest_probability=0.35,
        non_chord_tones=("passing", "neighbor", "anticipation", "appoggiatura"),
        repetition_limit=3,
        motif_reuse=0.6,
        contour="wave",
        register=(62, 81),
        notes_per_bar=(2.0, 5.0),
    ),
    roles=(
        RoleSpec(
            "harmony",
            "harmonic_accompaniment",
            "soft_keys",
            (4, 5, 0),
            (50, 74),
            0,
            articulations=("tenuto", "strum"),
        ),
        RoleSpec(
            "bass", "bass", "economical", (33, 32, 35), (33, 52), 0, articulations=("legato",)
        ),
        RoleSpec("drums", "primary_percussion", "lofi", (0,), (35, 81), 1, percussion=True),
        RoleSpec(
            "melody",
            "primary_melody",
            "relaxed",
            (11, 4, 26),
            (62, 81),
            1,
            articulations=("legato", "tenuto"),
        ),
        RoleSpec("pad", "pad", "sustain_open", (89, 88), (55, 76), 2, 0.6),
        RoleSpec("counter", "countermelody", "response", (26, 24), (55, 72), 3, 0.6),
    ),
    formation=(2, 4, 6),
    entry_order=("melody", "harmony", "bass", "drums", "pad", "counter"),
    dynamics=(40, 88),
    humanize_ticks=24,
    humanize_velocity=9,
    laid_back_ticks=18,
    affinity={
        "energy": 0.3,
        "tension": 0.3,
        "rhythmic_density": 0.4,
        "harmonic_complexity": 0.6,
        "texture_density": 0.4,
        "syncopation": 0.5,
        "stability": 0.7,
        "brightness": 0.35,
    },
    phrase_measures=(4,),
)

JAZZ = GenreProfile(
    name="jazz",
    label="Jazz",
    description="ii–V–I, extensões e dominantes alterados, trítono, walking bass e comping.",
    tempo_range=(110, 180),
    meters=((_meter("4/4"), 0.85), (_meter("3/4"), 0.15)),
    modes=(("major", 0.6), ("dorian", 0.25), ("melodic_minor", 0.15)),
    harmony=HarmonicLanguage(
        transitions=_JAZZ,
        start_degrees=((1, 0.6), (2, 1.0), (3, 0.4), (6, 0.3)),
        cadences=(("authentic", 0.7), ("deceptive", 0.2), ("half", 0.1)),
        qualities={
            "major": ("maj7", "6", "maj9", "69"),
            "minor": ("m7", "m9", "m11"),
            "dominant": ("7", "9", "13", "7b9", "7alt", "7#11"),
            "half_diminished": ("m7b5",),
            "diminished": ("dim7",),
        },
        chords_per_bar=((1, 0.5), (2, 0.5)),
        devices={
            "secondary_dominant": 0.9,
            "tonicization": 0.8,
            "tritone_substitution": 0.9,
            "altered_dominant": 0.8,
            "chromatic_approach": 0.6,
            "passing_diminished": 0.5,
            "secondary_leading_tone": 0.3,
            "modal_borrowing": 0.3,
            "deceptive_cadence": 0.4,
        },
        pedal_probability=0.05,
        repetition_tolerance=0.35,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(2, 3),
        swing_unit=480,
        triplet_probability=0.25,
        syncopation=0.7,
        polyrhythms=((3, 2),),
        anticipation_probability=0.45,
        drum_style="swing",
    ),
    melody=MelodicLanguage(
        strategy="improv",
        step_preference=0.65,
        max_leap=9,
        chromatic_approach=0.45,
        rest_probability=0.2,
        non_chord_tones=("passing", "neighbor", "chromatic_approach", "anticipation", "enclosure"),
        repetition_limit=2,
        motif_reuse=0.35,
        contour="wave",
        register=(60, 86),
        notes_per_bar=(4.0, 8.0),
    ),
    roles=(
        RoleSpec("bass", "bass", "walking", (32, 33), (28, 55), 0, articulations=("legato",)),
        RoleSpec(
            "harmony",
            "harmonic_accompaniment",
            "comping",
            (0, 4, 26),
            (50, 76),
            0,
            articulations=("staccato", "tenuto"),
        ),
        RoleSpec("drums", "primary_percussion", "swing", (0,), (35, 81), 1, percussion=True),
        RoleSpec(
            "melody",
            "primary_melody",
            "improv",
            (65, 66, 56, 11),
            (58, 86),
            1,
            articulations=("legato", "staccato", "accent", "ornament"),
        ),
        RoleSpec(
            "counter",
            "countermelody",
            "guide_tones",
            (57, 66, 64),
            (50, 72),
            2,
            0.7,
            articulations=("legato",),
        ),
    ),
    formation=(2, 4, 5),
    entry_order=("melody", "bass", "harmony", "drums", "counter"),
    dynamics=(48, 104),
    humanize_ticks=16,
    humanize_velocity=12,
    laid_back_ticks=8,
    affinity={
        "energy": 0.5,
        "tension": 0.55,
        "rhythmic_density": 0.6,
        "harmonic_complexity": 0.85,
        "texture_density": 0.55,
        "syncopation": 0.7,
        "stability": 0.45,
        "brightness": 0.5,
    },
    phrase_measures=(4, 8),
    solo_break_probability=0.12,
)

AMBIENT = GenreProfile(
    name="ambient",
    label="Ambient",
    description="Sustentação, poucos ataques, voicings abertos, modalismo e pedais.",
    tempo_range=(56, 76),
    meters=((_meter("4/4"), 0.6), (_meter("3/4"), 0.2), (_meter("6/8"), 0.2)),
    modes=(("lydian", 0.4), ("dorian", 0.3), ("major", 0.2), ("aeolian", 0.1)),
    harmony=HarmonicLanguage(
        transitions=_AMBIENT,
        start_degrees=((1, 1.0), (2, 0.5), (6, 0.4)),
        cadences=(("plagal", 0.5), ("open", 0.4), ("modal", 0.2)),
        qualities={
            "major": ("add9", "maj7", "maj7#11", "69"),
            "minor": ("madd9", "m9", "m11"),
            "dominant": ("sus2", "sus4", "9"),
            "half_diminished": ("m7b5",),
            "diminished": ("sus2",),
        },
        chords_per_bar=((1, 1.0),),
        devices={"modal_borrowing": 0.5, "suspension_chord": 0.4},
        pedal_probability=0.6,
        repetition_tolerance=0.8,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=960,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.1,
        polyrhythms=((3, 2), (4, 3)),
        anticipation_probability=0.1,
        drum_style="ambient",
    ),
    melody=MelodicLanguage(
        strategy="long_tones",
        step_preference=0.6,
        max_leap=7,
        chromatic_approach=0.0,
        rest_probability=0.45,
        non_chord_tones=("suspension", "neighbor"),
        repetition_limit=2,
        motif_reuse=0.5,
        contour="arch",
        register=(64, 84),
        notes_per_bar=(0.75, 2.5),
    ),
    roles=(
        RoleSpec(
            "pad", "pad", "sustain_open", (89, 94, 88, 92), (48, 79), 0, articulations=("sustain",)
        ),
        RoleSpec(
            "bass",
            "harmonic_pedal",
            "pedal",
            (89, 38, 42),
            (31, 50),
            1,
            0.5,
            articulations=("sustain",),
        ),
        RoleSpec("arpeggio", "texture", "shimmer", (98, 11, 46), (67, 91), 1, 0.5),
        RoleSpec(
            "melody",
            "primary_melody",
            "long_tones",
            (73, 92, 52),
            (64, 84),
            2,
            articulations=("legato", "sustain"),
        ),
        RoleSpec("harmony", "harmonic_accompaniment", "sustain", (88, 49), (52, 74), 3, 0.5),
        RoleSpec(
            "drums", "complementary_percussion", "ambient", (0,), (35, 81), 4, 0.4, percussion=True
        ),
    ),
    formation=(2, 3, 5),
    entry_order=("pad", "melody", "bass", "arpeggio", "harmony", "drums"),
    dynamics=(30, 72),
    humanize_ticks=30,
    humanize_velocity=6,
    laid_back_ticks=0,
    affinity={
        "energy": 0.12,
        "tension": 0.25,
        "rhythmic_density": 0.1,
        "harmonic_complexity": 0.45,
        "texture_density": 0.5,
        "syncopation": 0.1,
        "stability": 0.85,
        "brightness": 0.45,
    },
    phrase_measures=(4, 8),
)

ROCK = GenreProfile(
    name="rock",
    label="Rock",
    description="Power chords, riffs procedurais, baixo travado no bumbo e backbeat.",
    tempo_range=(100, 144),
    meters=((_meter("4/4"), 0.9), (_meter("12/8"), 0.1)),
    modes=(("mixolydian", 0.35), ("aeolian", 0.35), ("major", 0.3)),
    harmony=HarmonicLanguage(
        transitions=_MODAL_ROCK,
        start_degrees=((1, 1.0), (6, 0.4), (4, 0.3)),
        cadences=(("modal", 0.4), ("authentic", 0.3), ("plagal", 0.3)),
        qualities={
            "major": ("power", "maj", "add9"),
            "minor": ("power", "min"),
            "dominant": ("power", "maj", "7"),
            "half_diminished": ("power",),
            "diminished": ("power",),
        },
        chords_per_bar=((1, 0.6), (2, 0.4)),
        devices={"modal_borrowing": 0.6, "secondary_dominant": 0.2, "suspension_chord": 0.3},
        pedal_probability=0.15,
        repetition_tolerance=0.85,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.4,
        polyrhythms=(),
        anticipation_probability=0.4,
        drum_style="rock",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.55,
        max_leap=7,
        chromatic_approach=0.1,
        rest_probability=0.25,
        non_chord_tones=("passing", "neighbor", "anticipation"),
        repetition_limit=4,
        motif_reuse=0.8,
        contour="riff",
        register=(52, 76),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "rock", (0,), (35, 81), 0, percussion=True),
        RoleSpec("bass", "bass", "riff_lock", (34, 33), (28, 52), 0, articulations=("staccato",)),
        RoleSpec(
            "harmony",
            "rhythmic_accompaniment",
            "power",
            (29, 30),
            (40, 67),
            0,
            articulations=("marcato", "staccato"),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "riff",
            (30, 29, 81),
            (52, 79),
            1,
            articulations=("accent", "legato", "glissando", "bend"),
        ),
        RoleSpec("counter", "melodic_response", "response", (27, 25), (55, 74), 2, 0.6),
        RoleSpec("pad", "harmonic_reinforcement", "sustain_open", (16, 18), (52, 74), 3, 0.5),
    ),
    formation=(2, 4, 6),
    entry_order=("harmony", "melody", "drums", "bass", "counter", "pad"),
    dynamics=(64, 118),
    humanize_ticks=10,
    humanize_velocity=10,
    laid_back_ticks=0,
    affinity={
        "energy": 0.7,
        "tension": 0.55,
        "rhythmic_density": 0.65,
        "harmonic_complexity": 0.3,
        "texture_density": 0.65,
        "syncopation": 0.4,
        "stability": 0.55,
        "brightness": 0.6,
    },
    phrase_measures=(4,),
)

HARD_ROCK = GenreProfile(
    name="hard_rock",
    label="Hard Rock",
    description=(
        "Riffs de escala blues que desenham a progressão, power chords, backbeat com "
        "swing opcional (shuffle), baixo boogie e solos com bends."
    ),
    tempo_range=(96, 150),
    meters=((_meter("4/4"), 1.0),),
    modes=(("mixolydian", 0.4), ("major", 0.3), ("aeolian", 0.3)),
    harmony=HarmonicLanguage(
        transitions=_MODAL_ROCK,
        start_degrees=((1, 1.0),),
        cadences=(("plagal", 0.5), ("modal", 0.5)),
        qualities={
            "major": ("power",),
            "minor": ("power",),
            "dominant": ("power",),
            "half_diminished": ("power",),
            "diminished": ("power",),
        },
        chords_per_bar=((1, 0.7), (2, 0.3)),
        devices={"modal_borrowing": 0.5},
        pedal_probability=0.2,
        repetition_tolerance=0.9,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.45,
        polyrhythms=(),
        anticipation_probability=0.45,
        drum_style="rock",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.55,
        max_leap=7,
        chromatic_approach=0.15,
        rest_probability=0.25,
        non_chord_tones=("passing", "neighbor", "anticipation"),
        repetition_limit=4,
        motif_reuse=0.8,
        contour="riff",
        register=(55, 81),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "rock", (0,), (35, 81), 0, percussion=True),
        RoleSpec("bass", "bass", "riff_lock", (34, 33), (28, 52), 0, articulations=("staccato",)),
        RoleSpec(
            "harmony",
            "rhythmic_accompaniment",
            "power",
            (30, 29),
            (40, 67),
            0,
            articulations=("palm_mute", "accent"),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "riff",
            (29, 30),
            (55, 81),
            1,
            articulations=("accent", "legato", "bend"),
        ),
        RoleSpec("counter", "melodic_response", "response", (30, 29), (55, 76), 2, 0.6),
    ),
    formation=(3, 4, 5),
    entry_order=("harmony", "drums", "bass", "melody", "counter"),
    dynamics=(70, 120),
    humanize_ticks=10,
    humanize_velocity=10,
    laid_back_ticks=0,
    affinity={
        "energy": 0.75,
        "tension": 0.5,
        "rhythmic_density": 0.65,
        "harmonic_complexity": 0.25,
        "texture_density": 0.65,
        "syncopation": 0.45,
        "stability": 0.6,
        "brightness": 0.65,
    },
    phrase_measures=(4,),
)

BLUES_ROCK = GenreProfile(
    name="blues_rock",
    label="Blues Rock",
    description=(
        "Formas de blues de 12, 8 e 16 compassos com sétimas dominantes, linhas AAB "
        "respondidas pela guitarra, boogie, walking bass e solos em vários coros."
    ),
    tempo_range=(84, 150),
    meters=((_meter("4/4"), 1.0),),
    modes=(("mixolydian", 0.7), ("aeolian", 0.3)),
    harmony=HarmonicLanguage(
        transitions=_MODAL_ROCK,
        start_degrees=((1, 1.0),),
        cadences=(("plagal", 0.5), ("modal", 0.5)),
        qualities={
            "major": ("power",),
            "minor": ("power",),
            "dominant": ("power",),
            "half_diminished": ("power",),
            "diminished": ("power",),
        },
        chords_per_bar=((1, 0.7), (2, 0.3)),
        devices={"modal_borrowing": 0.5},
        pedal_probability=0.2,
        repetition_tolerance=0.9,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.45,
        polyrhythms=(),
        anticipation_probability=0.45,
        drum_style="rock",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.55,
        max_leap=7,
        chromatic_approach=0.15,
        rest_probability=0.25,
        non_chord_tones=("passing", "neighbor", "anticipation"),
        repetition_limit=4,
        motif_reuse=0.8,
        contour="riff",
        register=(55, 81),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "rock", (0,), (35, 81), 0, percussion=True),
        RoleSpec("bass", "bass", "riff_lock", (34, 33), (28, 52), 0, articulations=("staccato",)),
        RoleSpec(
            "harmony",
            "rhythmic_accompaniment",
            "power",
            (30, 29),
            (40, 67),
            0,
            articulations=("palm_mute", "accent"),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "riff",
            (29, 30),
            (55, 81),
            1,
            articulations=("accent", "legato", "bend"),
        ),
        RoleSpec("counter", "melodic_response", "response", (30, 29), (55, 76), 2, 0.6),
    ),
    formation=(3, 4, 5),
    entry_order=("harmony", "drums", "bass", "melody", "counter"),
    dynamics=(70, 120),
    humanize_ticks=10,
    humanize_velocity=10,
    laid_back_ticks=0,
    affinity={
        "energy": 0.65,
        "tension": 0.5,
        "rhythmic_density": 0.65,
        "harmonic_complexity": 0.35,
        "texture_density": 0.65,
        "syncopation": 0.45,
        "stability": 0.6,
        "brightness": 0.65,
    },
    phrase_measures=(4,),
)

PROGRESSIVE_ROCK = GenreProfile(
    name="progressive_rock",
    label="Progressive Rock",
    description=(
        "Suíte em movimentos com temas que retornam transformados, compassos ímpares, "
        "ostinato polimétrico, órgão Hammond, pad de Mellotron e solos longos."
    ),
    tempo_range=(84, 138),
    meters=((_meter("4/4"), 0.6), (_meter("7/8", (2, 2, 3)), 0.2), (_meter("5/4", (3, 2)), 0.2)),
    modes=(("dorian", 0.3), ("aeolian", 0.3), ("lydian", 0.2), ("major", 0.2)),
    harmony=HarmonicLanguage(
        transitions=_MODAL_ROCK,
        start_degrees=((1, 1.0),),
        cadences=(("plagal", 0.5), ("modal", 0.5)),
        qualities={
            "major": ("maj7", "add9", "maj9"),
            "minor": ("m9", "m7", "m11"),
            "dominant": ("9", "sus4"),
            "half_diminished": ("m7b5",),
            "diminished": ("dim",),
        },
        chords_per_bar=((1, 0.7), (2, 0.3)),
        devices={"modal_borrowing": 0.5},
        pedal_probability=0.2,
        repetition_tolerance=0.9,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.45,
        polyrhythms=(),
        anticipation_probability=0.45,
        drum_style="rock",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.55,
        max_leap=7,
        chromatic_approach=0.15,
        rest_probability=0.25,
        non_chord_tones=("passing", "neighbor", "anticipation"),
        repetition_limit=4,
        motif_reuse=0.8,
        contour="riff",
        register=(55, 81),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "rock", (0,), (35, 81), 0, percussion=True),
        RoleSpec("bass", "bass", "ostinato", (34, 33), (28, 55), 0, articulations=("normal",)),
        RoleSpec(
            "harmony",
            "harmonic_accompaniment",
            "organ",
            (17, 18),
            (48, 72),
            0,
            articulations=("legato", "accent"),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "theme",
            (81, 30),
            (55, 84),
            1,
            articulations=("legato", "accent", "vibrato"),
        ),
        RoleSpec("pad", "pad", "sustain_open", (49, 53), (52, 76), 1, 0.7),
        RoleSpec("counter", "countermelody", "imitation", (30, 27), (48, 74), 2, 0.6),
    ),
    formation=(3, 5, 6),
    entry_order=("harmony", "pad", "melody", "bass", "drums", "counter"),
    dynamics=(60, 116),
    humanize_ticks=8,
    humanize_velocity=8,
    laid_back_ticks=0,
    affinity={
        "energy": 0.6,
        "tension": 0.5,
        "rhythmic_density": 0.65,
        "harmonic_complexity": 0.75,
        "texture_density": 0.65,
        "syncopation": 0.45,
        "stability": 0.6,
        "brightness": 0.65,
    },
    phrase_measures=(4,),
)

ALTERNATIVE_ROCK = GenreProfile(
    name="alternative_rock",
    label="Alternative Rock",
    description=(
        "Versos contidos no baixo e bateria, refrões fortes com guitarras distorcidas, "
        "loops não funcionais e mediantes, baixo melódico e arpejos jangle."
    ),
    tempo_range=(88, 140),
    meters=((_meter("4/4"), 1.0),),
    modes=(("major", 0.4), ("aeolian", 0.35), ("mixolydian", 0.25)),
    harmony=HarmonicLanguage(
        transitions=_MODAL_ROCK,
        start_degrees=((1, 1.0),),
        cadences=(("plagal", 0.5), ("modal", 0.5)),
        qualities={
            "major": ("maj7", "add9", "maj9"),
            "minor": ("m9", "m7", "m11"),
            "dominant": ("9", "sus4"),
            "half_diminished": ("m7b5",),
            "diminished": ("dim",),
        },
        chords_per_bar=((1, 0.7), (2, 0.3)),
        devices={"modal_borrowing": 0.5},
        pedal_probability=0.2,
        repetition_tolerance=0.9,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.45,
        polyrhythms=(),
        anticipation_probability=0.45,
        drum_style="rock",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.55,
        max_leap=7,
        chromatic_approach=0.15,
        rest_probability=0.25,
        non_chord_tones=("passing", "neighbor", "anticipation"),
        repetition_limit=4,
        motif_reuse=0.8,
        contour="riff",
        register=(55, 81),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "rock", (0,), (35, 81), 0, percussion=True),
        RoleSpec("bass", "bass", "melodic", (34, 33), (28, 55), 0, articulations=("legato",)),
        RoleSpec(
            "harmony",
            "rhythmic_accompaniment",
            "jangle_power",
            (28, 30),
            (40, 76),
            0,
            articulations=("normal", "accent"),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "vocal_line",
            (29, 27),
            (55, 79),
            1,
            articulations=("legato", "accent"),
        ),
        RoleSpec("counter", "texture", "feedback", (30, 29), (64, 88), 2, 0.6),
    ),
    formation=(3, 4, 5),
    entry_order=("bass", "drums", "harmony", "melody", "counter"),
    dynamics=(60, 116),
    humanize_ticks=8,
    humanize_velocity=8,
    laid_back_ticks=0,
    affinity={
        "energy": 0.6,
        "tension": 0.5,
        "rhythmic_density": 0.65,
        "harmonic_complexity": 0.4,
        "texture_density": 0.65,
        "syncopation": 0.45,
        "stability": 0.6,
        "brightness": 0.65,
    },
    phrase_measures=(4,),
)

POP_ROCK = GenreProfile(
    name="pop_rock",
    label="Pop Rock",
    description=(
        "Harmonia funcional em maior (I–V–vi–IV, anos 50), verso, pré-refrão e refrão "
        "com gancho, middle eight, vocais de apoio, gear change e fade-out."
    ),
    tempo_range=(92, 140),
    meters=((_meter("4/4"), 1.0),),
    modes=(("major", 1.0),),
    harmony=HarmonicLanguage(
        transitions=_MODAL_ROCK,
        start_degrees=((1, 1.0),),
        cadences=(("plagal", 0.5), ("modal", 0.5)),
        qualities={
            "major": ("maj7", "add9", "maj9"),
            "minor": ("m9", "m7", "m11"),
            "dominant": ("9", "sus4"),
            "half_diminished": ("m7b5",),
            "diminished": ("dim",),
        },
        chords_per_bar=((1, 0.7), (2, 0.3)),
        devices={"modal_borrowing": 0.5},
        pedal_probability=0.2,
        repetition_tolerance=0.9,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.45,
        polyrhythms=(),
        anticipation_probability=0.45,
        drum_style="rock",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.55,
        max_leap=7,
        chromatic_approach=0.15,
        rest_probability=0.25,
        non_chord_tones=("passing", "neighbor", "anticipation"),
        repetition_limit=4,
        motif_reuse=0.8,
        contour="riff",
        register=(55, 81),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "rock", (0,), (35, 81), 0, percussion=True),
        RoleSpec("bass", "bass", "root_fifth", (34, 33), (28, 55), 0, articulations=("normal",)),
        RoleSpec(
            "harmony",
            "rhythmic_accompaniment",
            "strum",
            (25, 27),
            (48, 72),
            0,
            articulations=("normal",),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "vocal_line",
            (27, 29),
            (57, 81),
            1,
            articulations=("legato", "vibrato"),
        ),
        RoleSpec("counter", "backing_vocals", "thirds", (53, 54), (57, 84), 2, 0.7),
        RoleSpec("pad", "pad", "sustain_open", (49, 89), (52, 76), 2, 0.6),
    ),
    formation=(3, 5, 6),
    entry_order=("harmony", "drums", "bass", "melody", "counter", "pad"),
    dynamics=(60, 116),
    humanize_ticks=8,
    humanize_velocity=8,
    laid_back_ticks=0,
    affinity={
        "energy": 0.6,
        "tension": 0.5,
        "rhythmic_density": 0.65,
        "harmonic_complexity": 0.4,
        "texture_density": 0.65,
        "syncopation": 0.45,
        "stability": 0.6,
        "brightness": 0.65,
    },
    phrase_measures=(4,),
)

POWER_METAL = GenreProfile(
    name="power_metal",
    label="Power Metal",
    description=(
        "Hinos em maior ou menor harmônica, ritmo harmônico lento, gallop em palm mute, "
        "bumbo duplo em semicolcheias, refrões corais agudos e solos com sweep."
    ),
    tempo_range=(140, 190),
    meters=((_meter("4/4"), 1.0),),
    modes=(("major", 0.5), ("aeolian", 0.5)),
    harmony=HarmonicLanguage(
        transitions=_MODAL_ROCK,
        start_degrees=((1, 1.0),),
        cadences=(("plagal", 0.5), ("modal", 0.5)),
        qualities={
            "major": ("maj7", "add9", "maj9"),
            "minor": ("m9", "m7", "m11"),
            "dominant": ("9", "sus4"),
            "half_diminished": ("m7b5",),
            "diminished": ("dim",),
        },
        chords_per_bar=((1, 0.7), (2, 0.3)),
        devices={"modal_borrowing": 0.5},
        pedal_probability=0.2,
        repetition_tolerance=0.9,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.45,
        polyrhythms=(),
        anticipation_probability=0.45,
        drum_style="rock",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.55,
        max_leap=7,
        chromatic_approach=0.15,
        rest_probability=0.25,
        non_chord_tones=("passing", "neighbor", "anticipation"),
        repetition_limit=4,
        motif_reuse=0.8,
        contour="riff",
        register=(55, 81),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "double_bass", (0,), (35, 81), 0, percussion=True),
        RoleSpec("bass", "bass", "root", (34, 33), (28, 52), 0, articulations=("normal",)),
        RoleSpec(
            "harmony",
            "rhythmic_accompaniment",
            "gallop",
            (30, 29),
            (40, 72),
            0,
            articulations=("palm_mute", "accent"),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "tenor_anthem",
            (30, 81),
            (60, 88),
            1,
            articulations=("legato", "vibrato", "accent"),
        ),
        RoleSpec("counter", "choir_twin_lead", "layer", (53, 30), (52, 86), 1, 0.8),
        RoleSpec("pad", "keyboards", "sustain_open", (49, 48), (52, 79), 2, 0.7),
    ),
    formation=(3, 5, 6),
    entry_order=("harmony", "drums", "bass", "melody", "counter", "pad"),
    dynamics=(60, 116),
    humanize_ticks=8,
    humanize_velocity=8,
    laid_back_ticks=0,
    affinity={
        "energy": 0.8,
        "tension": 0.5,
        "rhythmic_density": 0.65,
        "harmonic_complexity": 0.4,
        "texture_density": 0.65,
        "syncopation": 0.45,
        "stability": 0.6,
        "brightness": 0.65,
    },
    phrase_measures=(4,),
)

SYMPHONIC_METAL = GenreProfile(
    name="symphonic_metal",
    label="Symphonic Metal",
    description=(
        "Soprano operística sobre orquestra e coro, banda com partes simples, "
        "estrofes menores, refrões em fanfarra maior com cordas rápidas."
    ),
    tempo_range=(90, 150),
    meters=((_meter("4/4"), 1.0),),
    modes=(("aeolian", 0.7), ("harmonic_minor", 0.3)),
    harmony=HarmonicLanguage(
        transitions=_MODAL_ROCK,
        start_degrees=((1, 1.0),),
        cadences=(("plagal", 0.5), ("modal", 0.5)),
        qualities={
            "major": ("maj7", "add9", "maj9"),
            "minor": ("m9", "m7", "m11"),
            "dominant": ("9", "sus4"),
            "half_diminished": ("m7b5",),
            "diminished": ("dim",),
        },
        chords_per_bar=((1, 0.7), (2, 0.3)),
        devices={"modal_borrowing": 0.5},
        pedal_probability=0.2,
        repetition_tolerance=0.9,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.45,
        polyrhythms=(),
        anticipation_probability=0.45,
        drum_style="rock",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.55,
        max_leap=7,
        chromatic_approach=0.15,
        rest_probability=0.25,
        non_chord_tones=("passing", "neighbor", "anticipation"),
        repetition_limit=4,
        motif_reuse=0.8,
        contour="riff",
        register=(55, 81),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "double_bass", (0,), (35, 81), 0, percussion=True),
        RoleSpec("bass", "bass", "root", (34, 33), (28, 52), 0, articulations=("normal",)),
        RoleSpec(
            "harmony",
            "rhythmic_accompaniment",
            "simple_chug",
            (30, 29),
            (40, 72),
            0,
            articulations=("palm_mute", "accent"),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "operatic_soprano",
            (53, 52),
            (60, 86),
            1,
            articulations=("legato", "vibrato", "accent"),
        ),
        RoleSpec("counter", "strings", "orchestral", (48, 49), (43, 88), 1, 0.85),
        RoleSpec("pad", "choir", "sustain", (52, 53), (48, 76), 2, 0.75),
    ),
    formation=(4, 5, 6),
    entry_order=("counter", "pad", "drums", "harmony", "bass", "melody"),
    dynamics=(60, 116),
    humanize_ticks=8,
    humanize_velocity=8,
    laid_back_ticks=0,
    affinity={
        "energy": 0.8,
        "tension": 0.5,
        "rhythmic_density": 0.65,
        "harmonic_complexity": 0.4,
        "texture_density": 0.85,
        "syncopation": 0.45,
        "stability": 0.6,
        "brightness": 0.5,
    },
    phrase_measures=(4,),
)

PROGRESSIVE_METAL = GenreProfile(
    name="progressive_metal",
    label="Progressive Metal",
    description=(
        "Riffs polimétricos sobre núcleo 4/4, seções em compasso ímpar, hemíola e "
        "modulação métrica, seções limpas com acordes estendidos e solos trocados."
    ),
    tempo_range=(100, 150),
    meters=((_meter("4/4"), 1.0),),
    modes=(("aeolian", 0.6), ("phrygian", 0.4)),
    harmony=HarmonicLanguage(
        transitions=_MODAL_ROCK,
        start_degrees=((1, 1.0),),
        cadences=(("plagal", 0.5), ("modal", 0.5)),
        qualities={
            "major": ("maj7", "add9", "maj9"),
            "minor": ("m9", "m7", "m11"),
            "dominant": ("9", "sus4"),
            "half_diminished": ("m7b5",),
            "diminished": ("dim",),
        },
        chords_per_bar=((1, 0.7), (2, 0.3)),
        devices={"modal_borrowing": 0.5},
        pedal_probability=0.2,
        repetition_tolerance=0.9,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.05,
        syncopation=0.45,
        polyrhythms=(),
        anticipation_probability=0.45,
        drum_style="rock",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.55,
        max_leap=7,
        chromatic_approach=0.15,
        rest_probability=0.25,
        non_chord_tones=("passing", "neighbor", "anticipation"),
        repetition_limit=4,
        motif_reuse=0.8,
        contour="riff",
        register=(55, 81),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "double_bass", (0,), (35, 81), 0, percussion=True),
        RoleSpec("bass", "bass", "riff_unison", (34, 33), (23, 52), 0, articulations=("normal",)),
        RoleSpec(
            "harmony",
            "rhythmic_accompaniment",
            "djent_riff",
            (30, 29),
            (35, 72),
            0,
            articulations=("palm_mute", "accent"),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "lead",
            (30, 81),
            (60, 88),
            1,
            articulations=("legato", "vibrato", "accent"),
        ),
        RoleSpec("counter", "lead_layer", "layer", (53, 30), (52, 86), 1, 0.8),
        RoleSpec("pad", "keyboards", "sustain_open", (49, 48), (52, 79), 2, 0.7),
    ),
    formation=(3, 5, 6),
    entry_order=("harmony", "drums", "bass", "melody", "counter", "pad"),
    dynamics=(60, 116),
    humanize_ticks=8,
    humanize_velocity=8,
    laid_back_ticks=0,
    affinity={
        "energy": 0.8,
        "tension": 0.5,
        "rhythmic_density": 0.65,
        "harmonic_complexity": 0.7,
        "texture_density": 0.65,
        "syncopation": 0.7,
        "stability": 0.35,
        "brightness": 0.65,
    },
    phrase_measures=(4,),
)

METAL = GenreProfile(
    name="metal",
    label="Metal",
    description="Riffs com pedal tone, palm mute, subdivisões rápidas e métricas irregulares.",
    tempo_range=(120, 176),
    meters=(
        (_meter("4/4"), 0.5),
        (_meter("7/8", (2, 2, 3)), 0.2),
        (_meter("5/4", (3, 2)), 0.15),
        (_meter("12/8"), 0.15),
    ),
    modes=(("phrygian", 0.4), ("aeolian", 0.4), ("harmonic_minor", 0.2)),
    harmony=HarmonicLanguage(
        transitions=_METAL,
        start_degrees=((1, 1.0),),
        cadences=(("phrygian", 0.4), ("modal", 0.4), ("authentic", 0.2)),
        qualities={
            "major": ("power",),
            "minor": ("power", "min"),
            "dominant": ("power", "7b9"),
            "half_diminished": ("power", "dim"),
            "diminished": ("dim", "power"),
        },
        chords_per_bar=((1, 0.5), (2, 0.5)),
        devices={"modal_borrowing": 0.3, "secondary_leading_tone": 0.2},
        pedal_probability=0.55,
        repetition_tolerance=0.9,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=240,
        swing=Fraction(1, 2),
        swing_unit=240,
        triplet_probability=0.1,
        syncopation=0.6,
        polyrhythms=((3, 2), (4, 3)),
        anticipation_probability=0.3,
        drum_style="metal",
    ),
    melody=MelodicLanguage(
        strategy="riff",
        step_preference=0.6,
        max_leap=7,
        chromatic_approach=0.25,
        rest_probability=0.15,
        non_chord_tones=("passing", "chromatic_approach", "neighbor"),
        repetition_limit=8,
        motif_reuse=0.85,
        contour="riff",
        register=(40, 70),
        notes_per_bar=(6.0, 14.0),
    ),
    roles=(
        RoleSpec(
            "harmony",
            "rhythmic_accompaniment",
            "palm_riff",
            (30, 29, 28),
            (38, 64),
            0,
            articulations=("palm_mute", "marcato"),
        ),
        RoleSpec("drums", "primary_percussion", "metal", (0,), (35, 81), 0, percussion=True),
        RoleSpec(
            "bass", "bass", "riff_lock", (34, 33, 38), (26, 50), 0, articulations=("staccato",)
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "riff",
            (30, 81, 29),
            (52, 82),
            1,
            articulations=("legato", "accent", "tremolo", "trill", "bend"),
        ),
        RoleSpec("pad", "harmonic_reinforcement", "sustain_open", (19, 52, 91), (48, 72), 2, 0.5),
        RoleSpec("counter", "countermelody", "contrary", (29, 30), (50, 74), 3, 0.5),
    ),
    formation=(2, 4, 6),
    entry_order=("harmony", "drums", "bass", "melody", "pad", "counter"),
    dynamics=(72, 124),
    humanize_ticks=6,
    humanize_velocity=8,
    laid_back_ticks=0,
    affinity={
        "energy": 0.92,
        "tension": 0.85,
        "rhythmic_density": 0.9,
        "harmonic_complexity": 0.35,
        "texture_density": 0.8,
        "syncopation": 0.6,
        "stability": 0.4,
        "brightness": 0.5,
    },
    phrase_measures=(4,),
)

ELECTRONIC = GenreProfile(
    name="electronic",
    label="Electronic",
    description="Arpejos, ostinatos, synth bass e camadas com repetição transformada.",
    tempo_range=(116, 132),
    meters=((_meter("4/4"), 1.0),),
    modes=(("natural_minor", 0.45), ("dorian", 0.25), ("major", 0.3)),
    harmony=HarmonicLanguage(
        transitions=_ELECTRONIC,
        start_degrees=((6, 1.0), (1, 0.8), (4, 0.5)),
        cadences=(("open", 0.5), ("modal", 0.3), ("authentic", 0.2)),
        qualities={
            "major": ("maj", "add9", "maj7"),
            "minor": ("min", "m7", "madd9"),
            "dominant": ("maj", "sus4", "7"),
            "half_diminished": ("dim",),
            "diminished": ("dim",),
        },
        chords_per_bar=((1, 1.0),),
        devices={"modal_borrowing": 0.4, "suspension_chord": 0.5},
        pedal_probability=0.3,
        repetition_tolerance=0.95,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=240,
        swing=Fraction(1, 2),
        swing_unit=240,
        triplet_probability=0.0,
        syncopation=0.55,
        polyrhythms=((3, 2),),
        anticipation_probability=0.35,
        drum_style="electronic",
    ),
    melody=MelodicLanguage(
        strategy="hook",
        step_preference=0.5,
        max_leap=12,
        chromatic_approach=0.0,
        rest_probability=0.3,
        non_chord_tones=("passing", "neighbor"),
        repetition_limit=4,
        motif_reuse=0.85,
        contour="hook",
        register=(64, 88),
        notes_per_bar=(3.0, 8.0),
    ),
    roles=(
        RoleSpec("drums", "primary_percussion", "electronic", (0,), (35, 81), 0, percussion=True),
        RoleSpec(
            "bass", "bass", "synth_ostinato", (38, 39), (28, 52), 0, articulations=("staccato",)
        ),
        RoleSpec(
            "arpeggio", "arpeggio", "arp_up", (81, 80, 98), (60, 88), 1, articulations=("staccato",)
        ),
        RoleSpec("pad", "pad", "sustain_open", (90, 89, 95), (52, 79), 1),
        RoleSpec(
            "melody",
            "primary_melody",
            "hook",
            (80, 81, 87),
            (64, 88),
            2,
            articulations=("staccato", "legato", "portamento"),
        ),
        RoleSpec("harmony", "rhythmic_accompaniment", "stabs", (90, 50), (55, 76), 3, 0.7),
        RoleSpec("counter", "melodic_response", "response", (98, 100), (64, 86), 4, 0.5),
    ),
    formation=(2, 5, 7),
    entry_order=("drums", "bass", "melody", "arpeggio", "pad", "harmony", "counter"),
    dynamics=(56, 112),
    humanize_ticks=0,
    humanize_velocity=4,
    laid_back_ticks=0,
    affinity={
        "energy": 0.65,
        "tension": 0.45,
        "rhythmic_density": 0.8,
        "harmonic_complexity": 0.4,
        "texture_density": 0.6,
        "syncopation": 0.55,
        "stability": 0.7,
        "brightness": 0.75,
    },
    phrase_measures=(4, 8),
)

CLASSICAL = GenreProfile(
    name="classical",
    label="Classical",
    description="Harmonia funcional, antecedente/consequente, contraponto e câmara.",
    tempo_range=(72, 116),
    meters=((_meter("4/4"), 0.4), (_meter("3/4"), 0.3), (_meter("6/8"), 0.2), (_meter("2/4"), 0.1)),
    modes=(("major", 0.6), ("harmonic_minor", 0.4)),
    harmony=HarmonicLanguage(
        transitions=_FUNCTIONAL,
        start_degrees=((1, 1.0),),
        cadences=(("authentic", 0.6), ("half", 0.25), ("plagal", 0.1), ("deceptive", 0.15)),
        qualities={
            "major": ("maj",),
            "minor": ("min",),
            "dominant": ("maj", "7"),
            "half_diminished": ("dim", "m7b5"),
            "diminished": ("dim", "dim7"),
        },
        chords_per_bar=((1, 0.6), (2, 0.4)),
        devices={
            "secondary_dominant": 0.6,
            "secondary_leading_tone": 0.4,
            "tonicization": 0.4,
            "deceptive_cadence": 0.3,
            "suspension_chord": 0.3,
        },
        pedal_probability=0.15,
        repetition_tolerance=0.3,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.08,
        syncopation=0.15,
        polyrhythms=(),
        anticipation_probability=0.15,
        drum_style="none",
    ),
    melody=MelodicLanguage(
        strategy="lyrical",
        step_preference=0.78,
        max_leap=8,
        chromatic_approach=0.05,
        rest_probability=0.1,
        non_chord_tones=("passing", "neighbor", "suspension", "appoggiatura", "anticipation"),
        repetition_limit=2,
        motif_reuse=0.7,
        contour="arch",
        register=(64, 88),
        notes_per_bar=(3.0, 7.0),
    ),
    roles=(
        RoleSpec(
            "melody",
            "primary_melody",
            "lyrical",
            (40, 73, 68),
            (62, 88),
            0,
            articulations=("legato", "tenuto", "trill", "ornament"),
        ),
        RoleSpec("bass", "bass", "functional", (42, 70), (36, 60), 0, articulations=("legato",)),
        RoleSpec("harmony", "harmonic_accompaniment", "alberti", (0, 46), (48, 72), 1),
        RoleSpec(
            "counter",
            "countermelody",
            "contrary",
            (41, 71, 42),
            (53, 74),
            1,
            articulations=("legato",),
        ),
        RoleSpec(
            "pad",
            "harmonic_reinforcement",
            "sustain",
            (48, 49),
            (52, 72),
            3,
            0.5,
            articulations=("sustain",),
        ),
    ),
    formation=(2, 4, 5),
    entry_order=("melody", "bass", "harmony", "counter", "pad"),
    dynamics=(36, 100),
    humanize_ticks=14,
    humanize_velocity=8,
    laid_back_ticks=0,
    affinity={
        "energy": 0.4,
        "tension": 0.45,
        "rhythmic_density": 0.45,
        "harmonic_complexity": 0.55,
        "texture_density": 0.45,
        "syncopation": 0.2,
        "stability": 0.65,
        "brightness": 0.55,
    },
    phrase_measures=(4, 8),
    solo_break_probability=0.06,
)

ORCHESTRAL = GenreProfile(
    name="orchestral",
    label="Orchestral",
    description="Famílias de cordas, madeiras, metais e percussão com reforço seletivo.",
    tempo_range=(66, 108),
    meters=(
        (_meter("4/4"), 0.5),
        (_meter("3/4"), 0.2),
        (_meter("6/8"), 0.15),
        (_meter("9/8"), 0.15),
    ),
    modes=(("natural_minor", 0.4), ("major", 0.35), ("dorian", 0.25)),
    harmony=HarmonicLanguage(
        transitions={**_FUNCTIONAL, 6: ((4, 1.0), (7, 0.6), (3, 0.6), (2, 0.5))},
        start_degrees=((1, 1.0), (6, 0.4)),
        cadences=(("authentic", 0.4), ("plagal", 0.3), ("deceptive", 0.2), ("half", 0.2)),
        qualities={
            "major": ("maj", "add9"),
            "minor": ("min", "madd9"),
            "dominant": ("maj", "7", "sus4"),
            "half_diminished": ("dim",),
            "diminished": ("dim7",),
        },
        chords_per_bar=((1, 0.8), (2, 0.2)),
        devices={
            "modal_borrowing": 0.7,
            "secondary_dominant": 0.4,
            "deceptive_cadence": 0.5,
            "suspension_chord": 0.4,
            "tonicization": 0.3,
        },
        pedal_probability=0.35,
        repetition_tolerance=0.4,
    ),
    rhythm=RhythmicLanguage(
        melody_grid=480,
        swing=Fraction(1, 2),
        swing_unit=480,
        triplet_probability=0.12,
        syncopation=0.2,
        polyrhythms=((3, 2),),
        anticipation_probability=0.15,
        drum_style="orchestral",
    ),
    melody=MelodicLanguage(
        strategy="lyrical",
        step_preference=0.72,
        max_leap=9,
        chromatic_approach=0.05,
        rest_probability=0.15,
        non_chord_tones=("passing", "neighbor", "suspension", "appoggiatura"),
        repetition_limit=2,
        motif_reuse=0.7,
        contour="arch",
        register=(62, 88),
        notes_per_bar=(2.0, 6.0),
    ),
    roles=(
        RoleSpec(
            "harmony",
            "harmonic_accompaniment",
            "section",
            (48, 49, 44),
            (48, 76),
            0,
            articulations=("sustain", "tremolo", "pizzicato"),
        ),
        RoleSpec(
            "bass",
            "bass",
            "orchestral_low",
            (43, 42, 58),
            (28, 55),
            0,
            articulations=("legato", "pizzicato"),
        ),
        RoleSpec(
            "melody",
            "primary_melody",
            "lyrical",
            (40, 73, 60, 68),
            (62, 88),
            1,
            articulations=("legato", "marcato", "trill"),
        ),
        RoleSpec(
            "counter",
            "countermelody",
            "contrary",
            (60, 42, 70, 71),
            (50, 74),
            1,
            articulations=("legato",),
        ),
        RoleSpec(
            "arpeggio", "arpeggio", "harp", (46,), (48, 88), 2, 0.6, articulations=("glissando",)
        ),
        RoleSpec(
            "reinforcement",
            "musical_accent",
            "brass_hits",
            (61, 57, 56),
            (48, 74),
            3,
            0.5,
            articulations=("marcato",),
        ),
        RoleSpec("timpani", "musical_accent", "timpani", (47,), (36, 55), 3, 0.5),
        RoleSpec(
            "drums",
            "complementary_percussion",
            "orchestral",
            (0,),
            (35, 81),
            4,
            0.4,
            percussion=True,
        ),
    ),
    formation=(2, 5, 8),
    entry_order=(
        "melody",
        "harmony",
        "bass",
        "counter",
        "arpeggio",
        "reinforcement",
        "timpani",
        "drums",
    ),
    dynamics=(32, 120),
    humanize_ticks=18,
    humanize_velocity=8,
    laid_back_ticks=0,
    affinity={
        "energy": 0.6,
        "tension": 0.65,
        "rhythmic_density": 0.5,
        "harmonic_complexity": 0.55,
        "texture_density": 0.85,
        "syncopation": 0.25,
        "stability": 0.5,
        "brightness": 0.55,
    },
    phrase_measures=(4, 8),
)

GENRES: dict[str, GenreProfile] = {
    profile.name: profile
    for profile in (
        LOFI,
        JAZZ,
        AMBIENT,
        ROCK,
        METAL,
        ELECTRONIC,
        CLASSICAL,
        ORCHESTRAL,
        HARD_ROCK,
        PROGRESSIVE_ROCK,
        ALTERNATIVE_ROCK,
        BLUES_ROCK,
        POP_ROCK,
        POWER_METAL,
        PROGRESSIVE_METAL,
        SYMPHONIC_METAL,
    )
}
GENRE_NAMES = tuple(GENRES)
# Genres the automatic (telemetry-driven) selection may choose. Styles with
# specialized engines are manual-only until validated by ear, so automatic behaviour —
# including the Windows validation server — is unchanged.
AUTO_GENRES = ("lofi", "jazz", "ambient", "rock", "metal", "electronic", "classical", "orchestral")


def get_genre(name: str) -> GenreProfile:
    try:
        return GENRES[name.strip().lower()]
    except (KeyError, AttributeError) as exc:
        raise ValueError(f"Gênero desconhecido: {name!r}. Disponíveis: {GENRE_NAMES}.") from exc
