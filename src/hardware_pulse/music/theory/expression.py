"""Dynamics and articulation as performable quantities (velocity, duration).

Sources: standard dynamic markings ppp–fff (MIDI velocity mapping follows
the common equal-step convention used by notation software, e.g. MuseScore
and Finale defaults — an approximation, not a standard); articulation
duration ratios from common performance practice (staccato ≈ half value,
staccatissimo ≈ quarter, tenuto/legato full or overlapping); phrase-arch
dynamics (Todd 1992, "The dynamics of dynamics").
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

DYNAMICS = {"ppp": 16, "pp": 33, "p": 49, "mp": 64, "mf": 80, "f": 96, "ff": 112, "fff": 127}


def dynamic_velocity(mark: str) -> int:
    return DYNAMICS[mark]


def nearest_dynamic(velocity: int) -> str:
    return min(DYNAMICS, key=lambda k: abs(DYNAMICS[k] - velocity))


def hairpin(start_mark: str, end_mark: str, steps: int) -> list[int]:
    """Crescendo/diminuendo as per-note velocities (perceptually ~linear in dB,
    so interpolation is done on velocity, which GM maps roughly logarithmically)."""
    a, b = DYNAMICS[start_mark], DYNAMICS[end_mark]
    if steps <= 1:
        return [b]
    return [round(a + (b - a) * i / (steps - 1)) for i in range(steps)]


def phrase_dynamics(count: int, base: int, *, depth: int = 12, peak: float = 0.62) -> list[int]:
    """Phrase-arch shaping: rise to a peak (default ~62 % through), fall at the end."""
    out = []
    for i in range(count):
        x = i / max(1, count - 1)
        y = (
            math.sin(math.pi * min(1.0, x / (2 * peak)))
            if x <= peak
            else math.cos(math.pi / 2 * (x - peak) / max(1e-6, 1 - peak))
        )
        out.append(max(1, min(127, round(base - depth / 2 + depth * y))))
    return out


def metric_accent(velocity: int, weight: int, *, strength: int = 6) -> int:
    """Add a metric accent from a hierarchical weight (0–4, see timing.metric_weight)."""
    return max(1, min(127, velocity + (weight - 2) * strength // 2))


@dataclass(frozen=True, slots=True)
class Articulation:
    name: str
    duration_ratio: float  # sounding / written
    velocity_delta: int
    overlap_ticks: int = 0  # legato overlap into the next note
    description: str = ""


ARTICULATIONS: dict[str, Articulation] = {
    a.name: a
    for a in (
        Articulation("legato", 1.0, -4, 20, "notas ligadas, leve sobreposição"),
        Articulation("tenuto", 0.98, 2, 0, "valor pleno, peso leve"),
        Articulation("normal", 0.9, 0, 0, "separação natural"),
        Articulation("portato", 0.75, 0, 0, "meio-separado"),
        Articulation("staccato", 0.5, 4, 0, "metade do valor"),
        Articulation("staccatissimo", 0.25, 6, 0, "muito curto"),
        Articulation("accent", 0.9, 16, 0, "acento dinâmico"),
        Articulation("marcato", 0.7, 22, 0, "acentuado e destacado"),
        Articulation("sforzando", 0.85, 28, 0, "ataque súbito forte"),
        Articulation("ghost", 0.6, -40, 0, "nota fantasma, quase inaudível"),
    )
}


def articulate(
    duration: int, velocity: int, name: str, *, gap_to_next: int | None = None
) -> tuple[int, int]:
    """(sounding duration, velocity) for a written note under an articulation.

    Legato overlap never extends past the next onset + overlap (no stuck notes).
    """
    a = ARTICULATIONS[name]
    sounding = max(15, round(duration * a.duration_ratio))
    if a.overlap_ticks and gap_to_next is not None:
        sounding = max(sounding, gap_to_next + a.overlap_ticks)
    return sounding, max(1, min(127, velocity + a.velocity_delta))


def velocity_balance(roles: Sequence[str], level: int) -> dict[str, int]:
    """Default inter-role balance: melody on top, accompaniment under it."""
    offsets = {
        "melody": 8,
        "counter": 0,
        "bass": 2,
        "harmony": -8,
        "pad": -14,
        "arpeggio": -10,
        "drums": 0,
    }
    return {r: max(1, min(127, level + offsets.get(r, -4))) for r in roles}
