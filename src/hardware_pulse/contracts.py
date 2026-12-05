"""Structural interfaces between telemetry, composition, and audio components."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

MetricSnapshot = Mapping[str, Any]
NoteEvent = tuple[str, int, int]


class TelemetryCollector(Protocol):
    def start(self) -> None: ...

    def get_detailed_stats(self) -> dict[str, Any]: ...

    def shutdown(self) -> None: ...


class CompositionEngine(Protocol):
    bpm: int
    state: str
    tension: float

    def update_composition_state(self, metrics: MetricSnapshot) -> str: ...

    def get_next_step(self, step_index: int) -> list[NoteEvent]: ...


class AudioBackend(Protocol):
    def update_effects(self, tension: float, state: str) -> None: ...

    def play_note(self, inst_name: str, note: int, velocity: int) -> None: ...

    def stop_note(self, inst_name: str, note: int) -> None: ...

    def shutdown(self) -> None: ...
