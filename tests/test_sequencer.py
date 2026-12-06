import pytest

from hardware_pulse.config import MusicConfig
from hardware_pulse.music.composer_engine import ComposerEngine
from hardware_pulse.music.scheduler import MusicalScheduler
from hardware_pulse.music.sequencer import CompositionSequencer


class ManualClock:
    def __init__(self) -> None:
        self.now = 50.0

    def monotonic(self) -> float:
        return self.now

    def set(self, instant: float) -> None:
        assert instant >= self.now
        self.now = instant


class RecordingBackend:
    def __init__(self) -> None:
        self.calls = []

    def play_note(self, instrument: str, pitch: int, velocity: int) -> None:
        self.calls.append(("on", instrument, pitch, velocity))

    def stop_note(self, instrument: str, pitch: int) -> None:
        self.calls.append(("off", instrument, pitch))

    def all_notes_off(self) -> None:
        self.calls.append(("all_off",))

    def update_effects(self, tension: float, state: str) -> None:
        pass

    def shutdown(self) -> None:
        pass


def test_controlled_clock_produces_first_step_at_zero_and_tracks_counters() -> None:
    clock = ManualClock()
    backend = RecordingBackend()
    scheduler = MusicalScheduler(backend, 80, clock=clock)
    scheduler.start(threaded=False)
    composer = ComposerEngine(seed=2)
    sequencer = CompositionSequencer(composer, scheduler)

    scheduled_count = sequencer.produce_due_step()
    scheduler.dispatch_due()

    assert scheduled_count > 0
    assert composer.current_chord == "Cmaj9"
    assert composer.get_state_snapshot().steps_emitted == 1
    assert sequencer.snapshot().steps_scheduled == 1
    assert sequencer.snapshot().steps_skipped == 0
    assert any(call[0] == "on" for call in backend.calls)
    scheduler.stop()


def test_sequencer_observer_receives_real_emitted_events_and_composition_snapshot() -> None:
    clock = ManualClock()
    backend = RecordingBackend()
    scheduler = MusicalScheduler(backend, 80, clock=clock)
    scheduler.start(threaded=False)
    composer = ComposerEngine(seed=9)
    observed = []
    sequencer = CompositionSequencer(
        composer,
        scheduler,
        event_observer=lambda events, step, snapshot: observed.append((events, step, snapshot)),
    )

    sequencer.produce_due_step()
    events, absolute_step, snapshot = observed[0]

    assert absolute_step == 0
    assert events
    assert isinstance(events, tuple)
    assert all(hasattr(event, "event_id") for event in events)
    assert snapshot.steps_emitted == 1
    scheduler.stop()


def test_absolute_deadlines_do_not_accumulate_processing_delay_as_drift() -> None:
    clock = ManualClock()
    backend = RecordingBackend()
    scheduler = MusicalScheduler(backend, 80, clock=clock, max_lateness_seconds=0.075)
    scheduler.start(threaded=False)
    composer = ComposerEngine(seed=23)
    sequencer = CompositionSequencer(composer, scheduler)
    origin = clock.now

    for absolute_step in range(256):
        deadline = scheduler.time_at_beat(absolute_step / 4)
        clock.set(deadline + 0.05)
        sequencer.produce_due_step()
        scheduler.dispatch_due()

    state = sequencer.snapshot()
    expected_next_deadline = origin + 256 * 60 / 80 / 4
    assert state.steps_scheduled == 256
    assert state.steps_skipped == 0
    assert state.next_step == 256
    assert scheduler.time_at_beat(state.next_step / 4) == pytest.approx(expected_next_deadline)
    assert scheduler.snapshot().late_note_ons_dropped == 0
    scheduler.stop()


def test_long_blockage_skips_obsolete_steps_without_catchup_burst() -> None:
    clock = ManualClock()
    backend = RecordingBackend()
    scheduler = MusicalScheduler(backend, 120, clock=clock)
    scheduler.start(threaded=False)
    composer = ComposerEngine(seed=3)
    sequencer = CompositionSequencer(composer, scheduler)

    clock.set(scheduler.time_at_beat(5 / 4) + 0.01)
    count = sequencer.produce_due_step()
    scheduler.dispatch_due()

    assert sequencer.snapshot().steps_skipped == 5
    assert sequencer.snapshot().steps_scheduled == 1
    assert sequencer.snapshot().next_step == 6
    composer_snapshot = composer.get_state_snapshot()
    assert composer_snapshot.steps_emitted == 1
    assert composer_snapshot.steps_skipped == 5
    assert composer_snapshot.steps_processed == 6
    assert count <= 10
    assert not any(call[0] == "on" and call[2] == 38 for call in backend.calls)
    scheduler.stop()


def test_sequencer_follows_bpm_changes_without_resetting_current_beat() -> None:
    clock = ManualClock()
    backend = RecordingBackend()
    scheduler = MusicalScheduler(backend, 120, clock=clock)
    scheduler.start(threaded=False)
    composer = ComposerEngine(MusicConfig(bpm=120), seed=5)
    sequencer = CompositionSequencer(composer, scheduler)
    sequencer.produce_due_step()

    clock.set(50.25)
    composer.bpm = 60
    sequencer.produce_due_step()

    assert scheduler.bpm == 60
    assert scheduler.beat_at_time(clock.now) == pytest.approx(0.5)
    assert scheduler.time_at_beat(1) == pytest.approx(50.75)
    scheduler.stop()


def test_sequencer_pause_and_resume_do_not_advance_musical_steps() -> None:
    clock = ManualClock()
    backend = RecordingBackend()
    scheduler = MusicalScheduler(backend, 120, clock=clock)
    scheduler.start(threaded=False)
    composer = ComposerEngine(seed=8)
    sequencer = CompositionSequencer(composer, scheduler)
    sequencer.produce_due_step()
    scheduler.dispatch_due()
    before = sequencer.snapshot()

    sequencer.pause()
    clock.set(53.0)
    assert sequencer.produce_due_step() == 0
    assert sequencer.snapshot() == before
    assert scheduler.snapshot().paused

    sequencer.resume()
    assert not scheduler.snapshot().paused
    assert sequencer.produce_due_step() == 0
    assert sequencer.snapshot() == before
    scheduler.stop()


def test_sequencer_requires_started_scheduler_and_rejects_invalid_time() -> None:
    clock = ManualClock()
    scheduler = MusicalScheduler(RecordingBackend(), 80, clock=clock)
    sequencer = CompositionSequencer(ComposerEngine(seed=1), scheduler)

    with pytest.raises(RuntimeError, match="scheduler"):
        sequencer.produce_due_step()
    scheduler.start(threaded=False)
    with pytest.raises(ValueError, match="now"):
        sequencer.produce_due_step(float("nan"))
    scheduler.stop()
