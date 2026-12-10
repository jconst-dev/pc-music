"""FastAPI adapter; imports no hardware backend during module import."""

from __future__ import annotations

import ipaddress
import json
import logging
import mimetypes
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse

from hardware_pulse import __version__
from hardware_pulse.config import AppConfig
from hardware_pulse.contracts import AudioBackend, CompositionEngine, TelemetryCollector
from hardware_pulse.music.genres.profiles import GENRE_NAMES
from hardware_pulse.telemetry.sampler import TelemetrySampler

# Windows: mimetypes reads the registry, which commonly maps .js to text/plain;
# browsers then refuse the dashboard's ES modules. Pin the web asset types.
for _type, _extension in (
    ("text/javascript", ".js"),
    ("text/javascript", ".mjs"),
    ("text/css", ".css"),
    ("image/svg+xml", ".svg"),
):
    mimetypes.add_type(_type, _extension)

logger = logging.getLogger(__name__)
WEB_DIRECTORY = Path(__file__).resolve().parents[1] / "web"


def create_app(
    engine: AudioBackend | None = None,
    composer: CompositionEngine | None = None,
    monitor: TelemetryCollector | None = None,
    config: AppConfig | None = None,
) -> Any:
    """Build the API explicitly so package imports do not require audio devices."""
    try:
        from fastapi import FastAPI, HTTPException
        from fastapi.staticfiles import StaticFiles
    except ImportError as exc:
        raise RuntimeError(
            "FastAPI não está instalado. Instale as dependências principais do projeto."
        ) from exc

    settings = config or AppConfig.from_env()
    telemetry = monitor or TelemetrySampler(
        settings.telemetry_intervals, platform_options=settings.telemetry_platform
    )
    if not WEB_DIRECTORY.is_dir():
        raise RuntimeError(f"Arquivos web do pacote não encontrados: {WEB_DIRECTORY}")

    @asynccontextmanager
    async def lifespan(app_instance):
        active_monitor = app_instance.state.monitor
        try:
            active_monitor.start()
            yield
        finally:
            active_monitor.shutdown()

    app = FastAPI(
        title="Hardware Pulse",
        version=__version__,
        lifespan=lifespan,
        **_no_external_telemetry(FastAPI),
    )
    app.state.engine = engine
    app.state.composer = composer
    app.state.monitor = telemetry
    app.state.config = settings
    app.mount("/static", StaticFiles(directory=str(WEB_DIRECTORY)), name="static")
    # Every route — page, static files, /api/stats, OpenAPI — is local-only, not
    # just the control routes: the dashboard exposes host telemetry.
    app.add_middleware(LocalOnlyMiddleware)

    @app.get("/", response_class=HTMLResponse)
    async def read_index() -> HTMLResponse:
        index_path = WEB_DIRECTORY / "index.html"
        return HTMLResponse(content=index_path.read_text(encoding="utf-8"))

    @app.get("/api/stats")
    async def get_stats(
        telemetry: bool = True, compact: bool = False, sections: str | None = None
    ) -> dict[str, Any]:
        # Optional ``sections=a,b`` computes only those sections
        # (the default response is unchanged). Unknown names → 422.
        wanted: set[str] | None = None
        if sections is not None:
            wanted = {name.strip() for name in sections.split(",") if name.strip()}
            unknown = wanted - STATS_SECTIONS
            if unknown or not wanted:
                raise HTTPException(
                    status_code=422,
                    detail=f"sections aceita: {', '.join(sorted(STATS_SECTIONS))}.",
                )

        def want(name: str) -> bool:
            return wanted is None or name in wanted

        try:
            active_monitor = app.state.monitor
            active_composer = app.state.composer
            get_snapshot = getattr(active_monitor, "get_snapshot", None)
            if get_snapshot is None:
                raise TypeError("O sampler não oferece snapshots imutáveis de telemetria.")
            snapshot = get_snapshot()
            now_monotonic = getattr(active_monitor, "clock", time.monotonic)()
            result = {
                "initialized": snapshot.snapshot_id > 0,
                "telemetry": snapshot.to_dict(now_monotonic)
                if telemetry and want("telemetry")
                else None,
            }
            audio_diagnostics = getattr(app.state.engine, "get_diagnostics", None)
            if callable(audio_diagnostics) and want("audio"):
                result["audio"] = asdict(audio_diagnostics())
            if settings.audio_diagnostics_enabled and want("audio_diagnostics"):
                diagnostic_state = getattr(app.state.engine, "get_diagnostic_state", None)
                if callable(diagnostic_state):
                    result["audio_diagnostics"] = diagnostic_state()
                event_diagnostics = getattr(active_composer, "audio_event_diagnostics", None)
                if event_diagnostics is not None:
                    result["musical_events"] = event_diagnostics.snapshot()
                scheduler = getattr(active_composer, "audio_scheduler", None)
                if scheduler is not None:
                    result["scheduler"] = asdict(scheduler.snapshot())
                sequencer = getattr(active_composer, "audio_sequencer", None)
                if sequencer is not None:
                    result["sequencer"] = asdict(sequencer.snapshot())
            if active_composer is not None:
                try:
                    orchestration_snapshot = object.__getattribute__(
                        active_composer, "get_orchestration_snapshot"
                    )
                except AttributeError:
                    orchestration_snapshot = None
                if callable(orchestration_snapshot) and want("orchestration"):
                    result["orchestration"] = orchestration_snapshot()
                genre_snapshot = getattr(type(active_composer), "get_genre_snapshot", None)
                if callable(genre_snapshot) and want("genre"):
                    result["genre"] = active_composer.get_genre_snapshot()
                longform_snapshot = getattr(type(active_composer), "get_longform_snapshot", None)
                if callable(longform_snapshot) and want("longform"):
                    result["longform"] = active_composer.get_longform_snapshot()
                get_composition_snapshot = getattr(active_composer, "get_state_snapshot", None)
                if get_composition_snapshot is None:
                    raise TypeError("O compositor não oferece snapshot coerente do estado.")
                if want("music"):
                    result["music"] = asdict(get_composition_snapshot())
                try:
                    get_mapping_snapshot = object.__getattribute__(
                        active_composer, "get_mapping_snapshot"
                    )
                except AttributeError:
                    get_mapping_snapshot = None
                if get_mapping_snapshot is not None and want("musical_mapping"):
                    mapping_snapshot = get_mapping_snapshot()
                    result["musical_mapping"] = (
                        None
                        if mapping_snapshot is None
                        else mapping_snapshot.to_dict(
                            max(now_monotonic, mapping_snapshot.created_monotonic)
                        )
                    )
                    mapping = result["musical_mapping"]
                    if compact and mapping is not None:
                        # Dashboard polling: keep dimensions, summarise bulky detail.
                        for key in ("features", "normalized_signals", "rejections"):
                            mapping[f"{key}_count"] = len(mapping.pop(key, None) or ())
            return result
        except Exception as exc:
            logger.exception("Falha ao atender /api/stats.")
            raise HTTPException(
                status_code=503,
                detail="Estado do sistema temporariamente indisponível.",
            ) from exc

    def require_local_control_request(request: Request) -> None:
        client_host = None if request.client is None else request.client.host
        violation = local_request_violation(
            client_host, request.url.hostname, request.headers.get("origin"), request.url.netloc
        )
        if violation is not None:
            raise HTTPException(status_code=403, detail=violation)

    if settings.genres.enabled:

        def require_genre_composer() -> Any:
            composer = app.state.composer
            if not callable(getattr(type(composer), "get_genre_snapshot", None)):
                raise HTTPException(status_code=409, detail="Compositor de gêneros inativo.")
            return composer

        @app.get("/api/genre")
        async def get_genre_state(request: Request) -> dict[str, Any]:
            require_local_control_request(request)
            return require_genre_composer().get_genre_snapshot()

        @app.put("/api/genre")
        async def set_genre_selection(request: Request) -> dict[str, Any]:
            require_local_control_request(request)
            composer = require_genre_composer()
            try:
                payload = await request.json()
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="JSON inválido.") from exc
            if not isinstance(payload, dict) or set(payload) - {"mode", "genre", "allowed"}:
                raise HTTPException(status_code=400, detail="Use mode, genre e allowed.")
            mode = payload.get("mode")
            genre = payload.get("genre")
            allowed = payload.get("allowed") or []
            if (
                mode not in {"manual", "auto"}
                or (genre is not None and not isinstance(genre, str))
                or not isinstance(allowed, list)
                or any(not isinstance(item, str) for item in allowed)
                or len(allowed) > len(GENRE_NAMES)
            ):
                raise HTTPException(status_code=400, detail="Seleção de gênero inválida.")
            try:
                return composer.set_genre_mode(mode, genre=genre, allowed=tuple(allowed))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    if settings.longform.enabled:

        def require_longform_composer() -> Any:
            composer = app.state.composer
            if not callable(getattr(type(composer), "get_longform_snapshot", None)):
                raise HTTPException(status_code=409, detail="Composição de longo prazo inativa.")
            return composer

        @app.get("/api/longform")
        async def get_longform_state(request: Request) -> dict[str, Any]:
            require_local_control_request(request)
            return require_longform_composer().get_longform_snapshot()

        @app.post("/api/longform/new-composition")
        async def request_new_composition(request: Request) -> dict[str, Any]:
            require_local_control_request(request)
            return require_longform_composer().request_new_composition()

    if settings.orchestration.enabled:

        def require_orchestration() -> Any:
            snapshot = getattr(app.state.composer, "get_orchestration_snapshot", None)
            if not callable(snapshot):
                raise HTTPException(status_code=503, detail="Orquestração não inicializada.")
            return app.state.composer

        @app.get("/api/orchestration")
        async def get_orchestration(request: Request) -> dict[str, Any]:
            require_local_control_request(request)
            composer = require_orchestration()
            return composer.get_orchestration_snapshot()

        @app.put("/api/orchestration/roles/{role}/mute")
        async def set_orchestration_role_mute(role: str, request: Request) -> dict[str, Any]:
            require_local_control_request(request)
            composer = require_orchestration()
            body = await request.json()
            muted = body.get("muted") if isinstance(body, dict) else None
            setter = getattr(composer, "set_role_muted", None)
            if role not in {"keys", "pad", "bass", "lead", "drums"}:
                raise HTTPException(status_code=404, detail="Papel musical desconhecido.")
            if not isinstance(muted, bool) or not callable(setter):
                raise HTTPException(status_code=422, detail="Informe muted como booleano.")
            try:
                setter(role, muted)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {"role": role, "muted": muted}

        @app.put("/api/orchestration/solo")
        async def set_orchestration_solo(request: Request) -> dict[str, Any]:
            require_local_control_request(request)
            composer = require_orchestration()
            body = await request.json()
            role = body.get("role") if isinstance(body, dict) else None
            setter = getattr(composer, "set_solo", None)
            if role is not None and role not in {"keys", "pad", "bass", "lead", "drums"}:
                raise HTTPException(status_code=422, detail="Papel musical desconhecido.")
            if not callable(setter):
                raise HTTPException(status_code=503, detail="Solo não disponível.")
            setter(role)
            return {"solo": role}

        @app.put("/api/orchestration/roles/{role}/mix")
        async def set_orchestration_role_mix(role: str, request: Request) -> dict[str, Any]:
            require_local_control_request(request)
            composer = require_orchestration()
            body = await request.json()
            if role not in {"keys", "pad", "bass", "lead", "drums"} or not isinstance(body, dict):
                raise HTTPException(status_code=422, detail="Papel ou corpo inválido.")
            volume = body.get("volume")
            pan = body.get("pan")
            if volume is not None and (isinstance(volume, bool) or not isinstance(volume, int)):
                raise HTTPException(status_code=422, detail="volume deve ser inteiro 0..127.")
            if pan is not None and (isinstance(pan, bool) or not isinstance(pan, int)):
                raise HTTPException(status_code=422, detail="pan deve ser inteiro 0..127.")
            setter = getattr(composer, "set_role_mix", None)
            if not callable(setter):
                raise HTTPException(status_code=503, detail="Mixagem por papel não disponível.")
            try:
                setter(role, volume=volume, pan=pan)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {"role": role, "volume": volume, "pan": pan}

    if settings.audio_diagnostics_enabled:

        def require_local_diagnostic_request(request: Request) -> None:
            require_local_control_request(request)

        @app.get("/api/audio/diagnostics")
        async def get_audio_diagnostics(request: Request) -> dict[str, Any]:
            require_local_diagnostic_request(request)
            getter = getattr(app.state.engine, "get_diagnostic_state", None)
            if not callable(getter):
                raise HTTPException(
                    status_code=503,
                    detail="Backend não oferece diagnóstico de áudio.",
                )
            return getter()

        @app.put("/api/audio/diagnostics/roles/{instrument}")
        async def set_role_mute(instrument: str, request: Request) -> dict[str, Any]:
            require_local_diagnostic_request(request)
            body = await request.json()
            muted = body.get("muted") if isinstance(body, dict) else None
            mixer = getattr(app.state.composer, "line_mixer", None)
            if (
                instrument not in {"keys", "pad", "bass", "lead", "drums"}
                and mixer is not None
                and f"line:{instrument}" in mixer.channel_map()
            ):
                # The nine genre/long-form lines (counter, arpeggio,
                # reinforcement, timpani, ...) are isolated by channel mute, which
                # releases sounding notes on the synth owner.
                if not isinstance(muted, bool):
                    raise HTTPException(status_code=422, detail="Informe muted como booleano.")
                result = mixer.set_muted(f"line:{instrument}", muted)
                return {"instrument": instrument, "muted": muted, "via": "line_mixer", **result}
            setter = getattr(app.state.composer, "set_role_muted", None)
            if not callable(setter):
                setter = getattr(app.state.engine, "set_role_muted", None)
            if not callable(setter):
                raise HTTPException(status_code=503, detail="Backend não oferece mute por papel.")
            if instrument not in {"keys", "pad", "bass", "lead", "drums"}:
                raise HTTPException(status_code=404, detail="Papel musical desconhecido.")
            if not isinstance(muted, bool):
                raise HTTPException(status_code=422, detail="Informe muted como booleano.")
            try:
                setter(instrument, muted)
            except Exception as exc:
                logger.exception("Falha ao alterar mute diagnóstico de %s.", instrument)
                raise HTTPException(
                    status_code=503, detail="Não foi possível alterar o mute."
                ) from exc
            return {"instrument": instrument, "muted": muted}

        @app.put("/api/audio/diagnostics/effects")
        async def set_effect_selection(request: Request) -> dict[str, Any]:
            require_local_diagnostic_request(request)
            body = await request.json()
            effects = body.get("effects") if isinstance(body, dict) else None
            setter = getattr(app.state.engine, "set_effect_selection", None)
            if not callable(setter):
                raise HTTPException(
                    status_code=503,
                    detail="Backend não oferece seleção de efeitos.",
                )
            if not isinstance(effects, list) or any(not isinstance(name, str) for name in effects):
                raise HTTPException(
                    status_code=422, detail="effects precisa ser uma lista de nomes."
                )
            try:
                setter(effects)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except Exception as exc:
                logger.exception("Falha ao alterar a cadeia DSP diagnóstica.")
                raise HTTPException(
                    status_code=503, detail="Não foi possível alterar os efeitos."
                ) from exc
            return {"effects": effects, "bypass": not effects}

        def require_diagnostic_sessions():
            sessions = getattr(app.state.engine, "diagnostic_sessions", None)
            if sessions is None:
                raise HTTPException(
                    status_code=503,
                    detail="Sessões de diagnóstico ainda não estão disponíveis.",
                )
            return sessions

        @app.get("/api/audio/diagnostics/session")
        async def get_audio_diagnostic_session(request: Request) -> dict[str, Any]:
            require_local_diagnostic_request(request)
            return require_diagnostic_sessions().snapshot()

        @app.post("/api/audio/diagnostics/capture")
        async def start_lead_event_capture(request: Request) -> dict[str, Any]:
            require_local_diagnostic_request(request)
            body = await request.json()
            duration = body.get("duration_seconds", 60) if isinstance(body, dict) else None
            if isinstance(duration, bool) or not isinstance(duration, int):
                raise HTTPException(status_code=422, detail="duration_seconds deve ser inteiro.")
            try:
                return require_diagnostic_sessions().start_capture(duration)
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        @app.put("/api/audio/diagnostics/capture/stop")
        async def stop_lead_event_capture(request: Request) -> dict[str, Any]:
            require_local_diagnostic_request(request)
            return require_diagnostic_sessions().stop_capture()

        @app.get("/api/audio/diagnostics/capture/report")
        async def get_lead_capture_report(request: Request) -> dict[str, Any]:
            require_local_diagnostic_request(request)
            return require_diagnostic_sessions().capture_report()

        async def diagnostic_program_request(request: Request) -> tuple[Any, int]:
            require_local_diagnostic_request(request)
            body = await request.json()
            program = body.get("program_index_0_based") if isinstance(body, dict) else None
            if isinstance(program, bool) or not isinstance(program, int):
                raise HTTPException(
                    status_code=422, detail="program_index_0_based deve ser inteiro."
                )
            return require_diagnostic_sessions(), program

        @app.post("/api/audio/diagnostics/replay")
        async def replay_captured_lead(request: Request) -> dict[str, Any]:
            sessions, program = await diagnostic_program_request(request)
            try:
                return sessions.start_replay(program)
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        @app.post("/api/audio/diagnostics/synth-tests")
        async def run_controlled_synth_tests(request: Request) -> dict[str, Any]:
            sessions, program = await diagnostic_program_request(request)
            try:
                return sessions.start_synth_tests(program)
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        @app.post("/api/audio/diagnostics/offline-render")
        async def render_lead_capture_offline(request: Request) -> dict[str, Any]:
            sessions, program = await diagnostic_program_request(request)
            try:
                return sessions.start_offline_render(program)
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        @app.put("/api/audio/diagnostics/job/stop")
        async def stop_diagnostic_job(request: Request) -> dict[str, Any]:
            require_local_diagnostic_request(request)
            return require_diagnostic_sessions().stop_job()

        @app.post("/api/audio/diagnostics/restore")
        async def restore_diagnostic_configuration(request: Request) -> dict[str, Any]:
            require_local_diagnostic_request(request)
            try:
                return require_diagnostic_sessions().restore_configuration()
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc

        @app.get("/api/audio/diagnostics/offline-render.wav")
        async def download_offline_diagnostic_render(request: Request):
            require_local_diagnostic_request(request)
            path = require_diagnostic_sessions().offline_render_path()
            if path is None:
                raise HTTPException(status_code=404, detail="WAV diagnóstico indisponível.")
            return FileResponse(
                path,
                media_type="audio/wav",
                headers={"Content-Disposition": f'inline; filename="{path.name}"'},
            )

    from hardware_pulse.api.dashboard import register_dashboard_routes

    register_dashboard_routes(app, settings, require_local_control_request)

    from hardware_pulse.api.recordings import register_recording_routes

    register_recording_routes(app, require_local_control_request)

    from hardware_pulse.api.studio import register_studio_routes

    register_studio_routes(app, require_local_control_request)

    return app


