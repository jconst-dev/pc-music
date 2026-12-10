"""Long-form runtime: the genre engine driven by a long-form director.

One decision chain per composition: ``LongFormDirector`` (structure) →
``plan_genre_phrase`` (local) → the same dispatch, sequencer, scheduler and
audio worker. Only the phrase-planning step and the BPM source are overridden;
contracts, diagnostics and the planner thread are inherited unchanged.
"""

from __future__ import annotations

import copy
import time
from collections import deque
from typing import Any

from hardware_pulse.config import CompositionConfig, GenreConfig, LongFormConfig, MusicConfig
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.genres.engine import (
    ROLE_MIX,
    GenreComposerEngine,
    _GenreState,
    _PlannedPhrase,
)
from hardware_pulse.music.genres.planner import plan_genre_phrase
from hardware_pulse.music.genres.profiles import GENRES, get_genre
from hardware_pulse.music.genres.selection import GenreDecision
from hardware_pulse.music.genres.timing import DISPATCH_STEP_TICKS, TICKS_PER_QUARTER, Meter
from hardware_pulse.music.longform.director import LongFormDirector, LongFormSettings


def settings_from_config(config: LongFormConfig) -> LongFormSettings:
    return LongFormSettings(
        form=config.form,
        target_minutes=config.target_minutes,
        section_phrase_bounds=(config.section_min_phrases, config.section_max_phrases),
        allow_modulation=config.allow_modulation,
        allow_meter_change=config.allow_meter_change,
        allow_genre_change=config.allow_genre_change,
        maximum_roles=config.maximum_roles,
        continuous=config.continuous,
        new_compositions=config.new_compositions,
        rest_bars=config.rest_bars,
        theme_capacity=config.theme_capacity,
    )


class _Rest:
    """Explicit silence between compositions (no events, tempo held)."""

    def __init__(self, start_step: int, steps: int, quarter_bpm: int) -> None:
        self.start_step = start_step
        self.steps = steps
        self.quarter_bpm = quarter_bpm

    @property
    def end_step(self) -> int:
        return self.start_step + self.steps


