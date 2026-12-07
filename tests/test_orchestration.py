from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from hardware_pulse.config import OrchestrationConfig
from hardware_pulse.music.events import CHANNEL_FOR_INSTRUMENT, MusicalEvent
from hardware_pulse.music.orchestration import (
    FAMILY_ORDER,
    GM_PERCUSSION_NOTES,
    GM_PROGRAMS,
    INSTRUMENT_PROFILES,
    InstrumentFamily,
    MidiChannelAllocator,
    OrchestrationEngine,
    get_percussion_profile,
    get_profile,
    get_program,
    percussion_notes_compatible,
    shape_percussion_velocity,
)


def mapping_snapshot(**values):
    now = time.monotonic()
    dimensions = tuple(
        SimpleNamespace(
            name=name,
            value=value,
            status="AVAILABLE",
            confidence=1.0,
            quality=1.0,
            consumed_by_composer=True,
            degraded=False,
            updated_at_monotonic=now,
        )
        for name, value in values.items()
    )
    return SimpleNamespace(dimensions=dimensions)


def legacy_step(*, start_beat=0.0, velocity=88):
    return [
        MusicalEvent("bass-1", "bass", 40, velocity, start_beat, 1.0),
        MusicalEvent("keys-1", "keys", 60, velocity, start_beat, 1.0),
        MusicalEvent("pad-1", "pad", 64, velocity, start_beat, 1.0),
        MusicalEvent("lead-1", "lead", 67, velocity, start_beat, 1.0),
        MusicalEvent("drum-1", "drums", 36, velocity, start_beat, 0.25),
    ]


def test_gm_catalog_has_128_consecutive_programs_and_16_families() -> None:
    assert len(GM_PROGRAMS) == 128
    assert [item.index_0_based for item in GM_PROGRAMS] == list(range(128))
    assert [item.number_1_based for item in GM_PROGRAMS] == list(range(1, 129))
    assert len(FAMILY_ORDER) == 16
    assert [item.family for item in GM_PROGRAMS[::8]] == list(FAMILY_ORDER)
    assert get_program(28).name == "Electric Guitar (muted)"
    assert get_program(28).number_1_based == 29
    with pytest.raises(ValueError):
        get_program(128)


def test_catalog_names_are_in_gm_family_order() -> None:
    assert GM_PROGRAMS[0].family is InstrumentFamily.PIANO
    assert GM_PROGRAMS[8].family is InstrumentFamily.CHROMATIC_PERCUSSION
    assert GM_PROGRAMS[32].family is InstrumentFamily.BASS
    assert GM_PROGRAMS[80].family is InstrumentFamily.SYNTH_LEAD
    assert GM_PROGRAMS[120].family is InstrumentFamily.SOUND_EFFECTS


def test_all_programs_have_individual_immutable_profiles_with_bounded_ranges() -> None:
    assert len(INSTRUMENT_PROFILES) == 128
    assert {item.program_index_0_based for item in INSTRUMENT_PROFILES} == set(range(128))
    assert all(item.values_are_heuristics for item in INSTRUMENT_PROFILES)
    assert all(
        item.recommended_polyphony <= item.maximum_recommended_voices
        for item in INSTRUMENT_PROFILES
    )
    assert all(
        item.comfortable_tessitura[0] <= item.comfortable_tessitura[1]
        for item in INSTRUMENT_PROFILES
    )
    assert get_profile(28).maximum_recommended_voices == 2
    assert get_profile(28).repetition_limit_per_phrase == 8
    with pytest.raises(ValueError):
        get_profile(128)


def test_percussion_catalog_covers_the_standard_35_to_81_pitch_span() -> None:
    assert len(GM_PERCUSSION_NOTES) == 47
    assert tuple(item.pitch for item in GM_PERCUSSION_NOTES) == tuple(range(35, 82))
    assert get_percussion_profile(36).note.function.value == "kick"
    assert get_percussion_profile(38).note.function.value == "snare"
    assert get_percussion_profile(42).note.choke_group == "gm-hi-hat"
    assert not get_percussion_profile(42).choke_group_supported
    assert shape_percussion_velocity(36, 127, accented=True) <= 120
    assert not percussion_notes_compatible(42, 46)
    assert percussion_notes_compatible(36, 38)
    with pytest.raises(ValueError):
        get_percussion_profile(34)


def test_channel_allocator_reserves_channel_10_and_never_changes_program_on_active_lease() -> None:
    allocator = MidiChannelAllocator()
    original = allocator.allocate("gm:lead", program_index_0_based=28)
    allocator.record_note(original, "event-1", 60, 2.0)
    replacement = allocator.allocate("gm:lead", program_index_0_based=73)
    drums = allocator.allocate("gm:drums", program_index_0_based=None, percussion=True)
    assert replacement.channel != original.channel
    assert replacement.program_change_required is True
    assert drums.channel == 9
    assert allocator.snapshot()["channel_count"] == 16
    assert all(
        item["channel_index_0_based"] != 9
        for item in allocator.snapshot()["allocations"]
        if not item["percussion"]
    )


