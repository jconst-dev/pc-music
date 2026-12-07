"""Bounded analysis of the musical events actually emitted by the sequencer."""

from __future__ import annotations

import hashlib
import json
import statistics
import threading
from collections import Counter, defaultdict, deque
from typing import Any

from hardware_pulse.music.events import CHANNEL_FOR_INSTRUMENT, MusicalEvent


def _summary(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0, "min": 0.0, "mean": 0.0, "median": 0.0, "max": 0.0}
    return {
        "count": len(values),
        "min": min(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "max": max(values),
    }


class MusicalEventDiagnostics:
    """Keep fixed-domain counters and short phrase history without retaining all events."""

    def __init__(self, *, phrase_steps: int = 64, history_phrases: int = 32) -> None:
        if phrase_steps < 1 or history_phrases < 1:
            raise ValueError("Os limites de histórico musical devem ser positivos.")
        self.phrase_steps = phrase_steps
        self.history_phrases = history_phrases
        self._lock = threading.RLock()
        self._counts = Counter()
        self._pitch_counts = {name: Counter() for name in CHANNEL_FOR_INSTRUMENT}
        self._duration_values = {name: deque(maxlen=16_384) for name in CHANNEL_FOR_INSTRUMENT}
        self._velocity_values = {name: deque(maxlen=16_384) for name in CHANNEL_FOR_INSTRUMENT}
        self._interval_counts = {name: Counter() for name in CHANNEL_FOR_INSTRUMENT}
        self._last_pitch: dict[str, int] = {}
        self._identical_runs = Counter()
        self._current_runs = Counter()
        self._active_until: dict[tuple[int, int], float] = {}
        self._retrigger_counts = Counter()
        self._chords = Counter()
        self._progression_indices = Counter()
        self._chord_transitions = Counter()
        self._chord_order: deque[str] = deque(maxlen=1024)
        self._last_chord: str | None = None
        self._telemetry_dimensions = Counter()
        self._telemetry_metrics = Counter()
        self._telemetry_values: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=2048))
        self._telemetry_states = Counter()
        self._motifs: deque[str] = deque(maxlen=1024)
        self._motif_reuses = 0
        self._last_motif_state: tuple[str, tuple[str, ...]] | None = None
        self._motif_transformations = Counter()
        self._legacy_motif_unavailable = False
        self._phrase_history: dict[str, deque[str]] = {
            name: deque(maxlen=history_phrases) for name in CHANNEL_FOR_INSTRUMENT
        }
        self._phrase_counts = {name: Counter() for name in CHANNEL_FOR_INSTRUMENT}
        self._phrase_tokens: dict[str, list[tuple[int, int, float, int]]] = {
            name: [] for name in CHANNEL_FOR_INSTRUMENT
        }
        self._current_phrase_index: int | None = None
        self._observed_steps = 0
        self._empty_steps = 0
        self._role_event_counts = Counter()

    def observe(
        self,
        events: tuple[MusicalEvent, ...] | list[MusicalEvent],
        absolute_step: int,
        composition_snapshot: Any | None,
        mapping_snapshot: Any | None = None,
    ) -> None:
        """Record one sequencer step after composition and before scheduler dispatch."""
        if (
            isinstance(absolute_step, bool)
            or not isinstance(absolute_step, int)
            or absolute_step < 0
        ):
            raise ValueError("absolute_step deve ser um inteiro não negativo.")
        materialized = tuple(events)
        if any(not isinstance(event, MusicalEvent) for event in materialized):
            raise TypeError("A análise aceita somente MusicalEvent.")
        phrase_index = absolute_step // self.phrase_steps
        with self._lock:
            self._observed_steps += 1
            self._empty_steps += not materialized
            if self._current_phrase_index is None:
                self._current_phrase_index = phrase_index
            elif phrase_index != self._current_phrase_index:
                self._finish_phrase()
                self._current_phrase_index = phrase_index

            for event in materialized:
                name = event.instrument
                if name not in self._pitch_counts:
                    self._pitch_counts[name] = Counter()
                    self._duration_values[name] = deque(maxlen=16_384)
                    self._velocity_values[name] = deque(maxlen=16_384)
                    self._interval_counts[name] = Counter()
                    self._phrase_history[name] = deque(maxlen=self.history_phrases)
                    self._phrase_counts[name] = Counter()
                    self._phrase_tokens[name] = []
                self._counts["events"] += 1
                self._counts[f"events:{name}"] += 1
                self._role_event_counts[str(event.role or name)] += 1
                self._pitch_counts[name][event.pitch] += 1
                self._duration_values[name].append(float(event.duration_beats))
                self._velocity_values[name].append(float(event.velocity))
                previous_pitch = self._last_pitch.get(name)
                if previous_pitch is not None:
                    self._interval_counts[name][event.pitch - previous_pitch] += 1
                if previous_pitch == event.pitch:
                    self._current_runs[name] += 1
                    self._counts[f"consecutive_repeats:{name}"] += 1
                else:
                    self._current_runs[name] = 1
                self._identical_runs[name] = max(
                    self._identical_runs[name], self._current_runs[name]
                )
                self._last_pitch[name] = event.pitch

                key = (event.channel, event.pitch)
                active_end = self._active_until.get(key)
                if active_end is not None and event.start_beat < active_end - 1e-9:
                    self._retrigger_counts[name] += 1
                self._active_until[key] = event.start_beat + event.duration_beats
                self._phrase_tokens[name].append(
                    (
                        absolute_step % self.phrase_steps,
                        event.pitch,
                        float(event.duration_beats),
                        event.velocity,
                    )
                )

            if composition_snapshot is None:
                return
            chord = getattr(composition_snapshot, "current_chord", None)
            if isinstance(chord, str) and chord:
                self._chords[chord] += 1
                if self._last_chord is not None:
                    self._chord_transitions[(self._last_chord, chord)] += 1
                if chord != self._last_chord:
                    self._chord_order.append(chord)
                self._last_chord = chord
            progression = getattr(composition_snapshot, "progression_index", None)
            if progression is not None:
                self._progression_indices[str(progression)] += 1
            dimensions = getattr(
                composition_snapshot,
                "mapping_dimensions_consumed",
                getattr(composition_snapshot, "dimensions_used", ()),
            )
            if mapping_snapshot is None:
                for dimension in dimensions or ():
                    self._telemetry_dimensions[str(dimension)] += 1
                for metric in getattr(composition_snapshot, "telemetry_metrics_used", ()) or ():
                    self._telemetry_metrics[str(metric)] += 1
            telemetry_available = getattr(composition_snapshot, "telemetry_available", None)
            if telemetry_available is None:
                telemetry_available = bool(dimensions)
            self._telemetry_states[str(bool(telemetry_available))] += 1
            if mapping_snapshot is not None:
                for dimension in getattr(mapping_snapshot, "dimensions", ()):
                    if (
                        dimension.consumed_by_composer
                        and dimension.status == "AVAILABLE"
                        and dimension.value is not None
                        and not dimension.degraded
                    ):
                        self._telemetry_values[dimension.name].append(float(dimension.value))
                        self._telemetry_dimensions[dimension.name] += 1
                        for contribution in dimension.contributions:
                            self._telemetry_metrics[contribution.metric_name] += 1
            motif = getattr(composition_snapshot, "active_motif", None)
            if motif is None:
                self._legacy_motif_unavailable = True
            else:
                pitches = tuple(getattr(motif, "pitches", ()))
                durations = tuple(getattr(motif, "durations_steps", ()))
                if pitches and durations:
                    signature = json.dumps([pitches, durations], separators=(",", ":"))
                    motif_signature = hashlib.sha256(signature.encode()).hexdigest()[:16]
                    if motif_signature not in self._motifs:
                        self._motifs.append(motif_signature)
                    else:
                        self._motif_reuses += 1
                    transformations = tuple(
                        str(transformation)
                        for transformation in (
                            getattr(composition_snapshot, "motif_transformations", ()) or ()
                        )
                    )
                    motif_state = (motif_signature, transformations)
                    if motif_state != self._last_motif_state:
                        self._motif_transformations.update(transformations or ("original",))
                        self._last_motif_state = motif_state

    def _finish_phrase(self) -> None:
        for name, tokens in self._phrase_tokens.items():
            signature = hashlib.sha256(
                json.dumps(tokens, separators=(",", ":")).encode()
            ).hexdigest()[:16]
            history = self._phrase_history[name]
            self._phrase_counts[name]["phrases"] += 1
            self._phrase_counts[name]["exact_reuses"] += signature in history
            self._phrase_counts[name]["unique_recent"] += signature not in history
            history.append(signature)
            tokens.clear()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            instruments: dict[str, Any] = {}
            for name in sorted(set(CHANNEL_FOR_INSTRUMENT) | set(self._pitch_counts)):
                intervals = self._interval_counts[name]
                durations = list(self._duration_values[name])
                velocities = list(self._velocity_values[name])
                phrases = self._phrase_counts[name]
                instruments[name] = {
                    "note_count": self._counts[f"events:{name}"],
                    "distinct_pitches": len(self._pitch_counts[name]),
                    "pitch_distribution": dict(sorted(self._pitch_counts[name].items())),
                    "consecutive_repeats": self._counts[f"consecutive_repeats:{name}"],
                    "maximum_identical_note_run": self._identical_runs[name],
                    "interval_distribution_semitones": dict(sorted(intervals.items())),
                    "duration_beats": _summary(durations),
                    "duration_distribution_beats": dict(sorted(Counter(durations).items())),
                    "velocity": _summary(velocities),
                    "velocity_distribution": dict(sorted(Counter(velocities).items())),
                    "retrigger_overlap_count": self._retrigger_counts[name],
                    "phrase_count": phrases["phrases"],
                    "exact_phrase_reuses": phrases["exact_reuses"],
                    "unique_recent_phrases": phrases["unique_recent"],
                    "phrase_history_capacity": self._phrase_history[name].maxlen,
                }
            chord_count = sum(self._chords.values())
            ordered_chords = list(self._chord_order)
            four_chord_progressions = Counter(
                tuple(ordered_chords[index : index + 4])
                for index in range(max(0, len(ordered_chords) - 3))
            )
            return {
                "source": "sequencer_emitted_events",
                "scope": "since_diagnostic_start",
                "distribution_windows": {
                    "pitch_and_event_counts": "cumulative since diagnostic start",
                    "duration_and_velocity": "last 16384 events per role",
                    "phrase_hashes_per_role": self._phrase_history["lead"].maxlen,
                    "telemetry_dimension_values": 2048,
                },
                "total_events": self._counts["events"],
                "steps_observed": self._observed_steps,
                "empty_steps": self._empty_steps,
                "instruments": instruments,
                "roles": dict(self._role_event_counts),
                "chords": {
                    "distinct": len(self._chords),
                    "distribution": dict(self._chords),
                    "transitions": {
                        f"{before}->{after}": count
                        for (before, after), count in self._chord_transitions.items()
                    },
                    "sample_count": chord_count,
                },
                "progression_indices_observed": dict(self._progression_indices),
                "four_chord_progressions": {
                    "distinct": len(four_chord_progressions),
                    "distribution": {
                        " -> ".join(progression): count
                        for progression, count in four_chord_progressions.items()
                    },
                    "history_capacity_chords": 1024,
                },
                "motifs": {
                    "distinct_signatures_recent": len(set(self._motifs)),
                    "reuses_within_recent_signature_history": self._motif_reuses,
                    "signature_history_capacity": self._motifs.maxlen,
                    "transformations": dict(self._motif_transformations),
                    "unsupported_for_legacy_composer": self._legacy_motif_unavailable,
                },
                "telemetry": {
                    "dimension_observation_counts": dict(self._telemetry_dimensions),
                    "source_metric_observation_counts": dict(self._telemetry_metrics),
                    "consumed_dimension_values_normalized": {
                        name: _summary(list(values))
                        for name, values in self._telemetry_values.items()
                    },
                    "telemetry_available_steps": self._telemetry_states.get("True", 0),
                    "telemetry_unavailable_steps": self._telemetry_states.get("False", 0),
                    "causal_influence_requires_controlled_comparison": True,
                },
                "notes": {
                    "repetition": (
                        "Counts describe emitted events; ostinatos and repeated pitches "
                        "are not classified as defects."
                    ),
                    "retrigger": (
                        "Counts same channel/pitch events whose intended beat intervals overlap."
                    ),
                    "phrase_reuse": (
                        "Exact per-role 64-step signatures within bounded recent history; "
                        "transformations are not inferred."
                    ),
                },
            }
