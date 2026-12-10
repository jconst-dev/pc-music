"""Every dashboard route is local-only (page, static, stats, OpenAPI)."""

import asyncio
import json

import pytest

from hardware_pulse.api.server import LocalOnlyMiddleware, local_request_violation


@pytest.mark.parametrize(
    ("client", "host", "origin", "netloc", "ok"),
    [
        ("127.0.0.1", "127.0.0.1", None, "127.0.0.1:8000", True),
        ("::1", "localhost", "http://localhost:8000", "localhost:8000", True),
        ("::1", "::1", None, "[::1]:8000", True),
        ("192.0.2.9", "127.0.0.1", None, "127.0.0.1:8000", False),
        ("127.0.0.1", "evil.example", None, "evil.example:8000", False),
        ("127.0.0.1", "127.0.0.1", "http://evil.example", "127.0.0.1:8000", False),
        ("127.0.0.1", "127.0.0.1", "http://127.0.0.1:9999", "127.0.0.1:8000", False),
        ("127.0.0.1", "127.0.0.1", "null", "127.0.0.1:8000", False),
        (None, "127.0.0.1", None, "127.0.0.1:8000", False),
    ],
)
def test_local_request_violation(client, host, origin, netloc, ok) -> None:
    assert (local_request_violation(client, host, origin, netloc) is None) is ok


def run(middleware, path, *, host=b"127.0.0.1:8000", client=("127.0.0.1", 5000), origin=None):
    sent = []
    headers = [(b"host", host)] + ([(b"origin", origin)] if origin else [])

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "path": path, "headers": headers, "client": client}
    asyncio.run(middleware(scope, receive, send))
    return sent


@pytest.mark.parametrize("path", ["/", "/api/stats", "/static/main.js", "/openapi.json", "/docs"])
def test_middleware_blocks_rebound_host_on_every_route(path) -> None:
    reached = []

    async def app(scope, receive, send):
        reached.append(scope["path"])

    middleware = LocalOnlyMiddleware(app)
    sent = run(middleware, path, host=b"attacker.example:8000")
    assert reached == []
    assert sent[0]["status"] == 403
    assert json.loads(sent[1]["body"])["detail"] == "Host de controle inválido."
    run(middleware, path)
    assert reached == [path]
    run(middleware, path, client=("10.0.0.5", 1))
    assert reached == [path]


def test_app_installs_local_only_middleware() -> None:
    from hardware_pulse.api.server import create_app
    from test_api import StubMonitor

    app = create_app(monitor=StubMonitor())
    assert any(m.cls is LocalOnlyMiddleware for m in app.user_middleware)


def test_diagnostic_mute_isolates_the_nine_genre_lines() -> None:
    from hardware_pulse.api.server import create_app
    from hardware_pulse.config import AppConfig
    from hardware_pulse.music.genres.profiles import ROLE_CHANNELS
    from hardware_pulse.music.mixer import LineMixer
    from test_api import StubMonitor, make_api_request

    class Audio:
        def __init__(self):
            self.channel_mutes = []

        def set_channel_muted(self, channel, muted):
            self.channel_mutes.append((channel, muted))

    class Composer:
        def get_genre_snapshot(self):
            return {"phrase": {}}

    audio = Audio()
    composer = Composer()
    composer.line_mixer = LineMixer(composer, audio)
    app = create_app(
        engine=audio,
        composer=composer,
        monitor=StubMonitor(),
        config=AppConfig(audio_diagnostics_enabled=True),
    )
    endpoint = next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == "/api/audio/diagnostics/roles/{instrument}"
    )
    for role in ("counter", "arpeggio", "reinforcement", "timpani"):
        path = f"/api/audio/diagnostics/roles/{role}"
        result = asyncio.run(endpoint(role, make_api_request("PUT", path, {"muted": True})))
        assert result["via"] == "line_mixer"
        assert (ROLE_CHANNELS[role], True) in audio.channel_mutes


def test_stats_sections_are_selective_and_default_is_unchanged() -> None:
    from fastapi import HTTPException

    from hardware_pulse.api.server import create_app
    from hardware_pulse.config import AppConfig
    from hardware_pulse.music.composer_engine import ComposerEngine
    from test_api import StubMonitor, stats_endpoint

    app = create_app(composer=ComposerEngine(seed=6), monitor=StubMonitor(), config=AppConfig())
    endpoint = stats_endpoint(app)
    full = asyncio.run(endpoint())
    only_music = asyncio.run(endpoint(sections="music"))
    assert set(only_music) == {"initialized", "telemetry", "music"}
    assert only_music["telemetry"] is None
    assert only_music["music"] == full["music"]
    assert "music" in full and "telemetry" in full
    for bad in ("", "music,kazoo"):
        with pytest.raises(HTTPException) as error:
            asyncio.run(endpoint(sections=bad))
        assert error.value.status_code == 422


def test_genres_package_imports_standalone_without_circular_import():
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-c", "import hardware_pulse.music.genres"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_middleware_rejects_oversized_bodies_declared_and_streamed() -> None:
    from hardware_pulse.api.server import MAX_REQUEST_BODY_BYTES

    reached = []

    async def app(scope, receive, send):
        while True:
            message = await receive()
            if not message.get("more_body"):
                break
        reached.append(scope["path"])

    middleware = LocalOnlyMiddleware(app)
    headers = [
        (b"host", b"127.0.0.1:8321"),
        (b"content-length", str(MAX_REQUEST_BODY_BYTES + 1).encode()),
    ]
    sent = []

    async def send(message):
        sent.append(message)

    async def one_chunk():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    scope = {"type": "http", "path": "/api/x", "headers": headers, "client": ("127.0.0.1", 1)}
    asyncio.run(middleware(scope, one_chunk, send))
    assert sent[0]["status"] == 413 and reached == []

    chunk = b"x" * (256 * 1024)

    async def endless():
        return {"type": "http.request", "body": chunk, "more_body": True}

    sent.clear()
    scope["headers"] = [(b"host", b"127.0.0.1:8321"), (b"transfer-encoding", b"chunked")]
    asyncio.run(middleware(scope, endless, send))
    assert sent[0]["status"] == 413 and reached == []
    sent.clear()
    scope["headers"] = [(b"host", b"127.0.0.1:8321"), (b"content-length", b"2")]
    asyncio.run(middleware(scope, one_chunk, send))
    assert reached == ["/api/x"]
