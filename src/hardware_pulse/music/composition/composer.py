"""Autonomous phrase planner and O(1) preplanned-event provider."""

from __future__ import annotations

import random
import threading
from collections import deque

from hardware_pulse.config import CompositionConfig, MusicConfig
from hardware_pulse.music.composition.context import intent_from_snapshot
from hardware_pulse.music.composition.memory import MusicalMemory
from hardware_pulse.music.composition.models import (
    AutonomousCompositionSnapshot,
    MusicalIntent,
    PlannedPhrase,
)
from hardware_pulse.music.composition.planner import plan_phrase
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.telemetry.models import TelemetrySnapshot
from hardware_pulse.telemetry.musical_mapping import MappingSnapshot


class AutonomousComposerEngine:
    """Compose short original phrases in advance and expose only ready events."""

    def __init__(
        self,
        music: MusicConfig | None = None,
        config: CompositionConfig | None = None,
        *,
        seed: int | None = None,
    ) -> None:
        self.config = config or CompositionConfig(mode="autonomous")
        self.bpm = (music or MusicConfig()).bpm
        self.seed = self.config.seed if seed is None else seed
        self._rng = random.Random(self.seed)
        self._condition = threading.Condition(threading.RLock())
        self._memory = MusicalMemory(self.config)
        self._intent = intent_from_snapshot(None, self.config)
        self._intent_baseline = self._intent
        self._mapping_snapshot: MappingSnapshot | None = None
        self._events_by_step: dict[int, list[MusicalEvent]] = {}
        self._phrases: list[PlannedPhrase] = []
        self._cursor_step = 0
        self._planned_until_step = 0
        self._steps_skipped = 0
        self._steps_emitted = 0
        self._events_emitted = 0
        self._total_candidates_visited = 0
        self._total_candidates_rejected = 0
        self._total_candidates_evaluated = 0
        self._total_operations_used = 0
        self._planning_durations: deque[float] = deque(maxlen=64)
        self._planning_count = 0
        self._failures = 0
        self._replans = 0
        self._planning_gaps = 0
        self._plan_generation = 0
        self._last_observed_snapshot_id: int | None = None
        self._pending_signature: tuple[tuple[str, int | None], ...] | None = None
        self._pending_change_count = 0
        self._state = "IDLE"
        self._tension = 50.0
        self._energy = 0.5
        self._started = False
        self._stopping = False
        self._planner_thread: threading.Thread | None = None
        self._latest_plan: PlannedPhrase | None = None
        self._last_voicing: tuple[int, ...] = ()
        self._last_degree: int | None = None

    @property
    def state(self) -> str:
        with self._condition:
            return self._state

    @property
    def tension(self) -> float:
        with self._condition:
            return self._tension

    @property
    def energy(self) -> float:
        with self._condition:
            return self._energy

    @property
    def telemetry_available(self) -> bool:
        with self._condition:
            return not self._intent.neutral

    @property
    def mapping_dimensions_consumed(self) -> tuple[str, ...]:
        with self._condition:
            return self._intent.used_dimensions

    def start(self) -> None:
        """Prepare initial bounded plans before the scheduler starts dispatching."""
        with self._condition:
            if self._started:
                return
            if self._stopping:
                raise RuntimeError("O compositor autônomo já foi encerrado.")
            self._started = True
            self._state = "COMPOSING"
            self._intent_baseline = self._intent
        for _ in range(self.config.planning_buffer_phrases):
            with self._condition:
                if self._stopping:
                    return
                start_step = self._planned_until_step
                intent = self._intent
                previous_motif = self._memory.previous_motif
                previous_degree = self._memory.previous_chord_degree
                previous_voicing = self._last_voicing
                previous_melody_pitch = self._memory.previous_melody_pitch
            phrase = self._create_phrase(
                start_step,
                intent,
                previous_motif,
                previous_degree,
                previous_voicing,
                previous_melody_pitch,
            )
            with self._condition:
                if self._stopping:
                    return
                self._append_phrase_locked(phrase)
        with self._condition:
            if self._stopping:
                return
            self._planner_thread = threading.Thread(
                target=self._planner_loop,
                name="hardware-pulse-autonomous-composer",
                daemon=False,
            )
            self._planner_thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Cancel planning and join its worker; no state is persisted."""
        with self._condition:
            self._stopping = True
            self._state = "STOPPED"
            self._condition.notify_all()
            worker = self._planner_thread
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=max(0.0, timeout))
            if worker.is_alive():
                with self._condition:
                    self._failures += 1
        with self._condition:
            self._memory.clear()
            self._events_by_step.clear()
            self._phrases.clear()
            self._latest_plan = None
            self._last_degree = None
            self._last_voicing = ()
            self._mapping_snapshot = None
            self._intent = intent_from_snapshot(None, self.config)
            self._intent_baseline = self._intent
            self._energy = 0.5
            self._tension = 50.0
            self._condition.notify_all()

    def apply_mapping_snapshot(self, snapshot: MappingSnapshot) -> str:
        """Accept only the mapper's immutable dimensions; never reads sensors."""
        if not isinstance(snapshot, MappingSnapshot):
            raise TypeError("O compositor autônomo requer MappingSnapshot do mapeador.")
        intent = intent_from_snapshot(snapshot, self.config)
        with self._condition:
            self._mapping_snapshot = snapshot
            self._intent = intent
            self._energy = intent.value("energy")
            self._tension = intent.value("tension") * 100.0
            if snapshot.snapshot_id != self._last_observed_snapshot_id:
                self._last_observed_snapshot_id = snapshot.snapshot_id
                self._consider_persistent_change_locked(intent)
            if self._started and not self._stopping:
                self._condition.notify_all()
            return "UPDATED" if not intent.neutral else "NEUTRAL_FALLBACK"

    def update_composition_state(self, snapshot: TelemetrySnapshot) -> str:
        """Compatibility method that deliberately ignores raw telemetry.

        Autonomous composition requires mapper output. If mapping is disabled or
        unavailable, the planner keeps its explicit neutral musical policy.
        """
        if not isinstance(snapshot, TelemetrySnapshot):
            raise TypeError("O método de compatibilidade exige TelemetrySnapshot.")
        return "MAPPER_REQUIRED"

    def get_mapping_snapshot(self) -> MappingSnapshot | None:
        with self._condition:
            return self._mapping_snapshot

    def get_state_snapshot(self) -> AutonomousCompositionSnapshot:
        with self._condition:
            phrase = self._phrase_for_step_locked(max(0, self._cursor_step - 1))
            if phrase is None:
                phrase = self._latest_plan
            phrase_measure = (
                0
                if phrase is None
                else max(0, min(phrase.measures - 1, (self._cursor_step - phrase.start_step) // 16))
            )
            current_chord = (
                "pending"
                if phrase is None or not phrase.chord_names
                else phrase.chord_names[min(phrase_measure, len(phrase.chord_names) - 1)]
            )
            phrase_index = 0 if phrase is None else phrase.start_step // (phrase.measures * 16)
            latest = self._latest_plan
            return AutonomousCompositionSnapshot(
                mode="autonomous",
                state=self._state,
                key=f"{self.config.key} {self.config.scale}",
                current_chord=current_chord,
                phrase_index=phrase_index,
                phrase_measure=phrase_measure,
                objective=None if phrase is None else phrase.goal,
                active_motif=None if phrase is None else phrase.motif,
                motif_transformations=() if phrase is None else phrase.motif_transformations,
                recent_evaluations=() if phrase is None else phrase.evaluations[-64:],
                planned_event_count=sum(len(events) for events in self._events_by_step.values()),
                memory=self._memory.snapshot(),
                candidates_visited=self._total_candidates_visited,
                candidates_rejected=self._total_candidates_rejected,
                candidates_evaluated=self._total_candidates_evaluated,
                operations_used=self._total_operations_used,
                planning_duration_seconds=0.0
                if latest is None
                else latest.planning_duration_seconds,
                planning_duration_history=tuple(self._planning_durations),
                planning_samples=self._planning_count,
                dimensions_used=self._intent.used_dimensions,
                dimension_sources=self._intent.sources,
                fallback_reasons=self._intent.rejected,
                steps_emitted=self._steps_emitted,
                steps_skipped=self._steps_skipped,
                events_emitted=self._events_emitted,
                replans=self._replans,
                planning_gaps=self._planning_gaps,
                failures=self._failures,
                bpm=self.bpm,
            )

    def get_next_step(self, step_index: int) -> list[MusicalEvent]:
        """Return only events already planned for this absolute scheduler step."""
        if (
            isinstance(step_index, bool)
            or not isinstance(step_index, int)
            or not 0 <= step_index < 16
        ):
            raise ValueError("step_index deve ser um inteiro entre 0 e 15.")
        with self._condition:
            expected = self._cursor_step % 16
            if step_index != expected:
                raise ValueError(
                    f"Passo fora de sequência: esperado {expected}, recebido {step_index}."
                )
            events = self._events_by_step.pop(self._cursor_step, [])
            self._cursor_step += 1
            self._steps_emitted += 1
            self._events_emitted += len(events)
            self._condition.notify_all()
            return list(events)

    def skip_steps(self, count: int) -> None:
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("count deve ser um inteiro não negativo.")
        with self._condition:
            self._cursor_step += count
            self._steps_skipped += count
            for step in tuple(self._events_by_step):
                if step < self._cursor_step:
                    del self._events_by_step[step]
            self._condition.notify_all()

    def _create_phrase(
        self,
        start_step: int,
        intent: MusicalIntent,
        previous_motif,
        previous_degree: int | None,
        previous_voicing: tuple[int, ...],
        previous_melody_pitch: int | None,
    ) -> PlannedPhrase:
        return plan_phrase(
            start_step=start_step,
            measures=self.config.phrase_measures,
            config=self.config,
            intent=intent,
            bpm=self.bpm,
            rng=self._rng,
            previous_motif=previous_motif,
            previous_chord_degree=previous_degree,
            previous_voicing=previous_voicing,
            previous_melody_pitch=previous_melody_pitch,
        )

    def _append_phrase_locked(self, phrase: PlannedPhrase) -> None:
        self._record_plan_stats_locked(phrase)
        phrase_end = phrase.start_step + phrase.measures * 16
        if phrase.start_step < self._cursor_step:
            # A worker miss becomes silence; already emitted events never move.
            self._failures += 1
            self._planned_until_step = max(self._planned_until_step, self._cursor_step)
            return
        for event in phrase.events:
            step = int(event.start_beat * 4 + 1e-8)
            if step >= self._cursor_step:
                self._events_by_step.setdefault(step, []).append(event)
        for events in self._events_by_step.values():
            events.sort(key=lambda item: (item.start_beat, item.instrument, item.pitch))
        self._planned_until_step = max(self._planned_until_step, phrase_end)
        self._phrases.append(phrase)
        maximum_steps = self.config.planning_buffer_phrases * self.config.phrase_measures * 16
        earliest_kept = max(0, self._cursor_step - 16)
        self._phrases = [
            item for item in self._phrases if item.start_step + item.measures * 16 >= earliest_kept
        ]
        self._latest_plan = phrase
        self._last_degree = phrase.chord_degrees[-1] if phrase.chord_degrees else self._last_degree
        last_bar_start = phrase.start_step + (phrase.measures - 1) * 16
        final_pitches = tuple(
            event.pitch
            for event in phrase.events
            if event.instrument == "keys" and int(event.start_beat * 4 + 1e-8) == last_bar_start
        )
        if final_pitches:
            self._last_voicing = final_pitches
        self._memory.remember(phrase, self._tension / 100.0)
        self._intent_baseline = phrase.intent
        maximum_events = maximum_steps * 12
        if (
            len(self._events_by_step) > maximum_steps
            or sum(map(len, self._events_by_step.values())) > maximum_events
        ):
            for step in sorted(self._events_by_step, reverse=True):
                if step >= self._cursor_step:
                    del self._events_by_step[step]
                if (
                    len(self._events_by_step) <= maximum_steps
                    and sum(map(len, self._events_by_step.values())) <= maximum_events
                ):
                    break
            self._failures += 1

    def _phrase_for_step_locked(self, step: int) -> PlannedPhrase | None:
        return next(
            (
                phrase
                for phrase in reversed(self._phrases)
                if phrase.start_step <= step < phrase.start_step + phrase.measures * 16
            ),
            None,
        )

    def _record_plan_stats_locked(self, phrase: PlannedPhrase) -> None:
        self._total_candidates_visited += phrase.candidates_visited
        self._total_candidates_rejected += phrase.candidates_rejected
        self._total_candidates_evaluated += phrase.candidates_evaluated
        self._total_operations_used += phrase.operations_used
        self._planning_durations.append(phrase.planning_duration_seconds)
        self._planning_count += 1

    def _planner_loop(self) -> None:
        phrase_steps = self.config.phrase_measures * 16
        while True:
            with self._condition:
                while (
                    not self._stopping
                    and self._planned_until_step - self._cursor_step > phrase_steps
                ):
                    self._condition.wait(timeout=0.5)
                if self._stopping:
                    return
                start_step = max(
                    self._planned_until_step,
                    ((self._cursor_step + phrase_steps - 1) // phrase_steps) * phrase_steps,
                )
                if start_step > self._planned_until_step:
                    self._planning_gaps += start_step - self._planned_until_step
                intent = self._intent
                previous_motif = self._memory.previous_motif
                previous_degree = self._memory.previous_chord_degree or self._last_degree
                previous_voicing = self._last_voicing
                previous_melody_pitch = self._memory.previous_melody_pitch
                generation = self._plan_generation
            try:
                phrase = self._create_phrase(
                    start_step,
                    intent,
                    previous_motif,
                    previous_degree,
                    previous_voicing,
                    previous_melody_pitch,
                )
                with self._condition:
                    if generation != self._plan_generation or self._stopping:
                        self._record_plan_stats_locked(phrase)
                        if self._stopping:
                            return
                        continue
                    self._append_phrase_locked(phrase)
            except Exception:
                with self._condition:
                    self._failures += 1
                    self._condition.wait(timeout=0.05)

    def _consider_persistent_change_locked(self, intent: MusicalIntent) -> None:
        if not self._started:
            return
        dimensions = (
            "tension",
            "transition_pressure",
            "harmonic_complexity",
            "rhythmic_density",
            "melodic_activity",
            "texture_density",
            "syncopation",
            "stability",
            "novelty",
        )
        baseline = dict(self._intent_baseline.dimensions)
        current = dict(intent.dimensions)
        changed = []
        for name in dimensions:
            old_value = baseline.get(name)
            new_value = current.get(name)
            if old_value is None and new_value is None:
                continue
            if old_value is None or new_value is None or abs(new_value - old_value) >= 0.25:
                changed.append((name, None if new_value is None else round(new_value * 10)))
        if not changed:
            self._pending_signature = None
            self._pending_change_count = 0
            return
        signature = tuple(changed)
        if signature == self._pending_signature:
            self._pending_change_count += 1
        else:
            self._pending_signature = signature
            self._pending_change_count = 1
        if self._pending_change_count < 3:
            return

        phrase_steps = self.config.phrase_measures * 16
        next_boundary = ((self._cursor_step + phrase_steps - 1) // phrase_steps) * phrase_steps
        for step in tuple(self._events_by_step):
            if step >= next_boundary:
                del self._events_by_step[step]
        self._phrases = [phrase for phrase in self._phrases if phrase.start_step < next_boundary]
        self._memory.clear()
        for phrase in self._phrases:
            self._memory.remember(phrase, phrase.intent.value("tension"))
        if self._phrases:
            latest_kept = self._phrases[-1]
            self._last_degree = latest_kept.chord_degrees[-1]
            last_bar_start = latest_kept.start_step + (latest_kept.measures - 1) * 16
            self._last_voicing = tuple(
                event.pitch
                for event in latest_kept.events
                if event.instrument == "keys" and int(event.start_beat * 4 + 1e-8) == last_bar_start
            )
        self._planned_until_step = min(self._planned_until_step, next_boundary)
        self._intent_baseline = intent
        self._pending_signature = None
        self._pending_change_count = 0
        self._plan_generation += 1
        self._replans += 1
