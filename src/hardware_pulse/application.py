"""Application startup, sequencer ownership, and coordinated component shutdown."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from hardware_pulse.audio.audio_engine import AudioEngine
from hardware_pulse.audio.diagnostic_sessions import AudioDiagnosticSessionController
from hardware_pulse.config import AppConfig, ConfigurationError, MusicalMappingConfig
from hardware_pulse.contracts import AudioBackend, CompositionEngine, TelemetryCollector
from hardware_pulse.music.composer_engine import ComposerEngine
from hardware_pulse.music.composition import AutonomousComposerEngine
from hardware_pulse.music.event_diagnostics import MusicalEventDiagnostics
from hardware_pulse.music.event_timeline import EventTimeline
from hardware_pulse.music.lead_event_capture import LeadEventCapture
from hardware_pulse.music.mixer import LineMixer
from hardware_pulse.music.orchestration import OrchestratedComposerEngine, OrchestrationEngine
from hardware_pulse.music.playback import PlaybackController
from hardware_pulse.music.scheduler import MusicalScheduler
from hardware_pulse.music.sequencer import CompositionSequencer
from hardware_pulse.telemetry.musical_mapping import DIMENSIONS, MusicalTelemetryMapper
from hardware_pulse.telemetry.sampler import TelemetrySampler

logger = logging.getLogger(__name__)


def music_loop(
    engine: AudioBackend,
    composer: CompositionEngine,
    monitor: TelemetryCollector | None = None,
    *,
    stop_event: threading.Event | None = None,
) -> None:
    """Compatibility loop backed by the deadline scheduler; caller owns shutdown."""
    stop = stop_event or threading.Event()
    mapping_engine: MusicalTelemetryMapper | None = None
    mapping_thread: threading.Thread | None = None
    composer_config = getattr(composer, "config", None)
    autonomous = getattr(composer_config, "mode", None) == "autonomous"
    if monitor is not None:
        monitor.start()
        if callable(getattr(composer, "apply_mapping_snapshot", None)):
            consumed_dimensions = (
                frozenset(DIMENSIONS) if autonomous else frozenset({"energy", "tension"})
            )
            mapping_engine = MusicalTelemetryMapper(
                MusicalMappingConfig(), composer_dimensions=consumed_dimensions
            )
            initial_snapshot = monitor.get_snapshot()
            mapping_engine.process(
                initial_snapshot,
                now_monotonic=max(time.monotonic(), initial_snapshot.created_monotonic),
            )
            composer.apply_mapping_snapshot(mapping_engine.get_snapshot())
        else:
            composer.update_composition_state(monitor.get_snapshot())
        engine.update_effects(composer.tension, composer.state)

        if mapping_engine is not None:

            def update_mapping() -> None:
                interval = mapping_engine.config.update_interval_seconds
                while not stop.wait(interval):
                    try:
                        telemetry_snapshot = monitor.get_snapshot()
                        mapping_snapshot = mapping_engine.process(
                            telemetry_snapshot,
                            now_monotonic=max(
                                time.monotonic(), telemetry_snapshot.created_monotonic
                            ),
                        )
                        if autonomous:
                            composer.apply_mapping_snapshot(mapping_snapshot)
                    except Exception:
                        logger.exception("Falha isolada no mapeamento da music_loop.")

            mapping_thread = threading.Thread(
                target=update_mapping,
                name="hardware-pulse-musical-mapping",
                daemon=False,
            )
            mapping_thread.start()

    scheduler = MusicalScheduler(engine, composer.bpm)
    composer_start = getattr(composer, "start", None)
    if callable(composer_start):
        composer_start()
    scheduler.start()

    def update_for_next_step() -> None:
        if monitor is not None:
            if mapping_engine is None:
                if not autonomous:
                    composer.update_composition_state(monitor.get_snapshot())
            elif not autonomous:
                mapping_snapshot = mapping_engine.get_snapshot()
                if mapping_snapshot is not None:
                    composer.apply_mapping_snapshot(mapping_snapshot)
            engine.update_effects(composer.tension, composer.state)

    sequencer = CompositionSequencer(
        composer,
        scheduler,
        after_step=update_for_next_step if monitor is not None else None,
    )
    try:
        sequencer.run(stop)
    finally:
        stop.set()
        if mapping_thread is not None and mapping_thread is not threading.current_thread():
            mapping_thread.join(timeout=5.0)
        scheduler.stop()
        composer_stop = getattr(composer, "stop", None)
        if callable(composer_stop):
            composer_stop()


def _fan_out(observers: list):
    """One observer slot, several consumers; a single consumer is used directly."""
    if len(observers) == 1:
        return observers[0]
    observers = tuple(observers)

    def observe(*args, **kwargs) -> None:
        for observer in observers:
            observer(*args, **kwargs)

    return observe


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
        mapping_engine: MusicalTelemetryMapper | None = None,
    ) -> None:
        if api_startup_timeout_seconds <= 0:
            raise ValueError("api_startup_timeout_seconds deve ser positivo.")
        self.config = config
        self.monitor = monitor
        self.composer = composer
        self.audio = audio
        orchestration = getattr(composer, "orchestration", None)
        if orchestration is not None:
            orchestration.set_audio_callbacks(
                controls=getattr(audio, "set_channel_controls", None),
                mute=getattr(audio, "set_channel_muted", None),
            )
            program_observer = getattr(audio, "set_orchestration_program_observer", None)
            if callable(program_observer):
                program_observer(orchestration.set_actual_program)
        # Dashboard: bounded dispatched-event record, line mixer and
        # playback controller, reachable by the API through the composer.
        self.event_timeline = EventTimeline()
        self.line_mixer = LineMixer(composer, audio)
        self.playback = PlaybackController(audio)
        setattr(self.composer, "event_timeline", self.event_timeline)
        setattr(self.composer, "line_mixer", self.line_mixer)
        setattr(self.composer, "playback_controller", self.playback)
        # Persisted dashboard preferences, applied over config defaults.
        self.preferences = None
        self.preferences_applied: dict | None = None
        if config.preferences_path is not None:
            from hardware_pulse.preferences import PreferencesStore, apply_preferences

            self.preferences = PreferencesStore(config.preferences_path)
            self.preferences.load()
            self.preferences_applied = apply_preferences(
                self.preferences, audio=audio, mixer=self.line_mixer, composer=composer
            )
            setattr(self.composer, "preferences_store", self.preferences)
            setattr(self.composer, "preferences_applied", self.preferences_applied)
        self.event_diagnostics = (
            MusicalEventDiagnostics() if config.audio_diagnostics_enabled else None
        )
        self.lead_capture = (
            LeadEventCapture(sample_rate=config.sample_rate)
            if config.audio_diagnostics_enabled
            else None
        )
        # Recordings library + manager fed by the same observers.
        self.recordings = None
        if config.recordings_path is not None:
            from hardware_pulse.recording.library import RecordingLibrary
            from hardware_pulse.recording.manager import RecordingManager

            try:
                self.recordings = RecordingManager(
                    RecordingLibrary(config.recordings_path),
                    audio=audio,
                    composer=composer,
                    config=config,
                )
            except OSError:
                logger.exception("Biblioteca de gravações indisponível; gravação desativada.")
            setattr(self.composer, "recording_manager", self.recordings)
        self.studio = None
        if callable(getattr(composer, "set_instrumentation", None)):
            from hardware_pulse.music.genres import GENRE_NAMES
            from hardware_pulse.studio import StudioController, StudioLibrary

            studio_path = (
                config.preferences_path.with_name("studio.json")
                if config.preferences_path is not None
                else None
            )
            library = StudioLibrary(studio_path, GENRE_NAMES)
            library.load()
            self.studio = StudioController(library, composer)
            self.studio.start()
            setattr(self.composer, "studio", self.studio)
        if self.event_diagnostics is not None:
            setattr(self.composer, "audio_event_diagnostics", self.event_diagnostics)
            setattr(self.audio, "lead_event_capture", self.lead_capture)
        render_observers = [
            observer
            for observer in (
                self.lead_capture.observe_render_event if self.lead_capture is not None else None,
                self.recordings.observe_render if self.recordings is not None else None,
            )
            if observer is not None
        ]
        if render_observers:
            observer_setter = getattr(self.audio, "set_midi_event_observer", None)
            if callable(observer_setter):
                observer_setter(_fan_out(render_observers))
        self.server_factory = server_factory
        self.scheduler_factory = scheduler_factory
        self.sequencer_factory = sequencer_factory
        self.api_startup_timeout_seconds = api_startup_timeout_seconds
        self.mapping_engine = mapping_engine
        if (
            self.mapping_engine is None
            and config.musical_mapping.enabled
            and callable(getattr(composer, "apply_mapping_snapshot", None))
        ):
            consumed_dimensions = (
                frozenset(DIMENSIONS)
                if config.composition.mode == "autonomous"
                else frozenset({"energy", "tension"})
            )
            self.mapping_engine = MusicalTelemetryMapper(
                config.musical_mapping, composer_dimensions=consumed_dimensions
            )
        elif self.mapping_engine is not None:
            consumed_dimensions = (
                frozenset(DIMENSIONS)
                if config.composition.mode == "autonomous"
                else frozenset({"energy", "tension"})
            )
            self.mapping_engine.configure_composer_dimensions(consumed_dimensions)
        self.stop_event = threading.Event()
        self.scheduler: MusicalScheduler | None = None
        self.sequencer: CompositionSequencer | None = None
        self.diagnostic_sessions: AudioDiagnosticSessionController | None = None
        self.server: Any | None = None
        self.server_thread: threading.Thread | None = None
        self.mapping_thread: threading.Thread | None = None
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
            self._refresh_mapping_once()
            self._start_mapping_worker()
            self._apply_composition_controls()
            composer_start = getattr(self.composer, "start", None)
            if callable(composer_start):
                composer_start()

            self._start_api_server()
            self.scheduler = self.scheduler_factory(self.audio, self.composer.bpm)
            self.scheduler.start(threaded=True)
            scheduler_observers = []
            if self.event_diagnostics is not None:
                setattr(self.composer, "audio_scheduler", self.scheduler)
                scheduler_observers.append(self.lead_capture.observe_scheduler_event)
            if self.recordings is not None:
                self.recordings.scheduler = self.scheduler
                scheduler_observers.append(self.recordings.observe_scheduler)
            if scheduler_observers:
                self.scheduler.event_observer = _fan_out(scheduler_observers)

            sequencer_options: dict[str, Any] = {
                "after_step": self._update_for_next_step,
                "event_observer": self._observe_musical_events,
                "lookahead_seconds": self.config.sequencer_lookahead_ms / 1000,
            }
            self.sequencer = self.sequencer_factory(
                self.composer, self.scheduler, **sequencer_options
            )
            self.playback.attach(self.sequencer)
            if self.event_diagnostics is not None:
                setattr(self.composer, "audio_sequencer", self.sequencer)
                self.diagnostic_sessions = AudioDiagnosticSessionController(
                    self.lead_capture,
                    self.audio,
                    self.scheduler,
                    self.sequencer,
                    self.config,
                )
                setattr(self.audio, "diagnostic_sessions", self.diagnostic_sessions)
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
        if self.diagnostic_sessions is not None:
            self.diagnostic_sessions.shutdown()
        self.stop_event.set()
        if self.studio is not None:
            self.studio.close()
        if self.recordings is not None:
            try:
                self.recordings.shutdown()
            except Exception:
                logger.exception("Falha ao finalizar gravações no encerramento.")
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

        if (
            self.mapping_thread is not None
            and self.mapping_thread is not threading.current_thread()
        ):
            self.mapping_thread.join(timeout=5.0)
            if self.mapping_thread.is_alive():
                logger.error("A thread de mapeamento não encerrou dentro do prazo de shutdown.")

        composer_stop = getattr(self.composer, "stop", None)
        if callable(composer_stop):
            try:
                composer_stop()
            except Exception:
                logger.exception("Falha ao encerrar o planejador do compositor.")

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
        self._apply_composition_controls()

    def _apply_composition_controls(self) -> None:
        mapping_snapshot = None
        if self.mapping_engine is None:
            if self.config.composition.mode != "autonomous":
                self.composer.update_composition_state(self.monitor.get_snapshot())
        else:
            mapping_snapshot = self.mapping_engine.get_snapshot()
            if mapping_snapshot is not None and self.config.composition.mode != "autonomous":
                self.composer.apply_mapping_snapshot(mapping_snapshot)
        update_musical_controls = getattr(self.audio, "update_musical_controls", None)
        if mapping_snapshot is not None and callable(update_musical_controls):
            update_musical_controls(mapping_snapshot)
        else:
            self.audio.update_effects(self.composer.tension, self.composer.state)

    def _refresh_mapping_once(self) -> None:
        if self.mapping_engine is None:
            if self.config.composition.mode != "autonomous":
                self.composer.update_composition_state(self.monitor.get_snapshot())
            return
        telemetry_snapshot = self.monitor.get_snapshot()
        now = max(time.monotonic(), telemetry_snapshot.created_monotonic)
        mapping_snapshot = self.mapping_engine.process(telemetry_snapshot, now_monotonic=now)
        self.composer.apply_mapping_snapshot(mapping_snapshot)

    def _observe_musical_events(self, events, absolute_step: int, composition_snapshot) -> None:
        self.event_timeline.observe(events, absolute_step)
        if self.recordings is not None:
            self.recordings.observe_step(events, absolute_step)
        if self.event_diagnostics is None:
            return
        get_mapping_snapshot = getattr(self.composer, "get_mapping_snapshot", None)
        mapping_snapshot = get_mapping_snapshot() if callable(get_mapping_snapshot) else None
        self.event_diagnostics.observe(
            events, absolute_step, composition_snapshot, mapping_snapshot
        )
        if self.lead_capture is not None:
            self.lead_capture.observe_step(
                events, absolute_step, composition_snapshot, mapping_snapshot
            )

    def _start_mapping_worker(self) -> None:
        if self.mapping_engine is None:
            return
        self.mapping_thread = threading.Thread(
            target=self._run_mapping_worker,
            name="hardware-pulse-musical-mapping",
            daemon=False,
        )
        self.mapping_thread.start()

    def _run_mapping_worker(self) -> None:
        interval = self.config.musical_mapping.update_interval_seconds
        while not self.stop_event.wait(interval):
            try:
                telemetry_snapshot = self.monitor.get_snapshot()
                now = max(time.monotonic(), telemetry_snapshot.created_monotonic)
                mapping_snapshot = self.mapping_engine.process(
                    telemetry_snapshot, now_monotonic=now
                )
                if self.config.composition.mode == "autonomous":
                    self.composer.apply_mapping_snapshot(mapping_snapshot)
            except Exception:
                logger.exception("Falha isolada ao processar snapshot de mapeamento musical.")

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
        if settings.composition.mode == "autonomous" and settings.longform.enabled:
            from hardware_pulse.music.longform.engine import LongFormComposerEngine

            composer = LongFormComposerEngine(
                settings.music, settings.composition, settings.genres, settings.longform
            )
        elif settings.composition.mode == "autonomous" and settings.genres.enabled:
            from hardware_pulse.music.genres.engine import GenreComposerEngine

            composer = GenreComposerEngine(settings.music, settings.composition, settings.genres)
        elif settings.composition.mode == "autonomous":
            autonomous_composer = AutonomousComposerEngine(settings.music, settings.composition)
            if settings.orchestration.enabled:
                orchestration = OrchestrationEngine(
                    settings.orchestration,
                    seed=settings.composition.seed,
                    bpm=settings.music.bpm,
                )
                composer = OrchestratedComposerEngine(autonomous_composer, orchestration)
            else:
                composer = autonomous_composer
        else:
            composer = ComposerEngine(
                settings.music,
                seed=settings.composition.seed if settings.audio_diagnostics_enabled else None,
            )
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
