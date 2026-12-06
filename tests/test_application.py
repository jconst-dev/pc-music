import threading
import time
from datetime import datetime, timezone

import pytest

from hardware_pulse.application import ApplicationRuntime
from hardware_pulse.config import AppConfig, CompositionConfig, MusicalMappingConfig
from hardware_pulse.music.composer_engine import ComposerEngine
from hardware_pulse.telemetry.collectors.system import detect_environment
from hardware_pulse.telemetry.models import TelemetrySnapshot


class StubMonitor:
    def __init__(self) -> None:
        self.started = 0
        self.shutdowns = 0
        self.snapshot_calls = 0

    def start(self) -> None:
        self.started += 1

    def get_snapshot(self) -> TelemetrySnapshot:
        self.snapshot_calls += 1
        now = time.monotonic()
        return TelemetrySnapshot(
            0,
            now,
            datetime.now(timezone.utc),
            detect_environment(),
            (),
            (),
        )

    def shutdown(self) -> None:
        self.shutdowns += 1


class StubAudio:
    def __init__(self) -> None:
        self.all_notes_off_calls = 0
        self.shutdowns = 0

    def update_effects(self, tension: float, state: str) -> None:
        pass

    def play_note(self, instrument: str, pitch: int, velocity: int) -> None:
        pass

    def stop_note(self, instrument: str, pitch: int) -> None:
        pass

    def all_notes_off(self) -> None:
        self.all_notes_off_calls += 1

    def shutdown(self) -> None:
        self.shutdowns += 1


class StubServer:
    def __init__(self) -> None:
        self.started = False
        self.should_exit = False
        self.force_exit = False

    def run(self) -> None:
        self.started = True
        while not self.should_exit:
            time.sleep(0.001)


class FailingSequencer:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def run(self, stop_event: threading.Event) -> None:
        raise RuntimeError("sequence failed")


class InterruptingSequencer:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def run(self, stop_event: threading.Event) -> None:
        raise KeyboardInterrupt


def create_runtime(sequencer_factory):
    monitor = StubMonitor()
    audio = StubAudio()
    composer = ComposerEngine(seed=5)
    servers = []

    def server_factory(*args):
        server = StubServer()
        servers.append(server)
        return server

    runtime = ApplicationRuntime(
        AppConfig(),
        monitor,
        composer,
        audio,
        server_factory=server_factory,
        sequencer_factory=sequencer_factory,
        api_startup_timeout_seconds=1,
    )
    return runtime, monitor, audio, servers


def test_runtime_cleans_up_components_and_threads_after_sequencer_exception() -> None:
    runtime, monitor, audio, servers = create_runtime(FailingSequencer)

    with pytest.raises(RuntimeError, match="sequence failed"):
        runtime.run()

    assert monitor.started == 1
    assert monitor.shutdowns == 1
    assert audio.all_notes_off_calls >= 2
    assert audio.shutdowns == 1
    assert servers[0].should_exit
    assert runtime.server_thread is not None and not runtime.server_thread.is_alive()
    assert runtime.mapping_thread is not None and not runtime.mapping_thread.is_alive()
    assert runtime.scheduler is not None and not runtime.scheduler._worker.is_alive()


def test_runtime_handles_keyboard_interrupt_and_stop_is_idempotent() -> None:
    runtime, monitor, audio, servers = create_runtime(InterruptingSequencer)

    runtime.run()
    runtime.stop()

    assert monitor.shutdowns == 1
    assert audio.shutdowns == 1
    assert servers[0].should_exit
    assert runtime.server_thread is not None and not runtime.server_thread.is_alive()


def test_api_server_failure_stops_music_and_releases_components() -> None:
    runtime, monitor, audio, servers = create_runtime(FailingSequencer)

    def failed_server_factory(*args):
        class FailedServer:
            started = False
            should_exit = False
            force_exit = False

            def run(self) -> None:
                raise OSError("port unavailable")

        server = FailedServer()
        servers.append(server)
        return server

    runtime.server_factory = failed_server_factory

    with pytest.raises(RuntimeError, match="servidor da API não iniciou"):
        runtime.run()

    assert monitor.shutdowns == 1
    assert audio.shutdowns == 1
    assert runtime.scheduler is None
    assert runtime.server_thread is not None and not runtime.server_thread.is_alive()


def test_autonomous_mapping_updates_happen_off_the_sequencer_step_path() -> None:
    class MappingAwareComposer:
        bpm = 80
        tension = 50.0
        state = "COMPOSING"

        def __init__(self) -> None:
            self.applied = []
            self.raw_updates = 0

        def apply_mapping_snapshot(self, snapshot) -> None:
            self.applied.append(snapshot)

        def update_composition_state(self, snapshot) -> None:
            self.raw_updates += 1

    class MappingEngine:
        def __init__(self) -> None:
            self.snapshot = object()

        def configure_composer_dimensions(self, _dimensions) -> None:
            pass

        def process(self, _telemetry, *, now_monotonic):
            return self.snapshot

        def get_snapshot(self):
            return self.snapshot

    class OnePassStop:
        def __init__(self) -> None:
            self.wait_count = 0

        def wait(self, _timeout: float) -> bool:
            self.wait_count += 1
            return self.wait_count > 1

    composer = MappingAwareComposer()
    mapping_engine = MappingEngine()
    audio = StubAudio()
    runtime = ApplicationRuntime(
        AppConfig(composition=CompositionConfig(mode="autonomous")),
        StubMonitor(),
        composer,
        audio,
        mapping_engine=mapping_engine,
    )

    runtime._update_for_next_step()
    assert composer.applied == []
    assert composer.raw_updates == 0

    runtime.stop_event = OnePassStop()
    runtime._run_mapping_worker()
    assert composer.applied == [mapping_engine.snapshot]
    assert composer.raw_updates == 0


def test_autonomous_mode_does_not_pass_raw_telemetry_when_mapping_is_disabled() -> None:
    class RawTelemetryRejectingComposer:
        bpm = 80
        tension = 50.0
        state = "COMPOSING"

        def __init__(self) -> None:
            self.raw_updates = 0

        def apply_mapping_snapshot(self, _snapshot) -> None:
            pass

        def update_composition_state(self, _snapshot) -> None:
            self.raw_updates += 1

    monitor = StubMonitor()
    composer = RawTelemetryRejectingComposer()
    runtime = ApplicationRuntime(
        AppConfig(
            composition=CompositionConfig(mode="autonomous"),
            musical_mapping=MusicalMappingConfig(enabled=False),
        ),
        monitor,
        composer,
        StubAudio(),
    )

    runtime._refresh_mapping_once()
    runtime._update_for_next_step()

    assert monitor.snapshot_calls == 0
    assert composer.raw_updates == 0
