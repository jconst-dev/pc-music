"""Key finding and chord recognition from notes (analysis, not generation).

Krumhansl–Schmuckler: correlate a duration-weighted pitch-class histogram
with the 24 rotations of the Krumhansl & Kessler (1982) probe-tone
profiles; the best Pearson correlation is the estimated key.

Profile values as reproduced by the AMADS library documentation and MTO
(Aarden & von Hippel 2004 discussion). One secondary source lists 2.23
instead of 2.33 for the major ♭2 entry; the difference does not change
rankings in practice. Known limitation (Temperley 1999): profile matching
ignores harmony and order, and is weaker on modal/pop repertoire.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

KK_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
KK_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)


def pitch_class_histogram(notes: Iterable[tuple[int, int]]) -> list[float]:
    """(pitch, duration) pairs → duration-weighted pitch-class histogram."""
    h = [0.0] * 12
    for pitch, duration in notes:
        h[pitch % 12] += max(0, duration)
    return h


def _pearson(x: Sequence[float], y: Sequence[float]) -> float:
    mx, my = sum(x) / len(x), sum(y) / len(y)
    num = sum((a - mx) * (b - my) for a, b in zip(x, y))
    den = math.sqrt(sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))
    return num / den if den else 0.0


def key_correlations(histogram: Sequence[float]) -> list[tuple[float, int, str]]:
    """All 24 (r, tonic pc, 'major'|'minor'), best first."""
    out = []
    for tonic in range(12):
        rotated = [histogram[(tonic + i) % 12] for i in range(12)]
        out.append((_pearson(rotated, KK_MAJOR), tonic, "major"))
        out.append((_pearson(rotated, KK_MINOR), tonic, "minor"))
    return sorted(out, reverse=True)


def estimate_key(notes: Iterable[tuple[int, int]]) -> tuple[int, str, float]:
    """(tonic pc, mode, correlation). Correlation < ~0.5 means weak tonality."""
    r, tonic, mode = key_correlations(pitch_class_histogram(notes))[0]
    return tonic, mode, r


_TEMPLATES = {
    "major": (0, 4, 7),
    "minor": (0, 3, 7),
    "diminished": (0, 3, 6),
    "augmented": (0, 4, 8),
    "sus4": (0, 5, 7),
    "sus2": (0, 2, 7),
    "dominant7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "half_diminished7": (0, 3, 6, 10),
    "diminished7": (0, 3, 6, 9),
    "power": (0, 7),
}


def recognize_chord(
    pitch_classes: Iterable[int], bass: int | None = None
) -> tuple[int, str, float] | None:
    """Best (root, quality, score) template match; score = matched − 0.5·missing − extra.

    The bass breaks ties toward root position. None for fewer than 2 pcs.
    """
    pcs = set(p % 12 for p in pitch_classes)
    if len(pcs) < 2:
        return None
    best = None
    for root in range(12):
        for quality, tpl in _TEMPLATES.items():
            t = {(root + i) % 12 for i in tpl}
            score = len(pcs & t) - 0.5 * len(t - pcs) - len(pcs - t) + (0.25 if bass == root else 0)
            if best is None or score > best[2]:
                best = (root, quality, score)
    return best
