"""Rhythm generators and performance timing: timelines, Euclidean rhythms,
polyrhythm, polymeter, hemiola, syncopation, swing, microtiming and rubato.

Pure functions over integer ticks (960 per quarter, like the scheduler).

Sources (docs/music-research.md §Teoria):
* Toussaint, *The Geometry of Musical Rhythm* (2013) and "A Mathematical
  Analysis of African, Brazilian and Cuban Clave Rhythms" (Bridges 2002):
  son clave [3-3-4-2-4] on 16 pulses, tresillo E(3,8), Euclidean rhythms,
  bossa-nova timeline [3-3-4-3-3];
* Friberg & Sundström (2002), *Music Perception* 19(3): drummers' swing ratio
  usually > 2:1 at medium tempi, soloists lower and delayed on downbeats;
  ratio falls toward 1:1 as tempo rises (exact slope not verified here — the
  curve below is a documented approximation, not measured data);
* Open Music Theory, "Syncopation", "Hemiola", "Metric dissonance".

Brazilian timelines (partido-alto, baião, samba tamborim) are NOT included
yet: the sources found did not confirm onset positions; they belong to the
Brazilian-genre research step.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

TPQ = 960

# ----------------------------------------------------------------------------- timelines


def euclidean(onsets: int, pulses: int, rotation: int = 0) -> tuple[int, ...]:
    """Euclidean rhythm E(k, n) as onset pulse indices (maximally even).

    Equal to Bjorklund's algorithm up to rotation (Toussaint 2005); use
    ``rotation`` to pick the necklace rotation a style uses.
    """
    if not 0 <= onsets <= pulses or pulses <= 0:
        raise ValueError("E(k, n) exige 0 <= k <= n e n > 0.")
    hits = [math.floor(i * pulses / onsets) for i in range(onsets)] if onsets else []
    return tuple(sorted((h + rotation) % pulses for h in hits))


def from_durations(durations: Sequence[int]) -> tuple[int, ...]:
    """Onset indices from an inter-onset duration list, e.g. [3,3,4,2,4]."""
    out, pos = [], 0
    for d in durations:
        out.append(pos)
        pos += d
    return tuple(out)


#: (pulses, onsets) — documented timelines only (Toussaint 2002/2013)
TIMELINES: dict[str, tuple[int, tuple[int, ...]]] = {
    "tresillo": (8, from_durations((3, 3, 2))),
    "son_clave_3_2": (16, from_durations((3, 3, 4, 2, 4))),
    "son_clave_2_3": (16, tuple(sorted((p + 8) % 16 for p in from_durations((3, 3, 4, 2, 4))))),
    "rumba_clave_3_2": (16, from_durations((3, 4, 3, 2, 4))),
    "bossa_nova": (16, from_durations((3, 3, 4, 3, 3))),
    "cinquillo": (8, from_durations((2, 1, 2, 1, 2))),
    "habanera": (8, (0, 3, 4, 6)),
    "four_on_floor": (16, (0, 4, 8, 12)),
    "backbeat": (16, (4, 12)),
    "shiko": (16, from_durations((4, 2, 4, 2, 4))),
}


def timeline_ticks(name: str, bar_ticks: int, *, bars: int = 1, start: int = 0) -> list[int]:
    """Absolute onset ticks of a timeline spread over ``bar_ticks`` per cycle.

    16-pulse timelines span one 4/4 bar; 8-pulse ones span half a bar and repeat.
    """
    pulses, onsets = TIMELINES[name]
    cycle = bar_ticks if pulses == 16 else bar_ticks // 2
    reps = bars * (bar_ticks // cycle)
    return [start + r * cycle + o * cycle // pulses for r in range(reps) for o in onsets]


# ----------------------------------------------------------------------------- polyrhythm


def polyrhythm(a: int, b: int, span_ticks: int, start: int = 0) -> tuple[list[int], list[int]]:
    """Two evenly spaced streams (a against b) over the same span (e.g. 3:2, 4:3)."""
    if a <= 0 or b <= 0:
        raise ValueError("Polirritmia exige divisões positivas.")
    return (
        [start + i * span_ticks // a for i in range(a)],
        [start + i * span_ticks // b for i in range(b)],
    )


def hemiola(bar_ticks: int, start: int = 0) -> list[int]:
    """3/4 hemiola: two bars of 3 heard as three groups of 2 beats (accent ticks)."""
    beat = bar_ticks // 3
    return [start + i * 2 * beat for i in range(3)]


def polymeter(
    cycle_a: int, cycle_b: int, pulse_ticks: int, length_pulses: int, start: int = 0
) -> tuple[list[int], list[int]]:
    """Accent ticks of two cycles of different length over one pulse (e.g. 3 vs 4)."""
    return (
        [start + p * pulse_ticks for p in range(0, length_pulses, cycle_a)],
        [start + p * pulse_ticks for p in range(0, length_pulses, cycle_b)],
    )


def metric_weight(tick: int, bar_ticks: int, grouping: Sequence[int], unit: int) -> int:
    """Hierarchical metric weight: 4 downbeat, 3 group start, 2 beat, 1 half-beat, 0 other."""
    pos = tick % bar_ticks
    if pos == 0:
        return 4
    acc = 0
    for g in grouping:
        if pos == acc * unit:
            return 3
        acc += g
    if pos % unit == 0:
        return 2
    if pos % (unit // 2) == 0:
        return 1
    return 0


def syncopation_index(
    onsets: Sequence[int], bar_ticks: int, grouping: Sequence[int], unit: int, grid: int
) -> float:
    """Longuet-Higgins & Lee style: sum of (weight of next silent stronger pulse − note weight)
    over notes followed by a rest on a stronger position, normalized by note count."""
    if not onsets:
        return 0.0
    hits = set(onsets)
    span = (max(onsets) // bar_ticks + 1) * bar_ticks  # the pattern is treated as cyclic
    score = 0
    for t in onsets:
        w = metric_weight(t, bar_ticks, grouping, unit)
        nxt = t + grid
        while nxt % span not in hits and nxt < t + unit * 2:
            wn = metric_weight(nxt, bar_ticks, grouping, unit)
            if wn > w:
                score += wn - w
                break
            nxt += grid
    return score / len(onsets)


# ----------------------------------------------------------------------------- swing & microtiming


def swing_ratio_for_tempo(bpm: float) -> float:
    """Approximate long:short eighth ratio vs tempo (≈2.5 slow → ≈1.2 very fast).

    Monotone decreasing as reported by Friberg & Sundström (2002); slope is an
    approximation, documented as such.
    """
    return max(1.1, min(3.0, 3.2 - bpm / 150.0))


def swing_offset(ratio: float, beat_ticks: int = TPQ) -> int:
    """Tick position of the swung off-beat inside the beat for a long:short ratio."""
    return round(beat_ticks * ratio / (ratio + 1))


def apply_swing(tick: int, ratio: float, beat_ticks: int = TPQ) -> int:
    """Move straight off-beat eighths to the swung position; others unchanged."""
    pos = tick % beat_ticks
    if pos == beat_ticks // 2:
        return tick - pos + swing_offset(ratio, beat_ticks)
    return tick


@dataclass(frozen=True, slots=True)
class FeelProfile:
    """Per-role systematic timing offsets (ticks; + = behind the beat) and jitter."""

    offsets: dict[str, int]
    jitter: int = 8

    def place(self, tick: int, role: str, rng: random.Random) -> int:
        j = rng.randint(-self.jitter, self.jitter) if self.jitter else 0
        return max(0, tick + self.offsets.get(role, 0) + j)


FEELS = {
    # soloist lays back, ride on top (Friberg & Sundström: soloist delayed on downbeats)
    "jazz_laid_back": FeelProfile({"melody": 20, "drums": -4, "bass": 0, "harmony": 6}, 10),
    "rock_on_top": FeelProfile({"drums": -3, "bass": 0, "harmony": 2, "melody": 5}, 6),
    "lofi_behind": FeelProfile({"drums": 18, "harmony": 25, "melody": 30, "bass": 10}, 14),
    "electronic_grid": FeelProfile({}, 0),
    "classical_free": FeelProfile({"melody": 0}, 12),
}


# ----------------------------------------------------------------------------- rubato


def rubato_curve(beats: int, *, depth: float = 0.08, shape: str = "phrase_arch") -> list[float]:
    """Per-beat tempo factors (1.0 = nominal) for a phrase.

    ``phrase_arch``: accelerate into the middle, broaden at the end (Todd's
    phrase-arch model of expressive timing); ``ritardando``: progressive
    slowing; ``fermata_end``: last beat held. The mean is renormalized to 1.0
    so total duration is preserved (rubato "robs and returns").
    """
    if beats <= 0:
        return []
    out = []
    for i in range(beats):
        x = i / max(1, beats - 1)
        if shape == "phrase_arch":
            f = 1 + depth * math.sin(math.pi * x) - depth * 1.5 * max(0.0, x - 0.8) / 0.2
        elif shape == "ritardando":
            f = 1 - depth * x * x * 2
        elif shape == "fermata_end":
            f = 1.0 if i < beats - 1 else 1 - depth * 4
        else:
            raise ValueError(f"Rubato desconhecido: {shape!r}.")
        out.append(max(0.5, f))
    mean = sum(out) / len(out)
    return [f / mean for f in out]


def apply_tempo_curve(
    ticks: Sequence[int], factors: Sequence[float], beat_ticks: int = TPQ
) -> list[int]:
    """Map nominal ticks through a per-beat tempo curve (factor > 1 = faster)."""
    bounds = [0.0]
    for f in factors:
        bounds.append(bounds[-1] + beat_ticks / f)
    out = []
    for t in ticks:
        b = min(len(factors) - 1, t // beat_ticks)
        frac = (t - b * beat_ticks) / beat_ticks
        out.append(round(bounds[b] + frac * beat_ticks / factors[b]))
    return out
