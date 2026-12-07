#!/usr/bin/env python3
"""Run a recoverable, headless Phase 9 session against real local telemetry.

The benchmark never opens an audio device or creates telemetry samples. Its audio
backend is an explicitly silent sink used only to exercise scheduler dispatch.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import threading
import time
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from hardware_pulse.config import (
    CompositionConfig,
    MusicalMappingConfig,
    MusicConfig,
    OrchestrationConfig,
)
from hardware_pulse.music.composer_engine import ComposerEngine
from hardware_pulse.music.composition import AutonomousComposerEngine
from hardware_pulse.music.orchestration import (
    OrchestratedComposerEngine,
    OrchestrationEngine,
)
from hardware_pulse.music.scheduler import MusicalScheduler
from hardware_pulse.music.sequencer import CompositionSequencer
from hardware_pulse.telemetry.musical_mapping import DIMENSIONS, MusicalTelemetryMapper
from hardware_pulse.telemetry.sampler import TelemetrySampler

_REPORT_LOCK = threading.Lock()


class SilentSink:
    """Count dispatched notes without loading a synthesizer or opening a device."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: set[tuple[int, int]] = set()
        self.note_ons = 0
        self.note_offs = 0
        self.maximum_active_notes = 0

    def update_effects(self, tension: float, state: str) -> None:
        del tension, state

    def play_note(self, instrument: str, note: int, velocity: int) -> None:
        del instrument, note, velocity

    def stop_note(self, instrument: str, note: int) -> None:
        del instrument, note

    def play_musical_event_at(self, event, deadline: float, dispatched_at: float) -> None:
        del deadline, dispatched_at
        with self._lock:
            key = (event.channel, event.pitch)
            self._active.add(key)
            self.note_ons += 1
            self.maximum_active_notes = max(self.maximum_active_notes, len(self._active))

    def stop_musical_event_at(self, event, deadline: float, dispatched_at: float) -> None:
        del deadline, dispatched_at
        with self._lock:
            if (event.channel, event.pitch) in self._active:
                self._active.remove((event.channel, event.pitch))
            self.note_offs += 1

    def all_notes_off(self) -> None:
        with self._lock:
            self._active.clear()

    def shutdown(self) -> None:
        self.all_notes_off()

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "note_ons": self.note_ons,
                "note_offs": self.note_offs,
                "active_notes": len(self._active),
                "maximum_active_notes": self.maximum_active_notes,
            }