def test_legacy_formation_is_explicit_when_no_eligible_telemetry_exists() -> None:
    engine = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=8)
    engine.choose_formation(0, None)
    snapshot = engine.snapshot()
    assignments = {item["source_role"]: item for item in snapshot["assignments"]}
    assert {
        role: item["program_index_0_based"] for role, item in assignments.items() if role != "drums"
    } == {"keys": 4, "pad": 89, "bass": 35, "lead": 28}
    assert assignments["drums"]["channel_index_0_based"] == 9
    assert snapshot["dimensions_used"] == ()
    assert all("no_eligible_real_telemetry_dimensions" in value for value in snapshot["fallbacks"])


def test_selection_is_deterministic_for_same_seed_and_mapping() -> None:
    dimensions = mapping_snapshot(
        energy=0.74,
        tension=0.55,
        rhythmic_density=0.66,
        melodic_activity=0.82,
        harmonic_complexity=0.61,
        texture_density=1.0,
        brightness=0.7,
        dynamics=0.5,
        syncopation=0.52,
        stability=0.4,
        novelty=0.7,
        transition_pressure=0.8,
    )
    first = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=93)
    second = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=93)
    first.choose_formation(0, dimensions, pitch_center=69, harmonic_context="Cmaj7")
    second.choose_formation(0, dimensions, pitch_center=69, harmonic_context="Cmaj7")
    assert first.snapshot()["assignments"] == second.snapshot()["assignments"]
    assert first.snapshot()["dimensions_used"] == tuple(
        sorted(item.name for item in dimensions.dimensions)
    )


def test_selection_has_seeded_diversity_without_changing_source_phrase() -> None:
    dimensions = mapping_snapshot(
        energy=0.6,
        tension=0.5,
        rhythmic_density=0.5,
        melodic_activity=0.5,
        harmonic_complexity=0.5,
        texture_density=1.0,
        brightness=0.5,
        syncopation=0.5,
        novelty=0.9,
        transition_pressure=0.9,
        dynamics=0.5,
        stability=0.5,
    )
    formations = set()
    source = legacy_step()
    for seed in range(8):
        engine = OrchestrationEngine(
            OrchestrationConfig(enabled=True, minimum_dwell_phrases=1), seed=seed
        )
        engine.choose_formation(0, dimensions)
        formations.add(
            tuple(
                (item["source_role"], item["program_index_0_based"])
                for item in engine.snapshot()["assignments"]
            )
        )
        output = engine.transform_step(source, 0)
        assert {item.event_id for item in output} == {item.event_id for item in source}
    assert len(formations) > 1


def test_articulation_diagnostics_distinguish_realized_labels_from_capabilities() -> None:
    engine = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=1)
    engine.choose_formation(0, None)
    snapshot = engine.snapshot()
    assert any("staccato" in item for item in snapshot["supported_articulations"])
    assert "legato" in snapshot["unsupported_articulations"]
    assert "vibrato" in snapshot["unsupported_articulations"]


def test_stale_degraded_or_low_confidence_dimensions_are_not_used() -> None:
    now = time.monotonic()
    invalid = SimpleNamespace(
        name="energy",
        value=0.99,
        status="AVAILABLE",
        confidence=0.01,
        quality=1.0,
        consumed_by_composer=True,
        degraded=False,
        updated_at_monotonic=now,
    )
    engine = OrchestrationEngine(OrchestrationConfig(enabled=True, minimum_confidence=0.2), seed=0)
    engine.choose_formation(0, SimpleNamespace(dimensions=(invalid,)))
    snapshot = engine.snapshot()
    assert snapshot["dimensions_used"] == ()
    assert ("energy", "confidence_below_threshold") in snapshot["dimensions_rejected"]
    assert snapshot["fallbacks"]


def test_minimum_dwell_holds_program_choices_during_high_transition_pressure() -> None:
    initial = mapping_snapshot(
        energy=0.2, novelty=0.1, transition_pressure=0.1, texture_density=1.0
    )
    changed = mapping_snapshot(
        energy=0.95, novelty=1.0, transition_pressure=1.0, texture_density=1.0
    )
    engine = OrchestrationEngine(OrchestrationConfig(enabled=True, minimum_dwell_phrases=2), seed=2)
    engine.choose_formation(0, initial)
    before = {
        item["source_role"]: item["program_index_0_based"]
        for item in engine.snapshot()["assignments"]
    }
    engine.choose_formation(1, changed)
    during_dwell = {
        item["source_role"]: item["program_index_0_based"]
        for item in engine.snapshot()["assignments"]
    }
    assert during_dwell == before


def test_selection_observes_family_filter_and_instrument_limit() -> None:
    engine = OrchestrationEngine(
        OrchestrationConfig(
            enabled=True,
            maximum_active_instruments=3,
            allowed_families=("Synth Lead", "Bass"),
        ),
        seed=1,
    )
    engine.choose_formation(0, mapping_snapshot(texture_density=1.0, energy=0.8))
    assignments = engine.snapshot()["assignments"]
    assert len(assignments) <= 3
    assert all(item["family"] in {"Synth Lead", "Bass", "Percussion"} for item in assignments)
    assert len({item["channel_index_0_based"] for item in assignments}) == len(assignments)


