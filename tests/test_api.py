import asyncio
import http.client
import json
import socket
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from hardware_pulse.api.server import create_app
from hardware_pulse.config import AppConfig, CompositionConfig, OrchestrationConfig
from hardware_pulse.music.composer_engine import ComposerEngine, CompositionSnapshot
from hardware_pulse.music.composition import AutonomousComposerEngine
from hardware_pulse.music.orchestration import OrchestratedComposerEngine, OrchestrationEngine
from hardware_pulse.telemetry.collectors.system import detect_environment
from hardware_pulse.telemetry.models import TelemetrySnapshot
from hardware_pulse.telemetry.musical_mapping import MusicalTelemetryMapper


class StubMonitor:
    def __init__(self, error=None, snapshot_id=1) -> None:
        self.error = error
        self.snapshot_calls = 0
        self.collection_calls = 0
        self.starts = 0
        self.shutdowns = 0
        self.clock = time.monotonic
        self.snapshot = TelemetrySnapshot(
            snapshot_id,
            self.clock(),
            datetime.now(timezone.utc),
            detect_environment(),
            (),
            (),
        )

    def start(self) -> None:
        self.starts += 1

    def get_snapshot(self) -> TelemetrySnapshot:
        self.snapshot_calls += 1
        if self.error is not None:
            raise self.error
        return self.snapshot

    def collect(self, *_args, **_kwargs):
        self.collection_calls += 1
        raise AssertionError("A rota HTTP não pode iniciar uma coleta.")

    def shutdown(self) -> None:
        self.shutdowns += 1


def stats_endpoint(app):
    return next(route.endpoint for route in app.routes if route.path == "/api/stats")


def test_api_defaults_to_loopback() -> None:
    app = create_app(config=AppConfig())

    assert app.state.config.host == "127.0.0.1"
    assert app.state.config.port == 8321
    assert app.state.monitor.started is False
    assert app.state.monitor.get_snapshot().snapshot_id == 0


def test_api_includes_initial_coherent_composition_snapshot() -> None:
    composer = ComposerEngine(seed=6)
    app = create_app(composer=composer, monitor=StubMonitor(), config=AppConfig())

    result = asyncio.run(stats_endpoint(app)())

    assert result["music"]["current_chord"] == "Cmaj9"
    assert result["music"]["steps_emitted"] == 0
    assert result["music"]["bpm"] == 80
    assert result["initialized"] is True
    assert result["telemetry"]["metrics"] == []


def test_api_includes_only_the_backend_audio_diagnostics_snapshot() -> None:
    @dataclass(frozen=True)
    class AudioSnapshot:
        backend: str
        state: str
        underruns: int

    class AudioStub:
        def get_diagnostics(self) -> AudioSnapshot:
            return AudioSnapshot("fluidsynth-pcm", "running", 2)

    app = create_app(engine=AudioStub(), monitor=StubMonitor(), config=AppConfig())
    result = asyncio.run(stats_endpoint(app)())

    assert result["audio"] == {
        "backend": "fluidsynth-pcm",
        "state": "running",
        "underruns": 2,
    }


def test_api_serializes_autonomous_composition_snapshot_for_dashboard() -> None:
    composer = AutonomousComposerEngine()
    app = create_app(composer=composer, monitor=StubMonitor(), config=AppConfig())

    result = asyncio.run(stats_endpoint(app)())

    assert result["music"]["mode"] == "autonomous"
    assert result["music"]["key"] == "C major"
    assert result["music"]["dimensions_used"] == ()
    assert result["music"]["fallback_reasons"]
    assert result["music"]["motif_transformations"] == ()
    assert result["music"]["recent_evaluations"] == ()
    assert result["music"]["memory"]["recent_event_count"] == 0
    assert result["music"]["memory"]["recent_lead_pitches"] == ()


def test_api_exposes_the_last_musical_mapping_snapshot_without_recomputing_it() -> None:
    composer = ComposerEngine(seed=6)
    monitor = StubMonitor()
    mapper = MusicalTelemetryMapper()
    mapping = mapper.process(
        monitor.get_snapshot(),
        now_monotonic=max(monitor.clock(), monitor.snapshot.created_monotonic),
    )
    composer.apply_mapping_snapshot(mapping)
    app = create_app(composer=composer, monitor=monitor, config=AppConfig())

    result = asyncio.run(stats_endpoint(app)())

    assert len(result["musical_mapping"]["dimensions"]) == 12
    assert result["musical_mapping"]["snapshot_id"] == mapping.snapshot_id
    assert result["music"]["mapping_dimensions_consumed"] == ()
    assert monitor.collection_calls == 0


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

    monitor = StubMonitor()
    app = create_app(composer=SnapshotOnlyComposer(), monitor=monitor, config=AppConfig())

    result = asyncio.run(stats_endpoint(app)())

    assert result["music"]["current_chord"] == "Dm9"
    assert result["music"]["tension"] == 32.5
    assert monitor.snapshot_calls == 1