class EventSummary:
    """Bounded objective event counters for the integrated sequencer session."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.note_ons = 0
        self.note_offs = 0
        self.roles: Counter[str] = Counter()
        self.programs: Counter[str] = Counter()
        self.pitches_by_role: dict[str, set[int]] = {}
        self.intervals_by_role: dict[str, Counter[str]] = {}
        self.durations: Counter[str] = Counter()
        self.velocities: Counter[int] = Counter()
        self.repeated_pitches = 0
        self.maximum_same_pitch_run = 0
        self._last_pitch: dict[str, int] = {}
        self._pitch_run: dict[str, int] = {}

    def observe(
        self,
        kind: str,
        event,
        deadline: float,
        observed_at: float,
        end_deadline: float | None,
        reason: str | None,
    ) -> None:
        del deadline, observed_at, end_deadline, reason
        role = str(event.role or event.instrument)
        with self._lock:
            if kind == "note_off":
                self.note_offs += 1
                return
            if kind != "note_on":
                return
            self.note_ons += 1
            self.roles[role] += 1
            self.programs[str(event.program_index_0_based)] += 1
            self.pitches_by_role.setdefault(role, set()).add(event.pitch)
            previous_pitch = self._last_pitch.get(role)
            if previous_pitch is not None:
                interval = event.pitch - previous_pitch
                self.intervals_by_role.setdefault(role, Counter())[str(interval)] += 1
            self.durations[f"{event.duration_beats:g}"] += 1
            self.velocities[event.velocity] += 1
            if self._last_pitch.get(role) == event.pitch:
                self.repeated_pitches += 1
                self._pitch_run[role] = self._pitch_run.get(role, 1) + 1
            else:
                self._pitch_run[role] = 1
            self._last_pitch[role] = event.pitch
            self.maximum_same_pitch_run = max(self.maximum_same_pitch_run, self._pitch_run[role])

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "note_ons": self.note_ons,
                "note_offs": self.note_offs,
                "roles": dict(self.roles),
                "program_indices_0_based": dict(self.programs),
                "distinct_pitches_by_role": {
                    role: len(pitches) for role, pitches in self.pitches_by_role.items()
                },
                "interval_distribution_by_role": {
                    role: dict(intervals) for role, intervals in self.intervals_by_role.items()
                },
                "duration_beats_distribution": dict(self.durations),
                "velocity_distribution": dict(self.velocities),
                "repeated_consecutive_pitches": self.repeated_pitches,
                "maximum_same_pitch_run": self.maximum_same_pitch_run,
            }


def _event_summary(events) -> dict[str, Any]:
    by_role: dict[str, list[Any]] = {}
    for event in events:
        by_role.setdefault(event.role or event.instrument, []).append(event)
    return {
        role: {
            "notes": len(items),
            "distinct_pitches": len({item.pitch for item in items}),
            "durations_beats": dict(Counter(f"{item.duration_beats:g}" for item in items)),
            "velocities": dict(Counter(str(item.velocity) for item in items)),
        }
        for role, items in sorted(by_role.items())
    }


def controlled_comparison(mapping_snapshot, seed: int, bpm: int) -> dict[str, Any]:
    """Compare legacy events with orchestration using identical events and mapper output."""
    base = ComposerEngine(MusicConfig(bpm=bpm), seed=seed)
    base.apply_mapping_snapshot(mapping_snapshot)
    orchestrator = OrchestrationEngine(OrchestrationConfig(enabled=True), seed=seed, bpm=bpm)
    legacy_events = []
    orchestrated_events = []
    for absolute_step in range(64):
        step_events = base.get_next_step(absolute_step % 16)
        if absolute_step == 0:
            melody = [event.pitch for event in step_events if event.instrument == "lead"]
            orchestrator.choose_formation(
                0,
                mapping_snapshot,
                pitch_center=(sum(melody) / len(melody)) if melody else None,
                harmonic_context=base.current_chord,
            )
        legacy_events.extend(step_events)
        orchestrated_events.extend(orchestrator.transform_step(step_events, absolute_step))
    state = orchestrator.snapshot()
    return {
        "telemetry_mapping_snapshot_id": mapping_snapshot.snapshot_id,
        "telemetry_dimensions_used": list(state["dimensions_used"]),
        "telemetry_eligible_dimensions": list(eligible_orchestration_dimensions(mapping_snapshot)),
        "same_seed": seed,
        "same_source_events": True,
        "legacy": {"events": len(legacy_events), "by_role": _event_summary(legacy_events)},
        "orchestrated": {
            "events": len(orchestrated_events),
            "by_role": _event_summary(orchestrated_events),
            "assignments": [
                {
                    key: item[key]
                    for key in (
                        "source_role",
                        "musical_role",
                        "program_index_0_based",
                        "program_number_1_based",
                        "requested_program_name",
                        "family",
                        "channel_index_0_based",
                        "availability",
                        "reason",
                    )
                }
                for item in state["assignments"]
            ],
            "programs": sorted(
                {
                    event.program_index_0_based
                    for event in orchestrated_events
                    if event.program_index_0_based is not None
                }
            ),
            "families": sorted(
                {item["family"] for item in state["assignments"] if item["family"] is not None}
            ),
            "voice_crossings_remaining": state["voice_crossings_remaining"],
            "polyphony_limit": state["global_polyphony_limit"],
            "events_dropped_by_limits": state["events_dropped_by_limits"],
            "global_polyphony_drops": state["global_polyphony_drops"],
            "profile_polyphony_drops": state["profile_polyphony_drops"],
            "attack_spacing_drops": state["attack_spacing_drops"],
            "duplicate_pitch_drops": state["duplicate_pitch_drops"],
            "percussion_retrigger_drops": state["percussion_retrigger_drops"],
        },
        "note": "Comparação objetiva de eventos; não mede som nem qualidade auditiva.",
    }


def mapping_summary(snapshot) -> dict[str, Any]:
    if snapshot is None:
        return {"available": False, "dimensions": {}}
    return {
        "available": True,
        "snapshot_id": snapshot.snapshot_id,
        "telemetry_snapshot_id": snapshot.telemetry_snapshot_id,
        "environment_scope": snapshot.environment_scope,
        "degraded": snapshot.degraded,
        "dimensions": {
            item.name: {
                "value": item.value,
                "status": item.status,
                "confidence": item.confidence,
                "quality": item.quality,
                "consumed_by_composer": item.consumed_by_composer,
                "degraded": item.degraded,
            }
            for item in snapshot.dimensions
        },
    }


def motif_summary(motif) -> dict[str, Any] | None:
    if motif is None:
        return None
    return {
        "pitches": list(motif.pitches),
        "intervals": list(motif.intervals),
        "durations_steps": list(motif.durations_steps),
        "transformation": motif.transformation,
    }


def eligible_orchestration_dimensions(snapshot) -> tuple[str, ...]:
    now = time.monotonic()
    return tuple(
        sorted(
            item.name
            for item in snapshot.dimensions
            if item.status == "AVAILABLE"
            and item.consumed_by_composer
            and not item.degraded
            and item.value is not None
            and item.confidence >= 0.2
            and item.quality >= 0.2
            and now - item.updated_at_monotonic <= 10.0
        )
    )


def write_record(file, record: dict[str, Any]) -> None:
    with _REPORT_LOCK:
        file.write(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        file.flush()
        os.fsync(file.fileno())


def run_session(
    *, duration_seconds: float, report_interval_seconds: float, output_path: Path, seed: int
) -> int:
    sampler = TelemetrySampler()
    mapper = MusicalTelemetryMapper(
        MusicalMappingConfig(), composer_dimensions=frozenset(DIMENSIONS)
    )
    composer_config = CompositionConfig(mode="autonomous", seed=seed)
    music_config = MusicConfig()
    autonomous = AutonomousComposerEngine(music_config, composer_config)
    orchestration = OrchestrationEngine(
        OrchestrationConfig(enabled=True), seed=seed, bpm=music_config.bpm
    )
    composer = OrchestratedComposerEngine(autonomous, orchestration)
    sink = SilentSink()
    events = EventSummary()
    scheduler = MusicalScheduler(sink, music_config.bpm, event_observer=events.observe)
    sequencer = CompositionSequencer(composer, scheduler)
    stop_event = threading.Event()
    mapping_thread: threading.Thread | None = None
    sequencer_thread: threading.Thread | None = None
    sequencer_failure: list[str] = []
    process = psutil.Process()
    process.cpu_percent(None)
    psutil.cpu_percent(None)
    started_at = time.monotonic()
    started_utc = datetime.now(timezone.utc).isoformat()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as report:
        write_record(
            report,
            {
                "record": "session_start",
                "timestamp_utc": started_utc,
                "duration_target_seconds": duration_seconds,
                "report_interval_seconds": report_interval_seconds,
                "seed": seed,
                "environment_scope": sampler.environment.scope.value,
                "telemetry_source": "real TelemetrySampler collectors on this host",
                "audio_backend": "silent counting sink; no native synthesis or device",
            },
        )

        try:
            sampler.start()

            def update_mapping() -> None:
                interval = mapper.config.update_interval_seconds
                while not stop_event.wait(interval):
                    try:
                        telemetry = sampler.get_snapshot()
                        mapping = mapper.process(
                            telemetry,
                            now_monotonic=max(time.monotonic(), telemetry.created_monotonic),
                        )
                        composer.apply_mapping_snapshot(mapping)
                    except Exception as exc:  # Keep the benchmark alive and report failures.
                        write_record(
                            report,
                            {
                                "record": "mapping_error",
                                "elapsed_seconds": time.monotonic() - started_at,
                                "error_type": type(exc).__name__,
                            },
                        )

            mapping_thread = threading.Thread(
                target=update_mapping, name="phase9-benchmark-mapping", daemon=False
            )
            mapping_thread.start()
            warmup_started = time.monotonic()
            warmup_deadline = warmup_started + 5.0
            while time.monotonic() < warmup_deadline:
                telemetry = sampler.get_snapshot()
                mapping = mapper.process(
                    telemetry,
                    now_monotonic=max(time.monotonic(), telemetry.created_monotonic),
                )
                composer.apply_mapping_snapshot(mapping)
                if eligible_orchestration_dimensions(mapping):
                    break
                time.sleep(0.1)

            mapping = mapper.get_snapshot()
            if mapping is not None:
                write_record(
                    report,
                    {
                        "record": "controlled_same_events_comparison",
                        "elapsed_seconds": time.monotonic() - started_at,
                        "warmup_elapsed_seconds": time.monotonic() - warmup_started,
                        "result": controlled_comparison(mapping, seed, music_config.bpm),
                    },
                )

            composer.start()
            scheduler.start(threaded=True)

            def run_sequencer() -> None:
                try:
                    sequencer.run(stop_event)
                except Exception as exc:
                    sequencer_failure.append(f"{type(exc).__name__}: {exc}")
                    stop_event.set()

            sequencer_thread = threading.Thread(
                target=run_sequencer, name="phase9-benchmark-sequencer", daemon=False
            )
            sequencer_thread.start()
            next_report = time.monotonic()
            deadline = time.monotonic() + duration_seconds
            while time.monotonic() < deadline and not stop_event.is_set():
                now = time.monotonic()
                if now >= next_report:
                    telemetry = sampler.get_snapshot()
                    mapping = mapper.get_snapshot()
                    schedule = scheduler.snapshot()
                    composer_state = autonomous.get_state_snapshot()
                    orchestration_state = orchestration.snapshot()
                    try:
                        process_memory = process.memory_info().rss
                        process_threads = process.num_threads()
                        process_cpu = process.cpu_percent(None)
                    except psutil.Error:
                        process_memory = None
                        process_threads = None
                        process_cpu = None
                    write_record(
                        report,
                        {
                            "record": "checkpoint",
                            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                            "elapsed_seconds": now - started_at,
                            "telemetry_snapshot_id": telemetry.snapshot_id,
                            "telemetry_capabilities": {
                                item.collector: item.status.value for item in telemetry.capabilities
                            },
                            "mapping": mapping_summary(mapping),
                            "resources": {
                                "process_cpu_percent_one_core": process_cpu,
                                "system_cpu_percent": psutil.cpu_percent(None),
                                "process_rss_bytes": process_memory,
                                "process_thread_count": process_threads,
                            },
                            "sequencer": asdict(sequencer.snapshot()),
                            "scheduler": asdict(schedule),
                            "composer": {
                                "phrase_index": composer_state.phrase_index,
                                "phrase_measure": composer_state.phrase_measure,
                                "current_chord": composer_state.current_chord,
                                "key": composer_state.key,
                                "objective": (
                                    None
                                    if composer_state.objective is None
                                    else {
                                        "function_arc": list(composer_state.objective.function_arc),
                                        "desired_tension": (
                                            composer_state.objective.desired_tension
                                        ),
                                        "cadence_degree": composer_state.objective.cadence_degree,
                                        "target_density": composer_state.objective.target_density,
                                        "target_syncopation": (
                                            composer_state.objective.target_syncopation
                                        ),
                                        "intent_dimensions": list(
                                            composer_state.objective.intent_dimensions
                                        ),
                                        "fallback": composer_state.objective.fallback,
                                    }
                                ),
                                "active_motif": motif_summary(composer_state.active_motif),
                                "motif_transformations": list(composer_state.motif_transformations),
                                "recent_chord_degrees": list(
                                    composer_state.memory.recent_chord_degrees
                                ),
                                "recent_motifs": [
                                    motif_summary(motif)
                                    for motif in composer_state.memory.recent_motifs
                                ],
                                "steps_emitted": composer_state.steps_emitted,
                                "steps_skipped": composer_state.steps_skipped,
                                "planning_failures": composer_state.failures,
                                "replans": composer_state.replans,
                                "planning_gaps": composer_state.planning_gaps,
                            },
                            "events": events.snapshot(),
                            "audio_sink": sink.snapshot(),
                            "orchestration": orchestration_state,
                            "sequencer_failure": sequencer_failure[-1]
                            if sequencer_failure
                            else None,
                        },
                    )
                    next_report = now + report_interval_seconds
                stop_event.wait(min(0.25, max(0.01, next_report - time.monotonic())))
        except KeyboardInterrupt:
            stop_event.set()
            write_record(
                report,
                {
                    "record": "interrupted",
                    "elapsed_seconds": time.monotonic() - started_at,
                    "reason": "KeyboardInterrupt; last checkpoint remains flushed",
                },
            )
        finally:
            stop_event.set()
            if sequencer_thread is not None:
                sequencer_thread.join(timeout=5.0)
            if mapping_thread is not None:
                mapping_thread.join(timeout=5.0)
            scheduler.stop()
            composer.stop()
            sampler.shutdown()
            sink.shutdown()
            write_record(
                report,
                {
                    "record": "session_end",
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "elapsed_seconds": time.monotonic() - started_at,
                    "target_reached": time.monotonic() - started_at >= duration_seconds,
                    "scheduler": asdict(scheduler.snapshot()),
                    "events": events.snapshot(),
                    "audio_sink": sink.snapshot(),
                    "orchestration": orchestration.snapshot(),
                    "sequencer_failure": sequencer_failure[-1] if sequencer_failure else None,
                },
            )
    return 1 if sequencer_failure else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration-seconds", type=float, default=1800.0)
    parser.add_argument("--report-interval-seconds", type=float, default=10.0)
    parser.add_argument("--output", type=Path, default=Path("phase9-benchmark.jsonl"))
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    if (
        not math.isfinite(args.duration_seconds)
        or args.duration_seconds <= 0
        or not math.isfinite(args.report_interval_seconds)
        or args.report_interval_seconds < 0.5
    ):
        parser.error("duration precisa ser finita e positiva; report interval >= 0.5 s")
    try:
        return run_session(
            duration_seconds=args.duration_seconds,
            report_interval_seconds=args.report_interval_seconds,
            output_path=args.output,
            seed=args.seed,
        )
    except (OSError, psutil.Error) as exc:
        parser.exit(1, f"benchmark encerrado com erro operacional: {type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
