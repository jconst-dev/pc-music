from array import array
from types import SimpleNamespace

from hardware_pulse.audio.diagnostic_sessions import (
    AudioDiagnosticSessionController,
    _render_frames_in_blocks,
    controlled_test_patterns,
)
from hardware_pulse.config import AppConfig
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.lead_event_capture import LeadEventCapture


class PausedScheduler:
    def __init__(self):
        self.paused = True
        self.started = True
        self.bpm = 120.0
        self.max_pending_items = 64
        self.events = []
        self.scheduled_history = []
        self.resume_calls = 0
        self.pause_calls = 0

    def snapshot(self):
        return SimpleNamespace(paused=self.paused)

    def beat_at_time(self, _instant):
        return 0.0

    def schedule_many(self, events):
        self.events.extend(events)
        self.scheduled_history.extend(events)

    def clear_pending(self):
        assert self.paused
        self.events.clear()

    def resume(self):
        self.resume_calls += 1
        self.paused = False

    def pause(self):
        self.pause_calls += 1
        self.paused = True


class PausedSequencer:
    def __init__(self):
        self.pause_calls = 0
        self.resume_calls = 0

    def pause(self):
        self.pause_calls += 1

    def resume(self):
        self.resume_calls += 1


class RecordingAudio:
    def __init__(self):
        self.commands = []
        self.all_off_calls = 0

    def play_musical_event_at(self, event, deadline, dispatched_at):
        self.commands.append(("on", event.event_id, deadline, dispatched_at))

    def stop_musical_event_at(self, event, deadline, dispatched_at):
        self.commands.append(("off", event.event_id, deadline, dispatched_at))

    def all_notes_off(self):
        self.all_off_calls += 1


class FakeSynth:
    def __init__(self):
        self.calls = []

    def render_s16(self, frames):
        self.calls.append(frames)
        return array("h", [frames, -frames] * frames)


def test_controlled_synth_fixtures_cover_the_ten_named_cases() -> None:
    patterns = controlled_test_patterns()

    assert [pattern["id"] for pattern in patterns] == list("ABCDEFGHIJ")
    assert patterns[0]["notes"] == ((0.0, 69, 64, 0.5),)
    assert len(patterns[3]["notes"]) == 8
    assert patterns[5]["notes"][0][1] == patterns[5]["notes"][1][1]


def test_dashboard_session_omits_raw_events_but_explicit_report_keeps_them() -> None:
    class DiagnosticAudio:
        def get_diagnostic_state(self):
            return {
                "roles": {"lead": {"muted": False, "midi_program": {"program_index_0_based": 28}}},
                "effects": {"selected": [], "enabled": False},
                "master_volume": 0.25,
            }

    capture = LeadEventCapture(sample_rate=44_100)
    scheduler = PausedScheduler()
    sequencer = PausedSequencer()
    controller = AudioDiagnosticSessionController(
        capture,
        audio=DiagnosticAudio(),
        scheduler=scheduler,
        sequencer=sequencer,
        config=AppConfig(audio_backend="disabled"),
    )
    capture.start(60, program={"program_index_0_based": 28})
    event = MusicalEvent("lead-report", "lead", 60, 72, 0.0, 0.5)
    capture.observe_step((event,), 0, None)

    session = controller.snapshot()
    report = controller.capture_report()

    assert session["capture"]["event_count"] == 1
    assert session["capture"]["events"] == []
    assert session["capture"]["events_included"] is False
    assert report["events"][0]["event_id"] == "lead-report"


def test_diagnostic_replay_resumes_only_scheduler_not_composition_sequencer() -> None:
    scheduler = PausedScheduler()
    sequencer = PausedSequencer()
    audio = RecordingAudio()
    controller = AudioDiagnosticSessionController(
        LeadEventCapture(sample_rate=44_100),
        audio=audio,
        scheduler=scheduler,
        sequencer=sequencer,
        config=AppConfig(audio_backend="disabled"),
    )
    event = MusicalEvent("captured-1", "lead", 64, 72, 0.0, 0.001)

    completed = controller._play_events((event,))

    assert completed is True
    assert scheduler.resume_calls == 0
    assert scheduler.pause_calls == 0
    assert scheduler.paused is True
    assert sequencer.resume_calls == 0
    assert [command[0] for command in audio.commands] == ["on", "off"]
    assert audio.commands[0][1] == audio.commands[1][1]
    assert audio.all_off_calls == 0


def test_offline_pcm_helper_renders_in_bounded_reference_blocks() -> None:
    synth = FakeSynth()
    output = array("h")

    _render_frames_in_blocks(synth, 10, 4, output, cancel_event=None)

    assert synth.calls == [4, 4, 2]
    assert len(output) == 20
