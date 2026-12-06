"""Immutable planning values used by the autonomous composition engine."""

from __future__ import annotations

from dataclasses import dataclass

from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.theory import KeyContext
from hardware_pulse.music.theory.rhythm import RhythmicEvent


@dataclass(frozen=True, slots=True)
class MusicalIntent:
    """Eligible mapper dimensions with explicit provenance and fallback reasons."""

    snapshot_id: int | None
    dimensions: tuple[tuple[str, float], ...]
    sources: tuple[tuple[str, tuple[str, ...]], ...]
    rejected: tuple[tuple[str, str], ...]

    @property
    def neutral(self) -> bool:
        return not self.dimensions

    @property
    def used_dimensions(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.dimensions)

    def value(self, name: str, *, neutral_value: float = 0.5) -> float:
        return dict(self.dimensions).get(name, neutral_value)

    def sources_for(self, name: str) -> tuple[str, ...]:
        return dict(self.sources).get(name, ())


@dataclass(frozen=True, slots=True)
class CompositionContext:
    key: KeyContext
    bpm: int
    meter_numerator: int
    meter_denominator: int
    intent: MusicalIntent
    current_step: int
    previous_chord_degree: int | None = None
    previous_voicing: tuple[int, ...] = ()
    tension: float = 0.5


@dataclass(frozen=True, slots=True)
class PhraseGoal:
    function_arc: tuple[str, ...]
    desired_tension: float
    cadence_degree: int
    target_density: float
    target_syncopation: float
    intent_dimensions: tuple[str, ...]
    fallback: str | None = None


@dataclass(frozen=True, slots=True)
class MusicalMotif:
    pitches: tuple[int, ...]
    durations_steps: tuple[int, ...]
    source_key: KeyContext
    transformation: str = "original"

    def __post_init__(self) -> None:
        object.__setattr__(self, "pitches", tuple(self.pitches))
        object.__setattr__(self, "durations_steps", tuple(self.durations_steps))
        if not self.pitches or len(self.pitches) != len(self.durations_steps):
            raise ValueError("Motivo precisa de pitches e durações alinhados e não vazios.")
        if any(not 0 <= pitch <= 127 for pitch in self.pitches):
            raise ValueError("Motivo contém pitch fora do limite MIDI.")
        if any(duration < 1 or duration > 16 for duration in self.durations_steps):
            raise ValueError("Duração de motivo deve usar de 1 a 16 passos de semicolcheia.")

    @property
    def intervals(self) -> tuple[int, ...]:
        return tuple(after - before for before, after in zip(self.pitches, self.pitches[1:]))


@dataclass(frozen=True, slots=True)
class CandidateEvaluation:
    candidate: str
    score: float
    components: tuple[tuple[str, float], ...]
    explanation: tuple[str, ...]
    accepted: bool = True
    selected: bool = False


@dataclass(frozen=True, slots=True)
class PlannedPhrase:
    start_step: int
    measures: int
    chord_degrees: tuple[int, ...]
    chord_names: tuple[str, ...]
    goal: PhraseGoal
    motif: MusicalMotif
    motif_transformations: tuple[str, ...]
    events: tuple[MusicalEvent, ...]
    evaluations: tuple[CandidateEvaluation, ...]
    candidates_visited: int
    candidates_rejected: int
    candidates_evaluated: int
    operations_used: int
    planning_duration_seconds: float
    intent: MusicalIntent


@dataclass(frozen=True, slots=True)
class MusicalMemorySnapshot:
    recent_event_count: int
    phrase_count: int
    motif_count: int
    recent_lead_pitches: tuple[int, ...]
    recent_melodic_intervals: tuple[int, ...]
    recent_rhythm_slots: tuple[int, ...]
    recent_lead_durations_beats: tuple[float, ...]
    recent_chord_degrees: tuple[int, ...]
    recent_motifs: tuple[MusicalMotif, ...]
    tension_history: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class AutonomousCompositionSnapshot:
    mode: str
    state: str
    key: str
    current_chord: str
    phrase_index: int
    phrase_measure: int
    objective: PhraseGoal | None
    active_motif: MusicalMotif | None
    motif_transformations: tuple[str, ...]
    recent_evaluations: tuple[CandidateEvaluation, ...]
    planned_event_count: int
    memory: MusicalMemorySnapshot
    candidates_visited: int
    candidates_rejected: int
    candidates_evaluated: int
    operations_used: int
    planning_duration_seconds: float
    planning_duration_history: tuple[float, ...]
    planning_samples: int
    dimensions_used: tuple[str, ...]
    dimension_sources: tuple[tuple[str, tuple[str, ...]], ...]
    fallback_reasons: tuple[tuple[str, str], ...]
    steps_emitted: int
    steps_skipped: int
    events_emitted: int
    replans: int
    planning_gaps: int
    failures: int
    bpm: int


@dataclass(frozen=True, slots=True)
class HarmonyDecision:
    degree: int
    chord_name: str
    function: str
    score: float
    components: tuple[tuple[str, float], ...]
    explanation: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RhythmDecision:
    slots: tuple[int, ...]
    events: tuple[RhythmicEvent, ...]
    score: float
    components: tuple[tuple[str, float], ...]
    candidate_evaluations: tuple[CandidateEvaluation, ...] = ()
    selected_candidate: str = ""
