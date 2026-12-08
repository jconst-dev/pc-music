"""Phase 12.1: event lifecycle counters — accepted/dropped/dispatched/applied/rendered/consumed."""

from __future__ import annotations

import time
from types import SimpleNamespace

from hardware_pulse.audio.pcm import AudioSynthCommand
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.scheduler import MusicalScheduler
from test_orchestration_audio import FakeSynth, bare_audio_engine


class _Sink:
    def play_note(self, *_):
        pass

    def stop_note(self, *_):
        pass


def _note_on(channel: int, pitch: int, event_id: str) -> AudioSynthCommand:
    now = time.monotonic()
    return AudioSynthCommand(
        "note_on", now, now, channel=channel, pitch=pitch, velocity=90, event_id=event_id
    )


def test_scheduler_counts_accepted_and_never_counts_dropped_as_dispatched() -> None:
    scheduler = MusicalScheduler(_Sink(), 120, max_lateness_seconds=0.05)
    scheduler.start(threaded=False)
    try:
        scheduler.schedule_many(
            [MusicalEvent(f"e{i}", "keys", 60 + i, 80, 0.0, 0.25) for i in range(3)]
        )
        snap = scheduler.snapshot()
        assert snap.events_accepted == 3
        assert snap.note_ons == 0
    finally:
        scheduler.stop()


def test_audio_engine_counts_applied_but_not_suppressed_note_ons() -> None:
    engine = bare_audio_engine(FakeSynth())
    engine._note_ons_applied = 0
    engine._channel_mutes = {5}
    engine._commands.put(_note_on(4, 60, "a"))
    engine._commands.put(_note_on(5, 62, "b"))
    engine._drain_commands()
    assert engine._note_ons_applied == 1
    assert engine._suppressed_note_ons == 1
    assert [flag for *_, flag in engine._pending_event_commands] == [True]


def test_consumed_counts_only_blocks_already_read_by_the_device() -> None:
    engine = bare_audio_engine(FakeSynth())
    engine._note_ons_applied = 3
    engine._note_ons_rendered = 3
    from collections import deque

    engine._note_on_render_marks = deque([256, 512, 768])
    engine._callback = SimpleNamespace(frames_consumed=512)
    counts = engine.event_lifecycle_counters()
    assert counts == {"note_ons_applied": 3, "note_ons_rendered": 3, "note_ons_consumed": 2}

    engine._callback = None
    assert engine.event_lifecycle_counters()["note_ons_consumed"] is None
