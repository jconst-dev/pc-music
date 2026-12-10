"""Regression: the primary melody must reach the synth at a real dynamic level.

The genre melody (and its theme statements) once reached the synth at velocity
1..13 — practically inaudible next to the other lines (55..105).
"""

import statistics
import time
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
        # Some engines open with instrumental sections (metal riffs, intros):
        # keep listening until the melody has entered, up to 32 phrases.
        velocities = defaultdict(list)
        for step in range(64 * 32):
            deadline = time.monotonic() + 5
            while engine._planned_until_step <= step and time.monotonic() < deadline:
                time.sleep(0.002)
            for event in engine.get_next_step(step % 16):
                velocities[event.role].append(event.velocity)
            if step >= 64 * 8 and len(velocities.get("primary_melody", ())) >= 16:
                break
    finally:
        engine.stop()
    melody = velocities.get("primary_melody")
    assert melody, f"{genre}: nenhuma melodia principal em 32 frases"
    others = [statistics.median(v) for role, v in velocities.items() if role != "primary_melody"]
    assert min(melody) > 20, (genre, min(melody))
    assert statistics.median(melody) >= 0.6 * statistics.median(others), (genre, velocities)
