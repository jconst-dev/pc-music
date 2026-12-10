"""Long-form composition (hierarchical structure over the genre composer)."""

from __future__ import annotations

__all__ = ["LongFormComposerEngine"]


def __getattr__(name: str):  # lazy: keeps config import light
    if name == "LongFormComposerEngine":
        from hardware_pulse.music.longform.engine import LongFormComposerEngine

        return LongFormComposerEngine
    raise AttributeError(name)
