import asyncio
import http.client
import json
import socket
import threading
import time
from pathlib import Path

import pytest
from fastapi import HTTPException

from hardware_pulse.api.server import create_app
from hardware_pulse.config import AppConfig
from hardware_pulse.music.composer_engine import ComposerEngine, CompositionSnapshot


class StubMonitor:
    def __init__(self, result=None, error=None) -> None:
        self.result = result if result is not None else {"cpu": {"total_percent": 0}}
        self.error = error

    def start(self) -> None:
        pass

    def get_detailed_stats(self) -> dict:
        if self.error is not None:
            raise self.error
        return dict(self.result)

    def shutdown(self) -> None:
        pass


def stats_endpoint(app):
    return next(route.endpoint for route in app.routes if route.path == "/api/stats")


def test_api_defaults_to_loopback() -> None:
    app = create_app(config=AppConfig())

    assert app.state.config.host == "127.0.0.1"
    assert app.state.config.port == 8321
    assert app.state.monitor._nvml is None


def test_api_includes_initial_coherent_composition_snapshot() -> None:
    composer = ComposerEngine(seed=6)
    app = create_app(composer=composer, monitor=StubMonitor(), config=AppConfig())

    result = asyncio.run(stats_endpoint(app)())

    assert result["music"]["current_chord"] == "Cmaj9"
    assert result["music"]["steps_emitted"] == 0
    assert result["music"]["bpm"] == 80


def test_api_uses_one_snapshot_instead_of_reading_mutable_composer_fields() -> None:
    class SnapshotOnlyComposer:
        def get_state_snapshot(self) -> CompositionSnapshot:
            return CompositionSnapshot(
                state="ACTIVE",
                current_chord="Dm9",
                progression_index=2,
                chord_index=0,
                section="GROOVE",
                tension=32.5,
                bpm=84,
                steps_emitted=15,
                steps_skipped=0,
                steps_processed=15,
                beats_completed=3,
                measures_completed=0,
                cycles_completed=0,
                next_step_index=15,
                next_beat_position=3.75,
            )

        def __getattr__(self, name):
            raise AssertionError(f"API leu estado mutável campo a campo: {name}")

    app = create_app(composer=SnapshotOnlyComposer(), monitor=StubMonitor(), config=AppConfig())

    result = asyncio.run(stats_endpoint(app)())

    assert result["music"]["current_chord"] == "Dm9"
    assert result["music"]["tension"] == 32.5


def test_api_returns_http_503_for_collector_failure() -> None:
    app = create_app(
        monitor=StubMonitor(error=PermissionError("denied")),
        config=AppConfig(),
    )

    with pytest.raises(HTTPException) as caught:
        asyncio.run(stats_endpoint(app)())

    assert caught.value.status_code == 503


def test_loopback_uvicorn_server_shuts_down_without_orphan_thread() -> None:
    from hardware_pulse.api.server import create_server

    try:
        probe = socket.socket()
    except OSError as exc:
        pytest.skip(f"O ambiente não permite sockets locais: {exc}")
    with probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = AppConfig(port=port)
    monitor = StubMonitor({"status": "test-only"})
    composer = ComposerEngine(seed=1)
    app = create_app(composer=composer, monitor=monitor, config=config)
    server = create_server(None, composer, monitor, config, app=app)
    server.config.log_level = "critical"
    thread = threading.Thread(target=server.run, name="test-uvicorn", daemon=False)
    thread.start()

    try:
        deadline = time.monotonic() + 3
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started

        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        connection.request("GET", "/api/stats")
        response = connection.getresponse()
        body = json.loads(response.read())
        connection.close()
        assert response.status == 200
        assert body["music"]["current_chord"] == "Cmaj9"
    finally:
        server.should_exit = True
        thread.join(timeout=3)

    assert not thread.is_alive()


def test_dashboard_uses_safe_dom_apis_for_environment_strings() -> None:
    script = (Path(__file__).resolve().parents[1] / "src/hardware_pulse/web/script.js").read_text(
        encoding="utf-8"
    )

    assert "innerHTML" not in script
    assert "textContent" in script
    assert "replaceChildren" in script
