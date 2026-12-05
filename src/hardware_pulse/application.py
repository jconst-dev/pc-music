"""Application startup, sequencer ownership, and coordinated component shutdown."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from hardware_pulse.audio.audio_engine import AudioEngine
from hardware_pulse.config import AppConfig, ConfigurationError
from hardware_pulse.contracts import AudioBackend, CompositionEngine, TelemetryCollector
from hardware_pulse.music.composer_engine import ComposerEngine
from hardware_pulse.music.scheduler import MusicalScheduler
from hardware_pulse.music.sequencer import CompositionSequencer
from hardware_pulse.telemetry.sampler import TelemetrySampler

logger = logging.getLogger(__name__)


def music_loop(
    engine: AudioBackend,
    composer: ComposerEngine,
    monitor: TelemetryCollector | None = None,
    *,
    stop_event: threading.Event | None = None,
) -> None:
    """Compatibility loop backed by the deadline scheduler; caller owns shutdown."""
    stop = stop_event or threading.Event()
    if monitor is not None:
        monitor.start()
        composer.update_composition_state(monitor.get_snapshot())
        engine.update_effects(composer.tension, composer.state)

    scheduler = MusicalScheduler(engine, composer.bpm)
    scheduler.start()

    def update_for_next_step() -> None:
        if monitor is not None:
            composer.update_composition_state(monitor.get_snapshot())
            engine.update_effects(composer.tension, composer.state)

    sequencer = CompositionSequencer(
        composer,
        scheduler,
        after_step=update_for_next_step if monitor is not None else None,
    )
    try:
        sequencer.run(stop)
    finally:
        scheduler.stop()


class ApplicationRuntime:
    """Own and stop the API, musical scheduler, MIDI backend, and telemetry lifecycle."""

    def __init__(
        self,
        config: AppConfig,
        monitor: TelemetryCollector,
        composer: CompositionEngine,
        audio: AudioBackend,
        *,
        server_factory: Callable[..., Any] | None = None,
        scheduler_factory: Callable[..., MusicalScheduler] = MusicalScheduler,
        sequencer_factory: Callable[..., CompositionSequencer] = CompositionSequencer,
        api_startup_timeout_seconds: float = 5.0,
    ) -> None:
        if api_startup_timeout_seconds <= 0:
            raise ValueError("api_startup_timeout_seconds deve ser positivo.")
        self.config = config
        self.monitor = monitor
        self.composer = composer
        self.audio = audio
        self.server_factory = server_factory
        self.scheduler_factory = scheduler_factory
        self.sequencer_factory = sequencer_factory
        self.api_startup_timeout_seconds = api_startup_timeout_seconds
        self.stop_event = threading.Event()
        self.scheduler: MusicalScheduler | None = None
        self.sequencer: CompositionSequencer | None = None
        self.server: Any | None = None
        self.server_thread: threading.Thread | None = None
        self.server_error: Exception | None = None
        self._server_exited = threading.Event()
        self._started = False
        self._closed = False
        self._lock = threading.RLock()

    def run(self) -> None:
        with self._lock:
            if self._started:
                raise RuntimeError("ApplicationRuntime só pode ser executado uma vez.")
            self._started = True

        try:
            self.monitor.start()
            self.composer.update_composition_state(self.monitor.get_snapshot())
            self.audio.update_effects(self.composer.tension, self.composer.state)

            self._start_api_server()
            self.scheduler = self.scheduler_factory(self.audio, self.composer.bpm)
            self.scheduler.start(threaded=True)

            self.sequencer = self.sequencer_factory(
                self.composer,
                self.scheduler,
                after_step=self._update_for_next_step,
            )
            self.sequencer.run(self.stop_event)
            if self.server_error is not None:
                raise RuntimeError("O servidor da API encerrou com erro.") from self.server_error
        except KeyboardInterrupt:
            logger.info("Interrupção recebida; encerrando a composição.")
        finally:
            self.stop()

    def stop(self) -> None:
        """Idempotently signal workers, release notes, and close owned resources."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self.stop_event.set()
            server = self.server
            server_thread = self.server_thread
            scheduler = self.scheduler

        if server is not None:
            server.should_exit = True

        if scheduler is not None:
            try:
                scheduler.stop()
            except Exception:
                logger.exception("Falha ao encerrar o scheduler; continuando a limpeza.")

        if server_thread is not None and server_thread is not threading.current_thread():
            server_thread.join(timeout=5.0)
            if server_thread.is_alive():
                if server is not None and hasattr(server, "force_exit"):
                    server.force_exit = True
                server_thread.join(timeout=2.0)
            if server_thread.is_alive():
                logger.error("A thread da API não encerrou dentro do prazo de shutdown.")

        try:
            self.audio.all_notes_off()
        except Exception:
            logger.exception("Falha no all-notes-off final da aplicação.")
        try:
            self.audio.shutdown()
        except Exception:
            logger.exception("Falha ao encerrar o backend de áudio.")
        try:
            self.monitor.shutdown()
        except Exception:
            logger.exception("Falha ao encerrar o sampler de telemetria.")

    def _update_for_next_step(self) -> None:
        self.composer.update_composition_state(self.monitor.get_snapshot())
        self.audio.update_effects(self.composer.tension, self.composer.state)

    def _start_api_server(self) -> None:
        if self.server_factory is None:
            from hardware_pulse.api.server import create_server

            factory = create_server
        else:
            factory = self.server_factory
        self.server = factory(self.audio, self.composer, self.monitor, self.config)
        self.server_thread = threading.Thread(
            target=self._serve_api,
            name="hardware-pulse-api",
            daemon=False,
        )
        self.server_thread.start()

        deadline = time.monotonic() + self.api_startup_timeout_seconds
        while time.monotonic() < deadline:
            if getattr(self.server, "started", False):
                logger.info(
                    "Dashboard disponível em http://%s:%s",
                    self.config.host,
                    self.config.port,
                )
                return
            if self.stop_event.is_set() or not self.server_thread.is_alive():
                break
            self.stop_event.wait(0.01)
        if self.server_error is not None:
            raise RuntimeError("O servidor da API não iniciou.") from self.server_error
        raise TimeoutError("O servidor da API não confirmou a inicialização dentro do prazo.")

    def _serve_api(self) -> None:
        try:
            self.server.run()
        except Exception as exc:
            self.server_error = exc
            logger.exception("A thread do servidor da API falhou.")
        finally:
            self._server_exited.set()
            if not self.stop_event.is_set() and self.server_error is None:
                self.server_error = RuntimeError("O servidor da API encerrou inesperadamente.")
            self.stop_event.set()


def main(config: AppConfig | None = None) -> None:
    try:
        settings = config or AppConfig.from_env()
    except ConfigurationError as exc:
        raise SystemExit(f"Configuração inválida: {exc}") from exc

    logging.basicConfig(
        level=settings.logging_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    monitor = TelemetrySampler(
        settings.telemetry_intervals, platform_options=settings.telemetry_platform
    )
    audio: AudioEngine | None = None
    runtime: ApplicationRuntime | None = None

    try:
        composer = ComposerEngine(settings.music)
        audio = AudioEngine(settings)
        runtime = ApplicationRuntime(settings, monitor, composer, audio)
        runtime.run()
    finally:
        if runtime is not None:
            runtime.stop()
        else:
            if audio is not None:
                try:
                    audio.all_notes_off()
                except Exception:
                    logger.exception("Falha no all-notes-off ao abortar a inicialização.")
                try:
                    audio.shutdown()
                except Exception:
                    logger.exception("Falha ao encerrar áudio após erro de inicialização.")
            try:
                monitor.shutdown()
            except Exception:
                logger.exception("Falha ao encerrar telemetria após erro de inicialização.")


if __name__ == "__main__":
    main()
