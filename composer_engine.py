"""Compatibility import for the former top-level composer module."""

import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parent / "src"
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from hardware_pulse.music.composer_engine import ComposerEngine  # noqa: E402

__all__ = ["ComposerEngine"]
