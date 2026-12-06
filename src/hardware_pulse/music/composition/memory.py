"""Bounded in-memory musical history; no telemetry or session persistence."""

from __future__ import annotations

from collections import deque

from hardware_pulse.config import CompositionConfig
from hardware_pulse.music.composition.models import (
    MusicalMemorySnapshot,
    MusicalMotif,
    PlannedPhrase,
)
from hardware_pulse.music.events import MusicalEvent


class MusicalMemory:
    def __init__(self, config: CompositionConfig) -> None:
        self._events: deque[MusicalEvent] = deque(maxlen=config.memory_event_capacity)
        self._phrases: deque[PlannedPhrase] = deque(maxlen=config.memory_phrase_capacity)
        self._motifs: deque[MusicalMotif] = deque(maxlen=config.memory_motif_capacity)
        self._chords: deque[int] = deque(maxlen=max(8, config.memory_phrase_capacity * 4))
        self._tensions: deque[float] = deque(maxlen=max(8, config.memory_phrase_capacity * 2))

    def remember(self, phrase: PlannedPhrase, tension: float) -> None:
        self._phrases.append(phrase)
        self._motifs.append(phrase.motif)
        self._events.extend(phrase.events)
        self._chords.extend(phrase.chord_degrees)
        self._tensions.append(tension)

    def clear(self) -> None:
        self._events.clear()
        self._phrases.clear()
        self._motifs.clear()
        self._chords.clear()
        self._tensions.clear()

    @property
    def previous_motif(self) -> MusicalMotif | None:
        return self._motifs[-1] if self._motifs else None

    @property
    def previous_chord_degree(self) -> int | None:
        return self._chords[-1] if self._chords else None

    @property
    def previous_melody_pitch(self) -> int | None:
        return next(
            (event.pitch for event in reversed(self._events) if event.instrument == "lead"),
            None,
        )

    def snapshot(self) -> MusicalMemorySnapshot:
        recent_lead = tuple(event for event in self._events if event.instrument == "lead")[-16:]
        pitches = tuple(event.pitch for event in recent_lead)
        return MusicalMemorySnapshot(
            len(self._events),
            len(self._phrases),
            len(self._motifs),
            pitches,
            tuple(after - before for before, after in zip(pitches, pitches[1:])),
            tuple(int(event.start_beat * 4) % 16 for event in recent_lead),
            tuple(event.duration_beats for event in recent_lead),
            tuple(self._chords),
            tuple(self._motifs),
            tuple(self._tensions),
        )
