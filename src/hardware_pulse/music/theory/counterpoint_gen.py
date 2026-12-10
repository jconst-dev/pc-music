"""Counterpoint *generation* (the analysis lives in ``counterpoint.py``).

* first species (1:1) above or below a given line, by dynamic programming
  over scale pitches with explicit, style-configurable costs;
* second species (2:1): first-species skeleton + passing/neighbor tones on
  weak halves;
* imitation / canon: a follower that repeats the leader at an interval and
  delay, adjusted diatonically;
* free counter-melody against a melody (contrary motion, rhythmic
  complementarity: it moves when the melody holds).

Sources: Fux, *Gradus ad Parnassum* rules as summarized in Open Music
Theory "Species counterpoint" chapters (perfect consonances at start/end,
no parallel perfect fifths/octaves, prefer contrary motion and steps,
dissonance only as passing tones on weak beats in 2nd species).
Rules are parameters (``CounterpointStyle``) because rock/pop allow
parallel fifths that chorale style forbids.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

from .melody import scale_step

PERFECT = {0, 7}
IMPERFECT = {3, 4, 8, 9}
CONSONANT = PERFECT | IMPERFECT


@dataclass(frozen=True, slots=True)
class CounterpointStyle:
    forbid_parallel_perfects: bool = True
    forbid_direct_perfects: bool = False  # similar motion into a perfect interval
    max_leap: int = 8
    leap_cost: float = 1.5
    step_bonus: float = 0.8
    contrary_bonus: float = 1.0
    repeat_cost: float = 1.2
    imperfect_bonus: float = 0.4
    max_voice_distance: int = 16
    allow_crossing: bool = False


CHORALE = CounterpointStyle()
POP = CounterpointStyle(forbid_parallel_perfects=False, max_leap=9, repeat_cost=0.6)


def _ic(a: int, b: int) -> int:
    return abs(a - b) % 12


def first_species(
    cantus: Sequence[int],
    scale_pcs: Sequence[int],
    *,
    above: bool = True,
    low: int,
    high: int,
    style: CounterpointStyle = CHORALE,
    rng: random.Random | None = None,
) -> list[int]:
    """1:1 counterpoint minimizing the cost of the whole line (Viterbi)."""
    pcs = set(p % 12 for p in scale_pcs)
    cands = [p for p in range(low, high + 1) if p % 12 in pcs]
    n = len(cantus)
    if n == 0:
        return []

    def vertical_ok(i: int, p: int) -> bool:
        c = cantus[i]
        if not style.allow_crossing and ((p <= c) if above else (p >= c)):
            return False
        if abs(p - c) > style.max_voice_distance:
            return False
        ic = _ic(p, c)
        if i in (0, n - 1):
            # a lower voice must sound the final itself (octave/unison), not a fifth
            # below it, or the mode would be heard on the wrong tonic (Fux)
            return ic in PERFECT if above else ic == 0
        return ic in CONSONANT

    def local(i: int, p: int) -> float:
        cost = 0.0 if _ic(p, cantus[i]) in PERFECT else -style.imperfect_bonus
        if rng is not None:
            cost += rng.random() * 0.3  # tie-breaking variety, never overrides rules
        return cost

    def trans(i: int, a: int, b: int) -> float | None:
        ca, cb = cantus[i - 1], cantus[i]
        move = b - a
        if abs(move) > style.max_leap:
            return None
        ia, ib = _ic(a, ca), _ic(b, cb)
        cm = cb - ca
        if style.forbid_parallel_perfects and ia in PERFECT and ib == ia and move and cm:
            return None
        if (
            style.forbid_direct_perfects
            and ib in PERFECT
            and move
            and cm
            and (move > 0) == (cm > 0)
        ):
            return None
        cost = 0.0
        if move == 0:
            cost += style.repeat_cost
        elif abs(move) <= 2:
            cost -= style.step_bonus
        elif abs(move) > 4:
            cost += style.leap_cost
        if move and cm and (move > 0) != (cm > 0):
            cost -= style.contrary_bonus
        return cost

    best: list[dict[int, tuple[float, int | None]]] = []
    best.append({p: (local(0, p), None) for p in cands if vertical_ok(0, p)})
    for i in range(1, n):
        layer: dict[int, tuple[float, int | None]] = {}
        for p in cands:
            if not vertical_ok(i, p):
                continue
            options = []
            for q, (c, _) in best[-1].items():
                t = trans(i, q, p)
                if t is not None:
                    options.append((c + t + local(i, p), q))
            if options:
                layer[p] = min(options)
        if not layer:
            raise ValueError("Nenhum contraponto válido nesta tessitura com estas regras.")
        best.append(layer)
    end = min(best[-1], key=lambda p: best[-1][p][0])
    line = [end]
    for i in range(n - 1, 0, -1):
        line.append(best[i][line[-1]][1])
    return list(reversed(line))


def second_species(
    cantus: Sequence[int],
    scale_pcs: Sequence[int],
    *,
    above: bool = True,
    low: int,
    high: int,
    style: CounterpointStyle = CHORALE,
    rng: random.Random | None = None,
) -> list[tuple[int, int]]:
    """2:1: returns (strong, weak) pairs; weak notes are consonant or passing/neighbor."""
    skeleton = first_species(
        cantus, scale_pcs, above=above, low=low, high=high, style=style, rng=rng
    )
    out = []
    for i, p in enumerate(skeleton):
        nxt = skeleton[i + 1] if i + 1 < len(skeleton) else None
        if nxt is None:
            out.append((p, p))
            continue
        gap = nxt - p
        if abs(gap) in (3, 4):  # fill a third with a passing tone
            weak = scale_step(p, 1 if gap > 0 else -1, scale_pcs)
        elif gap == 0:
            weak = scale_step(p, 1 if above else -1, scale_pcs)  # neighbor
        else:
            # consonant skip: another consonance against the same cantus note
            options = [
                q
                for q in range(low, high + 1)
                if q % 12 in set(x % 12 for x in scale_pcs)
                and _ic(q, cantus[i]) in CONSONANT
                and 0 < abs(q - p) <= 5
            ]
            weak = options[0] if options else p
        out.append((p, weak))
    return out


def imitation(
    leader: Sequence[tuple[int, int, int]],
    interval_steps: int,
    delay: int,
    scale_pcs: Sequence[int],
) -> list[tuple[int, int, int]]:
    """Diatonic imitation of (pitch, start, duration) notes.

    The follower enters ``delay`` ticks later, ``interval_steps`` degrees away.
    """
    return [(scale_step(p, interval_steps, scale_pcs), s + delay, d) for p, s, d in leader]


def counter_melody(
    melody: Sequence[tuple[int, int, int]],
    chord_pcs_at,
    scale_pcs: Sequence[int],
    *,
    low: int,
    high: int,
    beat: int = 480,
    rng: random.Random,
) -> list[tuple[int, int, int]]:
    """A free counter-line that moves where the melody holds (rhythmic complement)
    and in contrary motion where both move; chord tones on its onsets.

    ``chord_pcs_at(tick) -> set[int]`` gives the sounding harmony.
    """
    if not melody:
        return []
    out: list[tuple[int, int, int]] = []
    prev = None
    for i, (p, s, d) in enumerate(melody):
        onsets = [s] if d < 2 * beat else list(range(s + beat, s + d, beat))
        for t in onsets:
            chord = chord_pcs_at(t)
            cands = [
                q
                for q in range(low, high + 1)
                if q % 12 in chord and _ic(q, p) in CONSONANT and q < p
            ]
            if not cands:
                continue
            mel_dir = (melody[i + 1][0] - p) if i + 1 < len(melody) else 0

            def score(q: int) -> float:
                c = 0.0 if prev is None else abs(q - prev) * 0.3
                if prev is not None and mel_dir and (q - prev) * mel_dir < 0:
                    c -= 1.0
                return c + rng.random() * 0.2

            q = min(cands, key=score)
            dur = beat if d >= 2 * beat else d
            out.append((q, t, max(60, dur - 20)))
            prev = q
    return out
