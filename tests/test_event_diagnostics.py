from types import SimpleNamespace

from hardware_pulse.music.event_diagnostics import MusicalEventDiagnostics
from hardware_pulse.music.events import MusicalEvent


def test_event_analysis_reports_repeats_retriggers_harmony_and_telemetry_observations() -> None:
    analysis = MusicalEventDiagnostics(phrase_steps=4, history_phrases=4)
    snapshot = SimpleNamespace(
        current_chord="Cmaj9",
        progression_index=0,
        telemetry_available=True,
        telemetry_metrics_used=("cpu", "memory"),
        mapping_dimensions_consumed=("energy", "tension"),
        active_motif=None,
    )
    analysis.observe([MusicalEvent("a", "lead", 60, 90, 0.0, 0.5)], 0, snapshot)
    analysis.observe([MusicalEvent("b", "lead", 60, 84, 0.25, 0.5)], 1, snapshot)
    analysis.observe([], 2, snapshot)
    analysis.observe([MusicalEvent("d", "lead", 64, 96, 0.75, 0.25)], 3, snapshot)
    result = analysis.snapshot()

    lead = result["instruments"]["lead"]
    assert lead["note_count"] == 3
    assert lead["distinct_pitches"] == 2
    assert lead["pitch_distribution"] == {60: 2, 64: 1}
    assert lead["consecutive_repeats"] == 1
    assert lead["maximum_identical_note_run"] == 2
    assert lead["retrigger_overlap_count"] == 1
    assert lead["duration_beats"]["mean"] == 1.25 / 3
    assert lead["velocity"]["median"] == 90
    assert result["steps_observed"] == 4
    assert result["empty_steps"] == 1
    assert result["telemetry"]["dimension_observation_counts"] == {
        "energy": 4,
        "tension": 4,
    }
    assert result["telemetry"]["source_metric_observation_counts"] == {
        "cpu": 4,
        "memory": 4,
    }
    assert result["motifs"]["unsupported_for_legacy_composer"] is True


def test_event_analysis_detects_exact_reuse_of_a_bounded_phrase_signature() -> None:
    analysis = MusicalEventDiagnostics(phrase_steps=2, history_phrases=2)
    for start in (0, 2, 4):
        for offset in range(2):
            step = start + offset
            analysis.observe(
                [MusicalEvent(f"event-{step}", "bass", 36 + offset, 100, step / 4, 0.2)],
                step,
                None,
            )

    bass = analysis.snapshot()["instruments"]["bass"]
    assert bass["phrase_count"] == 2
    assert bass["exact_phrase_reuses"] == 1
    assert bass["phrase_history_capacity"] == 2