def test_repeated_api_reads_do_not_call_collector_or_multiply_sampling() -> None:
    monitor = StubMonitor(snapshot_id=0)
    app = create_app(monitor=monitor, config=AppConfig())
    endpoint = stats_endpoint(app)

    results = [asyncio.run(endpoint()) for _ in range(10)]

    assert all(result["initialized"] is False for result in results)
    assert monitor.snapshot_calls == 10
    assert monitor.collection_calls == 0


def test_api_lifespan_owns_sampler_start_and_shutdown() -> None:
    monitor = StubMonitor(snapshot_id=0)
    app = create_app(monitor=monitor, config=AppConfig())

    async def run_lifespan():
        async with app.router.lifespan_context(app):
            assert monitor.starts == 1
            assert monitor.shutdowns == 0

    asyncio.run(run_lifespan())

    assert monitor.shutdowns == 1


def test_api_lifespan_uses_current_monitor_reference() -> None:
    original_monitor = StubMonitor(snapshot_id=0)
    current_monitor = StubMonitor(snapshot_id=0)
    app = create_app(monitor=original_monitor, config=AppConfig())
    app.state.monitor = current_monitor

    async def run_lifespan():
        async with app.router.lifespan_context(app):
            assert current_monitor.starts == 1

    asyncio.run(run_lifespan())

    assert current_monitor.shutdowns == 1
    assert original_monitor.starts == 0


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
    monitor = StubMonitor(snapshot_id=0)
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


def test_local_audio_diagnostic_api_exposes_role_and_effect_controls() -> None:
    class DiagnosticAudio:
        def __init__(self):
            self.mutes = []
            self.effects = []

        def get_diagnostic_state(self):
            return {"enabled": True, "roles": {}, "effects": {"selected": self.effects}}

        def set_role_muted(self, instrument, muted):
            self.mutes.append((instrument, muted))

        def set_effect_selection(self, effects):
            self.effects = list(effects)

    audio = DiagnosticAudio()
    config = AppConfig(audio_diagnostics_enabled=True)
    app = create_app(
        engine=audio,
        composer=ComposerEngine(seed=4),
        monitor=StubMonitor(),
        config=config,
    )

    openapi = app.openapi()
    operations = (
        openapi["paths"]["/api/audio/diagnostics"]["get"],
        openapi["paths"]["/api/audio/diagnostics/roles/{instrument}"]["put"],
        openapi["paths"]["/api/audio/diagnostics/effects"]["put"],
    )
    assert all(
        parameter.get("name") != "request"
        for operation in operations
        for parameter in operation.get("parameters", [])
    )

    get_endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == "/api/audio/diagnostics"
    )
    mute_endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == "/api/audio/diagnostics/roles/{instrument}"
    )
    effects_endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == "/api/audio/diagnostics/effects"
    )

    status = asyncio.run(get_endpoint(make_api_request("GET", "/api/audio/diagnostics")))
    mute = asyncio.run(
        mute_endpoint(
            "lead",
            make_api_request("PUT", "/api/audio/diagnostics/roles/lead", {"muted": True}),
        )
    )
    effects = asyncio.run(
        effects_endpoint(
            make_api_request(
                "PUT", "/api/audio/diagnostics/effects", {"effects": ["compressor", "delay"]}
            )
        )
    )
    bypass = asyncio.run(
        effects_endpoint(make_api_request("PUT", "/api/audio/diagnostics/effects", {"effects": []}))
    )

    assert status["enabled"] is True
    assert mute == {"instrument": "lead", "muted": True}
    assert effects == {"effects": ["compressor", "delay"], "bypass": False}
    assert bypass == {"effects": [], "bypass": True}
    assert audio.mutes == [("lead", True)]
    assert audio.effects == []


def test_audio_session_routes_keep_request_objects_out_of_openapi_parameters() -> None:
    class DiagnosticSessions:
        def snapshot(self):
            return {"capture": {"state": "idle"}, "job": {"state": "idle"}}

        def start_capture(self, duration):
            return {"duration_seconds": duration}

        def stop_capture(self):
            return {"state": "closing"}

        def capture_report(self):
            return {"events": []}

        def start_replay(self, program):
            return {"program": program}

        def start_synth_tests(self, program):
            return {"program": program}

        def start_offline_render(self, program):
            return {"program": program}

        def stop_job(self):
            return {"state": "cancelled"}

        def restore_configuration(self):
            return {"restored": True}

        def offline_render_path(self):
            return None

    class DiagnosticAudio:
        diagnostic_sessions = DiagnosticSessions()

    app = create_app(
        engine=DiagnosticAudio(),
        monitor=StubMonitor(),
        config=AppConfig(audio_diagnostics_enabled=True),
    )
    openapi = app.openapi()
    session_paths = (
        ("/api/audio/diagnostics/session", "get"),
        ("/api/audio/diagnostics/capture", "post"),
        ("/api/audio/diagnostics/capture/stop", "put"),
        ("/api/audio/diagnostics/capture/report", "get"),
        ("/api/audio/diagnostics/replay", "post"),
        ("/api/audio/diagnostics/synth-tests", "post"),
        ("/api/audio/diagnostics/offline-render", "post"),
        ("/api/audio/diagnostics/job/stop", "put"),
        ("/api/audio/diagnostics/restore", "post"),
        ("/api/audio/diagnostics/offline-render.wav", "get"),
    )
    for path, method in session_paths:
        operation = openapi["paths"][path][method]
        assert all(
            parameter.get("name") != "request" for parameter in operation.get("parameters", [])
        )


