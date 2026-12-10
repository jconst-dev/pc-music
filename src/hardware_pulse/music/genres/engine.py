"""Runtime genre composer: plans whole phrases ahead and serves dispatch steps.

Contract-compatible with :class:`AutonomousComposerEngine` (``start``, ``stop``,
``apply_mapping_snapshot``, ``get_next_step``, ``skip_steps``, ``bpm``,
``get_state_snapshot``) so the existing sequencer, scheduler, audio worker, API
and diagnostics are reused unchanged. The sequencer's 16-slot loop is only a
dispatch grid (240 ticks); bars and phrases come from the genre's meter, and
every event is positioned from an absolute integer tick.
"""

from __future__ import annotations

import random
import statistics
import threading
from collections import Counter, deque
from dataclasses import replace
from typing import Any

from hardware_pulse.config import CompositionConfig, GenreConfig, MusicConfig
from hardware_pulse.music.composition.context import intent_from_snapshot
from hardware_pulse.music.composition.models import (
    AutonomousCompositionSnapshot,
    MusicalIntent,
    MusicalMemorySnapshot,
)
from hardware_pulse.music.controls import ControlPoint, controls_as_dicts
from hardware_pulse.music.engines.contracts import GenreEngine
from hardware_pulse.music.engines.registry import engine_for
from hardware_pulse.music.ensemble import Instrumentation
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.genres.lines import Motif
from hardware_pulse.music.genres.planner import GenrePhrase, plan_genre_phrase
from hardware_pulse.music.genres.profiles import GENRES, GenreProfile
from hardware_pulse.music.genres.selection import GenreDecision, GenreSelector
from hardware_pulse.music.genres.timing import (
    DISPATCH_STEP_TICKS,
    TICKS_PER_QUARTER,
    Meter,
)
from hardware_pulse.music.orchestration.catalog import get_program
from hardware_pulse.music.theory import KeyContext, Note
from hardware_pulse.telemetry.models import TelemetrySnapshot
from hardware_pulse.telemetry.musical_mapping import MappingSnapshot

ROLE_MIX = {  # (CC7 volume, CC10 pan)
    "melody": (104, 64),
    "counter": (84, 44),
    "harmony": (86, 80),
    "pad": (72, 60),
    "bass": (100, 64),
    "arpeggio": (76, 92),
    "reinforcement": (90, 52),
    "timpani": (92, 40),
    "drums": (100, 64),
}


def _program_name(index: int | None) -> str | None:
    """Name from the shared orchestration GM catalogue (single source of program data)."""
    return None if index is None else get_program(index).name


def _program_family(index: int | None) -> str | None:
    return None if index is None else get_program(index).family.value


class _GenreState:
    """Musical identity that stays fixed while one genre is active."""

    def __init__(
        self,
        profile: GenreProfile,
        key: KeyContext,
        meter: Meter,
        pulse_bpm: int,
        quarter_bpm: int,
        programs: dict[str, int],
    ) -> None:
        self.profile = profile
        self.key = key
        self.meter = meter
        self.pulse_bpm = pulse_bpm
        self.quarter_bpm = quarter_bpm
        self.programs = programs


class _PlannedPhrase:
    def __init__(
        self, index: int, start_step: int, phrase: GenrePhrase, decision: GenreDecision
    ) -> None:
        self.index = index
        self.start_step = start_step
        self.phrase = phrase
        self.decision = decision
        self.steps = phrase.total_ticks // DISPATCH_STEP_TICKS

    @property
    def end_step(self) -> int:
        return self.start_step + self.steps


