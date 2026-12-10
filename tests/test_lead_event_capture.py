import time
from types import SimpleNamespace

import pytest

from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.lead_event_capture import LeadEventCapture


def test_lead_capture_records_planning_scheduler_and_render_frames() -> None:
    capture = LeadEventCapture(sample_rate=48_000)
    capture.start(60, program={"program": 28, "gm_program": 29})
    event = MusicalEvent("lead-1", "lead", 64, 82, 1.0, 0.5)
    composition = SimpleNamespace(
        phrase_index=2,
        active_motif=SimpleNamespace(pitches=(64, 67), durations_steps=(2, 2)),
        mapping_dimensions_consumed=("energy", "tension"),
    )

    capture.observe_step((event,), 128, composition)
    capture.observe_scheduler_event("scheduled", event, 10.0, 9.9, 10.25)
    capture.observe_scheduler_event("note_on", event, 10.0, 10.02)
    capture.observe_render_event(
        "note_on", event.event_id, 480_000, 10.03, submitted_at=10.02, deadline=10.0
    )
    capture.observe_scheduler_event("note_off", event, 10.25, 10.26)
    capture.observe_render_event(
        "note_off", event.event_id, 492_000, 10.27, submitted_at=10.26, deadline=10.25
    )

    snapshot = capture.stop()
    assert snapshot["state"] == "ready"
    assert snapshot["program_at_capture"]["program"] == 28
    assert snapshot["events"][0]["phrase_id"] == "phrase-2"
    assert snapshot["events"][0]["motif_id"] == "motif:64,67/2,2"
    assert snapshot["events"][0]["dimensions_consumed"] == ["energy", "tension"]
    assert snapshot["events"][0]["note_on_frame"] == 480_000
    assert snapshot["events"][0]["note_off_frame"] == 492_000
    assert snapshot["statistics"]["total_notes"] == 1
    assert snapshot["statistics"]["effective_duration_seconds"]["mean"] == pytest.approx(0.24)


def test_lead_capture_keeps_missing_note_off_visible_and_requires_completion() -> None:
    capture = LeadEventCapture(sample_rate=44_100)
    capture.start(60)
    event = MusicalEvent("lead-open", "lead", 60, 70, 0.0, 1.0)
    capture.observe_step((event,), 0, None)
    capture.observe_scheduler_event("scheduled", event, 1.0, 1.0, 2.0)
    capture.observe_scheduler_event("note_on", event, 1.0, 1.0)
    capture.observe_render_event(
        "note_on", event.event_id, 100, 1.0, submitted_at=1.0, deadline=1.0
    )

    snapshot = capture.stop()
    assert snapshot["state"] == "closing"
    assert snapshot["statistics"]["analysis_pending"] is True
    with capture._lock:
        capture._close_deadline_monotonic = time.monotonic() - 1
    snapshot = capture.snapshot()
    assert snapshot["state"] == "incomplete"
    assert snapshot["statistics"]["missing_effective_note_offs"] == 1
    assert snapshot["statistics"]["missing_rendered_note_offs"] == 1


def test_capture_counts_motif_reuse_per_phrase_and_correlates_pcm_on_monotonic_time() -> None:
    capture = LeadEventCapture(sample_rate=48_000, phrase_steps=2)
    now = time.monotonic()
    capture.start(60)
    motif = SimpleNamespace(pitches=(60, 62), durations_steps=(1, 1))
    event_index = 0
    for phrase in range(2):
        for offset, pitch in enumerate((60, 62)):
            event = MusicalEvent(f"lead-{event_index}", "lead", pitch, 70, event_index * 0.5, 0.25)
            capture.observe_step(
                (event,),
                phrase * 2 + offset,
                SimpleNamespace(phrase_index=phrase, active_motif=motif),
            )
            on_time = now + event_index * 0.01
            off_time = on_time + 0.01
            capture.observe_scheduler_event("scheduled", event, on_time, on_time, off_time)
            capture.observe_scheduler_event("note_on", event, on_time, on_time)
            capture.observe_render_event(
                "note_on",
                event.event_id,
                480_000 + event_index * 480,
                on_time,
                submitted_at=on_time,
                deadline=on_time,
            )
            capture.observe_scheduler_event("note_off", event, off_time, off_time)
            capture.observe_render_event(
                "note_off",
                event.event_id,
                481_200 + event_index * 480,
                off_time,
                submitted_at=off_time,
                deadline=off_time,
            )
            event_index += 1
    capture.set_pcm_snapshot("start", {"captured_at_monotonic": now - 1, "diagnostics": {}})
    capture.set_pcm_snapshot(
        "end",
        {
            "captured_at_monotonic": now + 1,
            "diagnostics": {
                "device_reported_latency_seconds": 0.1,
                "nominal_queued_audio_ms": 10,
                "block_frames": 512,
            },
            "runtime": {
                "pcm": {
                    "anomaly_events": [
                        {
                            "kind": "pcm_underrun",
                            "monotonic_seconds": now + 0.005,
                            "output_frames_consumed": 480_100,
                        }
                    ],
                    "anomaly_events_truncated": False,
                }
            },
        },
    )

    stats = capture.stop()["statistics"]

    assert stats["distinct_phrases"] == 2
    assert stats["motif_id_reuses_across_phrases"] == 1
    assert stats["pcm_temporal_correlation"]["anomalies_in_capture_window"] == 1
    assert stats["pcm_temporal_correlation"]["nearby_midi_event_associations"] > 0
