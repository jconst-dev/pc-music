"""Independent style analysis.

Features are computed *only* from performed notes — role, tick, pitch,
velocity, duration — never from generator tags (``tone``) or engine
counters, so the measurement does not simply echo the rules that produced
the music. Ticks are quantized with a tolerance because notes are humanized.

Used by tests and by ``tools/phase13_1_style_report.py`` to show whether two
engines produce structurally different music, beyond BPM, scale or timbre.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

SNARES = frozenset({38, 40, 37})
KICKS = frozenset({35, 36})
TIMEKEEPERS = frozenset({42, 44, 46, 51, 53, 59, 43})
QUARTER = 960
FINE = QUARTER // 12  # covers sixteenths (3), eighth triplets (4) and 2:1 swing (8)
CHORD_WINDOW = 40  # humanized attacks of one chord land within a few ticks


@dataclass(frozen=True, slots=True)
class NoteView:
    role: str
    tick: int
    duration: int
    pitch: int
    velocity: int


def view(notes: Iterable) -> list[NoteView]:
    return [NoteView(n.role, n.tick, n.duration, n.pitch, n.velocity) for n in notes]


def _grid(tick: int, step: int) -> int | None:
    """Index of the nearest grid point, or None if the note is too far off-grid."""
    index = round(tick / step)
    return index if abs(tick - index * step) <= step // 4 else None


def backbeat_ratio(notes: Sequence[NoteView], bar_ticks: int) -> float:
    """Share of loud snare hits on weak *beats* (2, 3 or 4 of 4/4; 3 = half-time).

    Snares on beat 1 or on off-beats (jazz comping, fills) do not count.
    """
    hits = [n for n in notes if n.role == "drums" and n.pitch in SNARES and n.velocity >= 40]
    if not hits:
        return 0.0
    on = 0
    for n in hits:
        beat = _grid(n.tick % bar_ticks, QUARTER)
        if beat in (1, 2, 3):
            on += 1
    return on / len(hits)


def drum_bar_variety(notes: Sequence[NoteView], bar_ticks: int) -> float:
    """Distinct bar patterns / bars (1.0 = every bar different, 1/bars = loop)."""
    bars: dict[int, set] = {}
    for n in notes:
        if n.role != "drums":
            continue
        slot = _grid(n.tick % bar_ticks, FINE)
        bars.setdefault(n.tick // bar_ticks, set()).add((n.pitch, slot))
    if not bars:
        return 0.0
    return len({frozenset(v) for v in bars.values()}) / len(bars)


def offbeat_position(notes: Sequence[NoteView]) -> float | None:
    """Mean position of timekeeper off-beats inside the beat: ~0.5 straight, ~0.67 swung."""
    values = []
    for n in notes:
        if n.role != "drums" or n.pitch not in TIMEKEEPERS:
            continue
        inside = (n.tick % QUARTER) / QUARTER
        if 0.3 < inside < 0.85:
            values.append(inside)
    return sum(values) / len(values) if values else None


def walking_ratio(notes: Sequence[NoteView], total_ticks: int) -> float:
    """Share of quarter-note beats that carry a bass onset."""
    beats = max(1, total_ticks // QUARTER)
    onsets = {_grid(n.tick, QUARTER) for n in notes if n.role == "bass"}
    onsets.discard(None)
    return min(1.0, len(onsets) / beats)


def bass_step_ratio(notes: Sequence[NoteView]) -> float:
    """Share of consecutive bass intervals of 1-2 semitones (stepwise motion)."""
    bass = sorted((n for n in notes if n.role == "bass"), key=lambda n: n.tick)
    pairs = [abs(b.pitch - a.pitch) for a, b in zip(bass, bass[1:]) if b.tick > a.tick]
    return sum(1 for d in pairs if 1 <= d <= 2) / len(pairs) if pairs else 0.0


def harmony_profile(notes: Sequence[NoteView]) -> tuple[float, float]:
    """(share of sampled moments whose sounding harmony has a third/sixth, mean size).

    Samples the *sounding* harmony notes every eighth note, so block chords and
    arpeggiated chords are measured the same way (an arpeggio states its third
    over time, never as a simultaneous attack).
    """
    harmony = [n for n in notes if n.role == "harmony"]
    if not harmony:
        return 0.0, 0.0
    end = max(n.tick + n.duration for n in harmony)
    moments = with_third = 0
    sizes = []
    for t in range(0, end, QUARTER // 2):
        sounding = {n.pitch for n in harmony if n.tick <= t < n.tick + n.duration}
        if len(sounding) < 2:
            continue
        moments += 1
        sizes.append(len(sounding))
        low = min(sounding)
        if {(p - low) % 12 for p in sounding} & {3, 4, 8, 9}:
            with_third += 1
    if not moments:
        return 0.0, 0.0
    return with_third / moments, sum(sizes) / len(sizes)


def kick_bass_coincidence(notes: Sequence[NoteView]) -> float:
    kicks = {
        _grid(n.tick, QUARTER // 4)
        for n in notes
        if n.role == "drums" and n.pitch in KICKS and n.velocity >= 30
    }
    bass = [_grid(n.tick, QUARTER // 4) for n in notes if n.role == "bass"]
    bass = [b for b in bass if b is not None]
    return sum(1 for b in bass if b in kicks) / len(bass) if bass else 0.0


FEATURES = (
    "backbeat",
    "drum_variety",
    "offbeat",
    "walking",
    "bass_steps",
    "harmony_thirds",
    "harmony_size",
    "kick_bass",
)


def features(notes: Iterable, bar_ticks: int, total_ticks: int) -> dict[str, float]:
    views = view(notes)
    thirds, size = harmony_profile(views)
    off = offbeat_position(views)
    return {
        "backbeat": backbeat_ratio(views, bar_ticks),
        "drum_variety": drum_bar_variety(views, bar_ticks),
        "offbeat": 0.5 if off is None else off,
        "walking": walking_ratio(views, total_ticks),
        "bass_steps": bass_step_ratio(views),
        "harmony_thirds": thirds,
        "harmony_size": size / 6.0,
        "kick_bass": kick_bass_coincidence(views),
    }


def distance(a: dict[str, float], b: dict[str, float]) -> float:
    return math.sqrt(sum((a[k] - b[k]) ** 2 for k in FEATURES))


def mean_features(samples: Sequence[dict[str, float]]) -> dict[str, float]:
    return {k: sum(s[k] for s in samples) / len(samples) for k in FEATURES}


def separation(groups: dict[str, Sequence[dict[str, float]]]) -> dict[str, float]:
    """Between-centroid distance / mean within-group spread, per pair of groups.

    > 1 means two styles differ more than seeds of the same style differ.
    """
    centroids = {name: mean_features(samples) for name, samples in groups.items()}
    spread = {
        name: (sum(distance(s, centroids[name]) for s in samples) / len(samples)) or 1e-6
        for name, samples in groups.items()
    }
    names = sorted(groups)
    out = {}
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            out[f"{a}|{b}"] = distance(centroids[a], centroids[b]) / ((spread[a] + spread[b]) / 2)
    return out