class LongFormComposerEngine(GenreComposerEngine):
    """Opt-in through ``PC_MUSIC_LONGFORM_ENABLED`` (requires the genre composer)."""

    def __init__(
        self,
        music: MusicConfig | None = None,
        config: CompositionConfig | None = None,
        genres: GenreConfig | None = None,
        longform: LongFormConfig | None = None,
        *,
        seed: int | None = None,
    ) -> None:
        super().__init__(music, config, genres, seed=seed)
        self.longform_config = longform or LongFormConfig(enabled=True)
        seed_value = (
            self.longform_config.seed if self.longform_config.seed is not None else self.seed
        )
        pinned_meter = (
            Meter.parse(self.genre_config.meter, self.genre_config.grouping or None)
            if self.genre_config.meter
            else None
        )
        self.director = LongFormDirector(
            settings_from_config(self.longform_config),
            self.selector,
            seed=seed_value,
            default_measures=self.config.phrase_measures,
            pinned_key=self.config.key,
            pinned_meter=pinned_meter,
            pinned_pulse=self.genre_config.pulse_bpm,
        )
        self._rests: deque[_Rest] = deque(maxlen=8)
        self._checkpoint: dict[str, Any] | None = None
        self._phrase_plans: deque[tuple[int, dict[str, Any]]] = deque(maxlen=8)
        self._retractions = 0

    # ------------------------------------------------------------------ tempo

    @property
    def bpm(self) -> int:
        with self._condition:
            step = self._cursor_step
            planned = self._phrase_for_step_locked(step)
            if planned is not None:
                curve = planned.phrase.tempo_curve
                if curve:
                    bar = (
                        (step - planned.start_step)
                        * DISPATCH_STEP_TICKS
                        // planned.phrase.meter.bar_ticks
                    )
                    return curve[min(len(curve) - 1, bar)]
                return planned.phrase.quarter_bpm
            for rest in self._rests:
                if rest.start_step <= step < rest.end_step:
                    return rest.quarter_bpm
            if self._phrases:
                last = self._phrases[-1].phrase
                return last.tempo_curve[-1] if last.tempo_curve else last.quarter_bpm
            return self._default_bpm

    # ------------------------------------------------------------------ planning

    def _plan_one(self) -> None:
        with self._condition:
            if self._stopping:
                return
            dims, neutral = self._dims_locked()
            mark = time.perf_counter()
            checkpoint = self._make_checkpoint_locked()
            self._timings.setdefault("checkpoint_seconds", deque(maxlen=1024)).append(
                time.perf_counter() - mark
            )
            started = time.perf_counter()
            plan = self.director.next_phrase(dims, neutral=neutral)
            director_seconds = time.perf_counter() - started
            profile = GENRES[plan.genre]
            state = self._genre_state
            if state is None or state.profile.name != plan.genre:
                self._previous_motif = None
                self._previous_degrees = ()
            assert self.director.identity is not None
            programs = dict(self.director.identity.programs)
            self._genre_state = _GenreState(
                profile, plan.key, plan.meter, plan.pulse_bpm, plan.quarter_bpm, programs
            )
            start_step = self._planned_until_step
            index = self._phrase_index
            inputs = dict(
                genre=profile,
                key=plan.key,
                meter=plan.meter,
                quarter_bpm=plan.quarter_bpm,
                measures=plan.measures,
                dims=plan.dims,
                neutral=False,  # explicit structural dimensions (telemetry blended in)
                programs=programs,
                rng=self._rng,
                humanize_seed=self.seed * 1_000_003 + index,
                phrase_index=index,
                previous_degrees=self._previous_degrees,
                previous_motif=self._previous_motif,
                previous_melody_pitch=self._previous_melody_pitch,
                previous_bass_pitch=self._previous_bass_pitch,
                previous_role_count=self._previous_role_count,
                maximum_polyphony=self.genre_config.maximum_polyphony,
                directive=plan.directive,
                engine=self._genre_engine(profile.name),
                ensemble=self._ensemble_locked(profile),
            )
        phrase = plan_genre_phrase(**inputs)
        with self._condition:
            if self._stopping:
                return
            tension = self.director.observe(plan, phrase)
            decision = GenreDecision(
                plan.genre,
                False,
                self.selector.mode,
                (),
                ("decisão estrutural do diretor de longo prazo",),
            )
            planned = _PlannedPhrase(index, start_step, phrase, decision)
            self._append_locked(planned)
            self._timings.setdefault("director_seconds", deque(maxlen=1024)).append(
                director_seconds
            )
            self._phrase_plans.append((index, {**plan.info, "local_tension": tension}))
            self._checkpoint = {**checkpoint, "phrase_start": start_step}
            self.director.confirm_transition(plan.genre)
            rest_bars = plan.directive.rest_bars_after
            if rest_bars:
                steps = rest_bars * plan.meter.bar_ticks // DISPATCH_STEP_TICKS
                quarter = phrase.tempo_curve[-1] if phrase.tempo_curve else phrase.quarter_bpm
                rest_start = self._planned_until_step
                self._rests.append(_Rest(rest_start, steps, quarter))
                if self.longform_config.transition == "bridge":
                    self._add_bridge_locked(phrase, index, rest_start, steps)
                self._planned_until_step += steps
                self._totals["rest_steps"] += steps
                self._checkpoint = None  # never retract across a composition boundary

    def _add_bridge_locked(self, phrase: Any, index: int, start_step: int, steps: int) -> None:
        """Musical link across the rest between compositions.

        The pad (or harmony) holds the root and fifth of the final chord softly
        and ends one step before the next composition begins, so the next
        piece's program changes never cut a sounding note. No crossfade between
        two audio paths is claimed: it is one sustained MIDI dyad.
        """
        profile = GENRES[phrase.genre]
        spec = profile.role("pad") or profile.role("harmony")
        if spec is None or spec.percussion or steps < 2 or not phrase.slots:
            self._totals["bridges_skipped"] += 1
            return
        chord = phrase.slots[-1].chord
        low, high = spec.register
        root = low + ((chord.root_pc - low) % 12)
        if root + 7 > high:
            root -= 12
        program = phrase.programs.get(spec.role)
        duration_beats = (steps - 1) * DISPATCH_STEP_TICKS / TICKS_PER_QUARTER
        start_beat = start_step * DISPATCH_STEP_TICKS / TICKS_PER_QUARTER
        volume, pan = ROLE_MIX.get(spec.role, (90, 64))
        for offset, pitch in enumerate((root, root + 7)):
            if not 0 <= pitch <= 127:
                continue
            event = MusicalEvent(
                f"bridge{index}-{offset}",
                spec.instrument,
                pitch,
                38,
                start_beat,
                duration_beats,
                channel=spec.channel,
                role=spec.function,
                program_index_0_based=program,
                articulation="sustain",
                channel_volume=volume,
                channel_pan=pan,
                channel_expression=70,
            )
            self._events_by_step.setdefault(start_step, []).append(event)
        self._totals["bridges"] += 1

    def _make_checkpoint_locked(self) -> dict[str, Any]:
        return {
            "director": self.director.checkpoint(),
            "rng": self._rng.getstate(),
            "previous": (
                self._previous_degrees,
                self._previous_motif,
                self._previous_melody_pitch,
                self._previous_bass_pitch,
                self._previous_role_count,
            ),
            "phrase_index": self._phrase_index,
            "planned_until": self._planned_until_step,
            "genre_state": self._genre_state,
            "totals": copy.copy(self._totals),
            "role_notes": copy.copy(self._role_notes),
            "recent_melody": tuple(self._recent_melody),
            "recent_chords": tuple(self._recent_chords),
        }

    def _retract_unstarted_locked(self) -> bool:
        """Drop the last planned phrase if none of its steps has been dispatched.

        Its events are still in the engine (never handed to the scheduler), so
        removing them cannot lose delivered notes or create stuck notes.
        """
        checkpoint = self._checkpoint
        if checkpoint is None or not self._phrases:
            return False
        last = self._phrases[-1]
        if last.start_step != checkpoint["phrase_start"] or last.start_step <= self._cursor_step:
            return False
        for step in range(last.start_step, last.end_step):
            self._events_by_step.pop(step, None)
        self._phrases.pop()
        if self._phrase_plans and self._phrase_plans[-1][0] == last.index:
            self._phrase_plans.pop()
        self.director.restore(checkpoint["director"])
        self._rng.setstate(checkpoint["rng"])
        (
            self._previous_degrees,
            self._previous_motif,
            self._previous_melody_pitch,
            self._previous_bass_pitch,
            self._previous_role_count,
        ) = checkpoint["previous"]
        self._phrase_index = checkpoint["phrase_index"]
        self._planned_until_step = checkpoint["planned_until"]
        self._genre_state = checkpoint["genre_state"]
        self._totals = checkpoint["totals"]
        self._role_notes = checkpoint["role_notes"]
        self._recent_melody = deque(checkpoint["recent_melody"], maxlen=128)
        self._recent_chords = deque(checkpoint["recent_chords"], maxlen=32)
        self._checkpoint = None
        self._retractions += 1
        self._totals["retracted_phrases"] += 1
        return True

    # ------------------------------------------------------------------ controls

    def set_genre_mode(
        self, mode: str, *, genre: str | None = None, allowed: tuple[str, ...] = ()
    ) -> dict[str, Any]:
        with self._condition:
            if mode == "manual":
                if genre is None:
                    raise ValueError("Modo manual exige um gênero.")
                name = get_genre(genre).name  # validates before touching planned material
                retracted = self._retract_unstarted_locked()
                transition = self.director.request_genre(name)
                self._condition.notify_all()
                return {
                    "mode": self.selector.mode,
                    "genre": self.selector.current,
                    "allowed": list(self.selector.allowed),
                    "applies_from_step": self._planned_until_step,
                    "retracted_unstarted_phrase": retracted,
                    "transition": transition,
                }
            if mode == "auto":
                self.selector.set_auto(allowed)
                return {
                    "mode": self.selector.mode,
                    "genre": self.selector.current,
                    "allowed": list(self.selector.allowed),
                    "applies_from_step": self._planned_until_step,
                    "note": "trocas automáticas só ocorrem em fronteiras de seção",
                }
            raise ValueError("Modo deve ser manual ou auto.")

    SETTING_SCOPES = {
        "form": "próxima composição",
        "target_minutes": "próxima composição",
        "section_min_phrases": "próxima composição",
        "section_max_phrases": "próxima composição",
        "seed": "próxima composição",
        "allow_modulation": "próxima composição (trajetória tonal) e próxima seção",
        "allow_meter_change": "próxima seção",
        "allow_genre_change": "próxima fronteira de seção",
        "maximum_roles": "próxima frase ainda não planejada",
        "continuous": "fim da composição atual",
        "new_compositions": "fim da composição atual",
        "rest_bars": "próxima conclusão",
    }

    def get_longform_settings(self) -> dict[str, Any]:
        settings = self.director.settings
        return {
            "form": settings.form,
            "target_minutes": settings.target_minutes,
            "section_min_phrases": settings.section_phrase_bounds[0],
            "section_max_phrases": settings.section_phrase_bounds[1],
            "seed": self.director.base_seed,
            "allow_modulation": settings.allow_modulation,
            "allow_meter_change": settings.allow_meter_change,
            "allow_genre_change": settings.allow_genre_change,
            "maximum_roles": settings.maximum_roles,
            "continuous": settings.continuous,
            "new_compositions": settings.new_compositions,
            "rest_bars": settings.rest_bars,
            "scopes": dict(self.SETTING_SCOPES),
            "persistent": False,
        }

    def update_longform_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Validated runtime changes; never touches planned or dispatched material."""
        unknown = set(changes) - set(self.SETTING_SCOPES)
        if unknown:
            raise ValueError("Campos desconhecidos: " + ", ".join(sorted(unknown)))
        with self._condition:
            current = self.get_longform_settings()
            merged = {k: current[k] for k in self.SETTING_SCOPES} | dict(changes)
            validated = LongFormConfig(
                enabled=True,
                form=merged["form"],
                target_minutes=merged["target_minutes"],
                section_min_phrases=merged["section_min_phrases"],
                section_max_phrases=merged["section_max_phrases"],
                allow_modulation=merged["allow_modulation"],
                allow_meter_change=merged["allow_meter_change"],
                allow_genre_change=merged["allow_genre_change"],
                maximum_roles=merged["maximum_roles"],
                seed=merged["seed"],
                continuous=merged["continuous"],
                new_compositions=merged["new_compositions"],
                rest_bars=merged["rest_bars"],
                theme_capacity=self.director.settings.theme_capacity,
            )
            self.director.settings = settings_from_config(validated)
            if "seed" in changes and validated.seed is not None:
                self.director.base_seed = validated.seed
            self.director._decide(
                "settings", "configuração alterada: " + ", ".join(sorted(changes))
            )
            return {
                "applied": sorted(changes),
                "applies_from": {name: self.SETTING_SCOPES[name] for name in changes},
                "settings": self.get_longform_settings(),
            }

    def cancel_genre_transition(self) -> dict[str, Any]:
        """Cancel a requested/planned transition that has not become effective yet."""
        with self._condition:
            transition = self.director.transition
            if transition is None or transition.status not in {"planned", "preparing"}:
                return {"cancelled": False, "reason": "nenhuma transição cancelável"}
            retracted = self._retract_unstarted_locked()
            transition = self.director.transition or transition
            if transition.status not in {"planned", "preparing"}:
                return {"cancelled": False, "reason": "a transição já foi efetivada"}
            self.selector.set_manual(transition.source)
            transition.status = "cancelled"
            transition.history.append("cancelada pelo usuário antes de se tornar efetiva")
            self.director.transitions.append(transition.summary())
            self.director.transition = None
            self._condition.notify_all()
            return {
                "cancelled": True,
                "genre": transition.source,
                "retracted_unstarted_phrase": retracted,
            }

    def request_new_composition(self) -> dict[str, Any]:
        """Validation control: conclude at the next phrase boundary and start anew."""
        with self._condition:
            retracted = self._retract_unstarted_locked()
            director = self.director
            if director.identity is not None and director.state != "CONCLUDED":
                director.state = "CONCLUDED"
                director.compositions_completed += 1
                director.metrics["compositions_interrupted"] += 1
                director._decide("composition_end", "nova composição solicitada pela API")
            self._condition.notify_all()
            return {
                "retracted_unstarted_phrase": retracted,
                "applies_from_step": self._planned_until_step,
            }

    # ------------------------------------------------------------------ snapshots

    def get_longform_snapshot(self) -> dict[str, Any]:
        with self._condition:
            result = self.director.snapshot()
            planned = self._phrase_for_step_locked(max(0, self._cursor_step - 1))
            current = None
            if planned is not None:
                info = dict(self._phrase_plans_lookup(planned.index) or {})
                phrase = planned.phrase
                current = {
                    **info,
                    "genre": phrase.genre,
                    "key": f"{phrase.key.tonic.name} {phrase.key.mode_name}",
                    "meter": phrase.meter.label,
                    "grouping": phrase.meter.grouping_label,
                    "quarter_bpm": self.bpm,
                    "tempo_curve": list(phrase.tempo_curve),
                    "active_roles": list(phrase.formation.active_roles),
                    "cadence": phrase.harmony_info.get("cadence"),
                }
            in_rest = any(r.start_step <= self._cursor_step < r.end_step for r in self._rests)
            result["playing"] = current
            result["in_rest"] = in_rest
            result["engine"] = {
                "planned_phrases": len(self._phrases),
                "pending_events": sum(map(len, self._events_by_step.values())),
                "planning_gaps": self._planning_gaps,
                "failures": self._failures,
                "retracted_phrases": self._retractions,
                "planning": self._timing_summary_locked(),
                "director_planning": {
                    name: _summary(values) for name, values in self.director.timings.items()
                },
            }
            return result

    def _phrase_plans_lookup(self, index: int) -> dict[str, Any] | None:
        for number, info in reversed(self._phrase_plans):
            if number == index:
                return info
        return None

    def _recording_context_locked(self, planned) -> dict[str, Any]:
        context = super()._recording_context_locked(planned)
        info = self._phrase_plans_lookup(planned.index) or {}
        context.update(
            {
                "composition": info.get("composition_id"),
                "section": info.get("section_kind"),
                "form": info.get("form"),
                "modulation": info.get("modulation_stage"),
            }
        )
        return context

    def get_genre_snapshot(self) -> dict[str, Any]:
        result = super().get_genre_snapshot()
        result["longform"] = True
        return result


def _summary(values: deque[float]) -> dict[str, float]:
    ordered = sorted(values)
    if not ordered:
        return {}

    def pick(fraction: float) -> float:
        return ordered[min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))]

    return {
        "p50_ms": round(pick(0.5) * 1000, 3),
        "p95_ms": round(pick(0.95) * 1000, 3),
        "p99_ms": round(pick(0.99) * 1000, 3),
        "max_ms": round(ordered[-1] * 1000, 3),
        "samples": len(ordered),
    }
