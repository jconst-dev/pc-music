from __future__ import annotations

import random
import time

import pytest

from hardware_pulse.config import CompositionConfig, MusicConfig
from hardware_pulse.music.composition import AutonomousComposerEngine
from hardware_pulse.music.composition.context import build_context, intent_from_snapshot
from hardware_pulse.music.composition.harmony import chord_for_degree
from hardware_pulse.music.composition.memory import MusicalMemory
from hardware_pulse.music.composition.motifs import (
    TRANSFORMATIONS,
    adapt_motif_to_scale,
    create_motif,
    transform_motif,
)
from hardware_pulse.music.composition.planner import plan_phrase
from hardware_pulse.music.theory import KeyContext, Note
from hardware_pulse.telemetry.models import MetricStatus
from hardware_pulse.telemetry.musical_mapping import DIMENSIONS, MappingSnapshot, MusicalDimension


def mapping_snapshot(
    now: float,
    *,
    snapshot_id: int = 7,
    values: dict[str, float] | None = None,
    unavailable: tuple[str, ...] = (),
    degraded: bool = False,
) -> MappingSnapshot:
    selected = {name: 0.6 for name in DIMENSIONS}
    selected.update(values or {})
    dimensions = tuple(
        MusicalDimension(
            name=name,
            value=None if name in unavailable else selected.get(name),
            unit="normalized_0_to_1",
            status=(
                MetricStatus.UNAVAILABLE.value
                if name in unavailable
                else MetricStatus.AVAILABLE.value
            ),
            confidence=0.9,
            quality=0.9,
            sources=("fixture:mapper-test",),
            contributions=(),
            measured_at_monotonic=now,
            updated_at_monotonic=now,
            window_seconds=1.0,
            consumed_by_composer=name in {"energy", "tension"},
            degraded=False,
        )
        for name in DIMENSIONS
    )
    return MappingSnapshot(
        snapshot_id=snapshot_id,
        telemetry_snapshot_id=11,
        created_monotonic=now,
        environment_scope="fixture",
        dimensions=dimensions,
        features=(),
        normalized_signals=(),
        rejections=(),
        accepted_samples=1,
        duplicate_samples=0,
        accepted_samples_total=1,
        duplicate_samples_total=0,
        rejected_samples_total=0,
        degraded=degraded,
    )


def generate(seed: int, *, measures: int = 4, budget: int = 1024):
    config = CompositionConfig(
        mode="autonomous", seed=seed, phrase_measures=measures, operation_budget=budget
    )
    return plan_phrase(
        start_step=0,
        measures=measures,
        config=config,
        intent=intent_from_snapshot(None, config),
        bpm=80,
        rng=random.Random(seed),
    )


def test_mapper_snapshot_contract_rejects_unavailable_stale_and_degraded_dimensions() -> None:
    config = CompositionConfig(mode="autonomous", maximum_dimension_age_seconds=2)
    now = 100.0
    available = mapping_snapshot(now, unavailable=("brightness",))
    intent = intent_from_snapshot(available, config, now_monotonic=now)
    assert intent.value("energy") == 0.6
    assert "brightness" not in intent.used_dimensions
    assert ("brightness", "status_unavailable") in intent.rejected
    assert intent.sources_for("energy") == ("fixture:mapper-test",)

    stale = intent_from_snapshot(mapping_snapshot(10), config, now_monotonic=100)
    assert stale.neutral
    assert all(reason == "mapping_snapshot_stale" for _, reason in stale.rejected)

    degraded = intent_from_snapshot(mapping_snapshot(now, degraded=True), config, now_monotonic=now)
    assert degraded.neutral
    assert all(
        reason == "mapping_snapshot_degraded"
        for name, reason in degraded.rejected
        if name != "snapshot"
    )
    assert ("snapshot", "mapper_snapshot_degraded") in degraded.rejected


def test_mapper_recovery_updates_only_future_planning_intent() -> None:
    config = CompositionConfig(mode="autonomous")
    composer = AutonomousComposerEngine(MusicConfig(), config)
    now = time.monotonic()
    missing = tuple(name for name in DIMENSIONS if name not in {"energy", "tension"})
    assert (
        composer.apply_mapping_snapshot(
            mapping_snapshot(now, values={"energy": 0.2, "tension": 0.3}, unavailable=missing)
        )
        == "UPDATED"
    )
    before = composer.get_state_snapshot()
    assert before.dimensions_used == ("energy", "tension")
    assert before.fallback_reasons
    assert composer.apply_mapping_snapshot(mapping_snapshot(now)) == "UPDATED"
    after = composer.get_state_snapshot()
    assert len(after.dimensions_used) == 12
    assert after.dimension_sources
    composer.stop()
    assert composer.get_mapping_snapshot() is None
    assert composer.get_state_snapshot().dimensions_used == ()


