"""Local, bounded session controls for deterministic Phase 8.1 audio diagnostics."""

from __future__ import annotations

import sys
import tempfile
import threading
import time
import uuid
import wave
from array import array
from dataclasses import asdict
from pathlib import Path
from typing import Any

from hardware_pulse.audio.synthesizer import DIAGNOSTIC_PROGRAMS, FluidSynthPCM
from hardware_pulse.config import AppConfig
from hardware_pulse.music.controls import ControlPoint, controls_from_dicts
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.lead_event_capture import LeadEventCapture


def controlled_test_patterns() -> tuple[dict[str, Any], ...]:
    """Return explicit, bounded fixtures used only for synth diagnostics."""
    return (
        {"id": "A", "name": "nota isolada", "notes": ((0.0, 69, 64, 0.5),)},
        {"id": "B", "name": "nota sustentada", "notes": ((0.0, 69, 64, 2.0),)},
        {
            "id": "C",
            "name": "repetição lenta",
            "notes": tuple((float(i), 69, 64, 0.75) for i in range(4)),
        },
        {
            "id": "D",
            "name": "repetição rápida",
            "notes": tuple((i * 0.25, 69, 64, 0.18) for i in range(8)),
        },
        {
            "id": "E",
            "name": "alternância de pitches",
            "notes": tuple(
                (i * 0.45, pitch, 64, 0.35) for i, pitch in enumerate((60, 64, 67, 72, 67, 64))
            ),
        },
        {
            "id": "F",
            "name": "retrigger controlado",
            "notes": ((0.0, 69, 64, 0.8), (0.3, 69, 64, 0.5)),
        },
        {
            "id": "G",
            "name": "variação de velocidade",
            "notes": ((0.0, 69, 28, 0.5), (0.75, 69, 64, 0.5), (1.5, 69, 104, 0.5)),
        },
        {
            "id": "H",
            "name": "durações diferentes",
            "notes": (
                (0.0, 69, 64, 0.15),
                (0.5, 69, 64, 0.45),
                (1.5, 69, 64, 0.9),
                (3.0, 69, 64, 1.8),
            ),
        },
        {
            "id": "I",
            "name": "sobreposição controlada",
            "notes": ((0.0, 60, 58, 1.2), (0.2, 64, 58, 1.0), (0.4, 67, 58, 0.8)),
        },
        {"id": "J", "name": "encerramento e note-off", "notes": ((0.0, 69, 64, 1.5),)},
    )


