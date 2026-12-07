"""Phase 11 long-form composition (hierarchical structure over Phase 10 genres)."""

from __future__ import annotations

__all__ = ["LongFormComposerEngine"]


def __getattr__(name: str):  # lazy: keeps config import light
    if name == "LongFormComposerEngine":
        from hardware_pulse.music.longform.engine import LongFormComposerEngine

        return LongFormComposerEngine
    raise AttributeError(name)
