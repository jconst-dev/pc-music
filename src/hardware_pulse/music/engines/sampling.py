"""Offline composition sampling for analysis.

Builds a short multi-phrase composition with one engine instance (so form,
memory and motif history behave as at runtime) and returns the concatenated
notes. Used by the identity report and tests; never by the realtime path.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace

from ..genres.planner import plan_genre_phrase
from ..genres.profiles import GENRES
from ..theory import KeyContext, Note
from .contracts import EngineInfo, EngineStatus, GenreEngine
from .registry import engine_for

DIMS = (
    "energy",
    "tension",
    "rhythmic_density",
    "harmonic_complexity",
    "texture_density",
    "dynamics",
    "syncopation",
    "stability",
    "novelty",
    "brightness",
)
KEYS = ("C", "D", "E", "F", "G", "A", "Bb", "Eb")
#: energy arc of a composition: calm start, build, peak, release
ARC = (0.3, 0.45, 0.6, 0.75, 0.85, 0.7, 0.5, 0.35)


@dataclass(frozen=True, slots=True)
class Composition:
    genre: str
    engine_version: str
    seed: int
    notes: tuple
    bar_ticks: int
    total_ticks: int


def legacy_engine(genre: str) -> GenreEngine:
    return GenreEngine(EngineInfo(genre, genre, "legacy", "0", EngineStatus.PLANNED, genre))


def compose(
    genre: str,
    seed: int,
    *,
    engine: GenreEngine | None = None,
    phrases: int = 8,
    measures: int = 4,
    arc: tuple[float, ...] = ARC,
    level_shift: float = 0.0,
) -> Composition:
    profile = GENRES[genre]
    engine = engine or engine_for(genre)
    rng = random.Random(seed)
    meter = profile.meters[0][0]
    key = KeyContext(Note.parse(KEYS[seed % len(KEYS)]), profile.modes[0][0])
    programs = {r.role: r.programs[0] for r in profile.roles}
    notes: list = []
    offset = 0
    for index in range(phrases):
        level = max(0.05, min(0.95, arc[index % len(arc)] + level_shift))
        dims = {d: level for d in DIMS}
        dims["novelty"] = 0.5
        phrase = plan_genre_phrase(
            genre=profile,
            key=key,
            meter=meter,
            quarter_bpm=110,
            measures=measures,
            dims=dims,
            neutral=False,
            programs=programs,
            rng=rng,
            humanize_seed=seed * 1009 + index,
            phrase_index=index,
            engine=engine,
        )
        notes.extend(replace(n, tick=n.tick + offset) for n in phrase.notes)
        offset += phrase.total_ticks
    return Composition(genre, engine.info.version, seed, tuple(notes), meter.bar_ticks, offset)