class AudioDiagnosticSessionController:
    """Coordinate captures, A/B playback, controlled synth tests, and temporary WAV renders."""

    def __init__(
        self,
        capture: LeadEventCapture,
        audio: Any,
        scheduler: Any,
        sequencer: Any,
        config: AppConfig,
    ) -> None:
        self.capture = capture
        self.audio = audio
        self.scheduler = scheduler
        self.sequencer = sequencer
        self.config = config
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self._job: dict[str, Any] = {"state": "idle", "mode": None, "error": None}
        self._last_original_configuration: dict[str, Any] | None = None
        self._last_offline_render_path: str | None = None
        self._capture_end_snapshot_finalized = False

    def snapshot(self) -> dict[str, Any]:
        capture = self.capture.snapshot(include_events=False, include_pcm_trace=False)
        if capture["state"] in {"ready", "incomplete"} and not self._capture_end_snapshot_finalized:
            self.capture.set_pcm_snapshot(
                "end",
                self._pcm_snapshot(
                    include_anomaly_trace=True,
                    include_anomaly_events=True,
                ),
            )
            self._capture_end_snapshot_finalized = True
            capture = self.capture.snapshot(include_events=False, include_pcm_trace=False)
        with self._lock:
            return {
                "programs": [
                    {"index_0_based": index, "gm_number_1_based": index + 1, "name": name}
                    for index, name in DIAGNOSTIC_PROGRAMS.items()
                ],
                "capture": capture,
                "job": dict(self._job),
                "restore_available": self._last_original_configuration is not None,
                "offline_render_available": self.offline_render_path() is not None,
                "audio_environment": {
                    "sample_rate": self.config.sample_rate,
                    "block_frames": self.config.buffer_size,
                    "queue_capacity_blocks": self.config.audio_queue_blocks,
                    "soundfont_basename": (
                        None
                        if self.config.soundfont_path is None
                        else self.config.soundfont_path.name
                    ),
                    "dsp_must_be_bypassed_for_test": True,
                    "volume": self.audio.get_diagnostic_state().get("master_volume"),
                },
            }

    def capture_report(self) -> dict[str, Any]:
        """Return full MIDI events and the bounded PCM anomaly trace on explicit request."""
        self.snapshot()
        return self.capture.snapshot(include_events=True, include_pcm_trace=True)

    def start_capture(self, duration_seconds: int = 60) -> dict[str, Any]:
        self._require_idle_job()
        self._require_live_audio()
        state = self.audio.get_diagnostic_state()
        lead = state.get("roles", {}).get("lead", {})
        if lead.get("muted"):
            raise RuntimeError("Reative o Lead antes de capturar uma sequência audível.")
        pcm = self._pcm_snapshot(
            include_anomaly_trace=True,
            include_anomaly_events=False,
        )
        result = self.capture.start(duration_seconds, program=lead.get("midi_program"))
        self.capture.set_pcm_snapshot("start", pcm)
        self._capture_end_snapshot_finalized = False
        return result

    def stop_capture(self) -> dict[str, Any]:
        self.capture.set_pcm_snapshot(
            "end",
            self._pcm_snapshot(
                include_anomaly_trace=True,
                include_anomaly_events=True,
            ),
        )
        result = self.capture.stop(include_events=False, include_pcm_trace=False)
        self._capture_end_snapshot_finalized = result["state"] in {"ready", "incomplete"}
        return self.capture.snapshot(include_events=False, include_pcm_trace=False)

    def start_replay(self, program: int) -> dict[str, Any]:
        if program not in DIAGNOSTIC_PROGRAMS:
            raise ValueError("Programa fora da lista de comparação diagnóstica Fase 8.1.")
        self._require_live_audio()
        capture = self.capture.snapshot(include_events=False, include_pcm_trace=False)
        if capture["state"] != "ready":
            raise RuntimeError("Encerre e aguarde a captura completa do Lead antes da reprodução.")
        if not capture["event_count"]:
            raise RuntimeError("A captura não contém eventos do Lead.")
        if capture["statistics"]["missing_effective_note_offs"]:
            raise RuntimeError(
                "A captura contém note-offs efetivos ausentes; reprodução bloqueada."
            )
        if capture["statistics"].get("missing_rendered_note_offs", 0):
            raise RuntimeError("A captura ainda não confirmou todos os note-offs no render PCM.")
        if capture["statistics"].get("suppressed_note_ons", 0):
            raise RuntimeError("A captura contém note-ons suprimidos pelo mute do Lead.")
        self._start_job("captured_replay", program, self._run_captured_replay)
        return self.snapshot()["job"]

    def start_synth_tests(self, program: int) -> dict[str, Any]:
        if program not in DIAGNOSTIC_PROGRAMS:
            raise ValueError("Programa fora da lista de comparação diagnóstica Fase 8.1.")
        self._require_live_audio()
        capture = self.capture.snapshot(include_events=False, include_pcm_trace=False)
        if capture["state"] in {"capturing", "closing"}:
            raise RuntimeError("Encerre a captura antes de executar os testes de síntese.")
        self._start_job("controlled_synth_tests", program, self._run_synth_tests)
        return self.snapshot()["job"]

    def start_offline_render(self, program: int) -> dict[str, Any]:
        if program not in DIAGNOSTIC_PROGRAMS:
            raise ValueError("Programa fora da lista de comparação diagnóstica Fase 8.1.")
        capture = self.capture.snapshot(include_events=False, include_pcm_trace=False)
        if capture["state"] != "ready" or not capture["event_count"]:
            raise RuntimeError("É necessária uma captura Lead completa para renderizar o WAV.")
        if self.config.soundfont_path is None:
            raise RuntimeError("Configure um SoundFont verificado para o render offline.")
        if capture["statistics"]["missing_effective_note_offs"]:
            raise RuntimeError("A captura contém note-offs efetivos ausentes; render bloqueado.")
        if capture["statistics"].get("missing_rendered_note_offs", 0):
            raise RuntimeError("A captura ainda não confirmou todos os note-offs no render PCM.")
        if capture["statistics"].get("suppressed_note_ons", 0):
            raise RuntimeError("A captura contém note-ons suprimidos pelo mute do Lead.")
        self._start_job("offline_render", program, self._run_offline_render)
        return self.snapshot()["job"]

    def restore_configuration(self) -> dict[str, Any]:
        """Reapply the most recent pre-diagnostic Lead and DSP settings."""
        self._require_idle_job()
        configuration = self._last_original_configuration
        if configuration is None:
            return {"restored": False, "reason": "nenhuma sessão alterou a configuração"}
        was_paused = self.scheduler.snapshot().paused
        if not was_paused:
            self.sequencer.pause()
        pending: tuple[MusicalEvent, ...] = ()
        try:
            pending = self.scheduler.take_pending_events()
            details = self.audio.set_diagnostic_program(
                "lead", configuration["program"], bank=configuration["bank"]
            )
            self.audio.set_role_muted("lead", configuration["muted"])
            effects = configuration["effects"] if configuration["effects_enabled"] else []
            self.audio.set_effect_selection(effects)
            self._wait_role_mute(configuration["muted"])
            self._wait_effect_selection(effects)
            return {"restored": True, "lead_program": details, "effects": effects}
        finally:
            if pending:
                self.scheduler.schedule_many(pending)
            if not was_paused and self.scheduler.snapshot().paused:
                self.sequencer.resume()

    def offline_render_path(self) -> Path | None:
        with self._lock:
            path_value = self._last_offline_render_path
        if not isinstance(path_value, str):
            return None
        path = Path(path_value).resolve()
        expected_directory = (
            Path(tempfile.gettempdir()) / "hardware-pulse-phase8-1-diagnostics"
        ).resolve()
        if path.parent != expected_directory or path.suffix.lower() != ".wav" or not path.is_file():
            return None
        return path

    def stop_job(self) -> dict[str, Any]:
        self._cancel.set()
        return self.snapshot()["job"]

    def shutdown(self, timeout: float = 3.0) -> None:
        self._cancel.set()
        worker = self._worker
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=max(0.0, timeout))

    def _start_job(self, mode: str, program: int, target) -> None:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise RuntimeError("Outro diagnóstico de áudio já está em andamento.")
            self._cancel = threading.Event()
            self._job = {
                "id": uuid.uuid4().hex,
                "state": "starting",
                "mode": mode,
                "program_index_0_based": program,
                "gm_number_1_based": program + 1,
                "requested_program_name": DIAGNOSTIC_PROGRAMS[program],
                "effective_preset": None,
                "current_case": None,
                "result": None,
                "error": None,
            }
            self._worker = threading.Thread(
                target=target,
                args=(program,),
                name="hardware-pulse-audio-diagnostic",
                daemon=True,
            )
            self._worker.start()

    def _prepare_live_job(
        self, program: int
    ) -> tuple[int, int, bool, list[str], bool, bool, tuple[MusicalEvent, ...]]:
        state = self.audio.get_diagnostic_state()
        lead = state["roles"]["lead"]
        current_program = lead.get("midi_program") or {}
        original_program = current_program.get("program_index_0_based")
        if original_program is None:
            original_program = current_program.get("requested_program_index_0_based")
        if original_program is None or original_program not in range(128):
            raise RuntimeError("Não foi possível guardar o programa original do Lead.")
        original_mute = bool(lead.get("muted", False))
        original_effects = list(state.get("effects", {}).get("selected", []))
        original_effects_enabled = bool(state.get("effects", {}).get("enabled", False))
        original_bank = current_program.get("bank")
        if original_bank is None:
            original_bank = current_program.get("requested_bank", 0)
        original_bank = int(original_bank or 0)
        self._last_original_configuration = {
            "program": original_program,
            "bank": original_bank,
            "muted": original_mute,
            "effects": list(original_effects),
            "effects_enabled": original_effects_enabled,
        }
        was_paused = self.scheduler.snapshot().paused
        if not was_paused:
            self.sequencer.pause()
        pending = self.scheduler.take_pending_events()
        try:
            self.audio.set_role_muted("lead", False)
            self.audio.set_effect_selection([])
            self._wait_role_mute(False)
            self._wait_effect_selection([])
            details = self.audio.set_diagnostic_program("lead", program, bank=0)
            with self._lock:
                self._job["effective_preset"] = details
                self._job["state"] = "running"
            # Drain queued PCM and release tails before the controlled sequence starts.
            time.sleep(max(0.25, self.config.buffer_size / self.config.sample_rate * 3))
            return (
                original_program,
                original_bank,
                original_mute,
                original_effects,
                original_effects_enabled,
                was_paused,
                pending,
            )
        except Exception:
            self._restore_live_configuration(
                original_program,
                original_bank,
                original_mute,
                original_effects,
                original_effects_enabled,
                was_paused,
                pending,
            )
            raise

    def _finish_live_job(
        self,
        original_program: int,
        original_bank: int,
        original_mute: bool,
        original_effects: list[str],
        original_effects_enabled: bool,
        was_paused: bool,
        pending: tuple[MusicalEvent, ...],
    ) -> None:
        self._restore_live_configuration(
            original_program,
            original_bank,
            original_mute,
            original_effects,
            original_effects_enabled,
            was_paused,
            pending,
        )

    def _restore_live_configuration(
        self,
        original_program: int,
        original_bank: int,
        original_mute: bool,
        original_effects: list[str],
        original_effects_enabled: bool,
        was_paused: bool,
        pending: tuple[MusicalEvent, ...],
    ) -> None:
        try:
            if not self.scheduler.snapshot().paused:
                self.sequencer.pause()
            self.scheduler.clear_pending()
            try:
                self.audio.set_diagnostic_program("lead", original_program, bank=original_bank)
                self.audio.set_role_muted("lead", original_mute)
                self.audio.set_effect_selection(
                    original_effects if original_effects_enabled else []
                )
                self._wait_role_mute(original_mute)
                self._wait_effect_selection(original_effects if original_effects_enabled else [])
            finally:
                if pending:
                    self.scheduler.schedule_many(pending)
        finally:
            if not was_paused and self.scheduler.started:
                self.sequencer.resume()

    def _run_captured_replay(self, program: int) -> None:
        saved = None
        try:
            saved = self._prepare_live_job(program)
            pcm_before = self._pcm_snapshot()
            completed = self._play_events(self._captured_events_as_musical_events())
            pcm_after = self._pcm_snapshot()
            with self._lock:
                self._job["state"] = "completed" if completed else "cancelled"
                self._job["result"] = {
                    "sequence_event_count": len(self.capture.sequence()),
                    "same_captured_event_sequence": True,
                    "program_index_0_based": program,
                    "realtime_pcm_before": pcm_before,
                    "realtime_pcm_after": pcm_after,
                    "realtime_pcm_delta": self._pcm_delta(pcm_before, pcm_after),
                }
        except Exception as exc:
            with self._lock:
                self._job.update(state="failed", error=f"{type(exc).__name__}: {exc}")
        finally:
            if saved is not None:
                try:
                    self._finish_live_job(*saved)
                except Exception as exc:
                    with self._lock:
                        self._job.update(
                            state="failed",
                            error=f"Falha ao restaurar configuração: {type(exc).__name__}: {exc}",
                        )

    def _run_synth_tests(self, program: int) -> None:
        saved = None
        completed: list[str] = []
        try:
            saved = self._prepare_live_job(program)
            pcm_before = self._pcm_snapshot()
            for pattern in controlled_test_patterns():
                if self._cancel.is_set():
                    break
                with self._lock:
                    self._job["current_case"] = {"id": pattern["id"], "name": pattern["name"]}
                notes = tuple(
                    self._make_event(
                        f"diagnostic-{pattern['id']}-{index}",
                        offset,
                        pitch,
                        velocity,
                        duration,
                    )
                    for index, (offset, pitch, velocity, duration) in enumerate(pattern["notes"])
                )
                if not self._play_events(notes):
                    break
                completed.append(pattern["id"])
                if pattern["id"] == "J":
                    self.audio.all_notes_off()
                if self._cancel.wait(1.5):
                    break
            pcm_after = self._pcm_snapshot()
            with self._lock:
                self._job["state"] = "completed" if not self._cancel.is_set() else "cancelled"
                self._job["result"] = {
                    "completed_cases": completed,
                    "available_cases": 10,
                    "realtime_pcm_before": pcm_before,
                    "realtime_pcm_after": pcm_after,
                    "realtime_pcm_delta": self._pcm_delta(pcm_before, pcm_after),
                }
                self._job["current_case"] = None
        except Exception as exc:
            with self._lock:
                self._job.update(state="failed", error=f"{type(exc).__name__}: {exc}")
        finally:
            if saved is not None:
                try:
                    self._finish_live_job(*saved)
                except Exception as exc:
                    with self._lock:
                        self._job.update(
                            state="failed",
                            error=f"Falha ao restaurar configuração: {type(exc).__name__}: {exc}",
                        )

    def _run_offline_render(self, program: int) -> None:
        was_paused = self.scheduler.snapshot().paused
        pending: tuple[MusicalEvent, ...] = ()
        pcm_before: dict[str, Any] = {}
        try:
            if not was_paused:
                self.sequencer.pause()
            pending = self.scheduler.take_pending_events()
            self._set_job_state("running")
            master_volume = float(self.audio.get_diagnostic_state().get("master_volume", 0.25))
            pcm_before = self._pcm_snapshot()
            result = render_captured_sequence_wav(
                sequence=self.capture.sequence(),
                program=program,
                config=self.config,
                sample_rate=self.config.sample_rate,
                block_frames=self.config.buffer_size,
                master_volume=master_volume,
                cancel_event=self._cancel,
            )
            pcm_after = self._pcm_snapshot()
            result["realtime_pcm_before"] = pcm_before
            result["realtime_pcm_after"] = pcm_after
            result["realtime_pcm_delta"] = self._pcm_delta(pcm_before, pcm_after)
            with self._lock:
                self._last_offline_render_path = result.get("wav_path")
                self._job.update(
                    state="completed",
                    effective_preset=result.pop("preset"),
                    result=result,
                )
        except Exception as exc:
            with self._lock:
                state = "cancelled" if self._cancel.is_set() else "failed"
                error = None if state == "cancelled" else f"{type(exc).__name__}: {exc}"
                self._job.update(state=state, error=error)
        finally:
            if pending:
                self.scheduler.schedule_many(pending)
            if not was_paused and self.scheduler.started:
                self.sequencer.resume()

    def _play_events(self, events: tuple[MusicalEvent, ...]) -> bool:
        if not events:
            raise RuntimeError("A sequência diagnóstica está vazia.")
        if len(events) * 2 > self.scheduler.max_pending_items:
            raise RuntimeError("A captura excede a capacidade limitada da fila MIDI.")
        if not self.scheduler.snapshot().paused:
            raise RuntimeError("O compositor precisa permanecer pausado durante o replay.")
        bpm = self.scheduler.bpm
        sample_lead = max(
            0.05,
            self.config.buffer_size / self.config.sample_rate * 3,
        )
        base_time = time.monotonic() + sample_lead
        actions: list[tuple[float, int, MusicalEvent]] = []
        for index, event in enumerate(events):
            diagnostic_event = MusicalEvent(
                f"diagnostic-{uuid.uuid4().hex}-{index}",
                "lead",
                event.pitch,
                event.velocity,
                event.start_beat,
                event.duration_beats,
            )
            actions.append(
                (
                    base_time + event.start_beat * 60.0 / bpm,
                    1,
                    diagnostic_event,
                )
            )
            actions.append(
                (
                    base_time + event.end_beat * 60.0 / bpm,
                    0,
                    diagnostic_event,
                )
            )
        actions.sort(key=lambda action: (action[0], action[1], action[2].event_id))
        try:
            for deadline, kind_order, event in actions:
                if self._cancel.is_set():
                    return False
                if self._cancel.wait(max(0.0, deadline - time.monotonic())):
                    return False
                dispatched_at = time.monotonic()
                if kind_order == 0:
                    self.audio.stop_musical_event_at(event, deadline, dispatched_at)
                else:
                    self.audio.play_musical_event_at(event, deadline, dispatched_at)
            last_deadline = actions[-1][0]
            cancelled = self._cancel.wait(max(0.0, last_deadline - time.monotonic()) + 0.3)
            return not cancelled
        finally:
            if self._cancel.is_set():
                self.audio.all_notes_off()

    def _captured_events_as_musical_events(self) -> tuple[MusicalEvent, ...]:
        records = [
            record
            for record in self.capture.sequence()
            if record.get("note_on_frame") is not None and record.get("note_off_frame") is not None
        ]
        if not records:
            raise RuntimeError("A captura não possui pares note-on/note-off renderizados.")
        first_frame = min(record["note_on_frame"] for record in records)
        sample_rate = self.config.sample_rate
        events: list[MusicalEvent] = []
        for index, record in enumerate(
            sorted(records, key=lambda item: (item["note_on_frame"], item["event_id"]))
        ):
            onset_seconds = (record["note_on_frame"] - first_frame) / sample_rate
            duration_seconds = (record["note_off_frame"] - record["note_on_frame"]) / sample_rate
            if duration_seconds <= 0:
                raise RuntimeError(f"Duração PCM não positiva no evento {record['event_id']}.")
            events.append(
                self._make_event(
                    f"capture-{index}",
                    onset_seconds,
                    record["pitch"],
                    record["velocity"],
                    duration_seconds,
                    _rescaled_controls(record, duration_seconds * self.scheduler.bpm / 60.0),
                )
            )
        return tuple(events)

    def _make_event(
        self,
        event_id: str,
        offset_seconds: float,
        pitch: int,
        velocity: int,
        duration_seconds: float,
        controls: tuple = (),
    ) -> MusicalEvent:
        bpm = self.scheduler.bpm
        return MusicalEvent(
            event_id,
            "lead",
            pitch,
            velocity,
            offset_seconds * bpm / 60.0,
            duration_seconds * bpm / 60.0,
            controls=controls,
        )

    def _wait_role_mute(self, muted: bool, timeout: float = 2.0) -> None:
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            state = self.audio.get_diagnostic_state()
            if state.get("roles", {}).get("lead", {}).get("muted") is muted:
                return
            time.sleep(0.005)
        raise RuntimeError("O worker não confirmou o estado de mute do Lead.")

    def _wait_effect_selection(self, effects: list[str], timeout: float = 2.0) -> None:
        expected = tuple(effects)
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            state = self.audio.get_diagnostic_state().get("effects", {})
            if tuple(state.get("selected", ())) == expected:
                return
            time.sleep(0.005)
        raise RuntimeError("O backend não confirmou o bypass/seleção de efeitos.")

    def _pcm_snapshot(
        self,
        *,
        include_anomaly_trace: bool = False,
        include_anomaly_events: bool = False,
    ) -> dict[str, Any]:
        getter = getattr(self.audio, "get_diagnostics", None)
        runtime_getter = getattr(self.audio, "get_diagnostic_state", None)
        anomaly_getter = getattr(self.audio, "get_pcm_anomaly_trace", None)
        result: dict[str, Any] = {"captured_at_monotonic": time.monotonic()}
        try:
            result["available"] = True
            result["diagnostics"] = asdict(getter()) if callable(getter) else None
            result["runtime"] = runtime_getter() if callable(runtime_getter) else None
            result["anomaly_trace"] = (
                anomaly_getter(include_events=include_anomaly_events)
                if include_anomaly_trace and callable(anomaly_getter)
                else None
            )
            if not callable(getter) and not callable(runtime_getter):
                result.update(available=False, reason="backend sem snapshot PCM")
            return result
        except Exception as exc:
            return {"available": False, "reason": type(exc).__name__}

    @staticmethod
    def _pcm_delta(before: dict[str, Any], after: dict[str, Any]) -> dict[str, int | float]:
        before_diagnostics = before.get("diagnostics") or {}
        after_diagnostics = after.get("diagnostics") or {}
        return {
            name: after_diagnostics[name] - value
            for name, value in before_diagnostics.items()
            if name in after_diagnostics
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and isinstance(after_diagnostics[name], (int, float))
            and not isinstance(after_diagnostics[name], bool)
        }

    def _require_idle_job(self) -> None:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise RuntimeError("Aguarde ou encerre o diagnóstico de áudio em andamento.")

    def _require_live_audio(self) -> None:
        getter = getattr(self.audio, "get_diagnostics", None)
        if not callable(getter):
            raise RuntimeError("A sessão exige o backend de áudio FluidSynth PCM real.")
        state = getter()
        if (
            getattr(state, "backend", None) != "fluidsynth-pcm"
            or getattr(state, "state", None) != "running"
            or not getattr(state, "producer_alive", False)
        ):
            raise RuntimeError("Inicie o áudio PCM real antes de capturar ou testar o Lead.")

    def _set_job_state(self, state: str) -> None:
        with self._lock:
            self._job["state"] = state


