"""Selection policy facade, kept separate from musical candidate generation."""

from hardware_pulse.music.composition.evaluator import select_ranked

__all__ = ["select_ranked"]
