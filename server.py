"""Compatibility imports for the former top-level server module."""

import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parent / "src"
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from hardware_pulse.api.server import create_app  # noqa: E402
from hardware_pulse.api.server import run_server as _run_server  # noqa: E402
from hardware_pulse.config import AppConfig  # noqa: E402
from hardware_pulse.telemetry.sampler import TelemetrySampler  # noqa: E402

app = create_app()
engine_ref = None
composer_ref = None


def run_server(engine, composer, monitor=None, config=None):
    """Keep the former two-argument server entry point for source checkouts."""
    global engine_ref, composer_ref
    engine_ref = engine
    composer_ref = composer
    settings = config or AppConfig.from_env()
    telemetry = monitor or TelemetrySampler(settings.telemetry_intervals)
    app.state.engine = engine
    app.state.composer = composer
    app.state.monitor = telemetry
    app.state.config = settings
    _run_server(engine, composer, telemetry, settings, app=app)


__all__ = ["app", "composer_ref", "create_app", "engine_ref", "run_server"]
