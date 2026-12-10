"""Melody, phrasing, motivic development, non-chord tones and ornaments.

Register-free and key-relative: lines are sequences of :class:`Tone`
(MIDI pitch, onset tick, duration ticks). Universal; genre engines decide
which devices to use and how often.

Sources (docs/music-research.md §Teoria): Open Music Theory — "Embellishing
tones", "Phrase/sentence/period", "Motive" chapters; Caplin's formal
functions (sentence = presentation + continuation; period = antecedent +
consequent); common Baroque/Classical ornament tables (trill, mordent,
turn, appoggiatura, acciaccatura); jazz enclosure practice.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, replace

TICKS_PER_QUARTER = 960


@dataclass(frozen=True, slots=True)
class Tone:
    pitch: int
    start: int
    duration: int
    label: str = ""  # e.g. "chord", "passing", "ornament:trill"

    def __post_init__(self) -> None:
        if not 0 <= self.pitch <= 127 or self.duration <= 0 or self.start < 0:
            raise ValueError("Tom melódico fora dos limites (MIDI 0–127, duração > 0).")


# ----------------------------------------------------------------------------- scale steps


def scale_step(pitch: int, steps: int, scale_pcs: Sequence[int]) -> int:
    """Move ``steps`` scale degrees from ``pitch`` (snapping to the scale first)."""
    pcs = sorted(set(p % 12 for p in scale_pcs))
    p = pitch
    while p % 12 not in pcs:
        p -= 1
    direction = 1 if steps > 0 else -1
    for _ in range(abs(steps)):
        p += direction
        while p % 12 not in pcs:
            p += direction
    return p


def degree_distance(a: int, b: int, scale_pcs: Sequence[int]) -> int:
    """Signed number of scale steps from a to b (both snapped down to the scale)."""
    pcs = set(p % 12 for p in scale_pcs)
    lo, hi = sorted((a, b))
    count = sum(1 for p in range(lo + 1, hi + 1) if p % 12 in pcs)
    return count if b >= a else -count


# ----------------------------------------------------------------------------- contour

CONTOURS = ("arch", "inverted_arch", "ascending", "descending", "wave", "plateau")


def contour_targets(kind: str, count: int, center: int, span: int) -> list[int]:
    """Target pitch heights for ``count`` anchor points following a contour."""
    if count < 1:
        return []
    out = []
    for i in range(count):
        x = i / max(1, count - 1)
        if kind == "arch":
            y = 1 - abs(2 * x - 1)
        elif kind == "inverted_arch":
            y = abs(2 * x - 1)
        elif kind == "ascending":
            y = x
        elif kind == "descending":
            y = 1 - x
        elif kind == "wave":
            y = 0.5 + 0.5 * ((-1) ** i) * (0.6 if 0 < i < count - 1 else 0.2)
        elif kind == "plateau":
            y = 0.8 if 0.2 <= x <= 0.8 else 0.3
        else:
            raise ValueError(f"Contorno desconhecido: {kind!r}.")
        out.append(round(center - span / 2 + y * span))
    return out


def classify_contour(pitches: Sequence[int]) -> str:
    """Coarse contour class of a line (by the position of its extremes)."""
    if len(pitches) < 3:
        return "plateau"
    hi = max(range(len(pitches)), key=lambda i: pitches[i])
    lo = min(range(len(pitches)), key=lambda i: pitches[i])
    n = len(pitches) - 1
    if 0 < hi < n and pitches[hi] > max(pitches[0], pitches[-1]):
        return "arch"
    if 0 < lo < n and pitches[lo] < min(pitches[0], pitches[-1]):
        return "inverted_arch"
    if pitches[-1] > pitches[0]:
        return "ascending"
    if pitches[-1] < pitches[0]:
        return "descending"
    return "plateau"


# ----------------------------------------------------------------------------- phrase structure


@dataclass(frozen=True, slots=True)
class PhrasePlan:
    """Formal functions of a phrase, as unit labels over bars.

    ``units`` lists (label, bars): e.g. sentence = basic idea, repetition,
    continuation (fragmentation), cadence. ``cadences`` maps unit index →
    cadence kind ("half", "authentic", ...).
    """

    kind: str
    units: tuple[tuple[str, int], ...]
    cadences: tuple[tuple[int, str], ...]

    @property
    def bars(self) -> int:
        return sum(b for _, b in self.units)


def phrase_plan(kind: str, bars: int = 8) -> PhrasePlan:
    half = max(1, bars // 2)
    quarter = max(1, bars // 4)
    if kind == "sentence":
        return PhrasePlan(
            kind,
            (
                ("basic_idea", quarter),
                ("basic_idea_repeat", quarter),
                ("continuation", bars - 3 * quarter),
                ("cadential", quarter),
            ),
            ((3, "authentic"),),
        )
    if kind == "period":
        return PhrasePlan(
            kind,
            (("antecedent", half), ("consequent", bars - half)),
            ((0, "half"), (1, "authentic")),
        )
    if kind == "double_period":
        return PhrasePlan(
            kind,
            (
                ("antecedent_a", quarter),
                ("antecedent_b", quarter),
                ("consequent_a", quarter),
                ("consequent_b", bars - 3 * quarter),
            ),
            ((1, "half"), (3, "authentic")),
        )
    if kind == "call_response":
        return PhrasePlan(kind, (("call", half), ("response", bars - half)), ((1, "authentic"),))
    if kind == "aab":  # blues lyric form: statement, restatement, answer
        third = max(1, bars // 3)
        return PhrasePlan(
            kind, (("a", third), ("a_repeat", third), ("b", bars - 2 * third)), ((2, "authentic"),)
        )
    raise ValueError(f"Estrutura de frase desconhecida: {kind!r}.")


PHRASE_KINDS = ("sentence", "period", "double_period", "call_response", "aab")


# ----------------------------------------------------------------------------- motif development

DEVELOPMENTS = (
    "repeat",
    "sequence",
    "inversion",
    "retrograde",
    "retrograde_inversion",
    "augmentation",
    "diminution",
    "fragment",
    "extension",
    "interval_expansion",
    "interval_contraction",
    "rhythmic_displacement",
    "ornamented",
)


def develop(
    motif: Sequence[Tone],
    op: str,
    scale_pcs: Sequence[int],
    rng: random.Random,
    *,
    steps: int = 1,
) -> list[Tone]:
    """Apply a motivic development operation; result starts at motif[0].start."""
    if not motif:
        return []
    m = list(motif)
    t0 = m[0].start
    first = m[0].pitch
    if op == "repeat":
        return m
    if op == "sequence":  # diatonic transposition by ``steps`` degrees
        return [replace(t, pitch=scale_step(t.pitch, steps, scale_pcs)) for t in m]
    if op == "inversion":  # diatonic mirror around the first note
        return [
            replace(
                t, pitch=scale_step(first, -degree_distance(first, t.pitch, scale_pcs), scale_pcs)
            )
            for t in m
        ]
    if op in ("retrograde", "retrograde_inversion"):
        src = develop(m, "inversion", scale_pcs, rng) if op == "retrograde_inversion" else m
        end = max(t.start + t.duration for t in src)
        rev = [replace(t, start=t0 + (end - (t.start + t.duration))) for t in src]
        return sorted(rev, key=lambda t: t.start)
    if op in ("augmentation", "diminution"):
        f = 2 if op == "augmentation" else 0.5
        return [
            replace(t, start=t0 + int((t.start - t0) * f), duration=max(60, int(t.duration * f)))
            for t in m
        ]
    if op == "fragment":
        return m[: max(2, (len(m) + 1) // 2)]
    if op == "extension":
        last = m[-1]
        step = (last.pitch - m[-2].pitch) if len(m) > 1 else 2
        nxt = scale_step(last.pitch, 1 if step > 0 else -1, scale_pcs)
        return m + [replace(last, pitch=nxt, start=last.start + last.duration)]
    if op in ("interval_expansion", "interval_contraction"):
        k = 1 if op == "interval_expansion" else -1
        out = [m[0]]
        for a, b in zip(m, m[1:]):
            d = degree_distance(a.pitch, b.pitch, scale_pcs)
            nd = d + (k if d > 0 else -k if d < 0 else 0)
            if k < 0 and abs(d) <= 1:
                nd = d
            out.append(
                replace(b, pitch=scale_step(out[-1].pitch, nd, scale_pcs) if nd else out[-1].pitch)
            )
        return out
    if op == "rhythmic_displacement":
        shift = rng.choice((TICKS_PER_QUARTER // 2, TICKS_PER_QUARTER // 4))
        return [replace(t, start=t.start + shift) for t in m]
    if op == "ornamented":
        target = max(m, key=lambda t: t.duration)
        rest = [t for t in m if t is not target]
        return sorted(
            rest + ornament(target, rng.choice(("turn", "mordent", "appoggiatura")), scale_pcs),
            key=lambda t: t.start,
        )
    raise ValueError(f"Desenvolvimento desconhecido: {op!r}.")


# ----------------------------------------------------------------------------- non-chord tones

NON_CHORD_TONES = (
    "passing",
    "neighbor",
    "appoggiatura",
    "escape",
    "suspension",
    "retardation",
    "anticipation",
    "pedal",
    "chromatic_passing",
    "double_neighbor",
)


def classify_non_chord_tone(
    prev: int | None,
    tone: int,
    nxt: int | None,
    chord_pcs: set[int],
    *,
    accented: bool = False,
    held_from_prev: bool = False,
) -> str:
    """Label one melodic tone relative to the sounding chord (Open Music Theory taxonomy)."""
    if tone % 12 in chord_pcs:
        return "chord"
    if prev is None or nxt is None:
        return "unprepared"
    a, b = tone - prev, nxt - tone
    step_in, step_out = 0 < abs(a) <= 2, 0 < abs(b) <= 2
    if held_from_prev and a == 0 and step_out:
        return "suspension" if b < 0 else "retardation"
    if nxt == tone and not accented:
        return "anticipation"
    if prev == tone == nxt:
        return "pedal"
    if step_in and step_out and (a > 0) == (b > 0):
        return "chromatic_passing" if abs(a) == 1 and abs(b) == 1 else "passing"
    if step_in and step_out:
        return "neighbor"
    if accented and not step_in and step_out:
        return "appoggiatura"
    if step_in and not step_out:
        return "escape"
    return "other"


# ----------------------------------------------------------------------------- ornaments

ORNAMENTS = (
    "trill",
    "mordent",
    "inverted_mordent",
    "turn",
    "appoggiatura",
    "acciaccatura",
    "enclosure",
    "slide",
    "grace_chromatic",
)


def ornament(tone: Tone, kind: str, scale_pcs: Sequence[int], *, speed: int = 120) -> list[Tone]:
    """Realize an ornament on ``tone`` as explicit notes (never as metadata only).

    The ornament stays inside the original note's time span; the principal
    pitch always ends the figure (except trill, which alternates throughout).
    """
    up = scale_step(tone.pitch, 1, scale_pcs)
    down = scale_step(tone.pitch, -1, scale_pcs)
    s, d, p = tone.start, tone.duration, tone.pitch
    lab = f"ornament:{kind}"

    def seq(pitches: Sequence[int], each: int) -> list[Tone]:
        out = [Tone(q, s + i * each, each, lab) for i, q in enumerate(pitches)]
        used = each * len(pitches)
        return out + [Tone(p, s + used, max(30, d - used), tone.label or "chord")]

    if d < speed * 2:
        return [tone]  # too short to ornament honestly
    if kind == "trill":
        n = max(2, d // speed)
        return [
            Tone(up if i % 2 == 0 else p, s + i * (d // n), d // n, lab) for i in range(n - 1)
        ] + [Tone(p, s + (n - 1) * (d // n), d - (n - 1) * (d // n), tone.label or "chord")]
    if kind == "mordent":
        return seq((p, down), speed // 2 or 1)
    if kind == "inverted_mordent":
        return seq((p, up), speed // 2 or 1)
    if kind == "turn":
        return seq((up, p, down), speed)
    if kind == "appoggiatura":  # accented, takes half the value
        half = d // 2
        return [Tone(up, s, half, lab), Tone(p, s + half, d - half, tone.label or "chord")]
    if kind == "acciaccatura":
        return seq((down,), max(30, speed // 2))
    if kind == "enclosure":  # above (scale), below (chromatic), target
        return seq((up, p - 1), speed)
    if kind == "slide":  # chromatic slide from a half step below
        return seq((p - 1,), max(30, speed // 2))
    if kind == "grace_chromatic":
        return seq((p + 1,), max(30, speed // 2))
    raise ValueError(f"Ornamento desconhecido: {kind!r}.")


# ----------------------------------------------------------------------------- analysis


def range_and_tessitura(pitches: Sequence[int]) -> tuple[int, int, float]:
    """(lowest, highest, mean): tessitura is where the line *lives*, not its extremes."""
    if not pitches:
        raise ValueError("Linha vazia.")
    return min(pitches), max(pitches), sum(pitches) / len(pitches)


def leap_recovery_ratio(pitches: Sequence[int]) -> float:
    """Share of leaps (> 4 st) followed by stepwise motion in the opposite direction
    (the classic "gap-fill" tendency)."""
    leaps = recovered = 0
    for a, b, c in zip(pitches, pitches[1:], pitches[2:]):
        if abs(b - a) > 4:
            leaps += 1
            recovered += 0 < abs(c - b) <= 2 and (c - b) * (b - a) < 0
    return recovered / leaps if leaps else 1.0