def create_server(
    engine: AudioBackend,
    composer: CompositionEngine,
    monitor: TelemetryCollector,
    config: AppConfig,
    *,
    app: Any | None = None,
) -> Any:
    try:
        import uvicorn
    except ImportError as exc:
        message = "Uvicorn não está instalado. Instale as dependências principais."
        raise RuntimeError(message) from exc

    return uvicorn.Server(
        uvicorn.Config(
            app or create_app(engine, composer, monitor, config),
            host=config.host,
            port=config.port,
            log_level=config.logging_level.lower(),
        )
    )


def run_server(
    engine: AudioBackend,
    composer: CompositionEngine,
    monitor: TelemetryCollector,
    config: AppConfig,
    *,
    app: Any | None = None,
) -> None:
    create_server(engine, composer, monitor, config, app=app).run()


STATS_SECTIONS = frozenset(
    {
        "telemetry",
        "audio",
        "audio_diagnostics",
        "orchestration",
        "genre",
        "longform",
        "music",
        "musical_mapping",
    }
)


def _is_loopback_name(name: str | None) -> bool:
    if name is None:
        return False
    if name.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(name.strip("[]")).is_loopback
    except ValueError:
        return False


def local_request_violation(
    client_host: str | None, host_name: str | None, origin: str | None, netloc: str
) -> str | None:
    """Reason a request is not a same-machine, same-origin request, or ``None``.

    Checks the peer address, the Host header (DNS rebinding: a rebound page's
    same-origin GET carries no Origin but names the attacker's domain) and, when
    present, the Origin, which must be loopback and equal to the Host.
    """
    if not _is_loopback_name(client_host):
        return "Controle disponível somente localmente."
    if not _is_loopback_name(host_name):
        return "Host de controle inválido."
    if origin:
        parsed = urlparse(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not _is_loopback_name(parsed.hostname)
            or parsed.netloc.lower() != netloc.lower()
        ):
            return "Origem de controle inválida."
    return None


