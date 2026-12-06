"""Structural interfaces between telemetry, composition, and audio components."""

from __future__ import annotations

from typing import Protocol

from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.telemetry.models import TelemetrySnapshot

# Retained for callers of the pre-scheduler contract.
NoteEvent = tuple[str, int, int]


class TelemetryCollector(Protocol):
    def start(self) -> None: ...

    def get_snapshot(self) -> TelemetrySnapshot: ...

    def shutdown(self) -> None: ...


class CompositionEngine(Protocol):
    bpm: int
    state: str
    tension: float

    def update_composition_state(self, snapshot: TelemetrySnapshot) -> str: ...

    def get_next_step(self, step_index: int) -> list[MusicalEvent]: ...

    def skip_steps(self, count: int) -> None: ...


class AudioBackend(Protocol):
    def update_effects(self, tension: float, state: str) -> None: ...

    def play_note(self, inst_name: str, note: int, velocity: int) -> None: ...

    def stop_note(self, inst_name: str, note: int) -> None: ...

    def all_notes_off(self) -> None: ...

    def shutdown(self) -> None: ...


class TimedAudioBackend(AudioBackend, Protocol):
    """Optional scheduler-aware calls for backends that report render timing."""

    def play_note_at(
        self,
        inst_name: str,
        note: int,
        velocity: int,
        deadline_monotonic: float,
        dispatched_at_monotonic: float,
    ) -> None: ...

    def stop_note_at(
        self,
        inst_name: str,
        note: int,
        deadline_monotonic: float,
        dispatched_at_monotonic: float,
    ) -> None: ...
