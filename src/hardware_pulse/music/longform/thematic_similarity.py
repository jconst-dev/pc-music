"""Transformation-aware thematic similarity (procedural; no learned model).

:func:`hardware_pulse.music.longform.themes.similarity` compares cells position
by position on an absolute 16th grid, so augmentation, diminution, fragments and
ornaments look unrelated while independent cells of the same genre often look
close. This module compares two cells by *aligning* them:

* each step between consecutive notes is ``(interval, log2 IOI)``: intervals
  make it transposition- and register-invariant; a small explicit search over
  global tempo ratios (same, x2, /2, median ratio, span ratio) makes it
  invariant to uniform augmentation/diminution;
* the candidate is also read as inversion, retrograde and retrograde-inversion;
* a semi-global alignment leaves the unmatched head/tail of the *longer* cell
  free (fragmentation, extension, repeated statements) and charges that only
  through a coverage term;
* two consecutive steps may merge into one (an ornamental note splits an
  interval and its duration), at a small fixed cost;
* internal insertions/deletions cost a full step.

Constants were fixed before evaluation and are not tuned per test; the
evaluation tool ``tools/phase12_1_similarity_eval.py`` reports how well the
score separates transformations of a theme from independent themes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import median

from hardware_pulse.music.genres.lines import Motif

PITCH_SPAN = 4.0  # semitone/step difference that counts as a full mismatch
RHYTHM_SPAN = 1.0  # one octave of duration ratio (x2) counts as a full mismatch
W_PITCH, W_CONTOUR, W_RHYTHM = 0.5, 0.15, 0.35
GAP_COST = 1.0
MERGE_COST = 0.15
COVERAGE_WEIGHT = 0.4  # score *= (1 - w) + w * coverage of the longer cell
UNKNOWN = math.nan  # duration not observable in this reading of the cell
UNKNOWN_RHYTHM_COST = 0.5  # neither evidence for nor against
RELATIONS = ("direct", "inversion", "retrograde", "retrograde_inversion")


@dataclass(frozen=True, slots=True)
class ThematicMatch:
    score: float  # whole-cell identity (alignment x coverage), best relation
    relation: str
    alignment: float
    coverage: float
    containment: float = 0.0  # best alignment of the shorter cell inside the longer
    containment_relation: str = "direct"
    evidence_steps: int = 0  # steps of the shorter cell: how much the containment rests on

    def as_dict(self) -> dict[str, float | str]:
        return {
            "score": self.score,
            "relation": self.relation,
            "alignment": self.alignment,
            "coverage": self.coverage,
            "containment": self.containment,
            "containment_relation": self.containment_relation,
            "evidence_steps": self.evidence_steps,
        }


def _steps(onsets: tuple[int, ...], intervals: tuple[int, ...]) -> list[tuple[float, float]]:
    count = min(len(intervals), len(onsets) - 1)
    if count <= 0:
        return []
    return [
        (float(intervals[i]), math.log2(max(1, onsets[i + 1] - onsets[i]))) for i in range(count)
    ]


def _scales(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> tuple[float, ...]:
    """Candidate global tempo ratios (log2) of ``b`` relative to ``a``.

    Same tempo, exact augmentation/diminution, and the ratios of the median and
    of the total inter-onset span. Searching explicit scales (instead of
    normalising each cell by its own median) keeps a fragment or an ornamented
    cell on the time base of its source.
    """
    known_a = [r for _, r in a if not math.isnan(r)] or [0.0]
    known_b = [r for _, r in b if not math.isnan(r)] or [0.0]
    median_a, median_b = median(known_a), median(known_b)
    span_a = math.log2(sum(2.0**r for r in known_a))
    span_b = math.log2(sum(2.0**r for r in known_b))
    return tuple(sorted({0.0, 1.0, -1.0, round(median_b - median_a, 6), round(span_b - span_a, 6)}))


def _views(motif: Motif) -> dict[str, list[tuple[float, float]]]:
    forward = _steps(motif.onsets, motif.intervals)
    inverted = [(-p, r) for p, r in forward]
    # Read backwards, step m of the original pairs interval m with the duration
    # of note m+1 (a retrograde reverses note durations, not inter-onset gaps);
    # the first step's duration (the original's last note) is unknown here.
    reversed_steps = list(reversed(forward))
    backward = [
        (-p, UNKNOWN if m == 0 else reversed_steps[m - 1][1])
        for m, (p, _) in enumerate(reversed_steps)
    ]
    return {
        "direct": forward,
        "inversion": inverted,
        "retrograde": backward,
        "retrograde_inversion": [(-p, r) for p, r in backward],
    }


def _cost(x: tuple[float, float], y: tuple[float, float], scale: float) -> float:
    pitch = min(1.0, abs(x[0] - y[0]) / PITCH_SPAN)
    contour = 0.0 if (x[0] > 0) - (x[0] < 0) == (y[0] > 0) - (y[0] < 0) else 1.0
    if math.isnan(x[1]) or math.isnan(y[1]):
        rhythm = UNKNOWN_RHYTHM_COST
    else:
        rhythm = min(1.0, abs(x[1] + scale - y[1]) / RHYTHM_SPAN)
    return W_PITCH * pitch + W_CONTOUR * contour + W_RHYTHM * rhythm


def _merged(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    # Sum of intervals; durations add in the linear domain.
    return (a[0] + b[0], math.log2(2.0 ** a[1] + 2.0 ** b[1]))


def _align(
    short: list[tuple[float, float]], long: list[tuple[float, float]], scale: float
) -> tuple[float, int]:
    """Semi-global alignment: all of ``short`` against a free window of ``long``.

    Returns (cost, number of ``long`` steps inside the aligned window).
    """
    n, m = len(short), len(long)
    inf = float("inf")
    # cell = (cost, start column in long)
    table = [[(inf, 0)] * (m + 1) for _ in range(n + 1)]
    for j in range(m + 1):
        table[0][j] = (0.0, j)
    for i in range(1, n + 1):
        table[i][0] = (i * GAP_COST, 0)
        for j in range(1, m + 1):
            options = [
                (
                    table[i - 1][j - 1][0] + _cost(short[i - 1], long[j - 1], scale),
                    table[i - 1][j - 1][1],
                ),
                (table[i - 1][j][0] + GAP_COST, table[i - 1][j][1]),
                (table[i][j - 1][0] + GAP_COST, table[i][j - 1][1]),
            ]
            if j >= 2:
                merged = _merged(long[j - 2], long[j - 1])
                prev = table[i - 1][j - 2]
                options.append((prev[0] + _cost(short[i - 1], merged, scale) + MERGE_COST, prev[1]))
            if i >= 2:
                merged = _merged(short[i - 2], short[i - 1])
                prev = table[i - 2][j - 1]
                options.append((prev[0] + _cost(merged, long[j - 1], scale) + MERGE_COST, prev[1]))
            table[i][j] = min(options)
    best_cost, best_span = inf, 0
    for j in range(m + 1):
        cost, start = table[n][j]
        if cost < best_cost:
            best_cost, best_span = cost, j - start
    return best_cost, best_span


def thematic_similarity(source: Motif, candidate: Motif) -> ThematicMatch:
    """Transformation-aware similarity in [0, 1] and the relation that gave it.

    ``score`` measures whole-cell identity (fragments and repeated statements
    are discounted by coverage); ``containment`` measures whether the shorter
    cell is recognisable inside the longer one, which is the relevant evidence
    for fragmentation, augmentation clipped to the bar and diminution. It rests
    on ``evidence_steps`` steps only, so callers should weigh short cells.
    """
    base = _views(source)["direct"]
    if not base:
        return ThematicMatch(0.0, "direct", 0.0, 0.0)
    best: tuple[float, str, float, float] = (0.0, "direct", 0.0, 0.0)
    contained: tuple[float, str] = (0.0, "direct")
    evidence = 0
    for relation, steps in _views(candidate).items():
        if not steps:
            continue
        short, long = (base, steps) if len(base) <= len(steps) else (steps, base)
        evidence = len(short)
        cost, span = min(_align(short, long, scale) for scale in _scales(short, long))
        alignment = max(0.0, 1.0 - cost / len(short))
        coverage = min(1.0, max(span, len(short)) / len(long))
        score = alignment * ((1.0 - COVERAGE_WEIGHT) + COVERAGE_WEIGHT * coverage)
        if score > best[0] + 1e-12:
            best = (score, relation, alignment, coverage)
        if alignment > contained[0] + 1e-12:
            contained = (alignment, relation)
    return ThematicMatch(
        round(best[0], 4),
        best[1],
        round(best[2], 4),
        round(best[3], 4),
        round(contained[0], 4),
        contained[1],
        evidence,
    )
