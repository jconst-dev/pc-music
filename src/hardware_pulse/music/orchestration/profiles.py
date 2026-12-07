"""Typed musical recommendations for GM programs, not acoustic measurements."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from hardware_pulse.music.orchestration.catalog import (
    GM_PROGRAMS,
    InstrumentFamily,
)


class MusicalRole(StrEnum):
    PRIMARY_MELODY = "primary_melody"
    SECONDARY_MELODY = "secondary_melody"
    COUNTERMELODY = "countermelody"
    BASS = "bass"
    HARMONIC_ACCOMPANIMENT = "harmonic_accompaniment"
    RHYTHMIC_ACCOMPANIMENT = "rhythmic_accompaniment"
    PAD = "pad"
    TEXTURE = "texture"
    ARPEGGIO = "arpeggio"
    OSTINATO = "ostinato"
    PRIMARY_PERCUSSION = "primary_percussion"
    COMPLEMENTARY_PERCUSSION = "complementary_percussion"
    ORNAMENT = "ornament"
    MELODIC_RESPONSE = "melodic_response"
    HARMONIC_REINFORCEMENT = "harmonic_reinforcement"
    MUSICAL_ACCENT = "musical_accent"
    HARMONIC_PEDAL = "harmonic_pedal"


class Articulation(StrEnum):
    LEGATO = "legato"
    STACCATO = "staccato"
    TENUTO = "tenuto"
    MARCATO = "marcato"
    ACCENT = "accent"
    PORTATO = "portato"
    VIBRATO = "vibrato"
    TREMOLO = "tremolo"
    PIZZICATO = "pizzicato"
    ARPEGGIO = "arpeggio"
    GLISSANDO = "glissando"
    PORTAMENTO = "portamento"
    TRILL = "trill"
    ORNAMENT = "ornament"
    STRUM = "strum"
    SUSTAIN = "sustain"
    EXPRESSIVE_REST = "expressive_rest"


class ArticulationRealization(StrEnum):
    MIDI_DURATION_VELOCITY_TIMING = "midi_duration_velocity_timing"
    MIDI_CONTROL_CHANGE = "midi_control_change"
    MIDI_PITCH_BEND = "midi_pitch_bend"
    PRESET_OR_BANK_DEPENDENT = "preset_or_bank_dependent"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class ArticulationCapability:
    articulation: Articulation
    realization: ArticulationRealization
    supported_by_current_engine: bool
    fallback: str
    evidence: str


@dataclass(frozen=True, slots=True)
class InstrumentProfile:
    profile_id: str
    program_index_0_based: int
    program_number_1_based: int
    name: str
    family: InstrumentFamily
    recommended_range: tuple[int, int]
    preferred_register: tuple[int, int]
    comfortable_tessitura: tuple[int, int]
    melodic: bool
    harmonic: bool
    rhythmic: bool
    recommended_polyphony: int
    maximum_recommended_voices: int
    minimum_duration_beats: float
    maximum_duration_beats: float
    minimum_attack_spacing_beats: float
    velocity_range: tuple[int, int]
    sustains: bool
    attack_character: str
    release_character: str
    dynamic_sensitivity: str
    compatible_roles: frozenset[MusicalRole]
    articulations: tuple[ArticulationCapability, ...]
    repetition_limit_per_phrase: int
    expression_methods: tuple[str, ...]
    idiomatic_constraints: tuple[str, ...]
    values_are_heuristics: bool = True

    def __post_init__(self) -> None:
        if not 0 <= self.program_index_0_based <= 127:
            raise ValueError("profile program index must be 0..127")
        if self.program_number_1_based != self.program_index_0_based + 1:
            raise ValueError("Human and MIDI program numbers are inconsistent")
        for low, high in (
            self.recommended_range,
            self.preferred_register,
            self.comfortable_tessitura,
        ):
            if not 0 <= low <= high <= 127:
                raise ValueError("Profile pitch ranges must be MIDI pitches 0..127")
        if (
            not self.recommended_range[0]
            <= self.comfortable_tessitura[0]
            <= (self.comfortable_tessitura[1])
            <= self.recommended_range[1]
        ):
            raise ValueError("Comfortable tessitura must be inside the recommended range")
        if self.recommended_polyphony < 1 or self.maximum_recommended_voices < 1:
            raise ValueError("Recommended voice limits must be positive")
        if self.recommended_polyphony > self.maximum_recommended_voices:
            raise ValueError("Recommended polyphony cannot exceed its profile voice limit")


_FAMILY_GUIDANCE: dict[
    InstrumentFamily, tuple[tuple[int, int], tuple[int, int], int, int, float, float, bool]
] = {
    InstrumentFamily.PIANO: ((21, 108), (48, 84), 8, 16, 0.125, 8.0, True),
    InstrumentFamily.CHROMATIC_PERCUSSION: ((36, 96), (60, 84), 4, 8, 0.125, 4.0, False),
    InstrumentFamily.ORGAN: ((36, 96), (48, 84), 8, 16, 0.125, 8.0, True),
    InstrumentFamily.GUITAR: ((40, 88), (52, 79), 4, 6, 0.125, 4.0, False),
    InstrumentFamily.BASS: ((28, 76), (36, 60), 1, 4, 0.125, 4.0, False),
    InstrumentFamily.STRINGS: ((40, 100), (48, 84), 4, 12, 0.25, 12.0, True),
    InstrumentFamily.ENSEMBLE: ((40, 100), (48, 84), 6, 16, 0.25, 12.0, True),
    InstrumentFamily.BRASS: ((40, 88), (52, 79), 3, 8, 0.125, 6.0, True),
    InstrumentFamily.REED: ((40, 96), (52, 81), 2, 6, 0.125, 8.0, True),
    InstrumentFamily.PIPE: ((48, 96), (60, 84), 1, 4, 0.125, 8.0, True),
    InstrumentFamily.SYNTH_LEAD: ((36, 96), (48, 84), 1, 4, 0.125, 8.0, True),
    InstrumentFamily.SYNTH_PAD: ((36, 96), (48, 84), 6, 16, 0.25, 16.0, True),
    InstrumentFamily.SYNTH_EFFECTS: ((24, 108), (48, 84), 2, 8, 0.25, 8.0, True),
    InstrumentFamily.ETHNIC: ((36, 96), (48, 84), 2, 8, 0.125, 8.0, False),
    InstrumentFamily.PERCUSSIVE: ((24, 96), (48, 84), 2, 8, 0.125, 4.0, False),
    InstrumentFamily.SOUND_EFFECTS: ((0, 127), (48, 84), 1, 4, 0.25, 8.0, False),
}

_FAMILY_ROLES: dict[InstrumentFamily, frozenset[MusicalRole]] = {
    InstrumentFamily.PIANO: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.COUNTERMELODY,
            MusicalRole.HARMONIC_ACCOMPANIMENT,
            MusicalRole.RHYTHMIC_ACCOMPANIMENT,
            MusicalRole.ARPEGGIO,
            MusicalRole.HARMONIC_REINFORCEMENT,
            MusicalRole.MELODIC_RESPONSE,
        }
    ),
    InstrumentFamily.CHROMATIC_PERCUSSION: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.ORNAMENT,
            MusicalRole.MELODIC_RESPONSE,
            MusicalRole.MUSICAL_ACCENT,
        }
    ),
    InstrumentFamily.ORGAN: frozenset(
        {
            MusicalRole.HARMONIC_ACCOMPANIMENT,
            MusicalRole.PAD,
            MusicalRole.TEXTURE,
            MusicalRole.HARMONIC_PEDAL,
            MusicalRole.HARMONIC_REINFORCEMENT,
            MusicalRole.PRIMARY_MELODY,
        }
    ),
    InstrumentFamily.GUITAR: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.COUNTERMELODY,
            MusicalRole.HARMONIC_ACCOMPANIMENT,
            MusicalRole.ARPEGGIO,
            MusicalRole.OSTINATO,
            MusicalRole.MELODIC_RESPONSE,
        }
    ),
    InstrumentFamily.BASS: frozenset({MusicalRole.BASS, MusicalRole.OSTINATO}),
    InstrumentFamily.STRINGS: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.COUNTERMELODY,
            MusicalRole.PAD,
            MusicalRole.TEXTURE,
            MusicalRole.HARMONIC_ACCOMPANIMENT,
            MusicalRole.HARMONIC_PEDAL,
            MusicalRole.MELODIC_RESPONSE,
        }
    ),
    InstrumentFamily.ENSEMBLE: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.PAD,
            MusicalRole.TEXTURE,
            MusicalRole.HARMONIC_ACCOMPANIMENT,
            MusicalRole.HARMONIC_REINFORCEMENT,
        }
    ),
    InstrumentFamily.BRASS: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.COUNTERMELODY,
            MusicalRole.HARMONIC_REINFORCEMENT,
            MusicalRole.MUSICAL_ACCENT,
        }
    ),
    InstrumentFamily.REED: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.COUNTERMELODY,
            MusicalRole.MELODIC_RESPONSE,
        }
    ),
    InstrumentFamily.PIPE: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.ORNAMENT,
            MusicalRole.MELODIC_RESPONSE,
        }
    ),
    InstrumentFamily.SYNTH_LEAD: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.COUNTERMELODY,
            MusicalRole.MELODIC_RESPONSE,
            MusicalRole.ORNAMENT,
        }
    ),
    InstrumentFamily.SYNTH_PAD: frozenset(
        {
            MusicalRole.PAD,
            MusicalRole.TEXTURE,
            MusicalRole.HARMONIC_PEDAL,
            MusicalRole.HARMONIC_ACCOMPANIMENT,
        }
    ),
    InstrumentFamily.SYNTH_EFFECTS: frozenset(
        {
            MusicalRole.TEXTURE,
            MusicalRole.ORNAMENT,
            MusicalRole.MUSICAL_ACCENT,
        }
    ),
    InstrumentFamily.ETHNIC: frozenset(
        {
            MusicalRole.PRIMARY_MELODY,
            MusicalRole.SECONDARY_MELODY,
            MusicalRole.COUNTERMELODY,
            MusicalRole.OSTINATO,
            MusicalRole.ARPEGGIO,
            MusicalRole.MELODIC_RESPONSE,
        }
    ),
    InstrumentFamily.PERCUSSIVE: frozenset(
        {
            MusicalRole.RHYTHMIC_ACCOMPANIMENT,
            MusicalRole.OSTINATO,
            MusicalRole.MUSICAL_ACCENT,
        }
    ),
    InstrumentFamily.SOUND_EFFECTS: frozenset({MusicalRole.TEXTURE, MusicalRole.MUSICAL_ACCENT}),
}


def _articulation_set(family: InstrumentFamily) -> tuple[ArticulationCapability, ...]:
    duration = ArticulationRealization.MIDI_DURATION_VELOCITY_TIMING
    preset = ArticulationRealization.PRESET_OR_BANK_DEPENDENT
    unsupported = ArticulationRealization.UNSUPPORTED
    # These are the labels the current event adapter can realize, not the
    # articulation vocabulary a family might support acoustically.
    supported = {Articulation.STACCATO, Articulation.TENUTO, Articulation.ACCENT}
    if family in {InstrumentFamily.SYNTH_PAD, InstrumentFamily.ORGAN}:
        supported.add(Articulation.SUSTAIN)
    all_articulations = tuple(Articulation)
    result = []
    for item in all_articulations:
        is_supported = item in supported
        if item in {Articulation.VIBRATO, Articulation.PORTAMENTO, Articulation.GLISSANDO}:
            realization = preset
            fallback = "manter pitch e fraseado; o motor não garante modulação de preset"
        elif item in {Articulation.TRILL, Articulation.ORNAMENT}:
            realization = duration
            fallback = "usar eventos discretos limitados somente quando o compositor os fornecer"
        elif item == Articulation.EXPRESSIVE_REST:
            realization = duration
            fallback = "preservar o silêncio planejado; sem sintetizar eventos adicionais"
        else:
            realization = duration if is_supported else unsupported
            fallback = (
                "ajustar apenas duração, velocity e temporização MIDI"
                if is_supported
                else "tenuto sem alteração de controlador"
            )
        result.append(
            ArticulationCapability(
                item,
                realization,
                is_supported and item not in {Articulation.VIBRATO, Articulation.PORTAMENTO},
                fallback,
                "heurística de família/programa; não verificada no SoundFont carregado",
            )
        )
    return tuple(result)


_PROGRAM_OVERRIDES: dict[int, dict[str, object]] = {
    0: {
        "recommended_range": (21, 108),
        "preferred_register": (48, 84),
        "comfortable_tessitura": (36, 96),
        "recommended_polyphony": 8,
        "attack_character": "transiente de tecla; preset-dependent",
        "release_character": "decaimento de preset; sem controle de envelope no backend",
    },
    4: {
        "attack_character": "ataque de tecla com resposta dinâmica do preset",
        "release_character": "decaimento de preset",
    },
    5: {
        "attack_character": "ataque de tecla com resposta dinâmica do preset",
        "release_character": "decaimento de preset",
    },
    24: {
        "recommended_range": (40, 88),
        "comfortable_tessitura": (48, 79),
        "maximum_recommended_voices": 4,
        "attack_character": "ataque dedilhado; transiente pode ser pronunciado",
        "idiomatic_constraints": (
            "evitar acordes largos fora da tessitura confortável",
            "espaçar ataques de arpejo",
        ),
    },
    28: {
        "recommended_range": (40, 88),
        "comfortable_tessitura": (52, 76),
        "maximum_recommended_voices": 2,
        "recommended_polyphony": 1,
        "maximum_duration_beats": 1.5,
        "minimum_attack_spacing_beats": 0.5,
        "attack_character": "ataque curto/percussivo esperado pelo nome GM; não é medição acústica",
        "release_character": "sustain curto sugerido pelo nome; preset depende do SoundFont",
        "idiomatic_constraints": (
            "evitar retrigger rápido do mesmo pitch",
            "preferir frases curtas e monofônicas",
        ),
    },
    32: {
        "recommended_range": (28, 60),
        "comfortable_tessitura": (32, 55),
        "maximum_recommended_voices": 1,
        "recommended_polyphony": 1,
        "attack_character": "ataque grave; preset-dependent",
    },
    33: {
        "recommended_range": (28, 76),
        "comfortable_tessitura": (36, 60),
        "maximum_recommended_voices": 1,
        "recommended_polyphony": 1,
    },
    35: {
        "recommended_range": (28, 76),
        "comfortable_tessitura": (36, 60),
        "maximum_recommended_voices": 1,
        "recommended_polyphony": 1,
        "attack_character": "ataque percussivo sugerido por Slap Bass; não medido",
    },
    40: {
        "maximum_recommended_voices": 1,
        "recommended_polyphony": 1,
        "idiomatic_constraints": ("frasear como linha monofônica", "legato depende do preset"),
    },
    45: {
        "maximum_recommended_voices": 1,
        "recommended_polyphony": 1,
        "attack_character": "ataque articulado associado ao pizzicato; preset-dependent",
        "release_character": "decaimento curto esperado, não universal",
    },
    73: {
        "maximum_recommended_voices": 1,
        "recommended_polyphony": 1,
        "idiomatic_constraints": (
            "frases predominantemente monofônicas",
            "planejar pausas entre frases",
        ),
    },
    88: {"maximum_recommended_voices": 8, "recommended_polyphony": 4},
    89: {
        "minimum_duration_beats": 1.0,
        "maximum_duration_beats": 16.0,
        "minimum_attack_spacing_beats": 1.0,
        "attack_character": "ataque/tempo de entrada dependente do preset",
        "release_character": "cauda dependente do preset",
        "idiomatic_constraints": ("preferir notas sustentadas", "reduzir retriggers"),
    },
}


def _build_profile(program) -> InstrumentProfile:
    recommended_range, preferred, polyphony, maximum, min_duration, max_duration, sustains = (
        _FAMILY_GUIDANCE[program.family]
    )
    low, high = recommended_range
    preferred_low, preferred_high = preferred
    overrides = _PROGRAM_OVERRIDES.get(program.index_0_based, {})
    values: dict[str, object] = {
        "recommended_range": recommended_range,
        "preferred_register": preferred,
        "comfortable_tessitura": (preferred_low, preferred_high),
        "recommended_polyphony": polyphony,
        "maximum_recommended_voices": maximum,
        "minimum_duration_beats": min_duration,
        "maximum_duration_beats": max_duration,
        "minimum_attack_spacing_beats": 0.25
        if program.family
        in {InstrumentFamily.STRINGS, InstrumentFamily.SYNTH_PAD, InstrumentFamily.ENSEMBLE}
        else 0.125,
        "sustains": sustains,
        "attack_character": "family-level recommendation; actual attack is SoundFont-dependent",
        "release_character": "SoundFont-dependent; no envelope measurement available",
        "dynamic_sensitivity": "velocity mapping depends on the loaded SoundFont preset",
        "idiomatic_constraints": (
            "keep pitches in the recommended range",
            "respect the profile voice recommendation",
        ),
    }
    values.update(overrides)
    if (
        "maximum_recommended_voices" not in overrides
        and values["maximum_recommended_voices"] < values["recommended_polyphony"]
    ):
        values["recommended_polyphony"] = values["maximum_recommended_voices"]
    return InstrumentProfile(
        profile_id=f"gm:{program.index_0_based:03d}",
        program_index_0_based=program.index_0_based,
        program_number_1_based=program.number_1_based,
        name=program.name,
        family=program.family,
        melodic=program.family not in {InstrumentFamily.PERCUSSIVE, InstrumentFamily.SOUND_EFFECTS},
        harmonic=program.family
        in {
            InstrumentFamily.PIANO,
            InstrumentFamily.ORGAN,
            InstrumentFamily.GUITAR,
            InstrumentFamily.STRINGS,
            InstrumentFamily.ENSEMBLE,
            InstrumentFamily.SYNTH_PAD,
        },
        rhythmic=program.family
        in {
            InstrumentFamily.CHROMATIC_PERCUSSION,
            InstrumentFamily.PERCUSSIVE,
            InstrumentFamily.SOUND_EFFECTS,
        },
        velocity_range=(36, 112),
        compatible_roles=_FAMILY_ROLES[program.family],
        articulations=_articulation_set(program.family),
        repetition_limit_per_phrase=8 if program.index_0_based == 28 else 16,
        expression_methods=(
            "note velocity",
            "CC 7 channel volume",
            "CC 10 pan",
            "CC 11 expression",
        ),
        values_are_heuristics=True,
        **values,
    )


INSTRUMENT_PROFILES = tuple(_build_profile(program) for program in GM_PROGRAMS)
PROFILE_BY_PROGRAM = {profile.program_index_0_based: profile for profile in INSTRUMENT_PROFILES}


def get_profile(index_0_based: int) -> InstrumentProfile:
    if isinstance(index_0_based, bool) or not isinstance(index_0_based, int):
        raise ValueError("O índice de perfil deve ser inteiro entre 0 e 127.")
    try:
        return PROFILE_BY_PROGRAM[index_0_based]
    except KeyError as exc:
        raise ValueError("O índice de perfil deve ser inteiro entre 0 e 127.") from exc


def fit_pitch(profile: InstrumentProfile, pitch: int, previous_pitch: int | None = None) -> int:
    """Move a pitch by octaves into the heuristic tessitura, preserving pitch class."""
    low, high = profile.comfortable_tessitura
    candidates = [value for value in range(pitch % 12, 128, 12) if low <= value <= high]
    if not candidates:
        low, high = profile.recommended_range
        candidates = [value for value in range(pitch % 12, 128, 12) if low <= value <= high]
    if not candidates:
        return pitch
    anchor = (low + high) / 2 if previous_pitch is None else previous_pitch
    return min(candidates, key=lambda value: (abs(value - anchor), value))
