"""Regression: the primary melody must reach the synth at a real dynamic level.

Found during Phase 13 export validation: since Phase 10 the genre melody (and
its theme statements) were created with velocity 0 and only the ±8 expression
shaping was added, so in every genre the melody was played at velocity 1..13 —
practically inaudible next to the other lines (55..105).
"""

import statistics
from collections import defaultdict

import pytest

from hardware_pulse.config import CompositionConfig, GenreConfig, LongFormConfig, MusicConfig
from hardware_pulse.music.genres.profiles import GENRES
from hardware_pulse.music.longform import LongFormComposerEngine


@pytest.mark.parametrize("genre", sorted(GENRES))
def test_melody_velocity_is_audible_and_comparable_to_other_lines(genre):
    engine = LongFormComposerEngine(
        MusicConfig(),
        CompositionConfig(mode="autonomous", seed=3),
        GenreConfig(enabled=True, mode="manual", genre=genre),
        LongFormConfig(enabled=True, target_minutes=3),
        seed=3,
    )
    engine.start()
    try:
        velocities = defaultdict(list)
        for step in range(64 * 8):
            for event in engine.get_next_step(step % 16):
                velocities[event.role].append(event.velocity)
    finally:
        engine.stop()
    melody = velocities.get("primary_melody")
    if not melody:
        pytest.skip(f"{genre}: nenhuma melodia principal nestas frases")
    others = [statistics.median(v) for role, v in velocities.items() if role != "primary_melody"]
    assert min(melody) > 20, (genre, min(melody))
    assert statistics.median(melody) >= 0.6 * statistics.median(others), (genre, velocities)