def test_audio_diagnostic_api_rejects_non_loopback_clients_and_foreign_origins() -> None:
    class DiagnosticAudio:
        def get_diagnostic_state(self):
            return {"enabled": True}

        def set_role_muted(self, _instrument, _muted):
            raise AssertionError("A chamada remota não deve chegar ao backend.")

    app = create_app(
        engine=DiagnosticAudio(),
        monitor=StubMonitor(),
        config=AppConfig(audio_diagnostics_enabled=True),
    )
    mute_endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == "/api/audio/diagnostics/roles/{instrument}"
    )
    with pytest.raises(HTTPException) as remote:
        asyncio.run(
            mute_endpoint(
                "lead",
                make_api_request(
                    "PUT",
                    "/api/audio/diagnostics/roles/lead",
                    {"muted": True},
                    client=("192.0.2.9", 12345),
                ),
            )
        )
    with pytest.raises(HTTPException) as foreign_origin:
        asyncio.run(
            mute_endpoint(
                "lead",
                make_api_request(
                    "PUT",
                    "/api/audio/diagnostics/roles/lead",
                    {"muted": True},
                    headers={"origin": "http://localhost:9999"},
                ),
            )
        )

    assert remote.value.status_code == 403
    assert foreign_origin.value.status_code == 403


def test_orchestration_api_exposes_diagnostics_and_local_controls() -> None:
    orchestration_config = OrchestrationConfig(enabled=True)
    composer = OrchestratedComposerEngine(
        AutonomousComposerEngine(),
        OrchestrationEngine(orchestration_config, seed=7),
    )
    composer.orchestration.choose_formation(0, None)
    config = AppConfig(
        composition=CompositionConfig(mode="autonomous"),
        orchestration=orchestration_config,
    )
    app = create_app(composer=composer, monitor=StubMonitor(), config=config)
    operations = app.openapi()["paths"]
    get_endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == "/api/orchestration"
    )
    mute_endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == "/api/orchestration/roles/{role}/mute"
    )
    solo_endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == "/api/orchestration/solo"
    )
    mix_endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == "/api/orchestration/roles/{role}/mix"
    )

    result = asyncio.run(get_endpoint(make_api_request("GET", "/api/orchestration")))
    mute = asyncio.run(
        mute_endpoint(
            "lead",
            make_api_request("PUT", "/api/orchestration/roles/lead/mute", {"muted": True}),
        )
    )
    solo = asyncio.run(
        solo_endpoint(make_api_request("PUT", "/api/orchestration/solo", {"role": "bass"}))
    )
    mix = asyncio.run(
        mix_endpoint(
            "pad",
            make_api_request("PUT", "/api/orchestration/roles/pad/mix", {"volume": 90, "pan": 70}),
        )
    )

    assert result["enabled"] is True
    assert result["available_catalog_programs"] == 128
    assert mute == {"role": "lead", "muted": True}
    assert solo == {"solo": "bass"}
    assert mix == {"role": "pad", "volume": 90, "pan": 70}
    for path in (
        "/api/orchestration",
        "/api/orchestration/roles/{role}/mute",
        "/api/orchestration/solo",
        "/api/orchestration/roles/{role}/mix",
    ):
        assert all(
            parameter.get("name") != "request"
            for operation in operations[path].values()
            for parameter in operation.get("parameters", [])
        )


def make_api_request(method, path, body=None, *, headers=None, client=("127.0.0.1", 8000)):
    payload = b"" if body is None else json.dumps(body).encode()
    request_headers = [(b"host", b"127.0.0.1:8321")]
    if body is not None:
        request_headers.append((b"content-type", b"application/json"))
    for name, value in (headers or {}).items():
        request_headers.append((name.lower().encode(), value.encode()))

    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}

    return Request(
        {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": request_headers,
            "client": client,
            "server": ("127.0.0.1", 8321),
        },
        receive,
    )


def test_dashboard_uses_safe_dom_apis_for_environment_strings() -> None:
    web = Path(__file__).resolve().parents[1] / "src/hardware_pulse/web"
    scripts = {path.name: path.read_text(encoding="utf-8") for path in web.rglob("*.js")}
    assert {"main.js", "api.js", "dom.js", "charts.js"} <= set(scripts)
    combined = "\n".join(scripts.values())

    for unsafe in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
    ):
        assert unsafe not in combined, unsafe
    assert "textContent" in combined
    assert "replaceChildren" in combined
    assert "dimensions_used" in combined
    # No CDN or external service: every asset and request is same-origin.
    for path in [*web.rglob("*.js"), *web.rglob("*.html"), *web.rglob("*.css")]:
        text = path.read_text(encoding="utf-8")
        assert "http://" not in text and "https://" not in text, path.name
