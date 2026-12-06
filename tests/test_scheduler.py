import pytest

from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.scheduler import MusicalScheduler


class ManualClock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def set(self, instant: float) -> None:
        self.now = instant


class RecordingBackend:
    def __init__(self, *, fail_on: bool = False) -> None:
        self.calls: list[tuple] = []
        self.fail_on = fail_on

    def play_note(self, instrument: str, pitch: int, velocity: int) -> None:
        self.calls.append(("on", instrument, pitch, velocity))
        if self.fail_on:
            raise RuntimeError("backend failure")

    def stop_note(self, instrument: str, pitch: int) -> None:
        self.calls.append(("off", instrument, pitch))

    def all_notes_off(self) -> None:
        self.calls.append(("all_off",))

    def update_effects(self, tension: float, state: str) -> None:
        pass

    def shutdown(self) -> None:
        self.calls.append(("shutdown",))


def make_event(
    event_id: str,
    *,
    start: float = 0,
    duration: float = 1,
    pitch: int = 60,
    instrument: str = "keys",
) -> MusicalEvent:
    return MusicalEvent(event_id, instrument, pitch, 100, start, duration)


def create_scheduler(*, bpm: int = 120, max_late: float = 0.075, max_pending: int = 4096):
    clock = ManualClock()
    backend = RecordingBackend()
    scheduler = MusicalScheduler(
        backend,
        bpm,
        clock=clock,
        max_lateness_seconds=max_late,
        max_pending_items=max_pending,
    )
    scheduler.start(threaded=False)
    return clock, backend, scheduler


def test_note_on_and_note_off_are_scheduled_from_beats() -> None:
    clock, backend, scheduler = create_scheduler()
    event = make_event("held-note", start=1, duration=0.5)
    scheduler.schedule(event)

    assert scheduler.dispatch_due() == 0
    clock.advance(0.5)
    assert scheduler.dispatch_due() == 1
    assert backend.calls == [("on", "keys", 60, 100)]
    assert len(scheduler.active_notes) == 1

    clock.advance(0.25)
    scheduler.dispatch_due()
    assert backend.calls[-1] == ("off", "keys", 60)
    assert scheduler.active_notes == ()
    assert scheduler.snapshot().note_ons == 1
    assert scheduler.snapshot().note_offs == 1
    scheduler.stop()


def test_scheduler_passes_monotonic_deadlines_to_pcm_capable_backend() -> None:
    class TimedBackend(RecordingBackend):
        def play_note_at(self, instrument, pitch, velocity, deadline, dispatched_at):
            self.calls.append(("on_at", instrument, pitch, velocity, deadline, dispatched_at))

        def stop_note_at(self, instrument, pitch, deadline, dispatched_at):
            self.calls.append(("off_at", instrument, pitch, deadline, dispatched_at))

    clock = ManualClock()
    backend = TimedBackend()
    scheduler = MusicalScheduler(backend, 120, clock=clock)
    scheduler.start(threaded=False)
    scheduler.schedule(make_event("timed", start=0.5, duration=0.25))

    clock.advance(0.25)
    scheduler.dispatch_due()
    assert backend.calls == [("on_at", "keys", 60, 100, 100.25, 100.25)]
    clock.advance(0.125)
    scheduler.dispatch_due()
    assert backend.calls[-1] == ("off_at", "keys", 60, 100.375, 100.375)
    scheduler.stop()


def test_simultaneous_events_share_a_deadline_and_are_all_dispatched() -> None:
    clock, backend, scheduler = create_scheduler()
    scheduler.schedule_many(
        [make_event("a", pitch=60), make_event("b", pitch=64), make_event("c", pitch=67)]
    )

    assert scheduler.dispatch_due() == 3
    assert [call[2] for call in backend.calls if call[0] == "on"] == [60, 64, 67]
    assert scheduler.snapshot().active_notes == 3
    scheduler.stop()


