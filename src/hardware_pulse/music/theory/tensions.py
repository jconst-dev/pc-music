"""Chord tones, available tensions and avoid notes (genre-independent).

Rules (docs/music-research.md §Jazz — tensões; thejazzpianosite.com
"Available Tensions" and "Avoid Notes", read in full):

* chord tones are the notes of the chord;
* **non-dominant chords** (maj7, m7, m7b5, dim7, 6, triads): a note one
  semitone above a chord tone is an *avoid note* (it makes a ♭9 against that
  chord tone); a note a whole step above a chord tone is an *available
  tension*; anything else is an avoid note;
* **dominant chords** (major 3rd + minor 7th): only the notes a semitone above
  the guide tones (3rd and 7th) are avoid notes (the natural 11 and the
  major 7); every other note (♭9, 9, #9, #11, ♭13, 13) is available;
* avoid notes may still be used as passing/approach notes and as resolved
  tension, but should not be sat on (same source).

The functions take pitch classes, so they serve both the generators (which
know the chord) and the analysis (which only hears the sounding notes).
"""

from __future__ import annotations

from collections.abc import Iterable

CHORD = "chord"
TENSION = "tension"
AVOID = "avoid"


def is_dominant(chord_pcs: Iterable[int], root_pc: int) -> bool:
    pcs = {p % 12 for p in chord_pcs}
    return (root_pc + 4) % 12 in pcs and (root_pc + 10) % 12 in pcs


def tone_class(pc: int, chord_pcs: Iterable[int], root_pc: int | None = None) -> str:
    """``chord`` / ``tension`` / ``avoid`` for a pitch class over a chord.

    ``root_pc`` is needed only to recognize a dominant (its own avoid-note rule);
    without it the stricter non-dominant rule is used.
    """
    pcs = {p % 12 for p in chord_pcs}
    pc %= 12
    if pc in pcs:
        return CHORD
    if root_pc is not None and is_dominant(pcs, root_pc):
        third, seventh = (root_pc + 4) % 12, (root_pc + 10) % 12
        return AVOID if pc in ((third + 1) % 12, (seventh + 1) % 12) else TENSION
    if any((pc - p) % 12 == 1 for p in pcs):
        return AVOID
    if any((pc - p) % 12 == 2 for p in pcs):
        return TENSION
    return AVOID


def available(pc: int, chord_pcs: Iterable[int], root_pc: int | None = None) -> bool:
    """Chord tone or available tension: acceptable on a strong beat / long note."""
    return tone_class(pc, chord_pcs, root_pc) != AVOID


def guide_tones(chord_pcs: Iterable[int], root_pc: int) -> tuple[int, ...]:
    """3rd and 7th (6th standing in for a missing 7th, 4th for a missing 3rd)."""
    pcs = {p % 12 for p in chord_pcs}
    third = next((root_pc + i) % 12 for i in (4, 3, 5) if (root_pc + i) % 12 in pcs)
    seventh = next(((root_pc + i) % 12 for i in (10, 11, 9) if (root_pc + i) % 12 in pcs), None)
    return (third,) if seventh is None else (third, seventh)


def guide_tone_motion(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    """Smallest total semitone motion connecting two guide-tone sets (each voice
    moves to its nearest tone of the next chord) — the smoothness measure of a
    guide-tone line ("the 7th of one chord often falls a semitone to the 3rd of
    the next", JMI / LearnJazzStandards)."""

    def dist(x: int, y: int) -> int:
        d = (x - y) % 12
        return min(d, 12 - d)

    return sum(min(dist(x, y) for y in b) for x in a)