def test_orchestration_preserves_event_ids_and_emits_program_and_role_metadata() -> None:
    engine = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=1)
    engine.choose_formation(0, None)
    source = legacy_step()
    output = engine.transform_step(source, 0)
    assert {item.event_id for item in output} == {item.event_id for item in source}
    assert all(item.role in CHANNEL_FOR_INSTRUMENT for item in output)
    assert all(item.channel is not None for item in output)
    assert all(item.program_index_0_based is not None for item in output if item.role != "drums")
    assert next(item for item in output if item.role == "drums").channel == 9
    assert all(item.instrument != item.role for item in output)


def test_profile_register_adaptation_preserves_pitch_class_and_limits_polyphony() -> None:
    engine = OrchestrationEngine(OrchestrationConfig(enabled=True, maximum_polyphony=1), seed=1)
    engine.choose_formation(0, None)
    output = engine.transform_step(legacy_step(), 0)
    assert len(output) == 1
    source = next(item for item in legacy_step() if item.instrument == output[0].role)
    assert output[0].pitch % 12 == source.pitch % 12
    assert engine.snapshot()["events_dropped_by_limits"] == 4
    assert engine.snapshot()["global_polyphony_drops"] > 0
    assert engine.snapshot()["active_projected_notes"] == 1


def test_attack_spacing_preserves_rolled_chord_tones_and_limits_same_pitch_retriggers() -> None:
    rolled = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=1)
    rolled.choose_formation(0, None)
    rolled_events = [
        MusicalEvent("key-root", "keys", 60, 80, 0.0, 0.5),
        MusicalEvent("key-third", "keys", 64, 80, 0.015, 0.5),
    ]
    assert len(rolled.transform_step(rolled_events, 0)) == 2
    assert rolled.snapshot()["attack_spacing_drops"] == 0

    retrigger = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=1)
    retrigger.choose_formation(0, None)
    retrigger_events = [
        MusicalEvent("key-first", "keys", 60, 80, 0.0, 0.5),
        MusicalEvent("key-retrigger", "keys", 60, 80, 0.015, 0.5),
    ]
    assert len(retrigger.transform_step(retrigger_events, 0)) == 1
    assert retrigger.snapshot()["attack_spacing_drops"] == 1


def test_simultaneous_duplicate_channel_pitch_is_dropped_and_counted() -> None:
    engine = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=1)
    engine.choose_formation(0, None)
    events = [
        MusicalEvent("key-a", "keys", 60, 80, 0.0, 0.5),
        MusicalEvent("key-b", "keys", 60, 80, 0.0, 0.5),
    ]
    output = engine.transform_step(events, 0)
    assert len(output) == 1
    assert engine.snapshot()["duplicate_pitch_drops"] == 1


def test_percussion_profile_bounds_same_pitch_hits_per_beat() -> None:
    engine = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=1)
    engine.choose_formation(0, None)
    events = [
        MusicalEvent(f"kick-{index}", "drums", 36, 80, index * 0.05, 0.1) for index in range(5)
    ]
    output = engine.transform_step(events, 0)
    assert len(output) == 4
    assert all(item.channel == 9 for item in output)
    assert engine.snapshot()["percussion_retrigger_drops"] == 1


def test_mute_and_solo_are_role_scoped_and_do_not_recompose_notes() -> None:
    engine = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=1)
    engine.choose_formation(0, None)
    engine.set_role_muted("lead", True)
    muted = engine.transform_step(legacy_step(), 0)
    assert {item.role for item in muted} == {"keys", "pad", "bass", "drums"}

    engine.set_role_muted("lead", False)
    engine.set_solo("lead")
    soloed = engine.transform_step(legacy_step(start_beat=2.0), 8)
    assert {item.role for item in soloed} == {"lead"}
    assert engine.snapshot()["solo_role"] == "lead"


def test_dynamics_dimension_changes_velocity_without_timing_randomness() -> None:
    quiet = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=1)
    loud = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=1)
    quiet.choose_formation(0, mapping_snapshot(texture_density=1.0, dynamics=0.0))
    loud.choose_formation(0, mapping_snapshot(texture_density=1.0, dynamics=1.0))
    quiet_events = quiet.transform_step(legacy_step(velocity=80), 0)
    loud_events = loud.transform_step(legacy_step(velocity=80), 0)
    quiet_by_role = {item.role: item for item in quiet_events}
    loud_by_role = {item.role: item for item in loud_events}
    assert loud_by_role["lead"].velocity > quiet_by_role["lead"].velocity
    assert loud_by_role["lead"].start_beat == quiet_by_role["lead"].start_beat


@pytest.mark.parametrize("value", [0, 13, 129, True])
def test_orchestration_config_rejects_unbounded_limits(value) -> None:
    with pytest.raises(ValueError):
        OrchestrationConfig(maximum_active_instruments=value)
