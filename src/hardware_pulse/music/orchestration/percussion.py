"""GM channel-10 note validation and conservative kit-independent rules."""

from __future__ import annotations

from dataclasses import dataclass

from hardware_pulse.music.orchestration.catalog import (
    GM_PERCUSSION_BY_PITCH,
    GMPercussionNote,
    PercussionFunction,
)


@dataclass(frozen=True, slots=True)
class PercussionExecutionProfile:
    note: GMPercussionNote
    minimum_velocity: int = 24
    maximum_velocity: int = 120
    maximum_retriggers_per_beat: float = 4.0
    choke_group_supported: bool = False
    compatibility_note: str = "Kit behavior and choke support depend on the loaded SoundFont."


PERCUSSION_PROFILES = {
    pitch: PercussionExecutionProfile(note) for pitch, note in GM_PERCUSSION_BY_PITCH.items()
}


def get_percussion_profile(pitch: int) -> PercussionExecutionProfile:
    if isinstance(pitch, bool) or not isinstance(pitch, int):
        raise ValueError("Pitch de percussão deve ser um inteiro GM entre 35 e 81.")
    try:
        return PERCUSSION_PROFILES[pitch]
    except KeyError as exc:
        raise ValueError("Pitch de percussão GM deve estar entre 35 e 81.") from exc


def shape_percussion_velocity(pitch: int, velocity: int, *, accented: bool = False) -> int:
    profile = get_percussion_profile(pitch)
    if isinstance(velocity, bool) or not isinstance(velocity, int) or not 1 <= velocity <= 127:
        raise ValueError("Velocity de percussão deve estar entre 1 e 127.")
    adjusted = velocity + (6 if accented else 0)
    return max(profile.minimum_velocity, min(profile.maximum_velocity, adjusted))


def percussion_notes_compatible(first_pitch: int, second_pitch: int) -> bool:
    """Return false only for duplicate hits or the conventional GM hi-hat choke hint."""
    first = get_percussion_profile(first_pitch).note
    second = get_percussion_profile(second_pitch).note
    if first.pitch == second.pitch:
        return False
    if first.choke_group and first.choke_group == second.choke_group:
        return False
    # Kicks/snare/cymbals remain combinable; GM1 itself does not prescribe kit physics.
    return first.function in PercussionFunction and second.function in PercussionFunction