@pytest.mark.parametrize("operation", TRANSFORMATIONS)
def test_motif_transformations_preserve_midi_and_duration_bounds(operation: str) -> None:
    key = KeyContext(Note.parse("C"), "major")
    original = create_motif(key, random.Random(10))
    transformed = transform_motif(original, operation, key, random.Random(20))
    adapted = adapt_motif_to_scale(transformed, key)
    assert adapted.pitches
    assert len(adapted.pitches) == len(adapted.durations_steps)
    assert all(0 <= pitch <= 127 for pitch in adapted.pitches)
    assert all(1 <= duration <= 16 for duration in adapted.durations_steps)


def test_planning_is_seed_deterministic_and_distinct_seeds_can_diverge() -> None:
    first = generate(31)
    repeated = generate(31)
    other = generate(32)
    assert first.events == repeated.events
    assert first.chord_degrees == repeated.chord_degrees
    assert first.events != other.events
    assert first.candidates_evaluated > 0
    assert first.evaluations
    assert first.goal.cadence_degree == first.chord_degrees[-1]
    assert any(item.candidate.startswith("rhythm-bar-") for item in first.evaluations)
    assert any(item.selected for item in first.evaluations)
    assert all(item.components and item.explanation for item in first.evaluations)


@pytest.mark.parametrize("measures", [2, 4, 8])
@pytest.mark.parametrize("budget", [64, 1024])
def test_phrase_plan_respects_horizon_search_bounds_and_event_contract(
    measures: int, budget: int
) -> None:
    phrase = generate(40, measures=measures, budget=budget)
    assert phrase.measures == measures
    assert len(phrase.chord_degrees) == measures
    assert phrase.operations_used <= budget
    assert phrase.candidates_visited >= phrase.candidates_evaluated
    assert (
        tuple(
            sorted(
                phrase.events,
                key=lambda item: (item.start_beat, item.instrument, item.pitch, item.event_id),
            )
        )
        == phrase.events
    )
    assert {event.instrument for event in phrase.events} == {"keys", "pad", "bass", "lead", "drums"}
    assert all(0 <= event.pitch <= 127 for event in phrase.events)
    assert all(0 < event.duration_beats <= 64 for event in phrase.events)
    assert all(event.start_beat >= 0 for event in phrase.events)
    assert len(phrase.events) < measures * 16 * 12


def test_phrase_generation_supports_thousands_of_events_without_unbounded_history() -> None:
    config = CompositionConfig(
        mode="autonomous",
        phrase_measures=4,
        memory_phrase_capacity=3,
        memory_motif_capacity=2,
        memory_event_capacity=64,
    )
    intent = intent_from_snapshot(None, config)
    rng = random.Random(99)
    memory = MusicalMemory(config)
    total_events = 0
    previous_motif = None
    previous_degree = None
    previous_melody_pitch = None
    lead_pitches: set[int] = set()
    lead_durations: set[float] = set()
    chord_sequences: set[tuple[int, ...]] = set()
    observed_transformations: set[str] = set()
    observed_rhythm_slots: set[int] = set()
    rest_bars = 0
    for phrase_index in range(30):
        phrase = plan_phrase(
            start_step=phrase_index * 64,
            measures=4,
            config=config,
            intent=intent,
            bpm=80,
            rng=rng,
            previous_motif=previous_motif,
            previous_chord_degree=previous_degree,
            previous_melody_pitch=previous_melody_pitch,
        )
        total_events += len(phrase.events)
        chord_sequences.add(phrase.chord_degrees)
        observed_transformations.update(phrase.motif_transformations)
        lead = tuple(event for event in phrase.events if event.instrument == "lead")
        lead_pitches.update(event.pitch for event in lead)
        lead_durations.update(event.duration_beats for event in lead)
        observed_rhythm_slots.update(int(event.start_beat * 4) % 16 for event in lead)
        for bar in range(phrase.measures):
            bar_start_step = phrase.start_step + bar * 16
            occupied = {
                int(event.start_beat * 4) - bar_start_step
                for event in lead
                if bar_start_step <= int(event.start_beat * 4) < bar_start_step + 16
            }
            rest_bars += any(slot not in occupied for slot in range(16))
        first_lead = min(lead, key=lambda event: event.start_beat)
        if previous_melody_pitch is not None:
            assert abs(first_lead.pitch - previous_melody_pitch) <= 12
        final_bar_start = phrase.start_step / 4 + (phrase.measures - 1) * 4
        final_lead = max(
            (event for event in lead if event.start_beat >= final_bar_start),
            key=lambda event: event.start_beat,
        )
        context = build_context(
            phrase.intent,
            config,
            bpm=80,
            current_step=phrase.start_step + (phrase.measures - 1) * 16,
        )
        cadence_chord = chord_for_degree(context, phrase.chord_degrees[-1], voices=3)
        assert final_lead.pitch % 12 in cadence_chord.pitch_classes
        previous_melody_pitch = final_lead.pitch
        memory.remember(phrase, 0.5)
        previous_motif = phrase.motif
        previous_degree = phrase.chord_degrees[-1]
    snapshot = memory.snapshot()
    assert total_events > 1000
    assert snapshot.phrase_count == 3
    assert snapshot.motif_count == 2
    assert snapshot.recent_event_count <= 64
    assert len(snapshot.recent_chord_degrees) <= 12
    assert len(snapshot.recent_lead_pitches) <= 16
    assert len(snapshot.recent_melodic_intervals) <= 15
    assert len(snapshot.recent_rhythm_slots) == len(snapshot.recent_lead_pitches)
    assert len(snapshot.recent_lead_durations_beats) == len(snapshot.recent_lead_pitches)
    assert len(lead_pitches) >= 7
    assert len(lead_durations) >= 2
    assert len(chord_sequences) >= 10
    assert "repeat" in observed_transformations
    assert observed_transformations - {"original", "repeat"}
    assert len(observed_rhythm_slots) >= 8
    assert rest_bars > 0


