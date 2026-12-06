"""Chord-function bass line generation with bounded movement and rests."""

from __future__ import annotations

from hardware_pulse.music.composition.models import CompositionContext
from hardware_pulse.music.theory import ChordStructure


def bass_line(
    chord: ChordStructure,
    next_chord: ChordStructure | None,
    context: CompositionContext,
) -> tuple[tuple[int, int], ...]:
    density = context.intent.value("rhythmic_density")
    syncopation = context.intent.value("syncopation")
    root_pc = chord.root.pitch_class

    def in_range(pitch_class: int, around: int) -> int:
        options = [pitch for pitch in range(36, 56) if pitch % 12 == pitch_class]
        return min(options, key=lambda pitch: (abs(pitch - around), pitch))

    root = in_range(root_pc, 43)
    result = [(0, root)]
    if density >= 0.25:
        selected_tone = chord.tones[1] if len(chord.tones) > 1 else chord.tones[0]
        if len(chord.tones) > 2 and density >= 0.65:
            selected_tone = chord.tones[2]
        result.append((8, in_range((root_pc + selected_tone.semitones) % 12, root + 7)))
    if next_chord is not None and syncopation >= 0.7:
        target = next_chord.root.pitch_class
        approach = (
            (target - 1) % 12
            if (target - 1) % 12 in context.key.scale.pitch_classes
            else (target + 1) % 12
        )
        result.append((14, in_range(approach, root + 1)))
    return tuple(result)