def test_note_off_precedes_same_pitch_retrigger_at_the_same_deadline() -> None:
    clock, backend, scheduler = create_scheduler()
    scheduler.schedule(make_event("first", duration=1))
    scheduler.dispatch_due()
    scheduler.schedule(make_event("second", start=1, duration=1))

    clock.advance(0.5)
    scheduler.dispatch_due()

    same_deadline_calls = backend.calls[1:3]
    assert same_deadline_calls[0] == ("off", "keys", 60)
    assert same_deadline_calls[1][0] == "on"
    assert same_deadline_calls[1][2] == 60
    assert len(scheduler.active_notes) == 1
    scheduler.stop()


def test_retrigger_closes_previous_same_channel_pitch_before_restarting() -> None:
    clock, backend, scheduler = create_scheduler()
    scheduler.schedule(make_event("first", duration=1))
    scheduler.dispatch_due()
    scheduler.schedule(make_event("second", start=0.5, duration=1))
    clock.advance(0.25)
    scheduler.dispatch_due()

    assert backend.calls[:3] == [
        ("on", "keys", 60, 100),
        ("off", "keys", 60),
        ("on", "keys", 60, 100),
    ]
    assert scheduler.active_notes[0].event_id == "second"
    assert scheduler.snapshot().note_offs == 1
    assert scheduler.snapshot().same_pitch_retriggers == 1
    assert scheduler.snapshot().active_notes == 1
    clock.advance(0.50)
    scheduler.dispatch_due()
    assert backend.calls[-1] == ("off", "keys", 60)
    scheduler.stop()


def test_cancel_pending_and_active_events() -> None:
    clock, backend, scheduler = create_scheduler()
    scheduler.schedule(make_event("future", start=2))
    assert scheduler.cancel("future") is True
    clock.advance(1)
    scheduler.dispatch_due()
    assert not any(call[0] == "on" for call in backend.calls)

    scheduler.schedule(make_event("active", start=2))
    scheduler.dispatch_due()
    assert scheduler.cancel("active") is True
    assert backend.calls[-1] == ("off", "keys", 60)
    assert scheduler.active_notes == ()
    assert scheduler.cancel("missing") is False
    assert scheduler.snapshot().cancelled_events == 2
    scheduler.stop()


def test_late_note_on_is_dropped_and_not_replayed_as_a_burst() -> None:
    clock, backend, scheduler = create_scheduler(max_late=0.05)
    scheduler.schedule_many(
        [
            make_event("late-a", start=0),
            make_event("late-b", start=0.01, pitch=62),
            make_event("late-c", start=0.02, pitch=64),
        ]
    )
    clock.advance(1)

    scheduler.dispatch_due()

    assert not any(call[0] == "on" for call in backend.calls)
    assert scheduler.snapshot().late_note_ons_dropped == 3
    assert scheduler.active_notes == ()
    scheduler.stop()


def test_expired_short_note_is_dropped_without_a_note_on_burst() -> None:
    clock, backend, scheduler = create_scheduler(max_late=0.2)
    scheduler.schedule(make_event("expired", duration=0.1))
    clock.advance(0.2)

    scheduler.dispatch_due()

    assert backend.calls == []
    assert scheduler.snapshot().late_note_ons_dropped == 1
    scheduler.stop()


def test_late_note_off_still_releases_active_note_immediately() -> None:
    clock, backend, scheduler = create_scheduler(max_late=0.01)
    scheduler.schedule(make_event("held", duration=1))
    scheduler.dispatch_due()
    clock.advance(0.8)

    scheduler.dispatch_due()

    assert backend.calls[-1] == ("off", "keys", 60)
    assert scheduler.active_notes == ()
    assert scheduler.snapshot().late_note_ons_dropped == 0
    scheduler.stop()


