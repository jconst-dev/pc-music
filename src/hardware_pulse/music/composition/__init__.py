"""Procedural autonomous composition built on the independent music theory package."""

from hardware_pulse.music.composition.composer import AutonomousComposerEngine
from hardware_pulse.music.composition.context import intent_from_snapshot
from hardware_pulse.music.composition.models import (
    AutonomousCompositionSnapshot,
    CandidateEvaluation,
    CompositionContext,
    MusicalIntent,
    MusicalMemorySnapshot,
    MusicalMotif,
    PhraseGoal,
    PlannedPhrase,
)

__all__ = [
    "AutonomousComposerEngine",
    "AutonomousCompositionSnapshot",
    "CandidateEvaluation",
    "CompositionContext",
    "MusicalIntent",
    "MusicalMemorySnapshot",
    "MusicalMotif",
    "PhraseGoal",
    "PlannedPhrase",
    "intent_from_snapshot",
]
