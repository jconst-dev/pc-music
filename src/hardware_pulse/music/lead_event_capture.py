"""Bounded capture and analysis of real Lead events emitted by the sequencer."""

from __future__ import annotations

import copy
import heapq
import statistics
import threading
import time
from bisect import bisect_left, bisect_right
from collections import Counter
from typing import Any

from hardware_pulse.music.controls import controls_as_dicts
from hardware_pulse.music.events import MusicalEvent

MAX_CAPTURE_EVENTS = 8192


def _numeric_summary(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0, "min": 0.0, "mean": 0.0, "median": 0.0, "max": 0.0}
    return {
        "count": len(values),
        "min": min(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "max": max(values),
    }


class LeadEventCapture:
    """Capture a short real Lead window without retaining any computer telemetry values."""

    def __init__(self, *, sample_rate: int, phrase_steps: int = 64) -> None:
        if sample_rate < 1 or phrase_steps < 1:
            raise ValueError("sample_rate e phrase_steps precisam ser positivos.")
        self.sample_rate = sample_rate
        self.phrase_steps = phrase_steps
        self._lock = threading.RLock()
        self._state = "idle"
        self._start_monotonic: float | None = None
        self._end_monotonic: float | None = None
        self._closed_monotonic: float | None = None
        self._close_deadline_monotonic: float | None = None
        self._duration_seconds = 0.0
        self._capture_program: dict[str, Any] | None = None
        self._pcm_snapshots: dict[str, dict[str, Any]] = {}
        self._events: list[dict[str, Any]] = []
        self._by_id: dict[str, dict[str, Any]] = {}
        self._truncated = False
        self._scheduler_counts: Counter[str] = Counter()
        self._dimension_counts: Counter[str] = Counter()
        self._statistics_cache: dict[str, Any] | None = None

    def start(
        self,
        duration_seconds: int = 60,
        *,
        program: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if (
            isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, int)
            or not 60 <= duration_seconds <= 120
        ):
            raise ValueError("A captura do Lead deve durar de 60 a 120 segundos.")
        with self._lock:
            if self._state in {"capturing", "closing"}:
                raise RuntimeError("Já existe uma captura do Lead em andamento.")
            self._state = "capturing"
            self._start_monotonic = time.monotonic()
            self._duration_seconds = float(duration_seconds)
            self._end_monotonic = self._start_monotonic + self._duration_seconds
            self._closed_monotonic = None
            self._close_deadline_monotonic = None
            self._capture_program = None if program is None else dict(program)
            self._pcm_snapshots = {}
            self._events = []
            self._by_id = {}
            self._truncated = False
            self._scheduler_counts = Counter()
            self._dimension_counts = Counter()
            self._statistics_cache = None
            return self.snapshot()

    def set_pcm_snapshot(self, stage: str, snapshot: dict[str, Any]) -> None:
        if stage not in {"start", "end"}:
            raise ValueError("stage precisa ser start ou end.")
        with self._lock:
            self._pcm_snapshots[stage] = dict(snapshot)
            self._statistics_cache = None

    def stop(
        self, *, include_events: bool = True, include_pcm_trace: bool = True
    ) -> dict[str, Any]:
        with self._lock:
            if self._state == "capturing":
                self._state = "closing"
                self._closed_monotonic = time.monotonic()
                self._close_deadline_monotonic = time.monotonic() + 3.0
            self._finish_if_complete()
            return self.snapshot(
                include_events=include_events,
                include_pcm_trace=include_pcm_trace,
            )

    def observe_step(
        self,
        events: tuple[MusicalEvent, ...] | list[MusicalEvent],
        absolute_step: int,
        composition_snapshot: Any | None,
        mapping_snapshot: Any | None = None,
    ) -> None:
        now = time.monotonic()
        dimensions = tuple(
            getattr(
                composition_snapshot,
                "mapping_dimensions_consumed",
                getattr(composition_snapshot, "dimensions_used", ()),
            )
            or ()
        )
        if mapping_snapshot is not None:
            dimensions = (
                tuple(
                    item.name
                    for item in getattr(mapping_snapshot, "dimensions", ())
                    if getattr(item, "consumed_by_composer", False)
                )
                or dimensions
            )
        phrase_index = getattr(
            composition_snapshot, "phrase_index", absolute_step // self.phrase_steps
        )
        motif = getattr(
            composition_snapshot,
            "active_motif",
            getattr(composition_snapshot, "motif", None),
        )
        motif_id = None
        if motif is not None:
            pitches = tuple(getattr(motif, "pitches", ()))
            durations = tuple(getattr(motif, "durations_steps", ()))
            if pitches:
                motif_id = (
                    "motif:" + ",".join(map(str, pitches)) + "/" + ",".join(map(str, durations))
                )

        with self._lock:
            if self._state == "capturing" and self._end_monotonic is not None:
                if now >= self._end_monotonic:
                    self._state = "closing"
                    self._closed_monotonic = now
                    self._close_deadline_monotonic = now + 3.0
                else:
                    for event in events:
                        if getattr(event, "role", None) != "lead" and event.instrument != "lead":
                            continue
                        if len(self._events) >= MAX_CAPTURE_EVENTS:
                            self._truncated = True
                            self._state = "closing"
                            self._closed_monotonic = now
                            self._close_deadline_monotonic = now + 3.0
                            break
                        record = {
                            "event_id": event.event_id,
                            "instrument": event.instrument,
                            "role": getattr(event, "role", event.instrument),
                            "channel": event.channel,
                            "requested_program_index_0_based": getattr(
                                event, "program_index_0_based", None
                            ),
                            "requested_bank": getattr(event, "midi_bank", None),
                            "articulation": getattr(event, "articulation", None),
                            "controls": controls_as_dicts(getattr(event, "controls", ())),
                            "program_at_capture": self._capture_program,
                            "pitch": event.pitch,
                            "velocity": event.velocity,
                            "start_beat": float(event.start_beat),
                            "duration_beats": float(event.duration_beats),
                            "end_beat": float(event.end_beat),
                            "planned_at_monotonic": now,
                            "planned_duration_seconds": None,
                            "scheduled_deadline_monotonic": None,
                            "note_on_deadline_monotonic": None,
                            "note_on_dispatched_at_monotonic": None,
                            "note_on_frame": None,
                            "note_off_deadline_monotonic": None,
                            "note_off_dispatched_at_monotonic": None,
                            "note_off_frame": None,
                            "note_off_reason": None,
                            "render_events": [],
                            "absolute_step": absolute_step,
                            "phrase_id": f"phrase-{phrase_index}",
                            "motif_id": motif_id,
                            "dimensions_consumed": list(dimensions),
                        }
                        self._events.append(record)
                        self._by_id[event.event_id] = record
                        self._dimension_counts.update(dimensions)
                        self._statistics_cache = None
            self._finish_if_complete()

    def observe_scheduler_event(
        self,
        kind: str,
        event: MusicalEvent,
        deadline: float,
        dispatched_at: float,
        end_deadline: float | None = None,
        reason: str | None = None,
    ) -> None:
        with self._lock:
            record = self._by_id.get(event.event_id)
            if record is None:
                return
            if kind == "scheduled":
                record["scheduled_deadline_monotonic"] = deadline
                record["planned_end_deadline_monotonic"] = end_deadline
                record["planned_duration_seconds"] = (
                    None if end_deadline is None else max(0.0, end_deadline - deadline)
                )
            elif kind == "note_on":
                record["note_on_deadline_monotonic"] = deadline
                record["note_on_dispatched_at_monotonic"] = dispatched_at
            elif kind == "note_off":
                record["note_off_deadline_monotonic"] = deadline
                record["note_off_dispatched_at_monotonic"] = dispatched_at
                record["note_off_reason"] = reason or "scheduled"
            elif kind == "dropped_note_on":
                record["note_on_dropped"] = True
                record["note_off_reason"] = reason or "late_note_on_dropped"
            elif kind == "cancelled":
                record["note_on_dropped"] = True
                record["note_off_reason"] = reason or "cancelled_before_note_on"
            self._scheduler_counts[kind] += 1
            self._statistics_cache = None
            self._finish_if_complete()

    def observe_render_event(
        self,
        kind: str,
        event_id: str | None,
        frame: int,
        applied_at: float,
        *,
        submitted_at: float,
        deadline: float,
        suppressed: bool = False,
        applied: bool = True,
    ) -> None:
        if event_id is None:
            return
        with self._lock:
            record = self._by_id.get(event_id)
            if record is None:
                return
            render_event = {
                "kind": kind,
                "frame": frame,
                "applied_at_monotonic": applied_at,
                "submitted_at_monotonic": submitted_at,
                "deadline_monotonic": deadline,
                "suppressed": suppressed,
                "applied": applied,
            }
            record["render_events"].append(render_event)
            if kind == "note_on":
                record["note_on_frame"] = frame
                record["note_on_suppressed"] = suppressed
            elif kind == "note_off":
                if applied:
                    record["note_off_frame"] = frame
                else:
                    record["unmatched_rendered_note_off"] = True
            self._statistics_cache = None
            self._finish_if_complete()

    def sequence(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._copy_event(event) for event in self._events]

    def snapshot(
        self, *, include_events: bool = True, include_pcm_trace: bool = True
    ) -> dict[str, Any]:
        with self._lock:
            self._finish_if_complete()
            terminal = self._state in {"ready", "incomplete"}
            if terminal and self._statistics_cache is None:
                self._statistics_cache = self._analyze(self._events)
            events = [self._copy_event(event) for event in self._events] if include_events else []
            pcm_snapshots = self._copy_pcm_snapshots(include_pcm_trace)
            statistics_snapshot = (
                copy.deepcopy(self._statistics_cache)
                if terminal and self._statistics_cache is not None
                else {
                    "total_notes": len(self._events),
                    "analysis_pending": self._state in {"capturing", "closing"},
                    "dimensions_consumed": dict(sorted(self._dimension_counts.items())),
                }
            )
            return {
                "state": self._state,
                "duration_seconds": self._duration_seconds,
                "start_monotonic": self._start_monotonic,
                "end_monotonic": self._end_monotonic,
                "closed_monotonic": self._closed_monotonic,
                "observed_duration_seconds": (
                    0.0
                    if self._start_monotonic is None
                    else max(
                        0.0,
                        (self._closed_monotonic or time.monotonic()) - self._start_monotonic,
                    )
                ),
                "close_deadline_monotonic": self._close_deadline_monotonic,
                "event_count": len(self._events),
                "event_capacity": MAX_CAPTURE_EVENTS,
                "truncated": self._truncated,
                "events_included": include_events,
                "pcm_trace_included": include_pcm_trace,
                "scheduler_counts": dict(self._scheduler_counts),
                "program_at_capture": (
                    None if self._capture_program is None else dict(self._capture_program)
                ),
                "pcm_snapshots": pcm_snapshots,
                "statistics": statistics_snapshot,
                "events": events,
            }

    @staticmethod
    def _copy_event(event: dict[str, Any]) -> dict[str, Any]:
        result = dict(event)
        result["render_events"] = [dict(item) for item in event["render_events"]]
        result["dimensions_consumed"] = list(event["dimensions_consumed"])
        if event["program_at_capture"] is not None:
            result["program_at_capture"] = dict(event["program_at_capture"])
        return result

    def _copy_pcm_snapshots(self, include_trace: bool) -> dict[str, dict[str, Any]]:
        if include_trace:
            return copy.deepcopy(self._pcm_snapshots)
        result: dict[str, dict[str, Any]] = {}
        for name, snapshot in self._pcm_snapshots.items():
            copied = dict(snapshot)
            trace = snapshot.get("anomaly_trace")
            if isinstance(trace, dict):
                copied["anomaly_trace"] = {
                    key: value for key, value in trace.items() if key != "events"
                }
            runtime = snapshot.get("runtime")
            if isinstance(runtime, dict):
                copied_runtime = dict(runtime)
                runtime_pcm = runtime.get("pcm")
                if isinstance(runtime_pcm, dict):
                    copied_pcm = dict(runtime_pcm)
                    copied_pcm.pop("anomaly_events", None)
                    copied_runtime["pcm"] = copied_pcm
                copied["runtime"] = copied_runtime
            result[name] = copied
        return result

    def _finish_if_complete(self) -> None:
        if self._state != "closing":
            return
        pending = []
        for event in self._events:
            if event.get("note_on_dropped") or event.get("note_on_suppressed"):
                continue
            if event["note_on_dispatched_at_monotonic"] is None:
                pending.append(event)
                continue
            if event["note_off_dispatched_at_monotonic"] is None:
                pending.append(event)
                continue
            if event["note_off_frame"] is None:
                pending.append(event)
        if not pending:
            self._state = "ready"
        elif (
            self._close_deadline_monotonic is not None
            and time.monotonic() >= self._close_deadline_monotonic
        ):
            self._state = "incomplete"

    def _analyze(self, events: list[dict[str, Any]]) -> dict[str, Any]:
        ordered = sorted(
            events,
            key=lambda event: (
                event["note_on_dispatched_at_monotonic"]
                if event["note_on_dispatched_at_monotonic"] is not None
                else event["scheduled_deadline_monotonic"]
                if event["scheduled_deadline_monotonic"] is not None
                else event["planned_at_monotonic"]
            ),
        )
        pitches = [event["pitch"] for event in ordered]
        rendered_events = [
            event
            for event in ordered
            if event["note_on_frame"] is not None and not event.get("note_on_suppressed")
        ]
        rendered_pitches = [event["pitch"] for event in rendered_events]
        velocities = [float(event["velocity"]) for event in ordered]
        durations = [float(event["duration_beats"]) for event in ordered]
        planned_durations = [
            float(event["planned_duration_seconds"])
            for event in ordered
            if event["planned_duration_seconds"] is not None
        ]
        effective_durations = [
            event["note_off_dispatched_at_monotonic"] - event["note_on_dispatched_at_monotonic"]
            for event in ordered
            if event["note_off_dispatched_at_monotonic"] is not None
            and event["note_on_dispatched_at_monotonic"] is not None
        ]
        effective_pcm_durations = [
            (event["note_off_frame"] - event["note_on_frame"]) / self.sample_rate
            for event in ordered
            if event["note_on_frame"] is not None
            and event["note_off_frame"] is not None
            and event["note_off_frame"] > event["note_on_frame"]
        ]
        onsets = [
            event["note_on_dispatched_at_monotonic"]
            for event in ordered
            if event["note_on_dispatched_at_monotonic"] is not None
        ]
        onset_intervals = [after - before for before, after in zip(onsets, onsets[1:])]
        melodic_intervals = [after - before for before, after in zip(pitches, pitches[1:])]
        longest_run = current_run = 0
        previous_pitch: int | None = None
        for pitch in pitches:
            current_run = current_run + 1 if pitch == previous_pitch else 1
            longest_run = max(longest_run, current_run)
            previous_pitch = pitch

        rendered_longest_run = rendered_current_run = 0
        previous_rendered_pitch: int | None = None
        for pitch in rendered_pitches:
            rendered_current_run = (
                rendered_current_run + 1 if pitch == previous_rendered_pitch else 1
            )
            rendered_longest_run = max(rendered_longest_run, rendered_current_run)
            previous_rendered_pitch = pitch

        active: list[tuple[float, int, int]] = []
        active_pitch_counts: Counter[int] = Counter()
        overlaps = same_pitch_overlaps = 0
        for index, event in enumerate(ordered):
            onset = event["note_on_dispatched_at_monotonic"]
            offset = event["note_off_dispatched_at_monotonic"]
            if onset is None or offset is None:
                continue
            while active and active[0][0] <= onset:
                _, finished_pitch, _ = heapq.heappop(active)
                active_pitch_counts[finished_pitch] -= 1
                if not active_pitch_counts[finished_pitch]:
                    del active_pitch_counts[finished_pitch]
            overlaps += len(active)
            same_pitch_overlaps += active_pitch_counts[event["pitch"]]
            heapq.heappush(active, (offset, event["pitch"], index))
            active_pitch_counts[event["pitch"]] += 1

        phrase_signatures: Counter[tuple[int, ...]] = Counter()
        pitches_by_phrase: dict[str, list[int]] = {}
        motifs_by_phrase: dict[str, list[str]] = {}
        for event in ordered:
            phrase_id = str(event["phrase_id"])
            pitches_by_phrase.setdefault(phrase_id, []).append(event["pitch"])
            motif_id = event["motif_id"]
            if motif_id is not None:
                motifs = motifs_by_phrase.setdefault(phrase_id, [])
                if not motifs or motifs[-1] != motif_id:
                    motifs.append(motif_id)
        for phrase_pitches in pitches_by_phrase.values():
            phrase_signatures[tuple(phrase_pitches)] += 1
        motif_phrase_counts: Counter[str] = Counter(
            motif_id for motifs in motifs_by_phrase.values() for motif_id in set(motifs)
        )
        phrase_interval_signatures = Counter(
            tuple(after - before for before, after in zip(pitches, pitches[1:]))
            for pitches in pitches_by_phrase.values()
            if len(pitches) > 1
        )
        transformed_phrase_pairs = sum(
            count - 1 for count in phrase_interval_signatures.values() if count > 1
        )
        pcm_correlation = self._pcm_time_correlation(ordered)
        dimension_counts = Counter(
            dimension for event in ordered for dimension in event["dimensions_consumed"]
        )
        duplicate_ids = len(events) - len({event["event_id"] for event in events})
        late_note_offs = sum(
            event["note_off_dispatched_at_monotonic"] is not None
            and event["note_off_deadline_monotonic"] is not None
            and event["note_off_dispatched_at_monotonic"]
            > event["note_off_deadline_monotonic"] + 0.02
            for event in ordered
        )
        return {
            "total_notes": len(ordered),
            "scheduled_notes": sum(
                event["scheduled_deadline_monotonic"] is not None for event in ordered
            ),
            "effective_note_ons": sum(
                event["note_on_dispatched_at_monotonic"] is not None for event in ordered
            ),
            "rendered_note_ons": len(rendered_events),
            "distinct_pitches": len(set(pitches)),
            "pitch_distribution": {
                str(key): value for key, value in sorted(Counter(pitches).items())
            },
            "most_frequent_pitch": (Counter(pitches).most_common(1)[0][0] if pitches else None),
            "maximum_identical_pitch_run": longest_run,
            "rendered_distinct_pitches": len(set(rendered_pitches)),
            "rendered_pitch_distribution": {
                str(key): value for key, value in sorted(Counter(rendered_pitches).items())
            },
            "rendered_consecutive_identical_pitches": sum(
                before == after for before, after in zip(rendered_pitches, rendered_pitches[1:])
            ),
            "rendered_maximum_identical_pitch_run": rendered_longest_run,
            "melodic_interval_semitones": _numeric_summary(list(map(float, melodic_intervals))),
            "planned_duration_beats": _numeric_summary(durations),
            "planned_duration_seconds": _numeric_summary(planned_durations),
            "effective_duration_seconds": _numeric_summary(effective_durations),
            "effective_pcm_duration_seconds": _numeric_summary(effective_pcm_durations),
            "velocity": _numeric_summary(velocities),
            "onset_interval_seconds": _numeric_summary(onset_intervals),
            "overlap_pairs": overlaps,
            "same_pitch_overlap_pairs": same_pitch_overlaps,
            "retrigger_events": sum(
                event.get("note_off_reason") == "same_pitch_retrigger" for event in ordered
            ),
            "missing_effective_note_offs": sum(
                event["note_on_dispatched_at_monotonic"] is not None
                and event["note_off_dispatched_at_monotonic"] is None
                for event in ordered
            ),
            "effective_note_offs": sum(
                event["note_off_dispatched_at_monotonic"] is not None for event in ordered
            ),
            "missing_rendered_note_offs": sum(
                event["note_on_frame"] is not None
                and not event.get("note_on_suppressed")
                and event["note_off_frame"] is None
                for event in ordered
            ),
            "unmatched_rendered_note_offs": sum(
                bool(event.get("unmatched_rendered_note_off")) for event in ordered
            ),
            "suppressed_note_ons": sum(
                bool(render_event.get("suppressed"))
                for event in ordered
                for render_event in event["render_events"]
                if render_event.get("kind") == "note_on"
            ),
            "late_effective_note_ons_over_20ms": sum(
                event["note_on_dispatched_at_monotonic"] is not None
                and event["note_on_deadline_monotonic"] is not None
                and event["note_on_dispatched_at_monotonic"]
                > event["note_on_deadline_monotonic"] + 0.02
                for event in ordered
            ),
            "late_effective_note_offs_over_20ms": late_note_offs,
            "dropped_note_ons": sum(bool(event.get("note_on_dropped")) for event in ordered),
            "duplicate_event_ids": duplicate_ids,
            "distinct_phrases": len(pitches_by_phrase),
            "exact_repeated_phrase_signatures": sum(
                count - 1 for count in phrase_signatures.values() if count > 1
            ),
            "candidate_transformed_phrase_pairs_by_interval_shape": transformed_phrase_pairs,
            "distinct_motif_ids": len(
                {event["motif_id"] for event in ordered if event["motif_id"] is not None}
            ),
            "dimensions_consumed": dict(sorted(dimension_counts.items())),
            "motif_id_reuses_across_phrases": sum(
                count - 1 for count in motif_phrase_counts.values() if count > 1
            ),
            "pcm_temporal_correlation": pcm_correlation,
            "interpretation": (
                "Statistics describe captured events; repeated notes are not classified as defects."
            ),
        }

    def _pcm_time_correlation(self, events: list[dict[str, Any]]) -> dict[str, Any]:
        start = self._pcm_snapshots.get("start", {})
        end = self._pcm_snapshots.get("end", {})
        start_at = start.get("captured_at_monotonic")
        end_at = end.get("captured_at_monotonic")
        runtime = end.get("runtime") or {}
        pcm = runtime.get("pcm") or {}
        start_trace = start.get("anomaly_trace") or {}
        end_trace = end.get("anomaly_trace") or {}
        diagnostics = end.get("diagnostics") or {}
        anomaly_events = [
            item
            for item in end_trace.get("events", pcm.get("anomaly_events", []))
            if isinstance(item.get("monotonic_seconds"), (int, float))
            and (start_at is None or item["monotonic_seconds"] >= start_at)
            and (end_at is None or item["monotonic_seconds"] <= end_at)
        ]
        latency = diagnostics.get("device_reported_latency_seconds") or 0.0
        queued = diagnostics.get("nominal_queued_audio_ms") or 0.0
        block_window = (
            self.sample_rate and float(diagnostics.get("block_frames", 0) or 0) / self.sample_rate
        )
        correlation_window = max(
            block_window,
            float(latency) + float(queued) / 1000.0 + block_window,
        )
        render_times = sorted(
            item["applied_at_monotonic"]
            for event in events
            for item in event["render_events"]
            if item.get("applied", True)
            and isinstance(item.get("applied_at_monotonic"), (int, float))
        )
        correlated_anomaly_count = 0
        nearby_event_associations = 0
        for anomaly in anomaly_events:
            timestamp = anomaly["monotonic_seconds"]
            first = bisect_left(render_times, timestamp - correlation_window)
            after = bisect_right(render_times, timestamp + correlation_window)
            if first < after:
                correlated_anomaly_count += 1
                nearby_event_associations += after - first
        anomaly_delta = int(end_trace.get("total", 0)) - int(start_trace.get("total", 0))
        anomaly_capacity = int(end_trace.get("capacity", 0))
        return {
            "available": bool(start and end and end_trace.get("available", bool(pcm))),
            "time_reference": "monotonic_seconds",
            "midi_time_reference": "FluidSynth command application time",
            "pcm_time_reference": "PortAudio callback observation time",
            "correlation_window_seconds": correlation_window,
            "anomalies_in_capture_window": len(anomaly_events),
            "anomaly_event_log_truncated_during_capture": (
                anomaly_capacity > 0 and anomaly_delta > anomaly_capacity
            ),
            "anomaly_events_during_capture": anomaly_delta,
            "anomaly_event_kinds": dict(Counter(item["kind"] for item in anomaly_events)),
            "anomalies_temporally_near_midi_render_events": correlated_anomaly_count,
            "nearby_midi_event_associations": nearby_event_associations,
            "interpretation": (
                "Temporal proximity only; render and device-output timestamps describe different "
                "pipeline stages and do not establish that a MIDI event caused a PCM anomaly."
            ),
        }
