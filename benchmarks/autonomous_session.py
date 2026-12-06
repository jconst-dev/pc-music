"""Real-sampler headless session; the silent sink does not validate audio playback."""

from __future__ import annotations

import argparse
import json
import statistics
import threading
import time
from collections import deque
from datetime import datetime, timezone

import psutil

from hardware_pulse.config import (
    AppConfig,
    CompositionConfig,
    MusicalMappingConfig,
    MusicConfig,
)
from hardware_pulse.music.composition import AutonomousComposerEngine
from hardware_pulse.music.scheduler import MusicalScheduler
from hardware_pulse.music.sequencer import CompositionSequencer
from hardware_pulse.telemetry.musical_mapping import DIMENSIONS, MusicalTelemetryMapper
from hardware_pulse.telemetry.sampler import TelemetrySampler


class SilentSink:
    """Count scheduler dispatches in memory without opening audio or MIDI devices."""

    def __init__(self) -> None:
        self.note_ons = 0
        self.note_offs = 0
        self._active: set[tuple[str, int]] = set()
        self._lock = threading.Lock()

    def update_effects(self, tension: float, state: str) -> None:
        return None

    def play_note(self, inst_name: str, note: int, velocity: int) -> None:
        with self._lock:
            self.note_ons += 1
            self._active.add((inst_name, note))

    def stop_note(self, inst_name: str, note: int) -> None:
        with self._lock:
            self.note_offs += 1
            self._active.discard((inst_name, note))

    def all_notes_off(self) -> None:
        with self._lock:
            self._active.clear()

    def shutdown(self) -> None:
        self.all_notes_off()

    @property
    def active_notes(self) -> int:
        with self._lock:
            return len(self._active)


def _summary(samples: list[float]) -> dict[str, float | int | None]:
    if not samples:
        return {"count": 0, "mean": None, "p95": None, "max": None}
    ordered = sorted(samples)
    return {
        "count": len(samples),
        "mean": statistics.fmean(samples),
        "p95": ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))],
        "max": ordered[-1],
    }


