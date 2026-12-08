"""Themes, thematic transformations, similarity and bounded thematic memory.

A theme is a one-bar interval/rhythm cell (:class:`Motif`) generated
procedurally for each composition; no existing music is used as material.
Cell-level transformations change onsets and intervals; placement-level
transformations (diatonic/chromatic transposition, register, sequence,
instrumentation, reharmonisation) are applied when the cell is stated in a
phrase and are recorded as labels. Similarity is measured, not assumed.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

from hardware_pulse.music.genres.lines import Motif
from hardware_pulse.music.genres.profiles import GenreProfile
from hardware_pulse.music.genres.timing import Meter

CELL_TRANSFORMS = (
    "inversion",
    "retrograde",
    "augmentation",
    "diminution",
    "fragmentation",
    "extension",
    "rhythmic_variation",
    "melodic_variation",
    "metric_displacement",
    "ornamentation",
)
PLACEMENT_TRANSFORMS = (
    "diatonic_transposition",
    "chromatic_transposition",
    "sequence",
    "register_change",
    "instrumentation_change",
    "harmonic_variation",
    "combination",
)
GRID = 120


# --------------------------------------------------------------------------- generation


def generate_theme(
    genre: GenreProfile,
    meter: Meter,
    rng: random.Random,
    *,
    density: float,
    contour_bias: int,
    label: str,
) -> Motif:
    """Build a new one-bar cell from the genre's rhythmic and melodic language."""
    language = genre.melody
    low, high = language.notes_per_bar
    count = round((low + (high - low) * density) * meter.bar_ticks / 3840)
    count = max(3, min(8, count))
    grid = meter.unit_ticks // 2 if meter.unit_ticks % 2 == 0 else meter.unit_ticks
    grid = max(GRID, grid)
    positions = list(range(0, meter.bar_ticks, grid))
    weights = [0.3 + meter.accent_weight(tick) for tick in positions]
    onsets = {0}
    while len(onsets) < min(count, len(positions)):
        onsets.add(rng.choices(positions, weights=weights, k=1)[0])
    ordered = tuple(sorted(onsets))
    intervals: list[int] = []
    direction = contour_bias or rng.choice((-1, 1))
    leap_used = False
    for index in range(len(ordered) - 1):
        if not leap_used and rng.random() < 0.35 + 0.2 * (index == 0):
            size = rng.choice((3, 4, 5, 7))
            leap_used = True
        else:
            size = rng.choice((1, 2, 2, 2, 3))
        if rng.random() < 0.3:
            direction = -direction
        intervals.append(direction * size)
    if not leap_used and intervals:
        intervals[0] = (1 if intervals[0] >= 0 else -1) * rng.choice((4, 5))
    return Motif(ordered, tuple(intervals), f"theme_{label}")


