"""PCM audio backend. Native modules load only after explicit backend construction."""

from __future__ import annotations

import logging
import math
import os
import queue
import threading
import time
from collections import deque
from dataclasses import replace
from pathlib import Path
from typing import Any

from hardware_pulse.audio.buffer import BoundedPCMBuffer
from hardware_pulse.audio.devices import AudioDeviceState, load_sounddevice, validate_output_device
from hardware_pulse.audio.diagnostics import AudioDiagnosticsSnapshot, timing_summary
from hardware_pulse.audio.effects import StatefulEffects
from hardware_pulse.audio.output import PCMOutputCallback
from hardware_pulse.audio.pcm import (
    EFFECT_NAMES,
    AudioControls,
    AudioFormat,
    AudioPipelineState,
    AudioSynthCommand,
)
from hardware_pulse.audio.processor import PCMProcessor
from hardware_pulse.audio.synthesizer import DIAGNOSTIC_PROGRAMS, FluidSynthPCM
from hardware_pulse.config import AppConfig
from hardware_pulse.music.events import CHANNEL_FOR_INSTRUMENT

logger = logging.getLogger(__name__)


class AudioInitializationError(RuntimeError):
    """Raised when an explicitly requested audio backend cannot be initialized."""


def add_native_library_search_path(
    path: Path | None, *, platform_name: str | None = None
) -> Any | None:
    """Register a verified Windows DLL directory before importing FluidSynth."""
    current_platform = os.name if platform_name is None else platform_name
    if current_platform != "nt" or path is None:
        return None
    add_dll_directory = getattr(os, "add_dll_directory", None)
    if add_dll_directory is None:
        raise AudioInitializationError(
            "Este Python não oferece os.add_dll_directory para carregar FluidSynth no Windows."
        )
    if not path.is_dir():
        raise AudioInitializationError(f"Diretório de DLLs não encontrado: {path}")
    # pyfluidsynth locates the DLL with ctypes.util.find_library, which on
    # Windows scans only PATH (add_dll_directory affects dependent loads, not
    # that search). Prepend the verified directory once so the configured DLL
    # is found without a launcher-side PATH workaround.
    entries = os.environ.get("PATH", "").split(os.pathsep)
    if not any(os.path.normcase(entry) == os.path.normcase(str(path)) for entry in entries):
        os.environ["PATH"] = os.pathsep.join([str(path), *[e for e in entries if e]])
    try:
        return add_dll_directory(str(path))
    except OSError as exc:
        raise AudioInitializationError(
            f"Não foi possível registrar o diretório de DLLs {path}: {exc}"
        ) from exc