def run_session(duration_seconds: float, startup_timeout_seconds: float) -> dict[str, object]:
    started_at_utc = datetime.now(timezone.utc).isoformat()
    session_started_monotonic = time.monotonic()
    settings = AppConfig(
        composition=CompositionConfig(mode="autonomous", phrase_measures=4),
        musical_mapping=MusicalMappingConfig(),
    )
    sampler = TelemetrySampler(
        settings.telemetry_intervals, platform_options=settings.telemetry_platform
    )
    mapper = MusicalTelemetryMapper(
        settings.musical_mapping,
        composer_dimensions=frozenset(DIMENSIONS),
    )
    composer = AutonomousComposerEngine(MusicConfig(bpm=80), settings.composition)
    sink = SilentSink()
    scheduler = MusicalScheduler(sink, composer.bpm)
    stop_event = threading.Event()
    mapping_thread: threading.Thread | None = None
    sequence_thread: threading.Thread | None = None
    sequence_error: list[str] = []
    mapping_errors = 0
    mapping_snapshot_count = 0
    last_mapping_id: int | None = None
    mapping_durations_ms: deque[float] = deque(maxlen=100_000)
    planning_durations_ms: deque[float] = deque(maxlen=100_000)
    planning_timing_samples_missing = 0
    planning_samples_observed = 0
    cpu_global: deque[float] = deque(maxlen=86_400)
    cpu_process: deque[float] = deque(maxlen=86_400)
    rss_bytes: deque[int] = deque(maxlen=86_400)
    memory_events_peak = 0
    planned_events_peak = 0
    eligible_dimensions: set[str] = set()
    dimension_sources: dict[str, set[str]] = {}
    fallback_reasons: set[str] = set()
    composition_observation: dict[str, object] | None = None
    process = psutil.Process()

    def process_latest_snapshot() -> None:
        nonlocal mapping_errors, mapping_snapshot_count, last_mapping_id
        try:
            telemetry = sampler.get_snapshot()
            mapping = mapper.process(
                telemetry,
                now_monotonic=max(time.monotonic(), telemetry.created_monotonic),
            )
            if mapping.snapshot_id != last_mapping_id:
                last_mapping_id = mapping.snapshot_id
                mapping_snapshot_count += 1
                mapping_durations_ms.append(mapping.processing_duration_seconds * 1000)
            composer.apply_mapping_snapshot(mapping)
            fallback_reasons.update(
                f"{name}:{reason}"
                for name, reason in composer.get_state_snapshot().fallback_reasons
            )
            for dimension in mapping.dimensions:
                if dimension.status == "AVAILABLE" and dimension.value is not None:
                    eligible_dimensions.add(dimension.name)
                    dimension_sources.setdefault(dimension.name, set()).update(dimension.sources)
        except Exception as exc:
            mapping_errors += 1
            fallback_reasons.add(f"mapping_error:{type(exc).__name__}")

    def mapping_loop() -> None:
        interval = settings.musical_mapping.update_interval_seconds
        while not stop_event.is_set():
            process_latest_snapshot()
            stop_event.wait(interval)

    try:
        sampler.start()
        startup_deadline = time.monotonic() + startup_timeout_seconds
        while time.monotonic() < startup_deadline:
            process_latest_snapshot()
            if composer.telemetry_available:
                break
            time.sleep(min(0.1, max(0.0, startup_deadline - time.monotonic())))

        mapping_thread = threading.Thread(
            target=mapping_loop,
            name="hardware-pulse-session-mapper",
            daemon=False,
        )
        mapping_thread.start()
        composer.start()
        initial_composition = composer.get_state_snapshot()
        memory_events_peak = initial_composition.memory.recent_event_count
        planned_events_peak = initial_composition.planned_event_count
        planning_durations_ms.extend(
            value * 1000 for value in initial_composition.planning_duration_history
        )
        planning_samples_observed = initial_composition.planning_samples
        scheduler.start(threaded=True)

        sequencer = CompositionSequencer(composer, scheduler)

        def sequence_loop() -> None:
            try:
                sequencer.run(stop_event)
            except Exception as exc:
                sequence_error.append(f"{type(exc).__name__}: {exc}")
                stop_event.set()

        sequence_thread = threading.Thread(
            target=sequence_loop,
            name="hardware-pulse-session-sequencer",
            daemon=False,
        )
        sequence_thread.start()

        process.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None)
        integrated_started_monotonic = time.monotonic()
        deadline = time.monotonic() + duration_seconds
        next_sample = time.monotonic()
        while time.monotonic() < deadline and not stop_event.is_set():
            next_sample += 1.0
            time.sleep(max(0.0, min(1.0, next_sample - time.monotonic())))
            cpu_global.append(psutil.cpu_percent(interval=None))
            cpu_process.append(process.cpu_percent(interval=None))
            rss_bytes.append(process.memory_info().rss)
            composition_sample = composer.get_state_snapshot()
            composition_observation = {
                "state": composition_sample.state,
                "key": composition_sample.key,
                "current_chord": composition_sample.current_chord,
                "phrase_index": composition_sample.phrase_index,
                "phrase_measure": composition_sample.phrase_measure,
                "function_arc": (
                    []
                    if composition_sample.objective is None
                    else list(composition_sample.objective.function_arc)
                ),
                "dimensions_used": list(composition_sample.dimensions_used),
                "dimension_sources": {
                    name: list(sources) for name, sources in composition_sample.dimension_sources
                },
                "recent_lead_pitches": list(composition_sample.memory.recent_lead_pitches),
                "recent_rhythm_slots": list(composition_sample.memory.recent_rhythm_slots),
                "recent_lead_durations_beats": list(
                    composition_sample.memory.recent_lead_durations_beats
                ),
            }
            new_plans = max(0, composition_sample.planning_samples - planning_samples_observed)
            new_plan_durations = (
                composition_sample.planning_duration_history[-new_plans:] if new_plans else ()
            )
            planning_durations_ms.extend(value * 1000 for value in new_plan_durations)
            planning_timing_samples_missing += new_plans - len(new_plan_durations)
            planning_samples_observed = composition_sample.planning_samples
            memory_events_peak = max(
                memory_events_peak, composition_sample.memory.recent_event_count
            )
            planned_events_peak = max(planned_events_peak, composition_sample.planned_event_count)

        return_code = "completed" if not sequence_error else "sequence_error"
        integrated_elapsed_seconds = time.monotonic() - integrated_started_monotonic
    finally:
        stop_event.set()
        if sequence_thread is not None:
            sequence_thread.join(timeout=3)
        scheduler.stop(timeout=5)
        if mapping_thread is not None:
            mapping_thread.join(timeout=3)
        composer.stop(timeout=5)
        sampler.shutdown()
        sink.all_notes_off()
        sink.shutdown()

    composition = composer.get_state_snapshot()
    scheduler_state = scheduler.snapshot()
    active_collector_threads = [
        name for name, thread in sampler._threads.items() if thread.is_alive()
    ]
    return {
        "started_at_utc": started_at_utc,
        "session_elapsed_seconds": time.monotonic() - session_started_monotonic,
        "integrated_elapsed_seconds": integrated_elapsed_seconds,
        "requested_duration_seconds": duration_seconds,
        "result": return_code,
        "environment": sampler.environment.os_name,
        "environment_scope": sampler.environment.scope.value,
        "telemetry_source": "TelemetrySampler and MusicalTelemetryMapper running in this process",
        "audio_validation": "none; SilentSink counts calls and produces no sound",
        "eligible_dimensions_seen": sorted(eligible_dimensions),
        "dimension_sources_seen": {
            name: sorted(sources) for name, sources in dimension_sources.items()
        },
        "global_cpu_percent": _summary(cpu_global),
        "process_cpu_percent_one_core": _summary(cpu_process),
        "rss_bytes": _summary([float(value) for value in rss_bytes]),
        "rss_first_bytes": None if not rss_bytes else rss_bytes[0],
        "rss_last_bytes": None if not rss_bytes else rss_bytes[-1],
        "rss_growth_bytes": None if len(rss_bytes) < 2 else rss_bytes[-1] - rss_bytes[0],
        "mapping_duration_ms": _summary(list(mapping_durations_ms)),
        "mapping_snapshots": mapping_snapshot_count,
        "mapping_errors": mapping_errors,
        "fallback_reasons": sorted(fallback_reasons),
        "composition_observation_before_shutdown": composition_observation,
        "composition": {
            "steps_processed": composition.steps_emitted,
            "steps_skipped": composition.steps_skipped,
            "events_produced": composition.events_emitted,
            "planned_events_remaining": composition.planned_event_count,
            "candidates_visited": composition.candidates_visited,
            "candidates_rejected": composition.candidates_rejected,
            "candidates_evaluated": composition.candidates_evaluated,
            "operations_budget_accounted": composition.operations_used,
            "planning_duration_ms_recent": _summary(
                [value * 1000 for value in composition.planning_duration_history]
            ),
            "planning_duration_ms_session": _summary(list(planning_durations_ms)),
            "planning_timing_samples_missing": planning_timing_samples_missing,
            "planning_samples_total": composition.planning_samples,
            "memory_events": composition.memory.recent_event_count,
            "memory_events_peak": memory_events_peak,
            "memory_phrases": composition.memory.phrase_count,
            "memory_motifs": composition.memory.motif_count,
            "planned_events_peak": planned_events_peak,
            "replans": composition.replans,
            "planning_gap_steps": composition.planning_gaps,
            "failures": composition.failures,
        },
        "scheduler": {
            "note_on_calls_to_silent_sink": sink.note_ons,
            "note_off_calls_to_silent_sink": sink.note_offs,
            "pending_items_after_shutdown": scheduler_state.pending_items,
            "active_notes_after_shutdown": scheduler_state.active_notes,
            "late_note_ons_dropped": scheduler_state.late_note_ons_dropped,
            "cancelled_events": scheduler_state.cancelled_events,
            "failure": None
            if scheduler.failure is None
            else f"{type(scheduler.failure).__name__}: {scheduler.failure}",
            "dispatch_lateness_p95_ms": scheduler_state.p95_dispatch_lateness_seconds * 1000,
            "dispatch_lateness_max_ms": scheduler_state.max_dispatch_lateness_seconds * 1000,
            "worker_alive_after_shutdown": bool(scheduler._worker and scheduler._worker.is_alive()),
        },
        "sequence_errors": sequence_error,
        "sampler_threads_alive_after_shutdown": active_collector_threads,
        "mapping_thread_alive_after_shutdown": bool(mapping_thread and mapping_thread.is_alive()),
        "sequencer_thread_alive_after_shutdown": bool(
            sequence_thread and sequence_thread.is_alive()
        ),
        "composer_worker_alive_after_shutdown": bool(
            composer._planner_thread and composer._planner_thread.is_alive()
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration-seconds", type=float, default=1800)
    parser.add_argument("--startup-timeout-seconds", type=float, default=15)
    args = parser.parse_args()
    if not 1 <= args.duration_seconds <= 86_400:
        parser.error("--duration-seconds deve estar entre 1 e 86400")
    if not 1 <= args.startup_timeout_seconds <= 300:
        parser.error("--startup-timeout-seconds deve estar entre 1 e 300")
    print(json.dumps(run_session(args.duration_seconds, args.startup_timeout_seconds), indent=2))


if __name__ == "__main__":
    main()
