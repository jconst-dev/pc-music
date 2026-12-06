"""FastAPI adapter; imports no hardware backend during module import."""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from hardware_pulse.config import AppConfig
from hardware_pulse.contracts import AudioBackend, CompositionEngine, TelemetryCollector
from hardware_pulse.telemetry.sampler import TelemetrySampler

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
        from fastapi.responses import HTMLResponse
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

    app = FastAPI(title="Hardware Pulse", version="0.1.0", lifespan=lifespan)
    app.state.engine = engine
    app.state.composer = composer
    app.state.monitor = telemetry
    app.state.config = settings
    app.mount("/static", StaticFiles(directory=str(WEB_DIRECTORY)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def read_index() -> HTMLResponse:
        index_path = WEB_DIRECTORY / "index.html"
        return HTMLResponse(content=index_path.read_text(encoding="utf-8"))

    @app.get("/api/stats")
    async def get_stats() -> dict[str, Any]:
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
                "telemetry": snapshot.to_dict(now_monotonic),
            }
            audio_diagnostics = getattr(app.state.engine, "get_diagnostics", None)
            if callable(audio_diagnostics):
                result["audio"] = asdict(audio_diagnostics())
            if active_composer is not None:
                get_composition_snapshot = getattr(active_composer, "get_state_snapshot", None)
                if get_composition_snapshot is None:
                    raise TypeError("O compositor não oferece snapshot coerente do estado.")
                result["music"] = asdict(get_composition_snapshot())
                try:
                    get_mapping_snapshot = object.__getattribute__(
                        active_composer, "get_mapping_snapshot"
                    )
                except AttributeError:
                    get_mapping_snapshot = None
                if get_mapping_snapshot is not None:
                    mapping_snapshot = get_mapping_snapshot()
                    result["musical_mapping"] = (
                        None
                        if mapping_snapshot is None
                        else mapping_snapshot.to_dict(
                            max(now_monotonic, mapping_snapshot.created_monotonic)
                        )
                    )
            return result
        except Exception as exc:
            logger.exception("Falha ao atender /api/stats.")
            raise HTTPException(
                status_code=503,
                detail="Estado do sistema temporariamente indisponível.",
            ) from exc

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