def test_mapper_fixture_intent_changes_density_texture_and_dynamics() -> None:
    config = CompositionConfig(mode="autonomous", phrase_measures=4)
    now = time.monotonic()
    low_values = {
        "energy": 0.1,
        "dynamics": 0.1,
        "rhythmic_density": 0.1,
        "melodic_activity": 0.1,
        "texture_density": 0.1,
    }
    high_values = {
        "energy": 0.9,
        "dynamics": 0.9,
        "rhythmic_density": 0.9,
        "melodic_activity": 0.9,
        "texture_density": 0.9,
    }
    low = plan_phrase(
        start_step=0,
        measures=4,
        config=config,
        intent=intent_from_snapshot(mapping_snapshot(now, values=low_values), config),
        bpm=80,
        rng=random.Random(77),
    )
    high = plan_phrase(
        start_step=0,
        measures=4,
        config=config,
        intent=intent_from_snapshot(mapping_snapshot(now, values=high_values), config),
        bpm=80,
        rng=random.Random(77),
    )
    low_lead = tuple(event for event in low.events if event.instrument == "lead")
    high_lead = tuple(event for event in high.events if event.instrument == "lead")
    low_keys = tuple(event for event in low.events if event.instrument == "keys")
    high_keys = tuple(event for event in high.events if event.instrument == "keys")
    assert len(high_lead) > len(low_lead)
    assert len(high_keys) > len(low_keys)
    assert min(event.velocity for event in high_lead) > min(event.velocity for event in low_lead)


def test_composer_reads_preplanned_events_and_stops_its_worker() -> None:
    composer = AutonomousComposerEngine(
        MusicConfig(bpm=90),
        CompositionConfig(mode="autonomous", seed=17, operation_budget=1024),
    )
    composer.start()
    first = composer.get_next_step(0)
    assert first
    assert all(event.start_beat == 0 for event in first)
    for step in range(1, 16):
        composer.get_next_step(step)
    composer.skip_steps(16)
    assert composer.get_next_step(0)
    snapshot = composer.get_state_snapshot()
    assert snapshot.mode == "autonomous"
    assert snapshot.steps_emitted == 17
    assert snapshot.steps_skipped == 16
    worker = composer._planner_thread
    composer.stop()
    assert worker is not None and not worker.is_alive()
    stopped = composer.get_state_snapshot()
    assert stopped.state == "STOPPED"
    assert stopped.planned_event_count == 0
    assert stopped.memory.recent_event_count == 0


def test_event_step_order_is_checked_and_skipped_events_are_discarded() -> None:
    composer = AutonomousComposerEngine(
        config=CompositionConfig(mode="autonomous", seed=3),
    )
    composer.start()
    with pytest.raises(ValueError, match="fora de sequência"):
        composer.get_next_step(1)
    composer.skip_steps(16)
    assert composer.get_next_step(0)
    composer.stop()


def test_persistent_mapping_change_replans_only_unexecuted_phrase_boundary() -> None:
    composer = AutonomousComposerEngine(
        config=CompositionConfig(mode="autonomous", seed=8),
    )
    composer.start()
    composer.get_next_step(0)
    current_phrase_events = tuple(composer._events_by_step[16])
    now = time.monotonic()
    for snapshot_id in (1, 2, 3):
        composer.apply_mapping_snapshot(
            mapping_snapshot(
                now, snapshot_id=snapshot_id, values={name: 0.9 for name in DIMENSIONS}
            )
        )
    snapshot = composer.get_state_snapshot()
    assert snapshot.replans == 1
    assert tuple(composer._events_by_step[16]) == current_phrase_events
    composer.stop()
