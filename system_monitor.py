"""Compatibility imports for the former top-level telemetry module."""

import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parent / "src"
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from hardware_pulse.telemetry.system_monitor import (  # noqa: E402
    SystemMonitor,
    get_detailed_stats,
    get_ram_slots,
)

__all__ = ["SystemMonitor", "get_detailed_stats", "get_ram_slots"]