class LocalOnlyMiddleware:
    """Pure ASGI middleware applying ``local_request_violation`` to all HTTP requests."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {key.decode("latin-1").lower(): value for key, value in scope.get("headers", ())}
        host_header = headers.get("host", b"").decode("latin-1")
        host_name = urlparse(f"//{host_header}").hostname if host_header else None
        origin = headers.get("origin")
        client = scope.get("client")
        violation = local_request_violation(
            None if client is None else client[0],
            host_name,
            None if origin is None else origin.decode("latin-1"),
            host_header,
        )
        if violation is None:
            length = headers.get("content-length", b"0").decode("latin-1")
            if not length.isdigit() or int(length) > MAX_REQUEST_BODY_BYTES:
                await _reject(send, 413, "Corpo da requisição grande demais.")
                return
            try:
                await self.app(scope, _bounded_receive(receive), send)
            except _BodyTooLarge:
                await _reject(send, 413, "Corpo da requisição grande demais.")
            return
        await _reject(send, 403, violation)


MAX_REQUEST_BODY_BYTES = 1024 * 1024


class _BodyTooLarge(Exception):
    pass


def _bounded_receive(receive):
    """Stop reading a (chunked) body once it exceeds MAX_REQUEST_BODY_BYTES."""
    received = 0

    async def wrapper():
        nonlocal received
        message = await receive()
        if message.get("type") == "http.request":
            received += len(message.get("body", b""))
            if received > MAX_REQUEST_BODY_BYTES:
                raise _BodyTooLarge
        return message

    return wrapper


async def _reject(send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _no_external_telemetry(fastapi_class: Any) -> dict[str, Any]:
    """The API is local-only and exposes host telemetry: FastAPI's built-in
    OpenTelemetry instrumentation (spans, metrics, logs and OTLP auto-export via
    ``FASTAPI_OTEL_AUTO_CONFIGURE``) stays off. Older FastAPI has no such option."""
    import inspect

    if "telemetry" not in inspect.signature(fastapi_class.__init__).parameters:
        return {}
    return {
        "telemetry": {
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
        }
    }
