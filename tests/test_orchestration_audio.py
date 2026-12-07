from __future__ import annotations

import queue
import threading
import time
from collections import deque
from types import SimpleNamespace

from hardware_pulse.audio.audio_engine import AudioEngine
from hardware_pulse.audio.pcm import AudioSynthCommand
from hardware_pulse.music.events import MusicalEvent


class FakeSynth:
    def __init__(self, *, missing_program: int | None = None) -> None:
        self.missing_program = missing_program
        self.selected = []
        self.controls = []
        self.notes_on = []
        self.notes_off = []

    def control_change(self, channel, controller, value):
        self.controls.append((channel, controller, value))

    def select_channel_program(self, channel, program, bank, *, instrument_id):
        self.selected.append((channel, program, bank, instrument_id))
        if program == self.missing_program:
            raise RuntimeError("preset indisponível no fixture")
        return {
            "channel": channel,
            "available": True,
            "verified": True,
            "program_index_0_based": program,
            "bank": bank,
            "soundfont_id": 3,
            "soundfont_preset": f"Fixture {program}",
        }

    def note_on(self, channel, pitch, velocity):
        self.notes_on.append((channel, pitch, velocity))

    def note_off(self, channel, pitch):
        self.notes_off.append((channel, pitch))

    def all_notes_off(self):
        return None


def bare_audio_engine(native_synth: FakeSynth) -> AudioEngine:
    engine = object.__new__(AudioEngine)
    engine.config = SimpleNamespace(audio_backend="pcm")
    engine._shutdown = False
    engine._commands = queue.Queue(maxsize=32)
    engine._native_synth = native_synth
    engine._state_lock = threading.RLock()
    engine._commands_lock = threading.RLock()
    engine._command_queue_wait_ms = deque(maxlen=32)
    engine._pending_event_commands = deque(maxlen=32)
    engine._active_notes = set()
    engine._channel_mutes = set()
    engine._role_mutes = {"keys": False, "pad": False, "bass": False, "lead": False, "drums": False}
    engine._suppressed_note_ons = 0
    engine._suppressed_note_ons_by_instrument = {}
    engine._program_change_blocked = 0
    engine._program_by_channel = {}
    engine._program_fallback_by_channel = {}
    engine._requested_program_by_channel = {}
    engine._requested_controls_by_channel = {}
    engine._channel_controls_cache = {}
    engine._program_info = {}
    engine._midi_event_observer = None
    engine._orchestration_program_observer = None
    engine._stop_event = threading.Event()
    engine._buffer_space_event = threading.Event()
    engine._buffer_space_event.set()
    engine._command_queue_high_water = 0
    engine._command_queue_overflows = 0
    engine._frames_produced = 0
    engine._instruments = {"keys": 0, "pad": 1, "bass": 2, "lead": 3, "drums": 9}
    engine.instruments = engine._instruments
    return engine


def test_advanced_event_queues_program_controls_and_note_on_in_owner_order() -> None:
    engine = bare_audio_engine(FakeSynth())
    event = MusicalEvent(
        "lead-1",
        "gm:028",
        67,
        96,
        0.0,
        0.5,
        channel=4,
        role="lead",
        program_index_0_based=28,
        channel_volume=90,
        channel_pan=72,
    )
    now = time.monotonic()
    engine.play_musical_event_at(event, now - 0.001, now)
    commands = [engine._commands.get_nowait() for _ in range(3)]
    assert [item.kind for item in commands] == ["program_select", "channel_controls", "note_on"]
    assert commands[0].program == 28
    assert commands[0].instrument_id == "gm:028"
    assert commands[1].value == 90
    assert commands[1].pan == 72
    assert commands[2].program == 28
    assert commands[2].event_id == "lead-1"


def test_program_change_is_blocked_while_channel_has_an_active_note() -> None:
    engine = bare_audio_engine(FakeSynth())
    engine._program_by_channel[4] = (4, 0)
    engine._active_notes.add((4, 60))
    now = time.monotonic()
    engine._commands.put(
        AudioSynthCommand(
            "program_select", now, now, channel=4, program=28, bank=0, instrument_id="gm:028"
        )
    )
    engine._commands.put(
        AudioSynthCommand(
            "note_on",
            now,
            now,
            channel=4,
            pitch=67,
            velocity=96,
            program=28,
            bank=0,
            instrument_id="gm:028",
            event_id="lead-1",
        )
    )
    engine._drain_commands()
    assert engine._program_change_blocked == 1
    assert engine._native_synth.selected == []
    assert engine._native_synth.notes_on == []
    assert engine._suppressed_note_ons == 1


def test_unavailable_dynamic_program_uses_explicit_reported_piano_fallback() -> None:
    engine = bare_audio_engine(FakeSynth(missing_program=28))
    now = time.monotonic()
    engine._commands.put(
        AudioSynthCommand(
            "program_select", now, now, channel=4, program=28, bank=0, instrument_id="gm:028"
        )
    )
    engine._commands.put(
        AudioSynthCommand(
            "note_on",
            now,
            now,
            channel=4,
            pitch=67,
            velocity=96,
            program=28,
            bank=0,
            instrument_id="gm:028",
            event_id="lead-1",
        )
    )
    engine._drain_commands()
    assert engine._native_synth.selected == [(4, 28, 0, "gm:028"), (4, 0, 0, "gm:028")]
    assert engine._program_by_channel[4] == (0, 0)
    assert engine._program_fallback_by_channel[4] == ((28, 0), (0, 0))
    assert engine._native_synth.notes_on == [(4, 67, 96)]
    assert (
        engine._program_info["gm:028"]["selection_status"]
        == "explicit_acoustic_grand_piano_fallback"
    )
