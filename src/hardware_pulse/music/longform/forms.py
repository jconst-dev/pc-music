"""Procedural musical forms and section goals.

A form is a *grammar of section roles* (exposition, contrast, return…), not a
stored piece: every section's length, key region, theme usage, dynamics and
meter are instantiated per composition from the seed, the genre and the target
duration. Genres weight different forms; ``free`` builds a constrained random
walk so no composition is forced into one fixed sequence.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from enum import StrEnum


class FormKind(StrEnum):
    BINARY = "binary"
    TERNARY = "ternary"
    TERNARY_EXPANDED = "ternary_expanded"
    RONDO = "rondo"
    VARIATIONS = "variations"
    ARC = "arc"  # introduction, theme, development, resolution
    CYCLIC = "cyclic"
    PROGRESSIVE = "progressive"
    FREE = "free"


class SectionKind(StrEnum):
    INTRODUCTION = "introduction"
    EXPOSITION = "exposition"
    DEVELOPMENT = "development"
    CONTRAST = "contrast"
    TRANSITION = "transition"
    RECAPITULATION = "recapitulation"
    CLIMAX = "climax"
    RESOLUTION = "resolution"
    CODA = "coda"
    VARIATION = "variation"


@dataclass(frozen=True, slots=True)
class SectionGoals:
    """Musical objectives of a section role (defaults; instantiation varies them)."""

    phrases: tuple[int, int]
    tension: tuple[float, float]  # structural tension at start/end of section
    dynamics: tuple[float, float]  # 0..1 dynamic level at start/end
    density: float  # rhythmic note density target (0..1)
    formation: tuple[float, float]  # fraction of genre range (low, high)
    complexity_offset: float  # added to harmonic complexity
    theme_mode: str  # state | develop | fragment | contrast | return | vary | none
    end_cadence: str  # cadence of the last phrase
    harmonic_goal: str
    melodic_goal: str
    rhythmic_goal: str
    instrumental_goal: str
    tempo_factor: float = 1.0
    can_modulate: bool = False
    can_change_meter: bool = False
    pedal: bool = False
    counter_mode: str | None = None
    rest_bars_after: int = 0


GOALS: dict[SectionKind, SectionGoals] = {
    SectionKind.INTRODUCTION: SectionGoals(
        (1, 2),
        (0.15, 0.3),
        (0.3, 0.45),
        0.3,
        (0.0, 0.35),
        -0.15,
        "fragment",
        "half",
        "estabelecer tônica (pedal)",
        "insinuar o tema",
        "pulso estável e esparso",
        "formação reduzida",
        0.97,
        pedal=True,
    ),
    SectionKind.EXPOSITION: SectionGoals(
        (2, 4),
        (0.3, 0.45),
        (0.5, 0.6),
        0.5,
        (0.35, 0.7),
        0.0,
        "state",
        "authentic",
        "afirmar a tonalidade",
        "apresentar o tema principal",
        "identidade rítmica do tema",
        "acompanhamento complementar",
    ),
    SectionKind.CONTRAST: SectionGoals(
        (2, 4),
        (0.4, 0.55),
        (0.45, 0.6),
        0.45,
        (0.3, 0.7),
        0.08,
        "contrast",
        "half",
        "região tonal de contraste",
        "tema secundário",
        "contraste de subdivisão/swing",
        "alternância de famílias",
        can_modulate=True,
        can_change_meter=True,
        counter_mode="thematic",
    ),
    SectionKind.DEVELOPMENT: SectionGoals(
        (2, 5),
        (0.5, 0.8),
        (0.55, 0.8),
        0.65,
        (0.5, 1.0),
        0.2,
        "develop",
        "half",
        "instabilidade e sequências",
        "fragmentação e transformação do tema",
        "deslocamento métrico e síncope",
        "expansão e imitação",
        1.03,
        can_modulate=True,
        can_change_meter=True,
        counter_mode="imitation",
    ),
    SectionKind.TRANSITION: SectionGoals(
        (1, 1),
        (0.45, 0.6),
        (0.5, 0.55),
        0.5,
        (0.3, 0.6),
        0.05,
        "fragment",
        "half",
        "preparar a próxima região",
        "ligação motívica",
        "manter continuidade",
        "redução de camadas",
        can_modulate=True,
    ),
    SectionKind.CLIMAX: SectionGoals(
        (1, 2),
        (0.8, 0.95),
        (0.8, 0.95),
        0.75,
        (0.75, 1.0),
        0.15,
        "vary",
        "deceptive",
        "máxima tensão antes da resolução",
        "tema no registro agudo",
        "densidade máxima",
        "tutti",
        1.04,
        counter_mode="imitation",
    ),
    SectionKind.RECAPITULATION: SectionGoals(
        (2, 3),
        (0.4, 0.3),
        (0.6, 0.55),
        0.5,
        (0.35, 0.8),
        0.05,
        "return",
        "authentic",
        "retorno à tônica",
        "reapresentar o tema principal",
        "identidade rítmica original",
        "nova instrumentação do tema",
    ),
    SectionKind.RESOLUTION: SectionGoals(
        (1, 2),
        (0.35, 0.15),
        (0.5, 0.35),
        0.35,
        (0.2, 0.55),
        -0.05,
        "return",
        "authentic",
        "cadência conclusiva",
        "liquidação do tema",
        "desaceleração",
        "redução gradual",
        0.96,
        rest_bars_after=1,
    ),
    SectionKind.CODA: SectionGoals(
        (1, 1),
        (0.2, 0.05),
        (0.35, 0.15),
        0.25,
        (0.0, 0.35),
        -0.1,
        "fragment",
        "plagal",
        "pedal de tônica",
        "fragmento final do tema",
        "ritardando",
        "formação mínima",
        0.92,
        pedal=True,
        rest_bars_after=2,
    ),
    SectionKind.VARIATION: SectionGoals(
        (1, 2),
        (0.35, 0.6),
        (0.45, 0.75),
        0.55,
        (0.3, 0.9),
        0.1,
        "vary",
        "authentic",
        "reharmonização do tema",
        "variação do tema",
        "variação rítmica",
        "troca de timbre",
        can_modulate=True,
        can_change_meter=True,
    ),
}

# (section kind, theme label, key region)
_TEMPLATES: dict[FormKind, tuple[tuple[SectionKind, str, str], ...]] = {
    FormKind.BINARY: (
        (SectionKind.EXPOSITION, "A", "home"),
        (SectionKind.CONTRAST, "B", "contrast"),
        (SectionKind.RESOLUTION, "B", "home"),
    ),
    FormKind.TERNARY: (
        (SectionKind.EXPOSITION, "A", "home"),
        (SectionKind.CONTRAST, "B", "contrast"),
        (SectionKind.RECAPITULATION, "A", "home"),
    ),
    FormKind.TERNARY_EXPANDED: (
        (SectionKind.INTRODUCTION, "A", "home"),
        (SectionKind.EXPOSITION, "A", "home"),
        (SectionKind.TRANSITION, "A", "contrast"),
        (SectionKind.CONTRAST, "B", "contrast"),
        (SectionKind.DEVELOPMENT, "A", "development"),
        (SectionKind.RECAPITULATION, "A", "home"),
        (SectionKind.CODA, "A", "home"),
    ),
    FormKind.RONDO: (
        (SectionKind.EXPOSITION, "A", "home"),
        (SectionKind.CONTRAST, "B", "contrast"),
        (SectionKind.RECAPITULATION, "A", "home"),
        (SectionKind.CONTRAST, "C", "development"),
        (SectionKind.RECAPITULATION, "A", "home"),
    ),
    FormKind.VARIATIONS: (
        (SectionKind.EXPOSITION, "A", "home"),
        (SectionKind.VARIATION, "A", "home"),
        (SectionKind.VARIATION, "A", "contrast"),
        (SectionKind.VARIATION, "A", "home"),
        (SectionKind.CODA, "A", "home"),
    ),
    FormKind.ARC: (
        (SectionKind.INTRODUCTION, "A", "home"),
        (SectionKind.EXPOSITION, "A", "home"),
        (SectionKind.DEVELOPMENT, "A", "development"),
        (SectionKind.CLIMAX, "A", "climax"),
        (SectionKind.RESOLUTION, "A", "home"),
    ),
    FormKind.CYCLIC: (
        (SectionKind.EXPOSITION, "A", "home"),
        (SectionKind.CONTRAST, "B", "contrast"),
        (SectionKind.VARIATION, "A", "home"),
        (SectionKind.VARIATION, "B", "contrast"),
        (SectionKind.RECAPITULATION, "A", "home"),
    ),
    FormKind.PROGRESSIVE: (
        (SectionKind.EXPOSITION, "A", "home"),
        (SectionKind.DEVELOPMENT, "A", "contrast"),
        (SectionKind.CONTRAST, "B", "development"),
        (SectionKind.CLIMAX, "B", "climax"),
        (SectionKind.RESOLUTION, "B", "home"),
    ),
}

# Section roles that may follow each role in a free form (constrained walk).
_FREE_NEXT: dict[SectionKind, tuple[SectionKind, ...]] = {
    SectionKind.INTRODUCTION: (SectionKind.EXPOSITION,),
    SectionKind.EXPOSITION: (
        SectionKind.CONTRAST,
        SectionKind.TRANSITION,
        SectionKind.DEVELOPMENT,
        SectionKind.VARIATION,
    ),
    SectionKind.TRANSITION: (SectionKind.CONTRAST, SectionKind.DEVELOPMENT),
    SectionKind.CONTRAST: (
        SectionKind.DEVELOPMENT,
        SectionKind.RECAPITULATION,
        SectionKind.VARIATION,
    ),
    SectionKind.DEVELOPMENT: (SectionKind.CLIMAX, SectionKind.RECAPITULATION),
    SectionKind.VARIATION: (
        SectionKind.VARIATION,
        SectionKind.DEVELOPMENT,
        SectionKind.RECAPITULATION,
    ),
    SectionKind.CLIMAX: (SectionKind.RESOLUTION, SectionKind.RECAPITULATION),
    SectionKind.RECAPITULATION: (SectionKind.RESOLUTION, SectionKind.CODA),
    SectionKind.RESOLUTION: (SectionKind.CODA,),
    SectionKind.CODA: (),
}
_FREE_REGION = {
    SectionKind.CONTRAST: "contrast",
    SectionKind.DEVELOPMENT: "development",
    SectionKind.TRANSITION: "contrast",
    SectionKind.CLIMAX: "climax",
    SectionKind.VARIATION: "home",
}

GENRE_FORMS: dict[str, tuple[tuple[FormKind, float], ...]] = {
    "lofi": (
        (FormKind.BINARY, 1.0),
        (FormKind.CYCLIC, 1.2),
        (FormKind.TERNARY, 0.8),
        (FormKind.FREE, 0.4),
    ),
    "jazz": (
        (FormKind.TERNARY, 1.0),
        (FormKind.VARIATIONS, 1.2),
        (FormKind.RONDO, 0.6),
        (FormKind.FREE, 0.5),
    ),
    "ambient": ((FormKind.CYCLIC, 1.4), (FormKind.ARC, 1.0), (FormKind.FREE, 0.8)),
    "rock": (
        (FormKind.RONDO, 1.0),
        (FormKind.TERNARY, 1.0),
        (FormKind.ARC, 0.7),
        (FormKind.BINARY, 0.5),
    ),
    "metal": ((FormKind.PROGRESSIVE, 1.3), (FormKind.ARC, 1.0), (FormKind.RONDO, 0.6)),
    # verse–chorus recurrence (design choice; the engine owns the song form)
    "hard_rock": ((FormKind.RONDO, 1.2), (FormKind.TERNARY, 0.8), (FormKind.BINARY, 0.5)),
    "progressive_metal": ((FormKind.PROGRESSIVE, 1.2), (FormKind.ARC, 0.8), (FormKind.FREE, 0.5)),
    "symphonic_metal": ((FormKind.ARC, 1.2), (FormKind.RONDO, 0.9), (FormKind.CYCLIC, 0.6)),
    "power_metal": ((FormKind.RONDO, 1.2), (FormKind.ARC, 0.9), (FormKind.TERNARY, 0.6)),
    "pop_rock": ((FormKind.RONDO, 1.2), (FormKind.TERNARY, 0.9), (FormKind.BINARY, 0.6)),
    "blues_rock": ((FormKind.VARIATIONS, 1.2), (FormKind.RONDO, 0.8), (FormKind.BINARY, 0.5)),
    "alternative_rock": ((FormKind.RONDO, 1.0), (FormKind.TERNARY, 1.0), (FormKind.BINARY, 0.6)),
    "progressive_rock": ((FormKind.CYCLIC, 1.2), (FormKind.ARC, 1.0), (FormKind.PROGRESSIVE, 0.8)),
    "electronic": (
        (FormKind.CYCLIC, 1.2),
        (FormKind.ARC, 1.0),
        (FormKind.PROGRESSIVE, 0.6),
        (FormKind.FREE, 0.4),
    ),
    "classical": (
        (FormKind.TERNARY_EXPANDED, 1.2),
        (FormKind.VARIATIONS, 1.0),
        (FormKind.RONDO, 0.9),
        (FormKind.TERNARY, 0.7),
    ),
    "orchestral": (
        (FormKind.ARC, 1.2),
        (FormKind.TERNARY_EXPANDED, 1.0),
        (FormKind.PROGRESSIVE, 0.6),
    ),
}

MAX_SECTIONS = 9


@dataclass(frozen=True, slots=True)
class SectionPlan:
    index: int
    kind: SectionKind
    theme: str
    region: str
    phrases: int
    goals: SectionGoals
    variation_family: str | None = None

    @property
    def label(self) -> str:
        return f"{self.index + 1}:{self.kind.value}({self.theme})"


@dataclass(frozen=True, slots=True)
class FormPlan:
    kind: FormKind
    sections: tuple[SectionPlan, ...]
    continuous: bool

    @property
    def total_phrases(self) -> int:
        return sum(section.phrases for section in self.sections)


def choose_form(
    genre: str,
    rng: random.Random,
    *,
    requested: str = "auto",
    avoid: FormKind | None = None,
) -> FormKind:
    if requested != "auto":
        return FormKind(requested)
    options = [(kind, weight) for kind, weight in GENRE_FORMS[genre] if kind != avoid]
    options = options or list(GENRE_FORMS[genre])
    kinds, weights = zip(*options)
    return rng.choices(kinds, weights=weights, k=1)[0]


def _free_sequence(rng: random.Random) -> tuple[tuple[SectionKind, str, str], ...]:
    current = rng.choice((SectionKind.INTRODUCTION, SectionKind.EXPOSITION))
    sequence = [current]
    if current is SectionKind.INTRODUCTION:
        sequence.append(SectionKind.EXPOSITION)
        current = SectionKind.EXPOSITION
    while len(sequence) < MAX_SECTIONS - 1:
        options = _FREE_NEXT[current]
        if not options:
            break
        # Bias toward closing as the form grows so it always terminates.
        closing = [
            k
            for k in options
            if k in {SectionKind.RESOLUTION, SectionKind.CODA, SectionKind.RECAPITULATION}
        ]
        if closing and rng.random() < 0.12 * len(sequence):
            current = rng.choice(closing)
        else:
            current = rng.choice(options)
        sequence.append(current)
        if current in {SectionKind.CODA}:
            break
    if sequence[-1] not in {SectionKind.RESOLUTION, SectionKind.CODA}:
        sequence.append(SectionKind.RESOLUTION)
    result = []
    secondary_used = False
    for kind in sequence:
        theme = "A"
        if kind is SectionKind.CONTRAST:
            theme = "B"
            secondary_used = True
        elif kind is SectionKind.VARIATION and secondary_used and rng.random() < 0.4:
            theme = "B"
        region = _FREE_REGION.get(kind, "home")
        result.append((kind, theme, region))
    return tuple(result)


_VARIATION_FAMILIES = ("rhythmic", "melodic", "harmonic", "instrumental", "metric")


def instantiate_form(
    kind: FormKind,
    rng: random.Random,
    *,
    target_phrases: int,
    continuous: bool,
    section_phrase_bounds: tuple[int, int] = (1, 6),
) -> FormPlan:
    """Scale template sections to roughly ``target_phrases`` within goal bounds."""
    template = _free_sequence(rng) if kind is FormKind.FREE else _TEMPLATES[kind]
    low_bound, high_bound = section_phrase_bounds
    if continuous and template[-1][0] in {SectionKind.CODA, SectionKind.RESOLUTION}:
        # Continuous mode: no closing section; the form loops into new material.
        template = template[:-1] if len(template) > 2 else template
    base = [GOALS[section].phrases for section, _, _ in template]
    weights = [high - low + 1 for low, high in base]
    counts = [max(low_bound, min(high_bound, low)) for low, _ in base]
    budget = max(len(template), target_phrases) - sum(counts)
    order = list(range(len(template)))
    while budget > 0:
        grown = False
        rng.shuffle(order)
        for index in sorted(order, key=lambda i: -weights[i]):
            low, high = base[index]
            if counts[index] < min(high, high_bound) and budget > 0:
                counts[index] += 1
                budget -= 1
                grown = True
        if not grown:
            break
    families = list(_VARIATION_FAMILIES)
    rng.shuffle(families)
    sections = []
    for index, ((section, theme, region), phrases) in enumerate(zip(template, counts)):
        family = None
        if section is SectionKind.VARIATION:
            family = families[index % len(families)]
        sections.append(SectionPlan(index, section, theme, region, phrases, GOALS[section], family))
    return FormPlan(kind, tuple(sections), continuous)


def shorten_section(section: SectionPlan, phrases_done: int) -> SectionPlan:
    """Close a section early (structural telemetry change) at a phrase boundary."""
    return replace(section, phrases=max(1, phrases_done + 1))
