"""Idiomatic chord voicings as MIDI pitch sets (universal; styles choose which).

References (accessed by search, see docs/music-research.md §Teoria):
* drop voicings: lower the 2nd (drop-2), 3rd (drop-3) or 2nd+4th voice from
  the top of a four-note close-position chord by an octave;
* shell voicings: root + 3rd + 7th (or root + 7th + 3rd), the minimum that
  defines quality;
* rootless (Bill Evans/Wynton Kelly practice): type A = 3-5-7-9, type B =
  7-9-3-5; on dominants the 13th replaces the 5th;
* quartal voicings: stacked diatonic fourths (McCoy Tyner, "So What");
* upper-structure triads: a major triad over a dominant's 3rd/7th shell.

All functions are pure; results are ascending MIDI tuples inside 0..127.
"""

from __future__ import annotations

from collections.abc import Sequence

from .chords import ChordStructure

_DEGREE_ORDER = (1, 3, 5, 7, 9, 11, 13, 2, 4, 6)


def _semitones(chord: ChordStructure, degree: int) -> int | None:
    for tone in chord.tones:
        if tone.degree == degree:
            return tone.semitones % 12
    return None


def chord_degrees(chord: ChordStructure) -> dict[int, int]:
    """Degree → pitch class offset from the root (first spelling of each degree)."""
    out: dict[int, int] = {}
    for tone in chord.tones:
        out.setdefault(tone.degree, tone.semitones % 12)
    return out


def guide_tones(chord: ChordStructure) -> tuple[int, ...]:
    """Pitch classes of the 3rd and 7th (or 6th/sus tone when absent)."""
    root = chord.root.pitch_class
    deg = chord_degrees(chord)
    third = deg.get(3, deg.get(4, deg.get(2)))
    seventh = deg.get(7, deg.get(6))
    return tuple((root + s) % 12 for s in (third, seventh) if s is not None)


def _check(pitches: Sequence[int]) -> tuple[int, ...]:
    out = tuple(sorted(pitches))
    if not out or out[0] < 0 or out[-1] > 127:
        raise ValueError("Voicing fora da faixa MIDI.")
    return out


def _stack_up(base: int, offsets: Sequence[int]) -> list[int]:
    """Place pitch-class offsets in ascending order starting at ``base``."""
    out: list[int] = []
    previous = base - 1
    for offset in offsets:
        pitch = base + (offset - base) % 12
        while pitch <= previous:
            pitch += 12
        out.append(pitch)
        previous = pitch
    return out


def close_position(chord: ChordStructure, bass_midi: int, *, max_notes: int = 4) -> tuple[int, ...]:
    """Close position from ``bass_midi`` (root's octave at or above it)."""
    root = chord.root.pitch_class
    deg = chord_degrees(chord)
    order = [d for d in _DEGREE_ORDER if d in deg][:max_notes]
    start = bass_midi + (root - bass_midi) % 12
    return _check(_stack_up(start, [(root + deg[d]) % 12 for d in order]))


def drop(voicing: Sequence[int], *voices_from_top: int) -> tuple[int, ...]:
    """Drop the given voices (2 = second from top) an octave."""
    ordered = sorted(voicing)
    out = list(ordered)
    for v in voices_from_top:
        if not 1 < v <= len(ordered):
            raise ValueError("Voz a derrubar inexistente.")
        out[len(ordered) - v] -= 12
    return _check(out)


def drop2(chord: ChordStructure, top_midi: int) -> tuple[int, ...]:
    """Drop-2 voicing whose top voice sits at or just below ``top_midi``."""
    close = close_position(chord, top_midi - 12)
    while close[-1] > top_midi:
        close = tuple(p - 12 for p in close)
    return drop(close, 2)


def drop3(chord: ChordStructure, top_midi: int) -> tuple[int, ...]:
    close = close_position(chord, top_midi - 12)
    while close[-1] > top_midi:
        close = tuple(p - 12 for p in close)
    return drop(close, 3)


def shell(chord: ChordStructure, root_midi: int, *, seventh_below: bool = False) -> tuple[int, ...]:
    """Root + 3rd + 7th (or root + 7th + 3rd a tenth above)."""
    root = root_midi + (chord.root.pitch_class - root_midi) % 12
    deg = chord_degrees(chord)
    third = deg.get(3, deg.get(4, deg.get(2, 7)))
    seventh = deg.get(7, deg.get(6))
    if seventh is None:
        return _check((root, root + third, root + 7))
    if seventh_below:
        return _check((root, root + seventh, root + 12 + third))
    return _check((root, root + third, root + seventh))