def test_tempo_change_preserves_current_beat_and_retimes_pending_events() -> None:
    clock, backend, scheduler = create_scheduler(bpm=120)
    scheduler.schedule(make_event("future", start=2))
    clock.advance(0.25)
    scheduler.set_bpm(60)

    assert scheduler.beat_at_time(clock.now) == pytest.approx(0.5)
    assert scheduler.time_at_beat(2) == pytest.approx(101.75)
    clock.set(101.74)
    assert scheduler.dispatch_due() == 0
    clock.advance(0.01)
    assert scheduler.dispatch_due() == 1
    assert backend.calls[-1][0] == "on"
    scheduler.stop()


def test_pause_freezes_beat_releases_active_notes_and_shifts_pending_deadlines() -> None:
    clock, backend, scheduler = create_scheduler(bpm=120)
    scheduler.schedule(make_event("active", duration=2))
    scheduler.schedule(make_event("pending", start=1, duration=1, pitch=64))
    scheduler.dispatch_due()

    clock.advance(0.25)
    scheduler.pause()
    assert backend.calls[-1] == ("off", "keys", 60)
    assert scheduler.snapshot().paused is True
    assert scheduler.snapshot().note_offs == 1
    frozen_beat = scheduler.beat_at_time(clock.now)

    clock.advance(3)
    assert scheduler.beat_at_time(clock.now) == pytest.approx(frozen_beat)
    assert scheduler.dispatch_due() == 0
    assert not any(call[0] == "on" and call[2] == 64 for call in backend.calls)

    scheduler.resume()
    assert scheduler.snapshot().paused is False
    assert scheduler.beat_at_time(clock.now) == pytest.approx(frozen_beat)
    clock.advance(0.25)
    assert scheduler.dispatch_due() == 1
    assert backend.calls[-1] == ("on", "keys", 64, 100)
    scheduler.stop()


def test_pause_and_resume_are_idempotent_and_bpm_change_preserves_frozen_beat() -> None:
    clock, backend, scheduler = create_scheduler(bpm=120)
    clock.advance(0.25)
    scheduler.pause()
    scheduler.pause()
    clock.advance(2)
    scheduler.set_bpm(60)

    assert scheduler.beat_at_time(clock.now) == pytest.approx(0.5)
    scheduler.resume()
    scheduler.resume()
    assert scheduler.beat_at_time(clock.now) == pytest.approx(0.5)
    assert scheduler.bpm == 60
    scheduler.stop()


def test_scheduler_rejects_duplicate_ids_and_bounded_queue_overflow() -> None:
    clock, backend, scheduler = create_scheduler(max_pending=7)
    scheduler.schedule_many([make_event("one"), make_event("two", pitch=62)])
    scheduler.schedule_many([make_event("three", pitch=64), make_event("four", pitch=65)])
    with pytest.raises(OverflowError, match="limite"):
        scheduler.schedule_many([make_event("five", pitch=66), make_event("six", pitch=67)])
    with pytest.raises(ValueError, match="único"):
        scheduler.schedule(make_event("one"))
    scheduler.stop()


def test_backend_exception_is_reported_and_shutdown_releases_all_channels() -> None:
    clock = ManualClock()
    backend = RecordingBackend(fail_on=True)
    scheduler = MusicalScheduler(backend, 120, clock=clock)
    scheduler.start(threaded=False)
    scheduler.schedule(make_event("fails"))

    with pytest.raises(RuntimeError, match="backend failure"):
        scheduler.dispatch_due()
    assert isinstance(scheduler.failure, RuntimeError)
    scheduler.stop()
    assert backend.calls[-1] == ("all_off",)
    assert scheduler.snapshot().active_notes == 0


def test_shutdown_releases_active_notes_and_is_idempotent() -> None:
    clock, backend, scheduler = create_scheduler()
    scheduler.schedule(make_event("active"))
    scheduler.dispatch_due()

    scheduler.stop()
    scheduler.stop()

    assert backend.calls[-2:] == [("off", "keys", 60), ("all_off",)]
    assert scheduler.active_notes == ()
    assert scheduler.snapshot().pending_items == 0
