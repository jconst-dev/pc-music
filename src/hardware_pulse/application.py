"""Application startup and explicit component lifecycle."""

from __future__ import annotations

import logging
import threading
import time

from hardware_pulse.audio.audio_engine import AudioEngine
from hardware_pulse.config import AppConfig, ConfigurationError
from hardware_pulse.contracts import AudioBackend, CompositionEngine, TelemetryCollector
from hardware_pulse.music.composer_engine import ComposerEngine
from hardware_pulse.telemetry.system_monitor import SystemMonitor

logger = logging.getLogger(__name__)


def music_loop(
    engine: AudioBackend,
    composer: CompositionEngine,
    monitor: TelemetryCollector,
) -> None:
    step = 0
    while True:
        try:
            metrics = monitor.get_detailed_stats()
            state = composer.update_composition_state(metrics)
            engine.update_effects(composer.tension, state)
            notes = composer.get_next_step(step)
            for instrument, note, velocity in notes:
                engine.play_note(instrument, note, velocity)

            step = (step + 1) % 16
            time.sleep(60 / composer.bpm / 4)

            if step % 4 == 0:
                for note in range(128):
                    engine.stop_note("keys", note)
                    engine.stop_note("lead", note)
        except Exception:
            logger.exception("Erro no loop de música; retomando após uma pausa.")
            time.sleep(1)


def main(config: AppConfig | None = None) -> None:
    try:
        settings = config or AppConfig.from_env()
    except ConfigurationError as exc:
        raise SystemExit(f"Configuração inválida: {exc}") from exc

    logging.basicConfig(
        level=settings.logging_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    monitor = SystemMonitor()
    audio: AudioEngine | None = None

    try:
        monitor.start()
        composer = ComposerEngine(settings.music)
        audio = AudioEngine(settings)

        from hardware_pulse.api.server import run_server

        server_thread = threading.Thread(
            target=run_server,
            args=(audio, composer, monitor, settings),
            name="hardware-pulse-api",
            daemon=True,
        )
        server_thread.start()
        logger.info("Composição iniciada. Dashboard em http://%s:%s", settings.host, settings.port)
        music_loop(audio, composer, monitor)
    except KeyboardInterrupt:
        logger.info("Encerrando Hardware Pulse.")
    finally:
        if audio is not None:
            audio.shutdown()
        monitor.shutdown()


if __name__ == "__main__":
    main()