def rootless(chord: ChordStructure, low_midi: int, form: str = "A") -> tuple[int, ...]:
    """Type A (3-5-7-9) or B (7-9-3-5); dominants use the 13th for the 5th."""
    root = chord.root.pitch_class
    deg = chord_degrees(chord)
    third = deg.get(3, deg.get(4))
    seventh = deg.get(7, deg.get(6))
    if third is None or seventh is None:
        raise ValueError("Voicing sem fundamental exige terça e sétima (ou sexta).")
    ninth = deg.get(9, 2)
    dominant = third == 4 and seventh == 10
    fifth = deg.get(13, 9) if dominant else deg.get(5, 7)
    order = (
        (third, fifth, seventh, ninth) if form.upper() == "A" else (seventh, ninth, third, fifth)
    )
    start = low_midi + ((root + order[0]) - low_midi) % 12
    return _check(_stack_up(start, [(root + o) % 12 for o in order]))


def quartal(scale_pcs: Sequence[int], low_midi: int, notes: int = 3) -> tuple[int, ...]:
    """Stacked diatonic fourths from the scale note at/above ``low_midi``."""
    pcs = sorted(set(p % 12 for p in scale_pcs))
    if len(pcs) < 5:
        raise ValueError("Voicing quartal exige escala com pelo menos 5 notas.")
    pitch = low_midi
    while pitch % 12 not in pcs:
        pitch += 1
    out = [pitch]
    while len(out) < notes:
        nxt = out[-1] + 1
        while nxt % 12 not in pcs or not 5 <= nxt - out[-1] <= 6:
            nxt += 1
            if nxt - out[-1] > 6:
                raise ValueError("Escala sem quarta diatônica a partir desta nota.")
        out.append(nxt)
    return _check(out)


def power(root_midi: int, *, octave: bool = True) -> tuple[int, ...]:
    return _check(
        (root_midi, root_midi + 7, root_midi + 12) if octave else (root_midi, root_midi + 7)
    )


def open_spread(chord: ChordStructure, bass_midi: int) -> tuple[int, ...]:
    """Piano/orchestral spread: root low, 5th, then 3rd and 7th a tenth up."""
    root = bass_midi + (chord.root.pitch_class - bass_midi) % 12
    deg = chord_degrees(chord)
    out = [root, root + deg.get(5, 7)]
    if 3 in deg:
        out.append(root + 12 + deg[3])
    if 7 in deg:
        out.append(root + 12 + deg[7])
    for ext in (9, 11, 13):
        if ext in deg:
            out.append(root + 12 + deg[ext] % 12 + (12 if deg[ext] % 12 < deg.get(7, 0) else 0))
    return _check(out)


#: upper-structure triads over a dominant (interval of triad root above chord root)
UPPER_STRUCTURES = {
    "II": 2,  # 9, #11, 13
    "bIII": 3,  # #9, 5, b9 (= b3 major triad)
    "bV": 6,  # b9, #11, b7
    "VI": 9,  # 13, b9, 3
    "bVI": 8,  # b13, 1, #9
}


def upper_structure(dominant_root_midi: int, structure: str) -> tuple[int, ...]:
    """Dominant shell (3, b7) plus a major triad ``structure`` above the root."""
    if structure not in UPPER_STRUCTURES:
        raise ValueError(f"Estrutura superior desconhecida: {structure!r}.")
    root = dominant_root_midi
    shell_notes = (root + 4, root + 10)
    triad_root = root + 12 + UPPER_STRUCTURES[structure]
    return _check((*shell_notes, triad_root, triad_root + 4, triad_root + 7))


def voice_count_fits(voicing: Sequence[int], low: int, high: int) -> bool:
    return all(low <= p <= high for p in voicing)


def nearest_inversion(target: Sequence[int], candidate: Sequence[int]) -> tuple[int, ...]:
    """Octave-shift a voicing so its mean pitch is closest to ``target``'s."""
    if not target:
        return tuple(candidate)
    mean_t = sum(target) / len(target)
    best = tuple(candidate)
    for shift in (-24, -12, 12, 24):
        shifted = tuple(p + shift for p in candidate)
        if min(shifted) < 0 or max(shifted) > 127:
            continue
        if abs(sum(shifted) / len(shifted) - mean_t) < abs(sum(best) / len(best) - mean_t):
            best = shifted
    return best