class GenreComposerEngine:
    """Genre composer; opt-in through ``PC_MUSIC_GENRES_ENABLED``."""

    def __init__(
        self,
        music: MusicConfig | None = None,
        config: CompositionConfig | None = None,
        genres: GenreConfig | None = None,
        *,
        seed: int | None = None,
    ) -> None:
        self.config = config or CompositionConfig(mode="autonomous")
        self.genre_config = genres or GenreConfig(enabled=True)
        self.seed = self.config.seed if seed is None else seed
        self._default_bpm = (music or MusicConfig()).bpm
        self._rng = random.Random(self.seed)
        self._condition = threading.Condition(threading.RLock())
        self.selector = GenreSelector(
            mode=self.genre_config.mode,
            genre=self.genre_config.genre,
            allowed=self.genre_config.allowed,
            minimum_dwell_phrases=self.genre_config.minimum_dwell_phrases,
            hysteresis=self.genre_config.hysteresis,
            seed=self.seed,
        )
        self._intent: MusicalIntent = intent_from_snapshot(None, self.config)
        self._mapping_snapshot: MappingSnapshot | None = None
        self._genre_state: _GenreState | None = None
        self._events_by_step: dict[int, list[MusicalEvent]] = {}
        self._phrases: deque[_PlannedPhrase] = deque(maxlen=8)
        self._cursor_step = 0
        self._planned_until_step = 0
        self._phrase_index = 0
        self._previous_degrees: tuple[int, ...] = ()
        self._previous_motif: Motif | None = None
        self._previous_melody_pitch: int | None = None
        self._previous_bass_pitch: int | None = None
        self._previous_role_count: int | None = None
        self._timings: dict[str, deque[float]] = {}
        self._totals: Counter[str] = Counter()
        self._role_notes: Counter[str] = Counter()
        self._recent_melody: deque[int] = deque(maxlen=128)
        self._recent_chords: deque[str] = deque(maxlen=32)
        self._steps_emitted = 0
        self._steps_skipped = 0
        self._events_emitted = 0
        self._failures = 0
        self._planning_gaps = 0
        self._state = "IDLE"
        self._started = False
        self._stopping = False
        self._thread: threading.Thread | None = None
        self._pending_manual: str | None = None
        self._last_error: str | None = None
        self._mix_overrides: dict[int, tuple[int | None, int | None]] = {}
        self._instrumentation = Instrumentation()
        self._theme_label: str | None = None

    # ------------------------------------------------------------------ contract

    @property
    def bpm(self) -> int:
        with self._condition:
            planned = self._phrase_for_step_locked(self._cursor_step)
            if planned is not None:
                return planned.phrase.quarter_bpm
            if self._genre_state is not None:
                return self._genre_state.quarter_bpm
            return self._default_bpm

    @property
    def state(self) -> str:
        with self._condition:
            return self._state

    @property
    def tension(self) -> float:
        with self._condition:
            return self._intent.value("tension") * 100.0

    @property
    def energy(self) -> float:
        with self._condition:
            return self._intent.value("energy")

    @property
    def telemetry_available(self) -> bool:
        with self._condition:
            return not self._intent.neutral

    @property
    def mapping_dimensions_consumed(self) -> tuple[str, ...]:
        with self._condition:
            return self._intent.used_dimensions

    def start(self) -> None:
        with self._condition:
            if self._started:
                return
            if self._stopping:
                raise RuntimeError("O compositor de gêneros já foi encerrado.")
            self._started = True
            self._state = "COMPOSING"
        for _ in range(2):
            self._plan_one()
        with self._condition:
            if self._stopping:
                return
            self._thread = threading.Thread(
                target=self._planner_loop, name="hardware-pulse-genre-composer", daemon=False
            )
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        with self._condition:
            self._stopping = True
            self._state = "STOPPED"
            self._condition.notify_all()
            worker = self._thread
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=max(0.0, timeout))
            if worker.is_alive():
                with self._condition:
                    self._failures += 1
        with self._condition:
            self._events_by_step.clear()
            self._phrases.clear()
            self._mapping_snapshot = None
            self._intent = intent_from_snapshot(None, self.config)

    def apply_mapping_snapshot(self, snapshot: MappingSnapshot) -> str:
        if not isinstance(snapshot, MappingSnapshot):
            raise TypeError("O compositor de gêneros requer MappingSnapshot do mapeador.")
        intent = intent_from_snapshot(snapshot, self.config)
        with self._condition:
            self._mapping_snapshot = snapshot
            self._intent = intent
            self._condition.notify_all()
        return "UPDATED" if not intent.neutral else "NEUTRAL_FALLBACK"

    def update_composition_state(self, snapshot: TelemetrySnapshot) -> str:
        if not isinstance(snapshot, TelemetrySnapshot):
            raise TypeError("O método de compatibilidade exige TelemetrySnapshot.")
        return "MAPPER_REQUIRED"

    def get_mapping_snapshot(self) -> MappingSnapshot | None:
        with self._condition:
            return self._mapping_snapshot

    def get_next_step(self, step_index: int) -> list[MusicalEvent]:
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
            if self._mix_overrides and events:
                events = [self._with_mix_locked(event) for event in events]
            if self._cursor_step >= self._planned_until_step and self._started:
                self._planning_gaps += 1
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

    # ------------------------------------------------------------------ controls

    def set_channel_mix_override(self, channel: int, volume: int | None, pan: int | None) -> None:
        """Override CC7/CC10 of events dispatched from the next step (dashboard mixer)."""
        if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 15:
            raise ValueError("channel deve estar entre 0 e 15.")
        for name, value in (("volume", volume), ("pan", pan)):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 127
            ):
                raise ValueError(f"{name} deve estar entre 0 e 127.")
        with self._condition:
            if volume is None and pan is None:
                self._mix_overrides.pop(channel, None)
            else:
                self._mix_overrides[channel] = (volume, pan)

    def _with_mix_locked(self, event: MusicalEvent) -> MusicalEvent:
        override = self._mix_overrides.get(event.channel)
        if override is None:
            return event
        volume, pan = override
        return replace(
            event,
            channel_volume=event.channel_volume if volume is None else volume,
            channel_pan=event.channel_pan if pan is None else pan,
        )

    def peek_planned(self, steps: int = 64, limit: int = 256) -> list[dict[str, Any]]:
        """Planned (not yet dispatched) events; may still be retracted or replanned."""
        steps = max(1, min(256, steps))
        with self._condition:
            result = []
            for step in range(self._cursor_step, self._cursor_step + steps):
                for event in self._events_by_step.get(step, ()):
                    result.append(
                        {
                            "event_id": event.event_id,
                            "role": event.role,
                            "channel": event.channel,
                            "pitch": event.pitch,
                            "velocity": event.velocity,
                            "start_beat": event.start_beat,
                            "duration_beats": event.duration_beats,
                            "articulation": event.articulation,
                            "controls": controls_as_dicts(event.controls),
                            "step": step,
                            "status": "planned",
                        }
                    )
                    if len(result) >= limit:
                        return result
            return result

    def set_genre_mode(
        self, mode: str, *, genre: str | None = None, allowed: tuple[str, ...] = ()
    ) -> dict[str, Any]:
        """Change selection policy; applies from the next unplanned phrase boundary."""
        with self._condition:
            if mode == "manual":
                if genre is None:
                    raise ValueError("Modo manual exige um gênero.")
                self.selector.set_manual(genre)
            elif mode == "auto":
                self.selector.set_auto(allowed)
            else:
                raise ValueError("Modo deve ser manual ou auto.")
            return {
                "mode": self.selector.mode,
                "genre": self.selector.current,
                "allowed": list(self.selector.allowed),
                "applies_from_step": self._planned_until_step,
            }

    def set_instrumentation(
        self, instrumentation: Instrumentation, *, theme: str | None = None
    ) -> dict[str, Any]:
        """Change the instrumentation (and the theme label recorded with the
        music); applies from the next unplanned phrase."""
        if not isinstance(instrumentation, Instrumentation):
            raise ValueError("Instrumentação inválida.")
        with self._condition:
            self._instrumentation = instrumentation
            self._theme_label = theme
            return {
                **instrumentation.as_dict(),
                "theme": theme,
                "applies_from_step": self._planned_until_step,
            }

    def get_instrumentation_snapshot(self) -> dict[str, Any]:
        with self._condition:
            data = self._instrumentation.as_dict()
            state = self._genre_state
            if state is not None:
                ensemble = self._instrumentation.ensemble(state.profile)
                roles = [r.role for r in state.profile.roles]
                data["active_roles"] = sorted(ensemble) if ensemble is not None else roles
                data["genre_roles"] = [
                    {"role": r.role, "percussion": r.percussion, "default_program": r.programs[0]}
                    for r in state.profile.roles
                ]
            return data

    def _ensemble_locked(self, profile) -> dict[str, int | None] | None:
        return self._instrumentation.ensemble(profile)

    # ------------------------------------------------------------------ planning

    def _dims_locked(self) -> tuple[dict[str, float], bool]:
        return dict(self._intent.dimensions), self._intent.neutral

    def _activate_genre(self, name: str, dims: dict[str, float]) -> _GenreState:
        profile = GENRES[name]
        rng = self._rng
        modes, weights = zip(*profile.modes)
        mode = rng.choices(modes, weights=weights, k=1)[0]
        key = KeyContext(Note.parse(self.config.key), mode)
        if self.genre_config.meter:
            meter = Meter.parse(self.genre_config.meter, self.genre_config.grouping or None)
        else:
            meters, meter_weights = zip(*profile.meters)
            meter = rng.choices(meters, weights=meter_weights, k=1)[0]
        low, high = profile.tempo_range
        if self.genre_config.pulse_bpm:
            pulse = self.genre_config.pulse_bpm
        else:
            pulse = round(low + (high - low) * dims.get("energy", 0.5))
        # Quarter BPM must be an integer for the scheduler; report the exact pulse.
        quarter = max(1, min(300, round(meter.quarter_bpm(pulse))))
        programs = {
            role.role: rng.choice(role.programs[: min(2, len(role.programs))])
            for role in profile.roles
            if not role.percussion
        }
        return _GenreState(profile, key, meter, pulse, quarter, programs)

    def _plan_one(self) -> None:
        with self._condition:
            if self._stopping:
                return
            dims, neutral = self._dims_locked()
            decision = self.selector.decide(dims, neutral=neutral)
            state = self._genre_state
            if state is None or decision.genre != state.profile.name:
                state = self._activate_genre(decision.genre, dims)
                self._genre_state = state
                self._previous_motif = None
                self._previous_degrees = ()
            start_step = self._planned_until_step
            index = self._phrase_index
            options = state.profile.phrase_measures
            measures = (
                self.config.phrase_measures
                if self.config.phrase_measures in options
                else options[0]
            )
            inputs = dict(
                genre=state.profile,
                key=state.key,
                meter=state.meter,
                quarter_bpm=state.quarter_bpm,
                measures=measures,
                dims=dims,
                neutral=neutral,
                programs=dict(state.programs),
                rng=self._rng,
                humanize_seed=self.seed * 1_000_003 + index,
                phrase_index=index,
                previous_degrees=self._previous_degrees,
                previous_motif=self._previous_motif,
                previous_melody_pitch=self._previous_melody_pitch,
                previous_bass_pitch=self._previous_bass_pitch,
                previous_role_count=self._previous_role_count,
                maximum_polyphony=self.genre_config.maximum_polyphony,
                engine=self._genre_engine(state.profile.name),
                ensemble=self._ensemble_locked(state.profile),
            )
        # The shared RNG is only touched by this planner, never by the scheduler.
        phrase = plan_genre_phrase(**inputs)
        with self._condition:
            if self._stopping:
                return
            self._append_locked(_PlannedPhrase(index, start_step, phrase, decision))

    def _genre_engine(self, name: str) -> GenreEngine:
        """One engine per genre for this composer: keeps its bounded memory."""
        engines = self.__dict__.setdefault("_genre_engines", {})
        if name not in engines:
            engines[name] = engine_for(name)
        return engines[name]

    def _append_locked(self, planned: _PlannedPhrase) -> None:
        phrase = planned.phrase
        profile = GENRES[phrase.genre]
        roles = {spec.role: spec for spec in profile.roles}
        base_tick = planned.start_step * DISPATCH_STEP_TICKS
        for number, note in enumerate(phrase.notes):
            spec = roles[note.role]
            absolute = base_tick + note.tick
            step = absolute // DISPATCH_STEP_TICKS
            if step < self._cursor_step:
                self._totals["late_events_dropped"] += 1
                continue
            volume, pan = ROLE_MIX.get(note.role, (90, 64))
            event = MusicalEvent(
                f"g{planned.index}-{note.role}-{number}",
                spec.instrument,
                note.pitch,
                note.velocity,
                absolute / TICKS_PER_QUARTER,
                note.duration / TICKS_PER_QUARTER,
                channel=spec.channel,
                role=spec.function,
                program_index_0_based=None if spec.percussion else phrase.programs.get(note.role),
                articulation=note.articulation,
                channel_volume=volume,
                channel_pan=pan,
                channel_expression=note.expression,
                controls=_note_controls(note),
            )
            self._events_by_step.setdefault(step, []).append(event)
            self._role_notes[note.role] += 1
            if note.role == "melody":
                self._recent_melody.append(note.pitch)
        self._phrases.append(planned)
        self._planned_until_step = planned.end_step
        self._phrase_index += 1
        self._previous_degrees = tuple(phrase.harmony_info.get("skeleton", ()))
        self._previous_motif = phrase.motif
        self._previous_melody_pitch = phrase.last_melody_pitch
        self._previous_bass_pitch = phrase.last_bass_pitch
        self._previous_role_count = len(phrase.formation.active_roles)
        for slot in phrase.slots:
            self._recent_chords.append(slot.chord.symbol)
        for name, value in phrase.timings.items():
            self._timings.setdefault(name, deque(maxlen=1024)).append(value)
        self._totals["phrases"] += 1
        self._totals["candidates"] += phrase.candidates
        self._totals["operations"] += phrase.operations
        self._totals[f"genre_{phrase.genre}_phrases"] += 1
        if phrase.formation.solo:
            self._totals["solo_phrases"] += 1
        for name, value in phrase.discards.items():
            self._totals[f"discard_{name}"] += value
        for name, value in phrase.adjustments.items():
            self._totals[f"adjust_{name}"] += value
        for name, value in phrase.articulations.items():
            self._totals[f"articulation_{name}"] += value

    def _planner_loop(self) -> None:
        while True:
            with self._condition:
                while not self._stopping:
                    current = self._phrase_for_step_locked(self._cursor_step)
                    horizon = current.steps if current is not None else 64
                    if self._planned_until_step - self._cursor_step <= horizon:
                        break
                    self._condition.wait(timeout=0.5)
                if self._stopping:
                    return
            try:
                self._plan_one()
            except Exception as exc:  # isolated: a failed phrase becomes silence
                with self._condition:
                    self._failures += 1
                    self._last_error = f"{type(exc).__name__}: {exc}"
                    self._planned_until_step = max(self._planned_until_step, self._cursor_step)
                    self._condition.wait(timeout=0.05)

    def _phrase_for_step_locked(self, step: int) -> _PlannedPhrase | None:
        for planned in reversed(self._phrases):
            if planned.start_step <= step < planned.end_step:
                return planned
        return None

    # ------------------------------------------------------------------ recording

    def recording_context(self, step: int) -> dict[str, Any] | None:
        """Musical context of the phrase that owns ``step`` (recording journal).

        Cheap: one bounded lookup under the engine lock, no snapshot copies.
        """
        with self._condition:
            planned = self._phrase_for_step_locked(step)
            if planned is None:
                return None
            return self._recording_context_locked(planned)

    def _recording_context_locked(self, planned: _PlannedPhrase) -> dict[str, Any]:
        phrase = planned.phrase
        accidental = {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"}[phrase.key.tonic.accidental]
        return {
            "phrase": planned.index,
            "phrase_start_beat": planned.start_step * DISPATCH_STEP_TICKS / TICKS_PER_QUARTER,
            "bar_beats": phrase.meter.bar_ticks / TICKS_PER_QUARTER,
            "meter": f"{phrase.meter.numerator}/{phrase.meter.denominator}",
            "grouping": phrase.meter.grouping_label,
            "key_tonic": f"{phrase.key.tonic.letter}{accidental}",
            "key_mode": phrase.key.mode_name,
            "genre": phrase.genre,
            "engine": phrase.engine.get("style"),
            "engine_version": phrase.engine.get("version"),
            "engine_status": phrase.engine.get("status"),
            "engine_section": phrase.engine.get("section") or None,
            "theme": self._theme_label,
            "instrumentation": self._instrumentation.mode,
            "programs": dict(phrase.programs),
        }

    # ------------------------------------------------------------------ snapshots

    def _timing_summary_locked(self) -> dict[str, dict[str, float]]:
        summary = {}
        for name, values in self._timings.items():
            ordered = sorted(values)
            if not ordered:
                continue

            def pick(fraction: float, data=ordered) -> float:
                return data[min(len(data) - 1, max(0, round(fraction * (len(data) - 1))))]

            summary[name] = {
                "p50_ms": round(statistics.median(ordered) * 1000, 3),
                "p95_ms": round(pick(0.95) * 1000, 3),
                "p99_ms": round(pick(0.99) * 1000, 3),
                "max_ms": round(ordered[-1] * 1000, 3),
                "samples": len(ordered),
            }
        return summary

    def get_genre_snapshot(self) -> dict[str, Any]:
        with self._condition:
            planned = self._phrase_for_step_locked(max(0, self._cursor_step - 1))
            if planned is None and self._phrases:
                planned = self._phrases[-1]
            result: dict[str, Any] = {
                "enabled": True,
                "mode": self.selector.mode,
                "selected_genre": self.selector.current,
                "allowed": list(self.selector.allowed),
                "minimum_dwell_phrases": self.selector.minimum_dwell_phrases,
                "hysteresis": self.selector.hysteresis,
                "dimensions_used": list(self._intent.used_dimensions),
                "fallback_reasons": [list(item) for item in self._intent.rejected[:16]],
                "telemetry_neutral": self._intent.neutral,
                "planning": self._timing_summary_locked(),
                "totals": dict(self._totals),
                "notes_by_role": dict(self._role_notes),
                "pending_steps": len(self._events_by_step),
                "pending_events": sum(map(len, self._events_by_step.values())),
                "steps_emitted": self._steps_emitted,
                "steps_skipped": self._steps_skipped,
                "planning_gaps": self._planning_gaps,
                "failures": self._failures,
                "last_error": self._last_error,
                "recent_decisions": [
                    {
                        "genre": d.genre,
                        "changed": d.changed,
                        "reasons": list(d.reasons),
                        "scores": [list(item) for item in d.scores[:8]],
                    }
                    for d in list(self.selector.decisions)[-4:]
                ],
            }
            if planned is None:
                result["phrase"] = None
                return result
            phrase = planned.phrase
            tick = (self._cursor_step - planned.start_step) * DISPATCH_STEP_TICKS
            slot = next(
                (s for s in phrase.slots if s.start_tick <= tick < s.end_tick), phrase.slots[0]
            )
            profile = GENRES[phrase.genre]
            meter = phrase.meter
            result["phrase"] = {
                "index": planned.index,
                "genre": phrase.genre,
                "genre_label": profile.label,
                "key": f"{phrase.key.tonic.name} {phrase.key.mode_name}",
                "meter": meter.label,
                "grouping": meter.grouping_label,
                "meter_kind": meter.kind.value,
                "subdivision": meter.subdivision,
                "bar_ticks": meter.bar_ticks,
                "tempo_unit": meter.tempo_unit_label,
                "pulse_bpm": float(meter.pulse_bpm(phrase.quarter_bpm)),
                "quarter_bpm": phrase.quarter_bpm,
                "measures": phrase.measures,
                "swing": phrase.swing,
                "polyrhythm": None if phrase.polyrhythm is None else "%d:%d" % phrase.polyrhythm,
                "formation": {
                    "active_roles": list(phrase.formation.active_roles),
                    "minimum": phrase.formation.minimum,
                    "preferred": phrase.formation.preferred,
                    "maximum": phrase.formation.maximum,
                    "sparse": phrase.formation.sparse,
                    "solo": phrase.formation.solo,
                    "reasons": list(phrase.formation.reasons),
                },
                "roles": [
                    {
                        "role": spec.role,
                        "function": spec.function,
                        "strategy": spec.strategy,
                        "channel_0_based": spec.channel,
                        "program_index_0_based": phrase.programs.get(spec.role),
                        "program_name": _program_name(phrase.programs.get(spec.role)),
                        "program_family": _program_family(phrase.programs.get(spec.role)),
                        # The composer cannot see the synth; the effective preset per
                        # channel is joined in /api/mixer (effective_program, match).
                        "program_verified": None,
                        "program_verification": "ver /api/mixer: effective_program",
                        "active": spec.role in phrase.formation.active_roles,
                    }
                    for spec in profile.roles
                ],
                "chord": {
                    "symbol": slot.chord.symbol,
                    "roman": slot.chord.roman,
                    "function": slot.chord.function,
                    "extensions": list(slot.chord.extensions),
                    "device": slot.chord.device,
                    "bass_pitch_class": slot.chord.bass_pc,
                },
                "progression": [s.chord.symbol for s in phrase.slots],
                "harmony": {k: v for k, v in phrase.harmony_info.items() if k != "skeleton"},
                "reharmonization": list(phrase.reharmonization),
                "melody": phrase.melody_info,
                "articulations": phrase.articulations,
                "discards": phrase.discards,
                "adjustments": phrase.adjustments,
                "line_stats": phrase.line_stats,
                "genre_decision": list(planned.decision.reasons),
            }
            return result

    def get_state_snapshot(self) -> AutonomousCompositionSnapshot:
        """Legacy-compatible composition snapshot for ``/api/stats``."""
        with self._condition:
            planned = self._phrase_for_step_locked(max(0, self._cursor_step - 1))
            chord = "pending"
            measure = 0
            key = f"{self.config.key} {self.config.scale}"
            planning = 0.0
            if planned is not None:
                phrase = planned.phrase
                tick = (self._cursor_step - planned.start_step) * DISPATCH_STEP_TICKS
                measure = min(phrase.measures - 1, max(0, tick // phrase.meter.bar_ticks))
                slot = next(
                    (s for s in phrase.slots if s.start_tick <= tick < s.end_tick),
                    phrase.slots[0],
                )
                chord = slot.chord.symbol
                key = f"{phrase.key.tonic.name} {phrase.key.mode_name}"
                planning = phrase.timings.get("total_seconds", 0.0)
            totals = self._timings.get("total_seconds", deque())
            melody = tuple(self._recent_melody)
            return AutonomousCompositionSnapshot(
                mode="genre",
                state=self._state,
                key=key,
                current_chord=chord,
                phrase_index=0 if planned is None else planned.index,
                phrase_measure=measure,
                objective=None,
                active_motif=None,
                motif_transformations=(),
                recent_evaluations=(),
                planned_event_count=sum(map(len, self._events_by_step.values())),
                memory=MusicalMemorySnapshot(
                    recent_event_count=len(melody),
                    phrase_count=len(self._phrases),
                    motif_count=int(self._previous_motif is not None),
                    recent_lead_pitches=melody[-32:],
                    recent_melodic_intervals=tuple(
                        b - a for a, b in zip(melody[-33:], melody[-32:])
                    ),
                    recent_rhythm_slots=(),
                    recent_lead_durations_beats=(),
                    recent_chord_degrees=(),
                    recent_motifs=(),
                    tension_history=(),
                ),
                candidates_visited=self._totals["candidates"],
                candidates_rejected=0,
                candidates_evaluated=self._totals["candidates"],
                operations_used=self._totals["operations"],
                planning_duration_seconds=planning,
                planning_duration_history=tuple(list(totals)[-64:]),
                planning_samples=len(totals),
                dimensions_used=self._intent.used_dimensions,
                dimension_sources=self._intent.sources,
                fallback_reasons=self._intent.rejected,
                steps_emitted=self._steps_emitted,
                steps_skipped=self._steps_skipped,
                events_emitted=self._events_emitted,
                replans=0,
                planning_gaps=self._planning_gaps,
                failures=self._failures,
                bpm=self.bpm,
            )


def _note_controls(note) -> tuple[ControlPoint, ...]:
    """Tick-offset gestures → beat-offset ControlPoints inside the (final) note."""
    return tuple(
        ControlPoint(offset / TICKS_PER_QUARTER, kind, value, controller)
        for offset, kind, value, controller in note.controls
        if offset < note.duration
    )