class AudioEngine:
    """Own FluidSynth, DSP and one output stream behind the existing MIDI contract."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or AppConfig.from_env()
        self.instruments = CHANNEL_FOR_INSTRUMENT.copy()
        self.fs: Any | None = None
        self.board: Any | None = None
        self._native_synth: FluidSynthPCM | None = None
        self._effects: StatefulEffects | None = None
        self._processor: PCMProcessor | None = None
        self._callback: PCMOutputCallback | None = None
        self._stream: Any | None = None
        self._producer: threading.Thread | None = None
        self._commands: queue.Queue[AudioSynthCommand] | None = None
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._stream_started_event = threading.Event()
        self._fade_complete_event = threading.Event()
        self._state_lock = threading.RLock()
        self._control_lock = threading.Lock()
        self._shutdown = False
        self._state = (
            AudioPipelineState.DISABLED
            if self.config.audio_backend == "disabled"
            else AudioPipelineState.INITIALIZING
        )
        self._failure: str | None = None
        self._target_controls = AudioControls(
            master_volume=self.config.audio_master_volume,
            effects_enabled=self.config.audio_effects_enabled,
        )
        self._active_notes: set[tuple[int, int]] = set()
        self._channel_mutes: set[int] = set()
        self._command_queue_overflows = 0
        self._frames_produced = 0
        self._clipped_samples = 0
        self._last_peak = 0.0
        self._last_rms = 0.0
        # Bounded PCM observation for the dashboard: copies of recent rendered
        # blocks (bytes, producer thread only) and per-block peak/RMS history.
        # No FFT or analysis runs on the producer or the device callback.
        self._scope_blocks: deque[tuple[float, bytes, int]] = deque(maxlen=8)
        self._level_history: deque[tuple[float, float, float]] = deque(maxlen=1200)
        self._synthesis_ms: deque[float] = deque(maxlen=4096)
        self._dsp_ms: deque[float] = deque(maxlen=4096)
        self._command_to_render_ms: deque[float] = deque(maxlen=4096)
        self._pending_event_commands: deque[tuple[float, float, bool]] = deque(maxlen=2048)
        # Event lifecycle counters: applied = handed to the synth
        # (note_on executed, not suppressed); rendered = included in a PCM block
        # that was synthesised; consumed = that block's frames were pulled by the
        # device callback (marks bounded; older marks count as consumed).
        self._note_ons_applied = 0
        self._note_ons_rendered = 0
        self._note_on_render_marks: deque[int] = deque(maxlen=4096)
        self._command_queue_wait_ms: deque[float] = deque(maxlen=4096)
        self._maximum_quantization_error_frames = 0
        self._maximum_render_deadline_lateness_frames = 0
        self._command_queue_high_water = 0
        self._suppressed_note_ons = 0
        self._control_changes_applied = 0
        self._pitch_bends_applied = 0
        self._pitch_bends_unsupported = 0
        self._suppressed_note_ons_by_instrument = {name: 0 for name in CHANNEL_FOR_INSTRUMENT}
        self._role_mutes = {name: False for name in CHANNEL_FOR_INSTRUMENT}
        self._input_full_scale_samples = 0
        self._post_dsp_over_ceiling_samples = 0
        self._input_peak = 0.0
        self._post_dsp_peak = 0.0
        self._initial_prebuffer_blocks = 0
        self._program_info: dict[str, dict[str, Any]] = {}
        self._program_by_channel: dict[int, tuple[int, int]] = {}
        self._program_fallback_by_channel: dict[int, tuple[tuple[int, int], tuple[int, int]]] = {}
        self._requested_program_by_channel: dict[int, tuple[int, int]] = {}
        self._requested_controls_by_channel: dict[int, tuple[int, int, int]] = {}
        # Mixer overrides: applied immediately as CC7/CC10 and to
        # every later per-event channel_controls, so event values never undo them.
        self._mix_overrides: dict[int, tuple[int | None, int | None]] = {}
        self._event_controls_by_channel: dict[int, tuple[int, int, int]] = {}
        self._channel_controls_cache: dict[int, tuple[int, int, int]] = {}
        self._program_change_blocked = 0
        self._midi_event_observer: Any | None = None
        self._orchestration_program_observer: Any | None = None
        self._buffer_space_event = threading.Event()
        self._buffer_space_event.set()
        self._reported_latency_seconds: float | None = None
        self._device_state: AudioDeviceState | None = None

        if self.config.audio_backend == "disabled":
            return
        if self.config.audio_backend != "pcm":
            raise AudioInitializationError("PC_MUSIC_AUDIO_BACKEND deve ser `pcm` ou `disabled`.")
        if self.config.soundfont_path is None:
            raise AudioInitializationError(
                "SoundFont não configurado. Defina PC_MUSIC_SOUNDFONT para um arquivo com origem "
                "e licença verificadas."
            )

        try:
            self._initialize_pcm()
        except AudioInitializationError:
            self.shutdown()
            raise
        except Exception as exc:
            self.shutdown()
            raise AudioInitializationError(f"Falha ao inicializar o pipeline PCM: {exc}") from exc

    def _initialize_pcm(self) -> None:
        audio_format = AudioFormat(
            sample_rate=self.config.sample_rate, channels=self.config.audio_channels
        )
        self._native_synth = FluidSynthPCM(
            audio_format.sample_rate,
            self.config.soundfont_path,
            self.config.native_library_path,
        )
        self.fs = self._native_synth.synth
        self._effects = StatefulEffects(audio_format.sample_rate)
        self.board = self._effects.board
        self._processor = PCMProcessor(audio_format, self._effects)
        self._buffer = BoundedPCMBuffer(self.config.audio_queue_blocks)
        self._callback = PCMOutputCallback(
            audio_format,
            self._buffer,
            on_buffer_space=self._buffer_space_event.set,
            record_anomalies=self.config.audio_diagnostics_enabled,
        )
        record_path = getattr(self.config, "audio_record_path", None)
        if record_path is not None:
            from hardware_pulse.audio.recorder import DeviceStreamRecorder

            self._recorder = DeviceStreamRecorder(
                record_path,
                audio_format.sample_rate,
                audio_format.channels,
                max_seconds=self.config.audio_record_max_seconds,
            )
            self._recorder.start()
            self._callback.recorder = self._recorder
        self._commands = queue.Queue(maxsize=4096)
        get_programs = getattr(self._native_synth, "get_channel_programs", None)
        self._program_info = get_programs() if callable(get_programs) else {}
        self._program_by_channel = {
            details["channel"]: (
                details["requested_program_index_0_based"],
                details.get("requested_bank") or 0,
            )
            for details in self._program_info.values()
            if details.get("requested_program_index_0_based") is not None
            and isinstance(details.get("channel"), int)
        }
        self._requested_program_by_channel = dict(self._program_by_channel)

        sounddevice = load_sounddevice()
        device_info, device_name, device_index = validate_output_device(
            sounddevice, self.config.audio_device, audio_format
        )
        self._device_state = AudioDeviceState(
            name=device_name,
            index=device_index,
            max_output_channels=int(device_info.get("max_output_channels", 0)),
            default_samplerate=float(device_info.get("default_samplerate", 0.0)),
            reported_latency_seconds=None,
            state="validated",
        )
        self._stream = sounddevice.OutputStream(
            samplerate=audio_format.sample_rate,
            blocksize=self.config.buffer_size,
            latency=self.config.audio_latency if self.config.audio_latency is not None else "low",
            device=self.config.audio_device,
            channels=audio_format.channels,
            dtype=audio_format.sample_format,
            callback=self._callback,
            finished_callback=self._on_stream_finished,
        )
        latency = getattr(self._stream, "latency", None)
        if isinstance(latency, (int, float)) and math.isfinite(latency) and latency >= 0:
            self._reported_latency_seconds = float(latency)
            self._device_state = replace(
                self._device_state, reported_latency_seconds=float(latency)
            )

        self._producer = threading.Thread(
            target=self._produce, name="hardware-pulse-pcm-producer", daemon=False
        )
        self._producer.start()
        if not self._ready_event.wait(timeout=5.0):
            raise AudioInitializationError(
                "O produtor PCM não preparou um bloco em cinco segundos."
            )
        if self._failure is not None:
            raise AudioInitializationError(f"Falha no produtor PCM: {self._failure}")
        self._initial_prebuffer_blocks = self._buffer.occupancy_blocks
        self._stream.start()
        self._stream_started_event.set()
        with self._state_lock:
            self._state = AudioPipelineState.RUNNING
            if self._device_state is not None:
                self._device_state = replace(self._device_state, state="running")
        logger.info(
            "Pipeline PCM ativo: %s Hz, estéreo, bloco %s frames, dispositivo %s.",
            audio_format.sample_rate,
            self.config.buffer_size,
            device_name,
        )

    def _on_stream_finished(self) -> None:
        with self._state_lock:
            if not self._shutdown and self._state == AudioPipelineState.RUNNING:
                self._state = AudioPipelineState.FAILED
                self._failure = "PortAudio encerrou o stream inesperadamente."
                self._stop_event.set()
                self._stream_started_event.set()

    def play_note(self, inst_name: str, note: int, velocity: int) -> None:
        channel = self._channel_for(inst_name)
        self._validate_midi_value("pitch", note, allow_zero=True)
        self._validate_midi_value("velocity", velocity, allow_zero=False)
        self._submit_or_compat(("on", channel, note, velocity))

    def stop_note(self, inst_name: str, note: int) -> None:
        channel = self._channel_for(inst_name)
        self._validate_midi_value("pitch", note, allow_zero=True)
        self._submit_or_compat(("off", channel, note))

    def play_note_at(
        self, inst_name: str, note: int, velocity: int, deadline: float, dispatched_at: float
    ) -> None:
        """Accept scheduler clock data so block-boundary timing error is measurable."""
        self._validate_dispatch_times(deadline, dispatched_at)
        channel = self._channel_for(inst_name)
        self._validate_midi_value("pitch", note, allow_zero=True)
        self._validate_midi_value("velocity", velocity, allow_zero=False)
        self._submit_or_compat(("on", channel, note, velocity), deadline=deadline)

    def stop_note_at(
        self, inst_name: str, note: int, deadline: float, dispatched_at: float
    ) -> None:
        self._validate_dispatch_times(deadline, dispatched_at)
        channel = self._channel_for(inst_name)
        self._validate_midi_value("pitch", note, allow_zero=True)
        self._submit_or_compat(("off", channel, note), deadline=deadline)

    def play_musical_event_at(self, event: Any, deadline: float, dispatched_at: float) -> None:
        """Queue one scheduler event with its identity for frame-correlated diagnostics."""
        self._validate_dispatch_times(deadline, dispatched_at)
        channel = getattr(event, "channel", None)
        if channel is None:
            channel = self._channel_for(event.instrument)
        if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 15:
            raise ValueError("O evento contém canal MIDI inválido.")
        self._validate_midi_value("pitch", event.pitch, allow_zero=True)
        self._validate_midi_value("velocity", event.velocity, allow_zero=False)
        if getattr(event, "program_index_0_based", None) is not None:
            self._submit_or_compat(
                (
                    "program_select",
                    channel,
                    event.program_index_0_based,
                    getattr(event, "midi_bank", 0),
                    event.instrument,
                ),
                deadline=deadline,
            )
        if getattr(event, "instrument", None) != getattr(event, "role", None):
            self._submit_or_compat(
                (
                    "channel_controls",
                    channel,
                    event.channel_volume,
                    event.channel_pan,
                    event.channel_expression,
                ),
                deadline=deadline,
            )
        self._submit_or_compat(
            (
                "on",
                channel,
                event.pitch,
                event.velocity,
                event.event_id,
                getattr(event, "program_index_0_based", None),
                getattr(event, "midi_bank", 0),
                event.instrument,
            ),
            deadline=deadline,
        )

    def send_control_at(
        self,
        channel: int,
        kind: str,
        controller: int | None,
        value: int,
        deadline: float,
        dispatched_at: float,
    ) -> None:
        """Queue one note-attached control point (CC or pitch bend) on the synth owner."""
        self._validate_dispatch_times(deadline, dispatched_at)
        if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 15:
            raise ValueError("channel deve estar entre 0 e 15.")
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("value deve ser inteiro.")
        if kind == "cc":
            if controller not in {1, 5, 11, 64, 65} or not 0 <= value <= 127:
                raise ValueError("CC fora da lista permitida ou do intervalo 0–127.")
            self._submit_or_compat(("cc", channel, controller, value), deadline=deadline)
        elif kind == "pitch_bend":
            if controller is not None or not -8192 <= value <= 8191:
                raise ValueError("pitch bend deve estar entre -8192 e 8191.")
            self._submit_or_compat(("bend", channel, value), deadline=deadline)
        else:
            raise ValueError("kind deve ser cc ou pitch_bend.")

    def stop_musical_event_at(self, event: Any, deadline: float, dispatched_at: float) -> None:
        """Queue one event's note-off with the same identity used by its note-on."""
        self._validate_dispatch_times(deadline, dispatched_at)
        channel = getattr(event, "channel", None)
        if channel is None:
            channel = self._channel_for(event.instrument)
        self._validate_midi_value("pitch", event.pitch, allow_zero=True)
        self._submit_or_compat(("off", channel, event.pitch, event.event_id), deadline=deadline)

    def set_midi_event_observer(self, observer: Any | None) -> None:
        self._midi_event_observer = observer

    # ------------------------------------------------------------- recordings
    def attach_recorder(self, recorder: Any) -> bool:
        """Add a user recorder to the device callback; False without a PCM stream."""
        callback = self._callback
        if callback is None:
            return False
        callback.extra_recorders = (*callback.extra_recorders, recorder)
        return True

    def detach_recorder(self, recorder: Any) -> None:
        callback = self._callback
        if callback is not None:
            callback.extra_recorders = tuple(
                item for item in callback.extra_recorders if item is not recorder
            )

    def pcm_stream_format(self) -> dict[str, Any] | None:
        """Sample rate/channels of the live PCM stream (None if audio is not PCM)."""
        callback = self._callback
        if callback is None:
            return None
        return {"sample_rate": self.config.sample_rate, "channels": self.config.audio_channels}

    def device_recording(self) -> dict[str, Any] | None:
        recorder = getattr(self, "_recorder", None)
        return None if recorder is None else recorder.snapshot()

    def event_lifecycle_counters(self) -> dict[str, int | None]:
        """note_on counts after the scheduler: applied → rendered → consumed."""
        applied = getattr(self, "_note_ons_applied", 0)
        rendered = getattr(self, "_note_ons_rendered", 0)
        callback = getattr(self, "_callback", None)
        if callback is None:
            consumed = None
        else:
            played = callback.frames_consumed
            marks = list(getattr(self, "_note_on_render_marks", ()))
            consumed = rendered - sum(1 for mark in marks if mark > played)
        return {
            "note_ons_applied": applied,
            "note_ons_rendered": rendered,
            "note_ons_consumed": consumed,
        }

    def set_orchestration_program_observer(self, observer: Any | None) -> None:
        self._orchestration_program_observer = observer
        if observer is None:
            return
        with self._state_lock:
            initial = tuple(
                (details.get("channel"), details.copy())
                for details in self._program_info.values()
                if isinstance(details.get("channel"), int)
            )
        for channel, details in initial:
            observer(channel, details)

    def set_diagnostic_program(
        self, instrument: str, program: int, bank: int = 0, *, timeout: float = 3.0
    ) -> dict[str, Any]:
        """Select one of the bounded diagnostic presets without changing other roles."""
        if not self.config.audio_diagnostics_enabled:
            raise ValueError("A seleção de presets exige PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED.")
        if program not in DIAGNOSTIC_PROGRAMS:
            raise ValueError("Programa fora da lista de comparação diagnóstica.")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout precisa ser finito e positivo.")
        channel = self._channel_for(instrument)
        self._submit_or_compat(("program_select", channel, program, bank))
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            with self._state_lock:
                details = self._program_info.get(instrument, {}).copy()
                state = self._state
                failure = self._failure
            if (
                details.get("requested_program_index_0_based") == program
                and details.get("requested_bank") == bank
            ):
                if details.get("verified") and details.get("program_index_0_based") != program:
                    raise AudioInitializationError(
                        "O programa consultado no FluidSynth difere do programa solicitado."
                    )
                return details
            if state == AudioPipelineState.FAILED:
                raise AudioInitializationError(
                    f"O worker de áudio falhou durante a troca de programa: {failure}"
                )
            time.sleep(0.005)
        raise AudioInitializationError("O worker de áudio não confirmou a troca de programa.")

    def all_notes_off(self) -> None:
        if getattr(getattr(self, "config", None), "audio_backend", "pcm") == "disabled":
            return
        if self.fs is None:
            return
        self._submit_or_compat(("all_off",))

    def set_channel_pan(self, inst_name: str, pan: int) -> None:
        channel = self._channel_for(inst_name)
        self._validate_midi_value("pan", pan, allow_zero=True)
        self._submit_or_compat(("cc", channel, 10, pan))

    def set_channel_volume(self, inst_name: str, volume: int) -> None:
        channel = self._channel_for(inst_name)
        self._validate_midi_value("volume", volume, allow_zero=True)
        self._submit_or_compat(("cc", channel, 7, volume))

    def update_effects(self, tension: float, state: str) -> None:
        """Compatibility control from the legacy composer; no plugin is touched here."""
        if isinstance(tension, bool) or not isinstance(tension, (int, float)):
            raise ValueError("tension precisa ser numérico.")
        if not math.isfinite(tension) or not 0 <= tension <= 100:
            raise ValueError("tension precisa estar entre 0 e 100.")
        normalized = float(tension) / 100.0
        with self._control_lock:
            self._target_controls = replace(
                self._target_controls,
                tension=normalized,
                energy=0.8 if state == "INTENSE" else 0.5,
                dimensions_used=("tension",),
            )

    def update_musical_controls(self, mapping_snapshot: Any) -> None:
        """Apply only fresh, available, non-degraded mapped dimensions from the caller thread."""
        now = time.monotonic()
        values = {
            "energy": 0.5,
            "tension": 0.5,
            "brightness": 0.5,
            "texture_density": 0.5,
        }
        accepted: list[str] = []
        maximum_age = self.config.composition.maximum_dimension_age_seconds
        minimum_confidence = self.config.composition.minimum_confidence
        minimum_quality = self.config.composition.minimum_quality
        for dimension in getattr(mapping_snapshot, "dimensions", ()):
            if dimension.name not in values or dimension.value is None:
                continue
            if dimension.measured_at_monotonic is None:
                continue
            if dimension.measured_at_monotonic > now + 1.0:
                continue
            age = now - dimension.measured_at_monotonic
            if (
                dimension.status != "AVAILABLE"
                or dimension.degraded
                or dimension.confidence < minimum_confidence
                or dimension.quality < minimum_quality
                or age > maximum_age
            ):
                continue
            values[dimension.name] = dimension.value
            accepted.append(dimension.name)
        with self._control_lock:
            self._target_controls = replace(
                self._target_controls,
                energy=values["energy"],
                tension=values["tension"],
                brightness=values["brightness"],
                texture_density=values["texture_density"],
                dimensions_used=tuple(sorted(accepted)),
            )

    def set_master_volume(self, volume: float) -> None:
        if isinstance(volume, bool) or not isinstance(volume, (int, float)):
            raise ValueError("volume precisa ser numérico.")
        if not math.isfinite(volume) or not 0.0 <= volume <= 0.5:
            raise ValueError("volume principal deve estar entre 0 e 0.5.")
        with self._control_lock:
            self._target_controls = replace(self._target_controls, master_volume=float(volume))

    def set_muted(self, muted: bool) -> None:
        if not isinstance(muted, bool):
            raise ValueError("muted precisa ser booleano.")
        with self._control_lock:
            self._target_controls = replace(self._target_controls, muted=muted)

    def set_role_muted(self, instrument: str, muted: bool) -> None:
        """Mute one MIDI role on the synth owner thread without restarting playback."""
        channel = self._channel_for(instrument)
        if not isinstance(muted, bool):
            raise ValueError("muted precisa ser booleano.")
        self._submit_or_compat(("channel_mute", channel, muted, instrument))

    def set_channel_muted(self, channel: int, muted: bool) -> None:
        if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 15:
            raise ValueError("channel deve estar entre 0 e 15.")
        if not isinstance(muted, bool):
            raise ValueError("muted precisa ser booleano.")
        self._submit_or_compat(("channel_mute", channel, muted))

    def set_channel_controls(
        self, channel: int, volume: int, pan: int, expression: int = 100
    ) -> None:
        for name, value in (
            ("channel", channel),
            ("volume", volume),
            ("pan", pan),
            ("expression", expression),
        ):
            minimum, maximum = (0, 15) if name == "channel" else (0, 127)
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not minimum <= value <= maximum
            ):
                raise ValueError(f"{name} fora do intervalo permitido.")
        self._submit_or_compat(("channel_controls", channel, volume, pan, expression))

    def set_effect_selection(self, effects: tuple[str, ...] | list[str]) -> None:
        """Select an explicit diagnostic DSP chain; an empty sequence means dry bypass."""
        if not isinstance(effects, (tuple, list)):
            raise ValueError("effects precisa ser uma lista de nomes.")
        selected = tuple(effects)
        if any(not isinstance(name, str) or name not in EFFECT_NAMES for name in selected):
            raise ValueError("A seleção contém efeito desconhecido ou repetido.")
        if len(set(selected)) != len(selected):
            raise ValueError("A seleção contém efeito desconhecido ou repetido.")
        ordered = tuple(name for name in EFFECT_NAMES if name in selected)
        with self._control_lock:
            self._target_controls = replace(
                self._target_controls,
                effects_enabled=bool(ordered),
                enabled_effects=ordered,
            )

    def get_diagnostic_state(self) -> dict[str, Any]:
        """Return detailed audio diagnostics safe to serialize from the API thread."""
        controls = self._current_target_controls()
        queue_wait = timing_summary(self._command_queue_wait_ms.copy())
        anomaly_total, _, anomaly_truncated = (
            (0, 0, False) if self._callback is None else self._callback.anomaly_counts()
        )
        with self._state_lock:
            program_info = {name: details.copy() for name, details in self._program_info.items()}
        return {
            "enabled": self.config.audio_diagnostics_enabled,
            "master_volume": controls.master_volume,
            "roles": {
                instrument: {
                    "channel": channel,
                    "muted": self._role_mutes[instrument],
                    "midi_program": program_info.get(instrument),
                    "suppressed_note_ons": self._suppressed_note_ons_by_instrument[instrument],
                }
                for instrument, channel in self.instruments.items()
            },
            "orchestration_channels": {
                "programs": {
                    name: details.copy()
                    for name, details in program_info.items()
                    if name not in self.instruments
                },
                "active_note_count": len(self._active_notes),
                "muted_channels": sorted(self._channel_mutes),
                "program_change_blocked_by_active_notes": self._program_change_blocked,
            },
            "effects": {
                "available": list(EFFECT_NAMES),
                "enabled": bool(controls.effects_enabled),
                "selected": (
                    list(
                        EFFECT_NAMES
                        if controls.enabled_effects is None
                        else controls.enabled_effects
                    )
                    if controls.effects_enabled
                    else []
                ),
            },
            "prebuffer": {
                "target_blocks": self.config.audio_prebuffer_blocks,
                "capacity_blocks": self.config.audio_queue_blocks,
                "blocks_at_stream_start": self._initial_prebuffer_blocks,
                "added_startup_latency_ms": (
                    self._initial_prebuffer_blocks
                    * self.config.buffer_size
                    / self.config.sample_rate
                    * 1000.0
                ),
            },
            "command_queue": {
                "occupancy": 0 if self._commands is None else self._commands.qsize(),
                "capacity": 0 if self._commands is None else self._commands.maxsize,
                "high_water": self._command_queue_high_water,
                "wait_count": queue_wait[0],
                "wait_mean_ms": queue_wait[1],
                "wait_p95_ms": queue_wait[2],
                "wait_max_ms": queue_wait[3],
                "suppressed_note_ons": self._suppressed_note_ons,
                **self.event_lifecycle_counters(),
                "control_changes_applied": self._control_changes_applied,
                "pitch_bends_applied": self._pitch_bends_applied,
                "pitch_bends_unsupported": self._pitch_bends_unsupported,
            },
            "render_timing": {
                "maximum_deadline_lateness_frames": self._maximum_render_deadline_lateness_frames,
                "maximum_deadline_lateness_ms": (
                    self._maximum_render_deadline_lateness_frames / self.config.sample_rate * 1000.0
                ),
                "legacy_maximum_quantization_error_frames": self._maximum_quantization_error_frames,
                "deadline_lateness_semantics": (
                    "tempo deadline to start of the next PCM render block; includes scheduler, "
                    "queue wait, worker wakeup, and block-boundary delay"
                ),
            },
            "pcm": {
                "input_peak": self._input_peak,
                "input_full_scale_samples": self._input_full_scale_samples,
                "post_dsp_peak_before_master_gain": self._post_dsp_peak,
                "post_dsp_over_safety_ceiling_samples": self._post_dsp_over_ceiling_samples,
                "final_peak": self._last_peak,
                "final_clipped_samples": self._clipped_samples,
                "block_boundaries": (
                    0 if self._callback is None else self._callback.block_boundary_count
                ),
                "block_boundary_large_delta_threshold": 0.5,
                "block_boundary_large_delta_count": (
                    0 if self._callback is None else self._callback.block_boundary_large_delta_count
                ),
                "maximum_block_boundary_delta": (
                    0.0 if self._callback is None else self._callback.maximum_block_boundary_delta
                ),
                "block_sequence_gaps": (
                    0 if self._callback is None else self._callback.block_sequence_gaps
                ),
                "anomaly_event_total": anomaly_total,
                "anomaly_events_truncated": anomaly_truncated,
            },
        }

    def get_diagnostics(self) -> AudioDiagnosticsSnapshot:
        if self.config.audio_backend == "disabled":
            return AudioDiagnosticsSnapshot(
                backend="disabled",
                state="disabled",
                device=None,
                sample_rate=self.config.sample_rate,
                channels=2,
                block_frames=self.config.buffer_size,
                theoretical_block_latency_ms=self.config.buffer_size
                / self.config.sample_rate
                * 1000,
                nominal_queued_audio_ms=0.0,
                device_reported_latency_seconds=None,
                frames_produced=0,
                frames_consumed=0,
                queue_occupancy_blocks=0,
                queue_capacity_blocks=self.config.audio_queue_blocks,
                synthesis_timing_count=0,
                synthesis_mean_ms=0.0,
                synthesis_p95_ms=0.0,
                synthesis_max_ms=0.0,
                dsp_timing_count=0,
                dsp_mean_ms=0.0,
                dsp_p95_ms=0.0,
                dsp_max_ms=0.0,
                callback_timing_count=0,
                callback_mean_ms=0.0,
                callback_p95_ms=0.0,
                callback_max_ms=0.0,
                command_to_render_count=0,
                command_to_render_mean_ms=0.0,
                command_to_render_p95_ms=0.0,
                command_to_render_max_ms=0.0,
                block_boundary_quantization_frames=self.config.buffer_size,
                maximum_quantization_error_frames=0,
                underruns=0,
                silence_frames_from_underrun=0,
                buffer_overruns=0,
                dropped_blocks=0,
                command_queue_overflows=0,
                device_underflows=0,
                callback_errors=0,
                clipped_samples=0,
                peak=0.0,
                rms=0.0,
                effects_enabled=False,
                dimensions_used=(),
                producer_alive=False,
                failure=None,
            )

        synth_timing = timing_summary(self._synthesis_ms.copy())
        dsp_timing = timing_summary(self._dsp_ms.copy())
        callback_timing = timing_summary(self._callback.callback_durations_ms.copy())
        command_timing = timing_summary(self._command_to_render_ms.copy())
        controls = self._current_target_controls()
        with self._state_lock:
            state = self._state.value
            failure = self._failure
            frames_produced = self._frames_produced
            clipped_samples = self._clipped_samples
            peak = self._last_peak
            rms = self._last_rms
            overflows = self._command_queue_overflows
        return AudioDiagnosticsSnapshot(
            backend="fluidsynth-pcm",
            state=state,
            device=None if self._device_state is None else self._device_state.name,
            sample_rate=self.config.sample_rate,
            channels=2,
            block_frames=self.config.buffer_size,
            theoretical_block_latency_ms=self.config.buffer_size / self.config.sample_rate * 1000,
            nominal_queued_audio_ms=(self._callback.queued_frames / self.config.sample_rate * 1000),
            device_reported_latency_seconds=self._reported_latency_seconds,
            frames_produced=frames_produced,
            frames_consumed=self._callback.frames_consumed,
            queue_occupancy_blocks=self._buffer.occupancy_blocks,
            queue_capacity_blocks=self.config.audio_queue_blocks,
            synthesis_timing_count=synth_timing[0],
            synthesis_mean_ms=synth_timing[1],
            synthesis_p95_ms=synth_timing[2],
            synthesis_max_ms=synth_timing[3],
            dsp_timing_count=dsp_timing[0],
            dsp_mean_ms=dsp_timing[1],
            dsp_p95_ms=dsp_timing[2],
            dsp_max_ms=dsp_timing[3],
            callback_timing_count=callback_timing[0],
            callback_mean_ms=callback_timing[1],
            callback_p95_ms=callback_timing[2],
            callback_max_ms=callback_timing[3],
            command_to_render_count=command_timing[0],
            command_to_render_mean_ms=command_timing[1],
            command_to_render_p95_ms=command_timing[2],
            command_to_render_max_ms=command_timing[3],
            block_boundary_quantization_frames=self.config.buffer_size,
            maximum_quantization_error_frames=self._maximum_quantization_error_frames,
            underruns=self._callback.underruns,
            silence_frames_from_underrun=self._callback.silence_frames,
            buffer_overruns=self._buffer.overruns,
            dropped_blocks=self._buffer.dropped_blocks,
            command_queue_overflows=overflows,
            device_underflows=self._callback.device_underflows,
            callback_errors=self._callback.callback_errors,
            clipped_samples=clipped_samples,
            peak=peak,
            rms=rms,
            effects_enabled=controls.effects_enabled,
            dimensions_used=controls.dimensions_used,
            producer_alive=bool(self._producer and self._producer.is_alive()),
            failure=failure,
        )

    def get_pcm_observation(self) -> dict[str, Any]:
        """Recent real PCM (post-DSP, pre-device) for meters; empty when not rendering."""
        blocks = tuple(self._scope_blocks)
        levels = tuple(self._level_history)
        return {
            "sample_rate": self.config.sample_rate,
            "blocks": blocks,
            "levels": levels,
            "clipped_samples": self._clipped_samples,
        }

    def active_notes_by_channel(self) -> dict[int, int]:
        """Count sounding notes per channel (copy tolerant to producer mutation)."""
        for _ in range(3):
            try:
                notes = tuple(self._active_notes)
                break
            except RuntimeError:  # set changed size during iteration
                continue
        else:
            return {}
        counts: dict[int, int] = {}
        for channel, _pitch in notes:
            counts[channel] = counts.get(channel, 0) + 1
        return counts

    def channel_program_details(self) -> dict[int, dict[str, Any]]:
        """Requested/effective program per channel as reported by the synth owner."""
        details: list[dict[str, Any]] = []
        for _ in range(3):
            try:
                with self._state_lock:
                    details = [dict(item) for item in tuple(self._program_info.values())]
                break
            except RuntimeError:  # written by the synth owner thread
                continue
        return {item["channel"]: item for item in details if isinstance(item.get("channel"), int)}

    def muted_channels(self) -> tuple[int, ...]:
        return tuple(sorted(self._channel_mutes))

    def current_controls(self) -> dict[str, Any]:
        controls = self._current_target_controls()
        return {
            "master_volume": controls.master_volume,
            "master_volume_range": [0.0, 0.5],
            "muted": controls.muted,
            "effects_enabled": controls.effects_enabled,
            "effects_selected": list(
                EFFECT_NAMES if controls.enabled_effects is None else controls.enabled_effects
            )
            if controls.effects_enabled
            else [],
            "effects_available": list(EFFECT_NAMES),
        }

    def get_pcm_anomaly_trace(self, *, include_events: bool = True) -> dict[str, Any]:
        """Return the bounded callback anomaly history for explicit diagnostic reports."""
        if self._callback is None:
            return {"available": False, "capacity": 0, "total": 0, "events": []}
        total, capacity, truncated = self._callback.anomaly_counts()
        result = {
            "available": True,
            "capacity": capacity,
            "total": total,
            "truncated": truncated,
        }
        if include_events:
            result["events"] = self._callback.anomaly_snapshot()[2]
        return result

    def shutdown(self) -> None:
        if self._shutdown:
            return
        config = getattr(self, "config", None)
        if config is not None and config.audio_backend == "disabled":
            self._shutdown = True
            with self._state_lock:
                self._state = AudioPipelineState.STOPPED
            return
        if not hasattr(self, "_commands"):
            # Compatibility with the original explicitly constructed low-level engine object.
            try:
                if self.fs is not None:
                    self._apply_compat_command(("all_off",))
            except Exception:
                logger.debug("Falha no all-notes-off durante shutdown.", exc_info=True)
            self._shutdown = True
            if self.fs is not None:
                try:
                    self.fs.delete()
                except Exception:
                    logger.debug("Falha ao encerrar FluidSynth.", exc_info=True)
                self.fs = None
            self.board = None
            dll_handle = getattr(self, "_dll_directory_handle", None)
            if dll_handle is not None:
                try:
                    dll_handle.close()
                except Exception:
                    logger.debug("Falha ao fechar o diretório de DLLs.", exc_info=True)
                self._dll_directory_handle = None
            return
        self._shutdown = True
        self._stream_started_event.set()
        self.set_muted(True)
        if (
            getattr(self, "_commands", None) is not None
            and getattr(self, "_producer", None) is not None
        ):
            try:
                now = time.monotonic()
                self._commands.put(AudioSynthCommand("all_notes_off", now, now), timeout=0.25)
                self._buffer_space_event.set()
                if self._stream is not None:
                    block_seconds = self.config.buffer_size / self.config.sample_rate
                    reported = self._reported_latency_seconds or 0.0
                    fade_timeout = min(
                        0.5,
                        max(
                            0.05,
                            (self.config.audio_queue_blocks + 2) * block_seconds + reported,
                        ),
                    )
                    self._fade_complete_event.wait(timeout=fade_timeout)
                shutdown_time = time.monotonic()
                self._commands.put(
                    AudioSynthCommand("shutdown", shutdown_time, shutdown_time), timeout=0.25
                )
                self._buffer_space_event.set()
            except queue.Full:
                self._stop_event.set()
            self._producer.join(timeout=5.0)
            if self._producer.is_alive():
                self._stop_event.set()
                self._producer.join(timeout=1.0)
                logger.error("O produtor PCM não encerrou dentro do prazo.")
        if self._stream is not None:
            try:
                self._stream.stop()
            except Exception:
                logger.debug("Falha ao parar o stream de áudio.", exc_info=True)
        recorder = getattr(self, "_recorder", None)
        if recorder is not None:
            recorder.stop()
            try:
                self._stream.close()
            except Exception:
                logger.debug("Falha ao fechar o stream de áudio.", exc_info=True)
            self._stream = None
        if self._native_synth is not None:
            self._native_synth.shutdown()
            self._native_synth = None
        self.fs = None
        self.board = None
        with self._state_lock:
            if self._state != AudioPipelineState.FAILED:
                self._state = AudioPipelineState.STOPPED

    def _apply_mix_override(self, command: tuple[Any, ...]) -> tuple[Any, ...]:
        overrides = getattr(self, "_mix_overrides", None)
        if overrides is None:  # engine built without __init__ (legacy adapters/tests)
            return command
        _, channel, volume, pan, expression = command
        with self._state_lock:
            self._event_controls_by_channel[channel] = (volume, pan, expression)
            override = overrides.get(channel)
        if override is None:
            return command
        return (
            "channel_controls",
            channel,
            volume if override[0] is None else override[0],
            pan if override[1] is None else override[1],
            expression,
        )

    def set_channel_mix_override(self, channel: int, volume: int | None, pan: int | None) -> None:
        """Mixer volume/pan for a channel, applied now (sustained notes included).

        Sent through the synth-owner command queue as CC7/CC10; later per-event
        channel controls keep the override. ``None`` for both clears it and the
        channel returns to the last values requested by events.
        """
        if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 15:
            raise ValueError("channel deve estar entre 0 e 15.")
        for name, value in (("volume", volume), ("pan", pan)):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 127
            ):
                raise ValueError(f"{name} deve estar entre 0 e 127.")
        with self._state_lock:
            if volume is None and pan is None:
                self._mix_overrides.pop(channel, None)
            else:
                self._mix_overrides[channel] = (volume, pan)
            # Force the next per-event controls through the queue again.
            self._requested_controls_by_channel.pop(channel, None)
            last = self._event_controls_by_channel.get(channel)
        if volume is None and pan is None:
            if last is not None:
                self._submit_or_compat(("channel_controls", channel, *last))
            return
        if volume is not None:
            self._submit_or_compat(("cc", channel, 7, volume))
        if pan is not None:
            self._submit_or_compat(("cc", channel, 10, pan))

    def mix_overrides(self) -> dict[int, tuple[int | None, int | None]]:
        with self._state_lock:
            return dict(self._mix_overrides)

    def _submit_or_compat(self, command: tuple[Any, ...], *, deadline: float | None = None) -> None:
        if getattr(getattr(self, "config", None), "audio_backend", "pcm") == "disabled":
            return
        if getattr(self, "_shutdown", False):
            raise AudioInitializationError("O backend de áudio já foi encerrado.")
        commands = getattr(self, "_commands", None)
        kind, *arguments = command
        if kind == "channel_controls":
            command = self._apply_mix_override(command)
            arguments = list(command[1:])
        if commands is None:
            # Preserve the legacy synchronous adapter used by callers that construct
            # an engine without starting the PCM worker.
            self._apply_compat_command(command)
            return
        if kind == "program_select":
            channel, program, bank, *_ = arguments
            requested = (program, bank)
            with self._state_lock:
                if self._requested_program_by_channel.get(channel) == requested:
                    return
        elif kind == "channel_controls":
            channel, volume, pan, expression = arguments
            controls = (volume, pan, expression)
            with self._state_lock:
                if self._requested_controls_by_channel.get(channel) == controls:
                    return
        now = time.monotonic()
        command_deadline = now if deadline is None else deadline
        if kind == "on":
            channel, pitch, velocity, *trace = arguments
            event_id = trace[0] if trace else None
            expected_program = trace[1] if len(trace) > 1 else None
            expected_bank = trace[2] if len(trace) > 2 else None
            instrument_id = trace[3] if len(trace) > 3 else None
            synth_command = AudioSynthCommand(
                "note_on",
                now,
                command_deadline,
                channel=channel,
                pitch=pitch,
                velocity=velocity,
                event_id=event_id,
                program=expected_program,
                bank=expected_bank,
                instrument_id=instrument_id,
            )
        elif kind == "off":
            channel, pitch, *trace = arguments
            synth_command = AudioSynthCommand(
                "note_off",
                now,
                command_deadline,
                channel=channel,
                pitch=pitch,
                event_id=trace[0] if trace else None,
            )
        elif kind == "cc":
            channel, controller, value = arguments
            synth_command = AudioSynthCommand(
                "control_change",
                now,
                command_deadline,
                channel=channel,
                controller=controller,
                value=value,
            )
        elif kind == "bend":
            channel, value = arguments
            synth_command = AudioSynthCommand(
                "pitch_bend", now, command_deadline, channel=channel, value=value
            )
        elif kind == "channel_mute":
            channel, muted, *instrument_names = arguments
            synth_command = AudioSynthCommand(
                "channel_mute",
                now,
                command_deadline,
                channel=channel,
                value=int(muted),
                instrument_id=instrument_names[0] if instrument_names else None,
            )
        elif kind == "channel_controls":
            channel, volume, pan, expression = arguments
            synth_command = AudioSynthCommand(
                "channel_controls",
                now,
                command_deadline,
                channel=channel,
                value=volume,
                pan=pan,
                expression=expression,
            )
        elif kind == "program_select":
            channel, program, bank, *instrument_ids = arguments
            synth_command = AudioSynthCommand(
                "program_select",
                now,
                command_deadline,
                channel=channel,
                program=program,
                bank=bank,
                instrument_id=instrument_ids[0] if instrument_ids else None,
            )
        elif kind == "all_off":
            synth_command = AudioSynthCommand("all_notes_off", now, command_deadline)
        else:
            raise ValueError(f"Comando de áudio desconhecido: {kind}")
        try:
            commands.put_nowait(synth_command)
            with self._state_lock:
                if kind == "program_select":
                    self._requested_program_by_channel[channel] = requested
                    self._requested_controls_by_channel.pop(channel, None)
                elif kind == "channel_controls":
                    self._requested_controls_by_channel[channel] = controls
            self._command_queue_high_water = max(self._command_queue_high_water, commands.qsize())
            self._buffer_space_event.set()
        except queue.Full as exc:
            with self._state_lock:
                self._command_queue_overflows += 1
            raise AudioInitializationError(
                "A fila limitada de comandos de áudio está cheia."
            ) from exc

    def _apply_compat_command(self, command: tuple[Any, ...]) -> None:
        if self.fs is None:
            raise AudioInitializationError("O backend FluidSynth não está inicializado.")
        kind, *arguments = command
        if kind == "on":
            self.fs.noteon(*arguments[:3])
        elif kind == "off":
            self.fs.noteoff(*arguments)
        elif kind == "cc":
            self.fs.cc(*arguments)
        elif kind == "bend":
            self.fs.pitch_bend(*arguments)
        elif kind == "all_off":
            for channel in sorted(set(self.instruments.values())):
                self.fs.cc(channel, 123, 0)
        elif kind == "channel_mute":
            channel, muted, *instrument_names = arguments
            if muted:
                self.fs.cc(channel, 64, 0)  # sustained notes would keep sounding
                for active_channel, pitch in tuple(self._active_notes):
                    if active_channel == channel:
                        self.fs.noteoff(channel, pitch)
                        self._active_notes.discard((active_channel, pitch))
                self._channel_mutes.add(channel)
            else:
                self._channel_mutes.discard(channel)
            if instrument_names and instrument_names[0] in self._role_mutes:
                self._role_mutes[instrument_names[0]] = muted
        elif kind == "channel_controls":
            channel, volume, pan, expression = arguments
            if self._native_synth is not None:
                self._native_synth.control_change(channel, 7, volume)
                self._native_synth.control_change(channel, 10, pan)
                self._native_synth.control_change(channel, 11, expression)
            else:
                self.fs.cc(channel, 7, volume)
                self.fs.cc(channel, 10, pan)
                self.fs.cc(channel, 11, expression)
        elif kind == "program_select":
            if self._native_synth is None:
                raise AudioInitializationError("A seleção de programa exige o wrapper FluidSynth.")
            channel, program, bank, *instrument_ids = arguments
            instrument = (
                instrument_ids[0] if instrument_ids else self._instrument_for_channel(channel)
            )
            details = self._native_synth.select_channel_program(
                channel, program, bank, instrument_id=instrument
            )
            self._program_by_channel[channel] = (program, bank)
            self._program_info[instrument] = details

    def _produce(self) -> None:
        assert self._native_synth is not None and self._processor is not None
        try:
            while not self._stop_event.is_set():
                if self._drain_commands():
                    return
                if self._buffer.occupancy_blocks >= self._buffer.capacity_blocks:
                    self._buffer_space_event.clear()
                    if (
                        self._buffer.occupancy_blocks < self._buffer.capacity_blocks
                        or not self._commands.empty()
                    ):
                        continue
                    self._buffer_space_event.wait(timeout=0.1)
                    continue
                started = time.perf_counter()
                generated_at = time.monotonic()
                raw = self._native_synth.render_s16(self.config.buffer_size)
                synthesis_ms = (time.perf_counter() - started) * 1000.0
                processed = self._processor.process_s16(
                    raw,
                    self.config.buffer_size,
                    self._current_target_controls(),
                    sequence=self._frames_produced // self.config.buffer_size,
                    generated_at_monotonic=generated_at,
                    synthesis_ms=synthesis_ms,
                )
                self._buffer.push(processed.block)
                if self._current_target_controls().muted:
                    self._fade_complete_event.set()
                block_end_frame = self._frames_produced + self.config.buffer_size
                while self._pending_event_commands:
                    submitted_at, deadline, is_note_on = self._pending_event_commands.popleft()
                    if is_note_on:
                        self._note_ons_rendered += 1
                        self._note_on_render_marks.append(block_end_frame)
                    self._command_to_render_ms.append(
                        max(0.0, generated_at - submitted_at) * 1000.0
                    )
                    quantization_error = max(
                        0, math.ceil((generated_at - deadline) * self.config.sample_rate)
                    )
                    self._maximum_quantization_error_frames = max(
                        self._maximum_quantization_error_frames, quantization_error
                    )
                    self._maximum_render_deadline_lateness_frames = max(
                        self._maximum_render_deadline_lateness_frames, quantization_error
                    )
                if self._buffer.occupancy_blocks >= self.config.audio_prebuffer_blocks:
                    self._ready_event.set()
                self._synthesis_ms.append(processed.synthesis_ms)
                self._dsp_ms.append(processed.dsp_ms)
                with self._state_lock:
                    self._frames_produced += self.config.buffer_size
                    self._clipped_samples += processed.clipped_samples
                    self._input_full_scale_samples += processed.input_full_scale_samples
                    self._post_dsp_over_ceiling_samples += processed.post_dsp_over_ceiling_samples
                    self._input_peak = max(self._input_peak, processed.input_peak)
                    self._post_dsp_peak = max(self._post_dsp_peak, processed.post_dsp_peak)
                    self._last_peak = processed.peak
                    self._last_rms = processed.rms
                block = processed.block
                self._scope_blocks.append(
                    (block.generated_at_monotonic, block.data, block.audio_format.channels)
                )
                self._level_history.append(
                    (block.generated_at_monotonic, processed.peak, processed.rms)
                )
                # Before the stream opens, keep rendering until the prebuffer target
                # is reached; only then wait for the device to start consuming.
                if (
                    not self._stream_started_event.is_set()
                    and self._buffer.occupancy_blocks >= self.config.audio_prebuffer_blocks
                ):
                    while not self._stop_event.is_set() and not self._stream_started_event.wait(
                        timeout=0.1
                    ):
                        pass
        except Exception as exc:
            with self._state_lock:
                self._failure = f"{type(exc).__name__}: {exc}"
                self._state = AudioPipelineState.FAILED
            self._ready_event.set()
            logger.exception("O produtor PCM encerrou após falha.")
        finally:
            if self._native_synth is not None:
                self._native_synth.shutdown()

    def _drain_commands(self) -> bool:
        if self._commands is None or self._native_synth is None:
            return False
        while True:
            try:
                command = self._commands.get_nowait()
            except queue.Empty:
                return False
            kind = command.kind
            submitted_at = command.submitted_at_monotonic
            deadline = command.deadline_monotonic
            synth = self._native_synth
            self._command_queue_wait_ms.append(max(0.0, time.monotonic() - submitted_at) * 1000)
            if kind == "note_on":
                channel, pitch, velocity = command.channel, command.pitch, command.velocity
                try:
                    legacy_role = self._instrument_for_channel(channel)
                except ValueError:
                    legacy_role = f"channel:{channel}"
                instrument = command.instrument_id or legacy_role
                expected = None if command.program is None else (command.program, command.bank)
                selected = getattr(self, "_program_by_channel", {}).get(channel)
                fallback = getattr(self, "_program_fallback_by_channel", {}).get(channel)
                expected_matches = (
                    expected is None
                    or selected == expected
                    or (
                        fallback is not None and fallback[0] == expected and fallback[1] == selected
                    )
                )
                if (
                    self._role_mutes.get(legacy_role, False)
                    or channel in getattr(self, "_channel_mutes", set())
                    or not expected_matches
                ):
                    self._suppressed_note_ons += 1
                    self._suppressed_note_ons_by_instrument[instrument] = (
                        self._suppressed_note_ons_by_instrument.get(instrument, 0) + 1
                    )
                    self._notify_midi_event(
                        "note_on",
                        command,
                        suppressed=True,
                        applied=False,
                        applied_at=time.monotonic(),
                    )
                    continue
                synth.note_on(channel, pitch, velocity)
                self._active_notes.add((channel, pitch))
                self._note_ons_applied = getattr(self, "_note_ons_applied", 0) + 1
                self._pending_event_commands.append((submitted_at, deadline, True))
                self._notify_midi_event("note_on", command, applied_at=time.monotonic())
            elif kind == "note_off":
                channel, pitch = command.channel, command.pitch
                applied = (channel, pitch) in self._active_notes
                if applied:
                    synth.note_off(channel, pitch)
                    self._active_notes.discard((channel, pitch))
                self._pending_event_commands.append((submitted_at, deadline, False))
                self._notify_midi_event(
                    "note_off",
                    command,
                    applied=applied,
                    applied_at=time.monotonic(),
                )
            elif kind == "control_change":
                if command.channel in getattr(self, "_channel_mutes", set()) and (
                    command.controller == 64 and command.value > 0
                ):
                    continue  # a muted channel never re-engages the pedal
                synth.control_change(command.channel, command.controller, command.value)
                self._control_changes_applied = getattr(self, "_control_changes_applied", 0) + 1
            elif kind == "pitch_bend":
                bend = getattr(synth, "pitch_bend", None)
                if callable(bend):
                    bend(command.channel, command.value)
                    self._pitch_bends_applied = getattr(self, "_pitch_bends_applied", 0) + 1
                else:
                    self._pitch_bends_unsupported = getattr(self, "_pitch_bends_unsupported", 0) + 1
            elif kind == "channel_mute":
                channel = command.channel
                muted = bool(command.value)
                if muted:
                    # Release the pedal first: CC64 down would keep released notes sounding.
                    synth.control_change(channel, 64, 0)
                    for active_channel, pitch in tuple(self._active_notes):
                        if active_channel == channel:
                            synth.note_off(channel, pitch)
                            self._active_notes.discard((active_channel, pitch))
                    self._channel_mutes.add(channel)
                else:
                    self._channel_mutes.discard(channel)
                if command.instrument_id in self._role_mutes:
                    self._role_mutes[command.instrument_id] = muted
            elif kind == "channel_controls":
                controls = (command.value, command.pan, command.expression)
                cache = getattr(self, "_channel_controls_cache", {})
                if cache.get(command.channel) != controls:
                    synth.control_change(command.channel, 7, command.value)
                    synth.control_change(command.channel, 10, command.pan)
                    synth.control_change(command.channel, 11, command.expression)
                    cache[command.channel] = controls
                    self._channel_controls_cache = cache
            elif kind == "program_select":
                channel = command.channel
                instrument = command.instrument_id or f"channel:{channel}"
                program_cache = getattr(self, "_program_by_channel", {})
                requested = (command.program, command.bank)
                if program_cache.get(channel) == requested:
                    continue
                if any(active_channel == channel for active_channel, _ in self._active_notes):
                    self._program_change_blocked += 1
                    continue
                synth.control_change(channel, 64, 0)
                synth.control_change(channel, 123, 0)
                synth.control_change(channel, 121, 0)
                synth.control_change(channel, 7, 100)
                synth.control_change(channel, 10, 64)
                synth.control_change(channel, 11, 100)
                selector = getattr(synth, "select_channel_program", None)
                try:
                    if callable(selector):
                        details = selector(
                            channel, command.program, command.bank, instrument_id=instrument
                        )
                    else:
                        details = synth.select_program(instrument, command.program, command.bank)
                    if (
                        details.get("verified")
                        and details.get("program_index_0_based") != command.program
                    ):
                        raise AudioInitializationError(
                            "FluidSynth carregou outro programa do solicitado."
                        )
                    program_cache[channel] = requested
                    self._program_fallback_by_channel.pop(channel, None)
                except Exception as exc:
                    if not instrument.startswith("gm:") or command.program == 0:
                        details = {
                            "channel": channel,
                            "available": False,
                            "verified": False,
                            "requested_program_index_0_based": command.program,
                            "requested_gm_program_1_based": command.program + 1,
                            "requested_bank": command.bank,
                            "requested_soundfont_id": getattr(synth, "_soundfont_id", None),
                            "program_index_0_based": None,
                            "gm_program": None,
                            "gm_name": None,
                            "bank": None,
                            "soundfont_id": None,
                            "soundfont_preset": None,
                            "selection_status": "unavailable_no_fallback",
                            "selection_error": f"{type(exc).__name__}: {exc}",
                        }
                        program_cache.pop(channel, None)
                        self._program_fallback_by_channel.pop(channel, None)
                    else:
                        try:
                            if callable(selector):
                                details = selector(channel, 0, 0, instrument_id=instrument)
                            else:
                                details = synth.select_program(instrument, 0, 0)
                            details.update(
                                requested_program_index_0_based=command.program,
                                requested_gm_program_1_based=command.program + 1,
                                requested_bank=command.bank,
                                fallback_program_index_0_based=0,
                                fallback_program_number_1_based=1,
                                fallback_reason=f"{type(exc).__name__}: {exc}",
                                selection_status="explicit_acoustic_grand_piano_fallback",
                            )
                            program_cache[channel] = (0, 0)
                            self._program_fallback_by_channel[channel] = (requested, (0, 0))
                        except Exception as fallback_exc:
                            details = {
                                "channel": channel,
                                "available": False,
                                "verified": False,
                                "requested_program_index_0_based": command.program,
                                "requested_gm_program_1_based": command.program + 1,
                                "requested_bank": command.bank,
                                "program_index_0_based": None,
                                "gm_program": None,
                                "soundfont_id": None,
                                "soundfont_preset": None,
                                "selection_status": "unavailable_fallback_failed",
                                "selection_error": f"{type(fallback_exc).__name__}: {fallback_exc}",
                                "fallback_reason": f"{type(exc).__name__}: {exc}",
                            }
                            program_cache.pop(channel, None)
                            self._program_fallback_by_channel.pop(channel, None)
                self._program_by_channel = program_cache
                self._channel_controls_cache[channel] = (100, 64, 100)
                with self._state_lock:
                    self._program_info[instrument] = details
                observer = getattr(self, "_orchestration_program_observer", None)
                if callable(observer):
                    observer(channel, details)
            elif kind == "all_notes_off":
                synth.all_notes_off()
                self._active_notes.clear()
            elif kind == "shutdown":
                synth.all_notes_off()
                self._active_notes.clear()
                self._stop_event.set()
                return True

    def _notify_midi_event(
        self,
        kind: str,
        command: AudioSynthCommand,
        *,
        applied_at: float,
        suppressed: bool = False,
        applied: bool = True,
    ) -> None:
        observer = self._midi_event_observer
        if observer is None:
            return
        try:
            observer(
                kind,
                command.event_id,
                self._frames_produced,
                applied_at,
                submitted_at=command.submitted_at_monotonic,
                deadline=command.deadline_monotonic,
                suppressed=suppressed,
                applied=applied,
            )
        except Exception:
            logger.exception("Falha isolada no correlacionador MIDI/PCM.")

    def _current_target_controls(self) -> AudioControls:
        with self._control_lock:
            return self._target_controls

    def _channel_for(self, instrument: str) -> int:
        try:
            channel = self.instruments[instrument]
        except KeyError as exc:
            raise ValueError(f"Instrumento MIDI desconhecido: {instrument}") from exc
        if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 15:
            raise ValueError(f"Canal MIDI inválido para {instrument}: {channel}")
        return channel

    def _instrument_for_channel(self, channel: int) -> str:
        for instrument, selected_channel in self.instruments.items():
            if selected_channel == channel:
                return instrument
        raise ValueError(f"Canal MIDI sem papel configurado: {channel}")

    @staticmethod
    def _validate_dispatch_times(deadline: float, dispatched_at: float) -> None:
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in (deadline, dispatched_at)
        ):
            raise ValueError("Deadline e instante de dispatch precisam ser finitos.")
        if deadline < 0 or dispatched_at < deadline:
            raise ValueError("O dispatch não pode anteceder o deadline musical.")

    @staticmethod
    def _validate_midi_value(name: str, value: int, *, allow_zero: bool) -> None:
        minimum = 0 if allow_zero else 1
        if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= 127:
            raise ValueError(f"{name} deve ser um inteiro MIDI entre {minimum} e 127.")


__all__ = ["AudioEngine", "AudioInitializationError", "AudioDeviceState"]
