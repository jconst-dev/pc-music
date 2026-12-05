"""Source-checkout compatibility launcher; installed users can run hardware-pulse."""

import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parent / "src"
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from hardware_pulse.application import main, music_loop  # noqa: E402

__all__ = ["main", "music_loop"]

if __name__ == "__main__":
    main()
