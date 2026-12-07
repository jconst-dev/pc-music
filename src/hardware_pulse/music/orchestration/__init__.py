"""Procedural, SoundFont-independent instrument orchestration."""

from hardware_pulse.music.orchestration.catalog import (
    FAMILY_ORDER,
    GM_PERCUSSION_NOTES,
    GM_PROGRAMS,
    GMPercussionNote,
    GMProgram,
    InstrumentFamily,
    PercussionFunction,
    get_program,
)
from hardware_pulse.music.orchestration.channels import ChannelAllocation, MidiChannelAllocator
from hardware_pulse.music.orchestration.engine import (
    InstrumentAssignment,
    OrchestratedComposerEngine,
    OrchestrationEngine,
    OrchestrationSnapshot,
)
from hardware_pulse.music.orchestration.percussion import (
    PERCUSSION_PROFILES,
    PercussionExecutionProfile,
    get_percussion_profile,
    percussion_notes_compatible,
    shape_percussion_velocity,
)
from hardware_pulse.music.orchestration.profiles import (
    INSTRUMENT_PROFILES,
    Articulation,
    ArticulationCapability,
    ArticulationRealization,
    InstrumentProfile,
    MusicalRole,
    get_profile,
)

__all__ = [
    "Articulation",
    "ArticulationCapability",
    "ArticulationRealization",
    "ChannelAllocation",
    "FAMILY_ORDER",
    "GM_PROGRAMS",
    "GM_PERCUSSION_NOTES",
    "GMProgram",
    "GMPercussionNote",
    "INSTRUMENT_PROFILES",
    "InstrumentAssignment",
    "InstrumentFamily",
    "InstrumentProfile",
    "MidiChannelAllocator",
    "MusicalRole",
    "OrchestratedComposerEngine",
    "OrchestrationEngine",
    "OrchestrationSnapshot",
    "PercussionFunction",
    "PercussionExecutionProfile",
    "PERCUSSION_PROFILES",
    "get_profile",
    "get_percussion_profile",
    "get_program",
    "percussion_notes_compatible",
    "shape_percussion_velocity",
]