def period_tails(theme: Motif, meter: Meter) -> tuple[Motif, Motif]:
    """Antecedent and consequent continuation cells of a theme (Phase 12.1.6).

    Derived deterministically from the cell (same cell → same tails), so the
    four-bar period keeps one identity on every statement and return:
    - antecedent tail: the cell's rhythm, its contour answered (inverted second
      half), ending open;
    - consequent tail: the head of the cell with a long final note (cadential
      lengthening), ending on the tonic.
    The realization snaps pitches and sets the endings (see ``place_theme``).
    """
    bar = meter.bar_ticks
    intervals = list(theme.intervals)
    half = len(intervals) // 2
    answered = intervals[:half] + [-v for v in intervals[half:]]
    antecedent = Motif(theme.onsets, tuple(answered) or (2,), "period_antecedent")
    keep = max(2, (len(theme.onsets) + 1) // 2)
    head = list(theme.onsets[:keep])
    if head[-1] < bar // 2:
        head[-1] = bar // 2  # cadential arrival on the strong half of the bar
    consequent = Motif(
        tuple(sorted(set(head))), tuple(intervals[: keep - 1]) or (-2,), "period_consequent"
    )
    if len(consequent.onsets) - 1 != len(consequent.intervals):
        consequent = Motif(
            consequent.onsets,
            tuple((intervals + [-2] * keep)[: len(consequent.onsets) - 1]),
            "period_consequent",
        )
    return antecedent, consequent


# --------------------------------------------------------------------------- transformations


def _clip(onsets: list[int], intervals: list[int], bar_ticks: int) -> Motif | None:
    pairs = sorted(set(tick for tick in onsets if 0 <= tick < bar_ticks))
    if len(pairs) < 2:
        return None
    return Motif(tuple(pairs), tuple(intervals[: len(pairs) - 1]))


def transform(
    motif: Motif, name: str, meter: Meter, rng: random.Random, *, other: Motif | None = None
) -> Motif:
    """Apply one cell-level transformation; falls back to the source if degenerate."""
    bar = meter.bar_ticks
    onsets = list(motif.onsets)
    intervals = list(motif.intervals)
    result: Motif | None
    if name == "inversion":
        result = Motif(motif.onsets, tuple(-v for v in intervals))
    elif name == "retrograde":
        durations = [b - a for a, b in zip(onsets, onsets[1:])] + [bar - onsets[-1]]
        reverse_onsets, cursor = [], 0
        for duration in reversed(durations):
            reverse_onsets.append(cursor)
            cursor += duration
        result = Motif(tuple(reverse_onsets), tuple(-v for v in reversed(intervals)))
    elif name == "augmentation":
        result = _clip([t * 2 for t in onsets], intervals, bar)
    elif name == "diminution":
        half = [t // 2 for t in onsets]
        result = _clip(half + [t + bar // 2 for t in half], intervals + [0] + intervals, bar)
        if result is not None:
            # second statement repeats the cell; the joining interval returns home
            joined = list(result.intervals)
            if len(half) - 1 < len(joined):
                joined[len(half) - 1] = -sum(intervals)
            result = Motif(result.onsets, tuple(joined))
    elif name == "fragmentation":
        keep = max(2, (len(onsets) + 1) // 2)
        result = _clip(onsets[:keep], intervals[: keep - 1], bar)
    elif name == "extension":
        tail = intervals[-1] if intervals else 2
        extra = [onsets[-1] + max(GRID, (bar - onsets[-1]) // 2)]
        result = _clip(onsets + extra, intervals + [tail], bar) or motif
    elif name == "rhythmic_variation":
        index = rng.randrange(1, len(onsets)) if len(onsets) > 1 else 0
        shift = rng.choice((-GRID, GRID))
        moved = list(onsets)
        if index:
            moved[index] = max(moved[index - 1] + GRID, moved[index] + shift)
        result = _clip(moved, intervals, bar)
    elif name == "melodic_variation":
        if intervals:
            index = rng.randrange(len(intervals))
            changed = list(intervals)
            delta = rng.choice((-1, 1))
            if changed[index] + delta != 0:
                changed[index] += delta
            result = Motif(motif.onsets, tuple(changed))
        else:
            result = motif
    elif name == "metric_displacement":
        offset = meter.unit_ticks if meter.unit_ticks < bar else bar // 2
        result = _clip([t + offset for t in onsets], intervals, bar)
    elif name == "ornamentation":
        if len(onsets) >= 2 and onsets[1] - onsets[0] >= 2 * GRID:
            mid = onsets[0] + (onsets[1] - onsets[0]) // 2
            neighbor = rng.choice((-1, 1)) * rng.choice((1, 2))
            first = intervals[0] if intervals else 0
            result = Motif(
                (onsets[0], mid, *onsets[1:]),
                (neighbor, first - neighbor, *intervals[1:]),
            )
        else:
            result = motif
    elif name == "combination" and other is not None:
        keep = max(2, (len(onsets) + 1) // 2)
        head_onsets = onsets[:keep]
        tail_onsets = [t for t in other.onsets if t > head_onsets[-1]]
        tail_intervals = list(other.intervals[len(other.onsets) - len(tail_onsets) - 1 :])
        joined_intervals = intervals[: keep - 1] + tail_intervals[: len(tail_onsets)]
        result = _clip(head_onsets + tail_onsets, joined_intervals, bar)
    else:
        result = motif
    if result is None or len(result.onsets) < 2:
        return Motif(motif.onsets, motif.intervals, f"{motif.transformation}")
    label = name if motif.transformation.startswith("theme_") else f"{motif.transformation}+{name}"
    return Motif(result.onsets, result.intervals, label)


# --------------------------------------------------------------------------- similarity


def _rhythm_similarity(a: Motif, b: Motif) -> float:
    left = {t // GRID for t in a.onsets}
    right = {t // GRID for t in b.onsets}
    return len(left & right) / max(1, len(left | right))


def _contour_similarity(a: Motif, b: Motif) -> float:
    length = min(len(a.intervals), len(b.intervals))
    if length == 0:
        return 0.0

    def sign(value: int) -> int:
        return (value > 0) - (value < 0)

    same = sum(sign(x) == sign(y) for x, y in zip(a.intervals, b.intervals))
    return same / max(len(a.intervals), len(b.intervals))


def _interval_similarity(a: Motif, b: Motif) -> float:
    length = min(len(a.intervals), len(b.intervals))
    if length == 0:
        return 0.0
    diff = sum(abs(x - y) for x, y in zip(a.intervals, b.intervals)) / length
    return max(0.0, 1.0 - diff / 7.0)


def similarity(a: Motif, b: Motif) -> float:
    """Direct similarity in [0, 1]: rhythm, contour, interval sizes and length."""
    length = min(len(a.onsets), len(b.onsets)) / max(len(a.onsets), len(b.onsets), 1)
    value = (
        0.30 * _rhythm_similarity(a, b)
        + 0.35 * _contour_similarity(a, b)
        + 0.25 * _interval_similarity(a, b)
        + 0.10 * length
    )
    return round(value, 4)


def related_similarity(source: Motif, candidate: Motif) -> tuple[float, str]:
    """Best similarity allowing the classical mirror relations (inversion/retrograde)."""
    options = {
        "direct": candidate,
        "inversion": Motif(candidate.onsets, tuple(-v for v in candidate.intervals)),
        "retrograde": Motif(candidate.onsets, tuple(-v for v in reversed(candidate.intervals))),
    }
    best = ("direct", similarity(source, candidate))
    for relation, motif in options.items():
        if relation == "direct":
            continue
        value = similarity(source, motif) * 0.9  # mirrored identity is weaker
        if value > best[1]:
            best = (relation, round(value, 4))
    return best[1], best[0]


# --------------------------------------------------------------------------- memory


@dataclass(slots=True)
class ThemeEntry:
    key: str
    label: str
    kind: str  # primary | secondary | derived
    motif: Motif
    source: str | None = None
    importance: float = 1.0
    uses: int = 0
    created_phrase: int = 0
    last_phrase: int = -1
    transformations: deque = field(default_factory=lambda: deque(maxlen=8))
    harmonic_contexts: deque = field(default_factory=lambda: deque(maxlen=4))
    sections: deque = field(default_factory=lambda: deque(maxlen=8))
    instruments: deque = field(default_factory=lambda: deque(maxlen=4))
    registers: deque = field(default_factory=lambda: deque(maxlen=4))
    realized_similarity: deque = field(default_factory=lambda: deque(maxlen=8))

    @property
    def contour(self) -> tuple[int, ...]:
        return tuple((v > 0) - (v < 0) for v in self.motif.intervals)

    @property
    def characteristic_interval(self) -> int:
        return max(self.motif.intervals, key=abs) if self.motif.intervals else 0

    def summary(self, phrase_index: int) -> dict[str, object]:
        return {
            "key": self.key,
            "label": self.label,
            "kind": self.kind,
            "source": self.source,
            "onsets": list(self.motif.onsets),
            "intervals": list(self.motif.intervals),
            "transformation": self.motif.transformation,
            "contour": list(self.contour),
            "characteristic_interval": self.characteristic_interval,
            "uses": self.uses,
            "importance": round(self.importance, 3),
            "phrases_since_last_use": None
            if self.last_phrase < 0
            else phrase_index - self.last_phrase,
            "sections": list(self.sections),
            "recent_transformations": list(self.transformations),
            "harmonic_contexts": list(self.harmonic_contexts),
            "instruments": list(self.instruments),
            "registers": [list(item) for item in self.registers],
            "realized_similarity": list(self.realized_similarity),
        }


class ThemeMemory:
    """Bounded memory: primary/secondary themes are pinned, derived cells evicted.

    Retention score = importance × recency × (1 + log-ish use); the lowest-scored
    derived entry is evicted when capacity is reached. Archived identities of
    previous compositions are kept only as cells for anti-repetition checks.
    """

    def __init__(self, capacity: int = 12, archive_size: int = 4) -> None:
        if capacity < 3:
            raise ValueError("A memória temática precisa de pelo menos 3 entradas.")
        self.capacity = capacity
        self.entries: dict[str, ThemeEntry] = {}
        self.archive: deque[Motif] = deque(maxlen=archive_size)
        self.evictions = 0
        self.replacements = 0
        self._counter = 0

    def __len__(self) -> int:
        return len(self.entries)

    def add(
        self,
        label: str,
        kind: str,
        motif: Motif,
        *,
        phrase_index: int,
        source: str | None = None,
        importance: float = 1.0,
    ) -> ThemeEntry:
        for entry in self.entries.values():
            if entry.kind == "derived" and similarity(entry.motif, motif) >= 0.97:
                entry.importance = max(entry.importance, importance)
                self.replacements += 1
                return entry
        while len(self.entries) >= self.capacity:
            if not self._evict(phrase_index):
                break
        self._counter += 1
        key = f"{label}#{self._counter}"
        entry = ThemeEntry(key, label, kind, motif, source, importance, created_phrase=phrase_index)
        self.entries[key] = entry
        return entry

    def _score(self, entry: ThemeEntry, phrase_index: int) -> float:
        age = phrase_index - max(entry.last_phrase, entry.created_phrase)
        return entry.importance * (1.0 + 0.2 * min(entry.uses, 10)) / (1.0 + 0.15 * max(0, age))

    def _evict(self, phrase_index: int) -> bool:
        derived = [entry for entry in self.entries.values() if entry.kind == "derived"]
        if not derived:
            return False
        victim = min(derived, key=lambda entry: (self._score(entry, phrase_index), entry.key))
        del self.entries[victim.key]
        self.evictions += 1
        return True

    def get(self, label: str) -> ThemeEntry | None:
        matches = [e for e in self.entries.values() if e.label == label and e.kind != "derived"]
        return matches[0] if matches else None

    def record_use(
        self,
        entry: ThemeEntry,
        *,
        phrase_index: int,
        section: str,
        transformation: str,
        chord: str | None,
        instrument: str | None,
        register: tuple[int, int] | None,
        realized: float | None,
    ) -> None:
        entry.uses += 1
        entry.last_phrase = phrase_index
        if not entry.sections or entry.sections[-1] != section:
            entry.sections.append(section)
        entry.transformations.append(transformation)
        if chord:
            entry.harmonic_contexts.append(chord)
        if instrument and instrument not in entry.instruments:
            entry.instruments.append(instrument)
        if register:
            entry.registers.append(register)
        if realized is not None:
            entry.realized_similarity.append(realized)

    def archive_and_reset(self) -> None:
        for entry in self.entries.values():
            if entry.kind == "primary":
                self.archive.append(entry.motif)
        self.entries.clear()

    def novelty_against_archive(self, motif: Motif) -> float:
        if not self.archive:
            return 1.0
        return round(1.0 - max(similarity(old, motif) for old in self.archive), 4)

    def snapshot(self, phrase_index: int) -> dict[str, object]:
        return {
            "capacity": self.capacity,
            "size": len(self.entries),
            "archived_identities": len(self.archive),
            "evictions": self.evictions,
            "replacements": self.replacements,
            "entries": [e.summary(phrase_index) for e in self.entries.values()],
        }
