"""The existing procedural composer with explicit beat and state semantics."""

from __future__ import annotations

import random
from dataclasses import dataclass
from threading import RLock

from hardware_pulse.config import MusicConfig
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.telemetry.models import (
    MetricKind,
    MetricStatus,
    TelemetrySnapshot,
)
from hardware_pulse.telemetry.musical_mapping import MappingSnapshot


@dataclass(frozen=True, slots=True)
class CompositionSnapshot:
    state: str
    current_chord: str
    progression_index: int
    chord_index: int
    section: str
    tension: float
    bpm: int
    steps_emitted: int
    steps_skipped: int
    steps_processed: int
    beats_completed: int
    measures_completed: int
    cycles_completed: int
    next_step_index: int
    next_beat_position: float
    telemetry_available: bool = False
    telemetry_metrics_used: tuple[str, ...] = ()
    energy: float = 0.0
    mapping_dimensions_consumed: tuple[str, ...] = ()
    mapping_degraded: bool = False


class ComposerEngine:
    """Keep the legacy patterns while emitting validated, beat-based note events."""

    progressions = (
        ("Cmaj9", "Am9", "Dm11", "G13"),
        ("Fmaj7", "Bb13", "Cmaj9", "A7alt"),
        ("Dm9", "G7b13", "Cmaj9", "Ebdim7"),
        ("Abmaj7", "Dbmaj7", "Gm7b5", "C7alt"),
    )

    # MIDI voicings. Some extensions are deliberately omitted from individual voicings.
    chord_notes = {
        "Cmaj9": (48, 60, 64, 67, 71, 74),
        "Am9": (45, 57, 60, 64, 67, 71),
        "Dm9": (50, 57, 60, 64, 65, 69),
        "Dm11": (50, 57, 60, 64, 65, 67, 72),
        "G13": (43, 55, 59, 64, 65, 71),
        "Fmaj7": (53, 65, 69, 72, 76),
        "Bb13": (46, 58, 62, 65, 68, 79),
        "A7alt": (45, 57, 61, 67, 70, 77),
        "G7b13": (43, 55, 59, 63, 65, 71),
        "Ebdim7": (51, 63, 66, 69, 72),
        "Abmaj7": (44, 56, 60, 63, 67),
        "Dbmaj7": (49, 61, 65, 68, 72),
        "Gm7b5": (55, 67, 70, 73, 77),
        "C7alt": (48, 60, 64, 70, 73, 75),
    }

    drum_patterns = {
        "kick": (1, 0, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0),
        "snare": (0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0),
        "hihat": (1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1),
    }

    def __init__(self, config: MusicConfig | None = None, *, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._lock = RLock()
        self.seed = seed
        self.bpm = (config or MusicConfig()).bpm
        self.state = "IDLE"
        self.tension = 0.0
        self.energy = 0.0
        self.telemetry_available = False
        self.telemetry_metrics_used: tuple[str, ...] = ()
        self.mapping_dimensions_consumed: tuple[str, ...] = ()
        self.mapping_degraded = False
        self._mapping_snapshot: MappingSnapshot | None = None
        self.section = "INTRO"
        self.current_prog_index = 0
        self.current_chord_index = 0
        self.current_chord = self.progressions[0][0]
        self.steps_emitted = 0
        self.steps_skipped = 0
        self._steps_processed = 0
        self.last_notes = [60, 64, 67, 71]
        self.melody_history = [60, 64]

    @property
    def measures_count(self) -> int:
        """Compatibility name: the number of complete 4/4 measures emitted or skipped."""
        with self._lock:
            return self._steps_processed // 16

    def get_state_snapshot(self) -> CompositionSnapshot:
        """Return one coherent, immutable view for the API and logs."""
        with self._lock:
            measures = self._steps_processed // 16
            return CompositionSnapshot(
                state=self.state,
                current_chord=self.current_chord,
                progression_index=self.current_prog_index,
                chord_index=self.current_chord_index,
                section=self.section,
                tension=self.tension,
                bpm=self.bpm,
                steps_emitted=self.steps_emitted,
                steps_skipped=self.steps_skipped,
                steps_processed=self._steps_processed,
                beats_completed=self._steps_processed // 4,
                measures_completed=measures,
                cycles_completed=measures // 4,
                next_step_index=self._steps_processed % 16,
                next_beat_position=self._steps_processed / 4,
                telemetry_available=self.telemetry_available,
                telemetry_metrics_used=self.telemetry_metrics_used,
                energy=self.energy,
                mapping_dimensions_consumed=self.mapping_dimensions_consumed,
                mapping_degraded=self.mapping_degraded,
            )

    def get_mapping_snapshot(self) -> MappingSnapshot | None:
        """Return the last immutable mapping result for diagnostics and the API."""
        with self._lock:
            return self._mapping_snapshot

    def apply_mapping_snapshot(self, snapshot: MappingSnapshot) -> str:
        """Apply only available Energy/Tension controls; stale values never look measured."""
        if not isinstance(snapshot, MappingSnapshot):
            raise TypeError("O compositor requer MappingSnapshot do mapeador musical.")
        with self._lock:
            self._mapping_snapshot = snapshot
            dimensions = {dimension.name: dimension for dimension in snapshot.dimensions}
            consumed: list[str] = []
            energy = dimensions.get("energy")
            tension = dimensions.get("tension")
            if (
                energy is not None
                and energy.status == MetricStatus.AVAILABLE
                and energy.value is not None
            ):
                self.energy = energy.value
                consumed.append("energy")
            if (
                tension is not None
                and tension.status == MetricStatus.AVAILABLE
                and tension.value is not None
            ):
                self.tension = tension.value * 100.0
                consumed.append("tension")
                self._update_state_from_tension()
            elif energy is not None and energy.status == MetricStatus.AVAILABLE:
                # Energy is a usable control when load/pressure sources for tension are absent.
                self._update_state_from_tension(self.energy * 100.0)
            self.telemetry_available = bool(consumed)
            self.mapping_dimensions_consumed = tuple(consumed)
            self.mapping_degraded = snapshot.degraded or any(
                dimension.degraded
                for dimension in snapshot.dimensions
                if dimension.name in {"energy", "tension"}
            )
            self.telemetry_metrics_used = tuple(
                dict.fromkeys(
                    contribution.metric_name
                    for name in consumed
                    for contribution in dimensions[name].contributions
                )
            )
            return self.state

    def update_composition_state(self, snapshot: TelemetrySnapshot) -> str:
        if not isinstance(snapshot, TelemetrySnapshot):
            raise TypeError("O compositor requer um TelemetrySnapshot do sampler.")
        with self._lock:
            self._mapping_snapshot = None
            self.mapping_dimensions_consumed = ()
            self.mapping_degraded = False
            values: dict[str, float] = {}
            for metric in snapshot.metrics:
                if (
                    metric.status != MetricStatus.AVAILABLE
                    or metric.kind != MetricKind.GAUGE
                    or metric.unit != "percent"
                    or isinstance(metric.value, bool)
                    or not isinstance(metric.value, (int, float))
                ):
                    continue
                value = max(0.0, min(100.0, float(metric.value)))
                if metric.name == "cpu.utilization.total_percent":
                    values["cpu"] = value
                elif metric.name == "memory.used_percent":
                    values["memory"] = value
                elif metric.name == "gpu.utilization_percent":
                    values.setdefault("gpu_sum", 0.0)
                    values["gpu_sum"] += value
                    values["gpu_count"] = values.get("gpu_count", 0.0) + 1

            if values.get("gpu_count", 0) > 0:
                values["gpu"] = values["gpu_sum"] / values["gpu_count"]
            weights = {"cpu": 0.4, "memory": 0.3, "gpu": 0.3}
            available = {name: weights[name] for name in weights if name in values}
            if not available:
                self.telemetry_available = False
                self.telemetry_metrics_used = ()
                return self.state

            total_weight = sum(available.values())
            self.tension = (
                sum(values[name] * weight for name, weight in available.items()) / total_weight
            )
            self.energy = self.tension / 100.0
            self.telemetry_available = True
            self.telemetry_metrics_used = tuple(available)
            self._update_state_from_tension()
            return self.state

    def _update_state_from_tension(self, tension: float | None = None) -> None:
        current_tension = self.tension if tension is None else tension
        combined_activity = max(current_tension, self.energy * 100.0)
        if combined_activity < 15:
            self.state = "IDLE"
        elif combined_activity < 50:
            self.state = "ACTIVE"
        else:
            self.state = "INTENSE"

        measures_completed = self._steps_processed // 16
        if measures_completed < 2:
            self.section = "INTRO"
        elif current_tension > 70:
            self.section = "PEAK"
        elif current_tension < 10:
            self.section = "BREAK"
        else:
            self.section = "GROOVE"

    def get_next_step(self, step_index: int) -> list[MusicalEvent]:
        """Emit one 16th-note step; step_index is 0–15 within the current measure."""
        if (
            isinstance(step_index, bool)
            or not isinstance(step_index, int)
            or not 0 <= step_index < 16
        ):
            raise ValueError("step_index deve ser um inteiro entre 0 e 15.")

        with self._lock:
            expected = self._steps_processed % 16
            if step_index != expected:
                message = f"Passo fora de sequência: esperado {expected}, recebido {step_index}."
                raise ValueError(message)
            if self._steps_processed > 0 and step_index == 0:
                self._begin_next_measure()

            chord_notes = self.chord_notes[self.current_chord]
            start_beat = self._steps_processed / 4
            events: list[MusicalEvent] = []

            def emit(
                instrument: str,
                pitch: int,
                velocity: int,
                duration: float,
                offset: float = 0.0,
            ) -> None:
                events.append(
                    MusicalEvent(
                        event_id=f"step-{self._steps_processed:08d}-event-{len(events):02d}",
                        instrument=instrument,
                        pitch=pitch,
                        velocity=self._humanize(velocity),
                        start_beat=start_beat + offset,
                        duration_beats=duration,
                    )
                )

            if self.section != "INTRO" or self.tension > 30:
                if self.drum_patterns["kick"][step_index]:
                    emit("drums", 36, 100, 0.20)
                if self.drum_patterns["snare"][step_index]:
                    emit("drums", 38, 90, 0.20)
                if self.drum_patterns["hihat"][step_index]:
                    velocity = 65 if step_index % 2 == 0 else 35
                    emit("drums", 42, velocity, 0.08)

            if step_index % 8 == 0:
                emit("bass", chord_notes[0] - 12, 85, 1.75)

            if step_index == 0:
                self.last_notes = self._apply_voice_leading(chord_notes[1:5])
                for index, note in enumerate(self.last_notes):
                    emit("keys", note, 65 - index * 5, 3.70, offset=index * 0.015)
                emit("pad", self.last_notes[2] + 12, 40, 4.0)
            elif step_index == 6 and self.section == "GROOVE":
                emit("keys", self._rng.choice(self.last_notes), 50, 0.50)

            if self.section in ("GROOVE", "PEAK") and step_index % 4 == 2:
                if self._rng.random() < 0.4:
                    grace_note = self.melody_history[-1] + self._rng.choice((-1, 1, 2))
                    emit("lead", grace_note, 40, 0.12, offset=0.015)

                next_note = self._generate_intelligent_note(chord_notes)
                emit("lead", next_note, 75, 0.50, offset=0.04)
                if self._rng.random() < 0.3:
                    passing_note = (next_note + self._rng.choice(chord_notes)) // 2
                    emit("lead", passing_note, 50, 0.25, offset=0.10)

            self.steps_emitted += 1
            self._steps_processed += 1
            return events

    def skip_steps(self, count: int) -> None:
        """Advance musical counters after an overrun without emitting catch-up notes."""
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("count deve ser um inteiro não negativo.")
        with self._lock:
            for _ in range(count):
                if self._steps_processed > 0 and self._steps_processed % 16 == 0:
                    self._begin_next_measure()
                self.steps_skipped += 1
                self._steps_processed += 1

    def _begin_next_measure(self) -> None:
        measures_completed = self._steps_processed // 16
        if measures_completed % 4 == 0 and self._rng.random() < 0.2:
            self.current_prog_index = self._rng.randrange(len(self.progressions))
        self.current_chord_index = measures_completed % 4
        self.current_chord = self.progressions[self.current_prog_index][self.current_chord_index]

    def _apply_voice_leading(self, target_notes: tuple[int, ...]) -> list[int]:
        new_chord = []
        for index, target in enumerate(target_notes):
            if self._rng.random() < 0.2 and len(self.last_notes) > index:
                new_chord.append(self.last_notes[index])
                continue

            average_last = sum(self.last_notes) / len(self.last_notes)
            candidates = (target - 12, target, target + 12)
            new_chord.append(min(candidates, key=lambda note: abs(note - average_last)))
        return sorted(new_chord)

    def _humanize(self, velocity: int) -> int:
        return max(1, min(127, velocity + self._rng.randint(-10, 10)))

    def _generate_intelligent_note(self, chord_notes: tuple[int, ...]) -> int:
        last_note = self.melody_history[-1]
        candidates = [note + octave for note in chord_notes for octave in (12, 24)]
        melodic_candidates = [note for note in candidates if abs(note - last_note) <= 7]
        if not melodic_candidates:
            melodic_candidates = candidates

        next_note = self._rng.choice(melodic_candidates)
        self.melody_history.append(next_note)
        if len(self.melody_history) > 4:
            self.melody_history.pop(0)
        return next_note
