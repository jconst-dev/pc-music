"""Phase 10 genre-aware composition (opt-in via ``PC_MUSIC_GENRES_ENABLED``)."""

from hardware_pulse.music.genres.profiles import GENRE_NAMES, GENRES, GenreProfile, get_genre
from hardware_pulse.music.genres.timing import (
    SUPPORTED_SIGNATURES,
    TICKS_PER_QUARTER,
    Meter,
)

__all__ = [
    "GENRES",
    "GENRE_NAMES",
    "GenreComposerEngine",
    "GenreProfile",
    "Meter",
    "SUPPORTED_SIGNATURES",
    "TICKS_PER_QUARTER",
    "get_genre",
]


def __getattr__(name: str):
    # Lazy: the engine imports configuration, which imports this package's profiles.
    if name == "GenreComposerEngine":
        from hardware_pulse.music.genres.engine import GenreComposerEngine

        return GenreComposerEngine
    raise AttributeError(name)
