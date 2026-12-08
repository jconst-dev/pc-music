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


# --- Phase 12.1: lookahead (regression for events scheduled already late) ---


def test_lookahead_schedules_next_step_before_its_deadline() -> None:
    clock = ManualClock()
    backend = RecordingBackend()
    headroom = []
    scheduler = MusicalScheduler(
        backend,
        120,
        clock=clock,
        event_observer=lambda kind, event, deadline, observed, *_: (
            headroom.append(deadline - observed) if kind == "scheduled" else None
        ),
    )
    scheduler.start(threaded=False)
    sequencer = CompositionSequencer(ComposerEngine(seed=3), scheduler, lookahead_seconds=0.06)

    sequencer.produce_due_step()  # step 0 (due now); also syncs the composer BPM
    first = len(headroom)
    sixteenth = 15.0 / scheduler.bpm
    start = clock.now
    clock.set(start + sixteenth - 0.07)  # 70 ms before step 1: not yet in the horizon
    assert sequencer.produce_due_step() == 0
    for step in range(1, 17):  # each step is handed over inside its 60 ms horizon
        clock.set(start + step * sixteenth - 0.059)
        sequencer.produce_due_step()
        assert sequencer.snapshot().next_step == step + 1
    later = headroom[first:]
    assert later and min(later) > 0.05
    assert sequencer.snapshot().steps_skipped == 0
    scheduler.stop()


def test_lookahead_still_skips_steps_whose_beat_already_passed() -> None:
    clock = ManualClock()
    scheduler = MusicalScheduler(RecordingBackend(), 120, clock=clock)
    scheduler.start(threaded=False)
    sequencer = CompositionSequencer(ComposerEngine(seed=3), scheduler, lookahead_seconds=0.06)
    sequencer.produce_due_step()
    sixteenth = 15.0 / scheduler.bpm
    clock.set(clock.now + 8 * sixteenth + 0.001)  # steps 1..7 are obsolete
    sequencer.produce_due_step()
    snapshot = sequencer.snapshot()
    assert snapshot.steps_skipped == 7
    assert snapshot.next_step == 9  # step 8 (current) produced, nothing past the horizon
    scheduler.stop()


def test_zero_lookahead_preserves_original_one_step_behaviour() -> None:
    clock = ManualClock()
    scheduler = MusicalScheduler(RecordingBackend(), 120, clock=clock)
    scheduler.start(threaded=False)
    sequencer = CompositionSequencer(ComposerEngine(seed=3), scheduler)
    sequencer.produce_due_step()
    clock.set(clock.now + 15.0 / scheduler.bpm - 0.01)
    sequencer.produce_due_step()
    assert sequencer.snapshot().next_step == 1
    scheduler.stop()


@pytest.mark.parametrize("bad", [-0.01, 0.6, float("nan"), True, "0.1"])
def test_lookahead_is_validated(bad) -> None:
    scheduler = MusicalScheduler(RecordingBackend(), 120, clock=ManualClock())
    with pytest.raises(ValueError):
        CompositionSequencer(ComposerEngine(seed=3), scheduler, lookahead_seconds=bad)


def _lookahead_rig(observer=None):
    clock = ManualClock()
    backend = RecordingBackend()
    scheduler = MusicalScheduler(backend, 120, clock=clock, event_observer=observer)
    scheduler.start(threaded=False)
    sequencer = CompositionSequencer(ComposerEngine(seed=3), scheduler, lookahead_seconds=0.06)
    sequencer.produce_due_step()
    scheduler.dispatch_due()
    return clock, backend, scheduler, sequencer


def test_pause_is_immediate_even_with_events_already_handed_ahead() -> None:
    clock, backend, scheduler, sequencer = _lookahead_rig()
    sixteenth = 15.0 / scheduler.bpm
    start = clock.now
    for step in range(1, 9):  # hand steps over 59 ms early, dispatching what is due
        clock.set(start + step * sixteenth - 0.059)
        sequencer.produce_due_step()
        scheduler.dispatch_due()
    assert scheduler.snapshot().pending_items > 0  # events sitting in the lookahead window
    sequencer.pause()
    calls = len(backend.calls)
    clock.set(clock.now + 5.0)  # far past every pending deadline
    scheduler.dispatch_due()
    sequencer.produce_due_step()
    assert not [c for c in backend.calls[calls:] if c[0] == "on"]  # nothing sounds while paused
    sequencer.resume()
    clock.set(clock.now + 0.06)
    scheduler.dispatch_due()  # the held lookahead events play after resume, at their beat
    assert [c for c in backend.calls[calls:] if c[0] == "on"]
    scheduler.stop()


def test_tempo_change_retimes_events_already_handed_ahead() -> None:
    scheduled = []
    clock, backend, scheduler, sequencer = _lookahead_rig(
        lambda kind, event, *_: scheduled.append(event) if kind == "scheduled" else None
    )
    sixteenth = 15.0 / scheduler.bpm
    start = clock.now
    ahead = []
    for step in range(1, 17):
        clock.set(start + step * sixteenth - 0.059)
        before = len(scheduled)
        sequencer.produce_due_step()
        ahead = scheduled[before:]
        if ahead:
            break
    assert ahead, "no step produced events within 16 steps"
    beat = ahead[0].start_beat
    old_wait = scheduler.time_at_beat(beat) - clock.now
    assert old_wait == pytest.approx(0.059, abs=0.002)
    scheduler.set_bpm(scheduler.bpm / 2)  # half speed: the pending note is twice as far
    calls = len(backend.calls)
    clock.set(clock.now + old_wait + 0.005)
    scheduler.dispatch_due()
    assert not [c for c in backend.calls[calls:] if c[0] == "on"]  # not fired at old time
    assert scheduler.time_at_beat(beat) - (clock.now - old_wait - 0.005) == pytest.approx(
        2 * old_wait, abs=0.002
    )
    scheduler.stop()