def render_captured_sequence_wav(
    *,
    sequence: list[dict[str, Any]],
    program: int,
    config: AppConfig,
    sample_rate: int,
    block_frames: int,
    master_volume: float,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Render the captured Lead events to a temporary diagnostic-only WAV via real FluidSynth."""
    if program not in DIAGNOSTIC_PROGRAMS:
        raise ValueError("Programa fora da lista de comparação diagnóstica Fase 8.1.")
    if config.soundfont_path is None:
        raise RuntimeError("SoundFont não configurado para render PCM offline.")
    records = [
        record
        for record in sequence
        if record.get("note_on_frame") is not None and record.get("note_off_frame") is not None
    ]
    if not records:
        raise RuntimeError("Nenhum evento renderizado com frames MIDI/PCM foi capturado.")
    first_frame = min(record["note_on_frame"] for record in records)
    timed_events: list[tuple[int, int, dict[str, Any]]] = []
    for record in records:
        on_frame = record["note_on_frame"] - first_frame
        off_frame = record["note_off_frame"] - first_frame
        if off_frame <= on_frame:
            raise ValueError(f"Duração PCM inválida em {record['event_id']}.")
        timed_events.append((on_frame, 1, record))
        timed_events.append((off_frame, 0, record))
    timed_events.sort(key=lambda item: (item[0], item[1], item[2]["event_id"]))
    final_frame = max(frame for frame, _, _ in timed_events)
    tail_frames = sample_rate * 2
    rendered = array("h")
    synth = FluidSynthPCM(sample_rate, config.soundfont_path, config.native_library_path)
    preset: dict[str, Any] = {}
    try:
        preset = synth.select_program("lead", program, 0)
        cursor = 0
        for frame, kind_order, record in timed_events:
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Render offline cancelado pelo usuário.")
            if frame > cursor:
                _render_frames_in_blocks(
                    synth, frame - cursor, block_frames, rendered, cancel_event
                )
                cursor = frame
            if kind_order == 0:
                synth.note_off(3, record["pitch"])
            else:
                synth.note_on(3, record["pitch"], record["velocity"])
        remaining = max(0, final_frame - cursor) + tail_frames
        if remaining:
            _render_frames_in_blocks(synth, remaining, block_frames, rendered, cancel_event)
    finally:
        synth.all_notes_off()
        synth.shutdown()

    raw_peak = max((abs(value) for value in rendered), default=0)
    raw_full_scale = sum(abs(value) >= 32767 for value in rendered)
    volume = min(1.0, max(0.0, float(master_volume)))
    scaled = array("h", (max(-32768, min(32767, round(value * volume))) for value in rendered))
    if scaled.itemsize != 2:
        raise RuntimeError("O tipo array('h') não é int16 nesta plataforma.")
    if sys.byteorder != "little":
        scaled.byteswap()

    output_dir = Path(tempfile.gettempdir()) / "hardware-pulse-phase8-1-diagnostics"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"lead-program-{program}-{uuid.uuid4().hex[:10]}.wav"
    with wave.open(str(output_path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(scaled.tobytes())

    frame_peaks: list[tuple[int, int, int, int]] = []
    for frame_start in range(0, len(scaled) // 2, block_frames):
        start = frame_start * 2
        end = min(len(scaled), (frame_start + block_frames) * 2)
        frame_peaks.append((scaled[start], scaled[start + 1], scaled[end - 2], scaled[end - 1]))
    boundary_deltas = [
        max(abs(current[0] - previous[2]), abs(current[1] - previous[3]))
        for previous, current in zip(frame_peaks, frame_peaks[1:])
    ]
    scaled_peak = max((abs(value) for value in scaled), default=0)
    return {
        "wav_path": str(output_path),
        "temporary_diagnostic_artifact": True,
        "event_count": len(records),
        "sample_rate": sample_rate,
        "channels": 2,
        "block_frames_reference": block_frames,
        "queue_capacity_blocks_reference_only": config.audio_queue_blocks,
        "master_volume_applied": volume,
        "dsp": "bypass; offline FluidSynth PCM before PortAudio",
        "raw_peak_int16": raw_peak,
        "raw_full_scale_samples": raw_full_scale,
        "scaled_peak_int16": scaled_peak,
        "scaled_clipped_samples": sum(abs(value) >= 32767 for value in scaled),
        "maximum_block_boundary_delta_int16": max(boundary_deltas, default=0),
        "large_boundary_count_over_half_scale": sum(delta > 16384 for delta in boundary_deltas),
        "frames": len(scaled) // 2,
        "duration_seconds": (len(scaled) // 2) / sample_rate,
        "preset": preset,
    }


def _render_frames_in_blocks(
    synth: FluidSynthPCM,
    frame_count: int,
    block_frames: int,
    output: array,
    cancel_event: threading.Event | None,
) -> None:
    remaining = frame_count
    while remaining:
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Render offline cancelado pelo usuário.")
        count = min(block_frames, remaining)
        output.extend(synth.render_s16(count))
        remaining -= count


def _rescaled_controls(record: dict, replay_duration_beats: float) -> tuple:
    """Captured control points, kept at the same fraction of the (replayed) note."""
    original = float(record.get("duration_beats") or 0.0)
    points = controls_from_dicts(record.get("controls"))
    if not points or original <= 0 or replay_duration_beats <= 0:
        return ()
    scale = replay_duration_beats / original
    return tuple(
        ControlPoint(point.offset_beats * scale, point.kind, point.value, point.controller)
        for point in points
        if point.offset_beats * scale < replay_duration_beats
    )
