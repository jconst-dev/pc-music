"""Contextual formation policy, separate from note density and dynamics.

The number of active lines follows texture (plus a smaller share of energy and
dynamics); how many notes each line plays follows rhythmic density. A low
``texture_density`` therefore yields *sparse accompaniment* (few roles playing
few notes), not an automatic solo. Intentional solos are rare, labelled,
genre-gated decisions. Transitions change at most two roles per phrase.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from hardware_pulse.music.genres.profiles import GenreProfile


@dataclass(frozen=True, slots=True)
class FormationDecision:
    active_roles: tuple[str, ...]
    minimum: int
    preferred: int
    maximum: int
    target: int
    sparse: bool
    solo: bool
    reasons: tuple[str, ...]


def decide_formation(
    genre: GenreProfile,
    dims: dict[str, float],
    *,
    neutral: bool,
    previous_count: int | None,
    rng: random.Random,
) -> FormationDecision:
    minimum, preferred, maximum = genre.formation
    ordered = genre.ordered_roles()
    reasons: list[str] = []
    if neutral:
        target = preferred
        reasons.append("sem dimensões elegíveis: formação preferencial explícita do gênero")
    else:
        missing = [name for name in ("texture_density", "energy", "dynamics") if name not in dims]
        if missing:
            reasons.append("neutro 0.5 explícito para indisponíveis: " + ", ".join(missing))
        texture = dims.get("texture_density", 0.5)
        energy = dims.get("energy", 0.5)
        dynamics = dims.get("dynamics", 0.5)
        drive = 0.6 * texture + 0.25 * energy + 0.15 * dynamics
        target = minimum + round((maximum - minimum) * drive)
        reasons.append(
            f"textura {texture:.2f}, energia {energy:.2f}, "
            f"dinâmica {dynamics:.2f} → {target} linhas"
        )
    if previous_count is not None and abs(target - previous_count) > 2:
        target = previous_count + (2 if target > previous_count else -2)
        reasons.append("transição gradual: no máximo duas linhas entram/saem por frase")
    target = max(minimum, min(maximum, target, len(ordered)))
    sparse = not neutral and dims.get("texture_density", 0.5) < 0.3
    if sparse:
        reasons.append("textura baixa: acompanhamento esparso, não solo")
    solo = False
    if (
        not neutral
        and genre.solo_break_probability > 0
        and dims.get("melodic_activity", 0.5) > 0.6
        and rng.random() < genre.solo_break_probability
    ):
        solo = True
    if solo:
        keep = {"melody"} | ({"bass", "drums"} if genre.name == "jazz" else set())
        active = tuple(role.role for role in ordered if role.role in keep)
        reasons.append("solo intencional rotulado (decisão do gênero, não falta de dados)")
    else:
        active = tuple(role.role for role in ordered[:target])
    return FormationDecision(
        active, minimum, preferred, maximum, target, sparse, solo, tuple(reasons)
    )
