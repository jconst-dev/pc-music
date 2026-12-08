"""Hierarchical long-form director: composition → section → phrase directives.

Structural decisions (identity, form, key regions, genre, formation, tension,
thematic development, meter, tempo, dynamics) live here. Local decisions
(notes, chords, rhythms, voicings, articulations) remain in the Phase 10
planner, which receives one :class:`PhraseDirective` per phrase.

The director runs only on the existing planner thread; it never touches the
audio callback. All of its memory is bounded and does not grow with session
length.
"""

from __future__ import annotations

import copy
import random
import time
from collections import Counter, deque
from dataclasses import dataclass, field, replace
from typing import Any

from hardware_pulse.music.genres.directive import PhraseDirective, ThemePlacement
from hardware_pulse.music.genres.lines import Motif
from hardware_pulse.music.genres.profiles import GENRES, GenreProfile
from hardware_pulse.music.genres.selection import GenreSelector
from hardware_pulse.music.genres.timing import Meter
from hardware_pulse.music.longform.forms import (
    FormKind,
    FormPlan,
    SectionKind,
    SectionPlan,
    choose_form,
    instantiate_form,
    shorten_section,
)
from hardware_pulse.music.longform.identity import CompositionIdentity
from hardware_pulse.music.longform.tension import (
    HorizonState,
    measure_local_tension,
    section_curve,
)
from hardware_pulse.music.longform.thematic_similarity import thematic_similarity
from hardware_pulse.music.longform.themes import (
    CELL_TRANSFORMS,
    ThemeMemory,
    generate_theme,
    period_tails,
    related_similarity,
    similarity,
    transform,
)
from hardware_pulse.music.longform.tonal import (
    ModulationPlan,
    key_label,
    plan_modulation,
    plan_trajectory,
)
from hardware_pulse.music.theory import KeyContext, Note

_TONICS = ("C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
_RUBATO_GENRES = {"classical", "ambient", "orchestral", "jazz"}
_TRANSFORM_FAMILIES = {
    "rhythmic": ("rhythmic_variation", "diminution", "augmentation"),
    "melodic": ("ornamentation", "melodic_variation", "extension"),
    "harmonic": ("melodic_variation",),
    "instrumental": ("melodic_variation",),
    "metric": ("metric_displacement", "rhythmic_variation"),
}
DEVELOPMENT_FLOOR = 0.3  # legacy related_similarity floor (kept for reports/comparison)
# Phase 12.1: development keeps a transformation only if the cell remains
# recognisable (thematic_similarity containment). Declared rule: the value that
# keeps >= 99 % of the generator's legitimate transformations on calibration
# seeds 1-4 (0.8625, rounded down); held-out seeds 101-104 keep 99.1 % and accept
# 19.8 % of independent same-genre themes, versus 94 % for related_similarity at
# the same retention (tools/phase12_1_similarity_eval.py).
DEVELOPMENT_CONTAINMENT_FLOOR = 0.86
RETURN_FLOOR = 0.7  # direct similarity floor for thematic returns
MAX_TEMPO_STEP = 0.02  # max relative BPM change per bar


@dataclass(frozen=True, slots=True)
class LongFormSettings:
    form: str = "auto"
    target_minutes: float = 6.0
    section_phrase_bounds: tuple[int, int] = (1, 6)
    allow_modulation: bool = True
    allow_meter_change: bool = True
    allow_genre_change: bool = True
    maximum_roles: int = 0
    continuous: bool = False
    new_compositions: bool = True
    rest_bars: int = 2
    theme_capacity: int = 12


@dataclass(slots=True)
class PhrasePlan:
    """Everything the engine needs to plan one phrase."""

    genre: str
    key: KeyContext
    meter: Meter
    pulse_bpm: int
    quarter_bpm: int
    measures: int
    dims: dict[str, float]
    directive: PhraseDirective
    info: dict[str, Any]
    intended_themes: tuple[tuple[str, Motif], ...] = ()


@dataclass(slots=True)
class GenreTransition:
    target: str
    requested_phrase: int
    source: str
    compatibility: dict[str, float]
    status: str = "requested"
    boundary_phrase: int | None = None
    effective_phrase: int | None = None
    confirmed_phrase: int | None = None
    needs_preparation: bool = False
    history: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "source": self.source,
            "status": self.status,
            "requested_phrase": self.requested_phrase,
            "boundary_phrase": self.boundary_phrase,
            "effective_phrase": self.effective_phrase,
            "confirmed_phrase": self.confirmed_phrase,
            "needs_preparation": self.needs_preparation,
            "compatibility": dict(self.compatibility),
            "history": list(self.history[-8:]),
        }


def genre_compatibility(
    source: GenreProfile, target: GenreProfile, key: KeyContext, meter: Meter, pulse: int
) -> dict[str, float]:
    modes = {KeyContext(key.tonic, mode).mode_name for mode, _ in target.modes}
    tonal = 1.0 if key.mode_name in modes else 0.5
    meters = {m.label for m, _ in target.meters}
    metric = 1.0 if meter.label in meters else 0.3
    low, high = target.tempo_range
    tempo = (
        1.0
        if low <= pulse <= high
        else max(0.0, 1.0 - min(abs(pulse - low), abs(pulse - high)) / 60)
    )
    roles_a = {role.role for role in source.roles}
    roles_b = {role.role for role in target.roles}
    instrumentation = len(roles_a & roles_b) / max(1, len(roles_a | roles_b))
    specs_a = {spec for specs in source.harmony.qualities.values() for spec in specs}
    specs_b = {spec for specs in target.harmony.qualities.values() for spec in specs}
    harmony = len(specs_a & specs_b) / max(1, len(specs_a | specs_b))
    dyn = 1.0 - abs(sum(source.dynamics) - sum(target.dynamics)) / 254
    total = (
        0.2 * tonal
        + 0.2 * metric
        + 0.2 * tempo
        + 0.15 * instrumentation
        + 0.15 * harmony
        + 0.1 * dyn
    )
    return {
        "tonal": round(tonal, 3),
        "metric": round(metric, 3),
        "tempo": round(tempo, 3),
        "instrumentation": round(instrumentation, 3),
        "harmonic_vocabulary": round(harmony, 3),
        "dynamics": round(dyn, 3),
        "total": round(total, 3),
    }


class LongFormDirector:
    def __init__(
        self,
        settings: LongFormSettings,
        selector: GenreSelector,
        *,
        seed: int,
        default_measures: int = 4,
        pinned_key: str | None = None,
        pinned_meter: Meter | None = None,
        pinned_pulse: int = 0,
    ) -> None:
        self.settings = settings
        self.selector = selector
        self.base_seed = seed
        self.default_measures = default_measures
        self.pinned_key = pinned_key
        self.pinned_meter = pinned_meter
        self.pinned_pulse = pinned_pulse
        self.memory = ThemeMemory(settings.theme_capacity)
        self.horizons = HorizonState()
        self.identity: CompositionIdentity | None = None
        self.rng = random.Random(seed)
        self.phrase_index = 0
        self.section_index = 0
        self.phrase_in_section = 0
        self.form: FormPlan | None = None
        self.state = "IDLE"
        self.compositions_started = 0
        self.compositions_completed = 0
        self.current_quarter_bpm: int | None = None
        self.current_meter: Meter | None = None
        self.current_key: KeyContext | None = None
        self.section_meter: Meter | None = None
        self.section_key: KeyContext | None = None
        self.pending_modulation: ModulationPlan | None = None
        self.modulation_stage: str | None = None
        # Timbre changes persist until the section ends (Phase 12.1.6).
        self.section_programs: dict[str, int] = {}
        self.intensity_offset = 0.0
        self.transition: GenreTransition | None = None
        self.transitions: deque[dict[str, Any]] = deque(maxlen=8)
        self.decisions: deque[dict[str, Any]] = deque(maxlen=24)
        self.limits_hit: Counter[str] = Counter()
        self.fallbacks: Counter[str] = Counter()
        self.metrics: Counter[str] = Counter()
        self.sections_log: deque[dict[str, Any]] = deque(maxlen=24)
        self.compositions_log: deque[dict[str, Any]] = deque(maxlen=8)
        self.tension_log: deque[dict[str, Any]] = deque(maxlen=64)
        self.similarity_log: deque[dict[str, Any]] = deque(maxlen=64)
        self.tempo_log: deque[int] = deque(maxlen=128)
        self.timings: dict[str, deque[float]] = {}
        self.recent_tonics: deque[int] = deque(maxlen=3)
        self.last_form: FormKind | None = None
        self.last_plan_info: dict[str, Any] = {}
        self.section_tension: list[float] = []
        self.composition_start_phrase = 0

    # ------------------------------------------------------------------ helpers

    def _time(self, name: str, started: float) -> None:
        self.timings.setdefault(name, deque(maxlen=512)).append(time.perf_counter() - started)

    def _decide(self, kind: str, detail: str, **extra: Any) -> None:
        self.decisions.append(
            {"phrase": self.phrase_index, "kind": kind, "detail": detail, **extra}
        )

    def checkpoint(self) -> dict[str, Any]:
        state = {k: v for k, v in self.__dict__.items() if k not in {"settings", "selector"}}
        return copy.deepcopy(state)

    def restore(self, state: dict[str, Any]) -> None:
        self.__dict__.update(copy.deepcopy(state))

    @property
    def profile(self) -> GenreProfile:
        assert self.identity is not None
        return GENRES[self.identity.genre]

    def _measures(self, profile: GenreProfile) -> int:
        options = profile.phrase_measures
        return self.default_measures if self.default_measures in options else options[0]

    def _quarter(self, meter: Meter, pulse: int) -> int:
        return max(30, min(300, round(meter.quarter_bpm(pulse))))

    # ------------------------------------------------------------------ identity

    def _new_composition(self, dims: dict[str, float], neutral: bool) -> None:
        started = time.perf_counter()
        index = self.compositions_started
        seed = (self.base_seed * 1_000_003 + index * 7919) & 0xFFFFFFFF
        self.rng = random.Random(seed)
        rng = self.rng
        if self.selector.mode == "auto" and self.settings.allow_genre_change:
            genre = self.selector.decide(dims, neutral=neutral).genre
        else:
            genre = self.selector.current
        if self.transition is not None and self.transition.status in {"requested", "planned"}:
            genre = self.transition.target
            self.transition.status = "effective"
            self.transition.effective_phrase = self.phrase_index
            self.transition.history.append("efetiva no início de nova composição")
        profile = GENRES[genre]
        modes, weights = zip(*profile.modes)
        mode = rng.choices(modes, weights=weights, k=1)[0]
        if self.pinned_key and index == 0:
            tonic = Note.parse(self.pinned_key)
        else:
            options = [
                name for name in _TONICS if Note.parse(name).pitch_class not in self.recent_tonics
            ]
            tonic = Note.parse(rng.choice(options))
        home = KeyContext(tonic, mode)
        self.recent_tonics.append(home.tonic.pitch_class)
        if self.pinned_meter is not None:
            meter = self.pinned_meter
        else:
            meters, meter_weights = zip(*profile.meters)
            meter = rng.choices(meters, weights=meter_weights, k=1)[0]
        low, high = profile.tempo_range
        energy = dims.get("energy", 0.5)
        pulse = self.pinned_pulse or round(low + (high - low) * (0.3 + 0.4 * energy))
        pulse = max(low, min(high, pulse)) if not self.pinned_pulse else pulse
        form_kind = choose_form(genre, rng, requested=self.settings.form, avoid=self.last_form)
        quarter = self._quarter(meter, pulse)
        bar_seconds = meter.bar_ticks / 960 * 60 / quarter
        measures = self._measures(profile)
        target_phrases = max(3, round(self.settings.target_minutes * 60 / (bar_seconds * measures)))
        form = instantiate_form(
            form_kind,
            rng,
            target_phrases=target_phrases,
            continuous=self.settings.continuous,
            section_phrase_bounds=self.settings.section_phrase_bounds,
        )
        regions = tuple(section.region for section in form.sections)
        trajectory = plan_trajectory(
            home, genre, regions, rng, allow_modulation=self.settings.allow_modulation
        )
        self.memory.archive_and_reset()
        density = 0.35 + 0.4 * dims.get("melodic_activity", 0.5)
        best: Motif | None = None
        novelty = 0.0
        for _attempt in range(4):
            candidate = generate_theme(
                profile, meter, rng, density=density, contour_bias=rng.choice((-1, 1)), label="A"
            )
            score = self.memory.novelty_against_archive(candidate)
            if best is None or score > novelty:
                best, novelty = candidate, score
            if score >= 0.25:
                break
        assert best is not None
        secondary: dict[str, Motif] = {}
        for label in ("B", "C"):
            for _attempt in range(4):
                candidate = generate_theme(
                    profile,
                    meter,
                    rng,
                    density=max(0.1, min(0.95, 1.0 - density + rng.uniform(-0.1, 0.1))),
                    contour_bias=-1 if best.intervals and best.intervals[0] > 0 else 1,
                    label=label,
                )
                if similarity(best, candidate) < 0.6:
                    break
            secondary[label] = candidate
        self.memory.add("A", "primary", best, phrase_index=self.phrase_index, importance=2.0)
        for label, motif in secondary.items():
            self.memory.add(
                label, "secondary", motif, phrase_index=self.phrase_index, importance=1.4
            )
        programs = {
            role.role: rng.choice(role.programs[: min(2, len(role.programs))])
            for role in profile.roles
            if not role.percussion
        }
        prefs = list(CELL_TRANSFORMS)
        rng.shuffle(prefs)
        preferences = tuple((name, round(1.0 - i * 0.08, 2)) for i, name in enumerate(prefs))
        self.identity = CompositionIdentity(
            composition_id=f"c{index + 1:04d}-{seed & 0xFFFF:04x}",
            index=index,
            seed=seed,
            genre=genre,
            home_key=home,
            current_key=home,
            meter=meter,
            home_meter=meter,
            pulse_bpm=pulse,
            form=form,
            trajectory=trajectory,
            main_theme=best,
            secondary_themes=secondary,
            swing=profile.rhythm.swing != 0.5,
            syncopation=profile.rhythm.syncopation,
            density=density,
            complexity=0.35 + 0.3 * dims.get("harmonic_complexity", 0.5),
            formation=profile.formation,
            dynamic_profile=profile.dynamics,
            tension_contour=tuple(s.goals.tension for s in form.sections),
            development_preferences=preferences,
            programs=programs,
            novelty=novelty,
        )
        self.form = form
        self.last_form = form_kind
        self.section_index = 0
        self.phrase_in_section = 0
        self.composition_start_phrase = self.phrase_index
        self.compositions_started += 1
        self.state = "STARTING"
        self.current_key = home
        self.current_meter = meter
        self.section_key = home
        self.section_meter = meter
        self.pending_modulation = None
        self.modulation_stage = None
        self.intensity_offset = 0.0
        self.horizons.rebase()
        if self.current_quarter_bpm is None:
            self.current_quarter_bpm = quarter
        self.section_tension = []
        self._decide(
            "composition",
            f"nova composição {self.identity.composition_id}: "
            f"{genre}, {key_label(home)}, {meter.label}, forma {form_kind.value}, "
            f"{len(form.sections)} seções, ~{form.total_phrases} frases",
        )
        self._time("structural_planning_seconds", started)

    # ------------------------------------------------------------------ sections

    @property
    def section(self) -> SectionPlan:
        assert self.form is not None
        return self.form.sections[self.section_index]

    def _enter_section(self) -> None:
        """Section-boundary decisions: key region, meter, genre."""
        started = time.perf_counter()
        identity = self.identity
        assert identity is not None and self.form is not None
        section = self.section
        rng = self.rng
        target_key = identity.trajectory.key_for(section.region)
        if section.kind in {SectionKind.RECAPITULATION, SectionKind.RESOLUTION, SectionKind.CODA}:
            target_key = identity.home_key
        if not section.goals.can_modulate and section.region != "home":
            target_key = self.section_key or identity.home_key
        previous_key = self.section_key or identity.home_key
        if target_key != previous_key:
            relation = identity.trajectory.relations.get(section.region, "return")
            self.pending_modulation = plan_modulation(
                previous_key, target_key, relation, identity.genre, rng
            )
            self.modulation_stage = "transition"
            self.metrics[f"modulation_{self.pending_modulation.kind}"] += 1
            self.metrics[f"modulation_strategy_{self.pending_modulation.strategy}"] += 1
            self._decide(
                "modulation",
                f"{key_label(previous_key)} → {key_label(target_key)} "
                f"({relation}, {self.pending_modulation.strategy})",
            )
        self.section_key = target_key
        identity.current_key = target_key
        meter = self.section_meter or identity.meter
        if section.kind in {SectionKind.RECAPITULATION, SectionKind.RESOLUTION, SectionKind.CODA}:
            meter = identity.home_meter
        elif (
            self.settings.allow_meter_change
            and self.pinned_meter is None
            and section.goals.can_change_meter
            and len(self.profile.meters) > 1
            and rng.random() < (0.6 if section.variation_family == "metric" else 0.3)
        ):
            others = [
                (m, w)
                for m, w in self.profile.meters
                if m.label != meter.label or m.grouping != meter.grouping
            ]
            if others:
                meters, weights = zip(*others)
                meter = rng.choices(meters, weights=weights, k=1)[0]
        if meter != (self.section_meter or identity.meter):
            self.metrics["meter_changes"] += 1
            self._decide(
                "meter",
                f"{(self.section_meter or identity.meter).label} → "
                f"{meter.label} ({meter.grouping_label}); pulso preservado "
                f"({identity.pulse_bpm} por {meter.tempo_unit_label})",
            )
        self.section_meter = meter
        identity.meter = meter
        self.section_tension = []
        identity.remember(
            {
                "phrase": self.phrase_index,
                "section": section.label,
                "key": key_label(target_key),
                "meter": meter.label,
            }
        )
        self._time("section_planning_seconds", started)

    def _close_section(self) -> None:
        section = self.section
        values = self.section_tension or [0.0]
        self.sections_log.append(
            {
                "composition": self.identity.composition_id if self.identity else None,
                "section": section.label,
                "kind": section.kind.value,
                "theme": section.theme,
                "phrases": self.phrase_in_section,
                "planned_phrases": section.phrases,
                "key": key_label(self.section_key) if self.section_key else None,
                "meter": self.section_meter.label if self.section_meter else None,
                "local_tension_mean": round(sum(values) / len(values), 3),
                "structural_tension": list(section.goals.tension),
            }
        )
        self.metrics["sections_completed"] += 1
        self.metrics[f"section_{section.kind.value}"] += 1

    def _extend_continuous(self) -> None:
        """Continuous mode: append a new development cycle instead of concluding."""
        assert self.form is not None and self.identity is not None
        rng = self.rng
        label = rng.choice(("B", "C"))
        extra = instantiate_form(
            FormKind.CYCLIC,
            rng,
            target_phrases=6,
            continuous=True,
            section_phrase_bounds=self.settings.section_phrase_bounds,
        )
        base = len(self.form.sections)
        sections = tuple(
            replace(s, index=base + i, theme=label if s.theme == "B" else s.theme)
            for i, s in enumerate(extra.sections)
        )
        # Keep the form bounded: only the active tail is retained.
        kept = self.form.sections[self.section_index :]
        reindexed = tuple(replace(s, index=i) for i, s in enumerate(kept + sections))
        self.form = FormPlan(self.form.kind, reindexed, True)
        self.identity.form = self.form
        self.section_index = 0
        self.metrics["continuous_extensions"] += 1
        self._decide("continuous", f"composição contínua: novo ciclo com tema {label}")

    # ------------------------------------------------------------------ genre transitions

    def request_genre(self, genre: str) -> dict[str, Any]:
        profile = GENRES[genre]
        if self.identity is None or genre == self.identity.genre:
            self.selector.set_manual(genre)
            return {"status": "noop" if self.identity else "applies_on_start"}
        quarter = self.current_quarter_bpm or 90
        compat = genre_compatibility(
            self.profile,
            profile,
            self.identity.current_key,
            self.identity.meter,
            round(self.identity.meter.pulse_bpm(quarter)),
        )
        self.selector.set_manual(genre)
        transition = GenreTransition(genre, self.phrase_index, self.identity.genre, compat)
        transition.needs_preparation = compat["total"] < 0.6
        transition.status = "planned"
        transition.boundary_phrase = self.phrase_index + (1 if transition.needs_preparation else 0)
        transition.history.append(
            "compatível: troca na próxima fronteira de frase"
            if not transition.needs_preparation
            else "baixa compatibilidade: uma frase de preparação (decrescendo e cadência)"
        )
        self.transition = transition
        self._decide(
            "genre_request", f"{self.identity.genre} → {genre}", compatibility=compat["total"]
        )
        return transition.summary()

    def _apply_genre_change(self, genre: str, reason: str) -> None:
        identity = self.identity
        assert identity is not None
        old = identity.genre
        profile = GENRES[genre]
        modes = [
            KeyContext(identity.current_key.tonic, mode).mode_name for mode, _ in profile.modes
        ]
        mode = (
            identity.current_key.mode_name if identity.current_key.mode_name in modes else modes[0]
        )
        identity.current_key = KeyContext(identity.current_key.tonic, mode)
        identity.home_key = KeyContext(identity.home_key.tonic, mode)
        identity.trajectory = plan_trajectory(
            identity.home_key,
            genre,
            tuple(s.region for s in identity.form.sections),
            self.rng,
            allow_modulation=self.settings.allow_modulation,
        )
        self.section_key = identity.current_key
        meters = [m for m, _ in profile.meters]
        if identity.meter not in meters and self.pinned_meter is None:
            identity.meter = meters[0]
            identity.home_meter = meters[0]
            self.section_meter = meters[0]
        low, high = profile.tempo_range
        identity.pulse_bpm = max(low, min(high, identity.pulse_bpm))
        identity.genre = genre
        identity.programs = {
            role.role: self.rng.choice(role.programs[: min(2, len(role.programs))])
            for role in profile.roles
            if not role.percussion
        }
        identity.swing = profile.rhythm.swing != 0.5
        self.metrics["genre_changes"] += 1
        identity.remember(
            {"phrase": self.phrase_index, "genre": f"{old}→{genre}", "reason": reason}
        )
        self._decide("genre_change", f"{old} → {genre}: {reason}")

    # ------------------------------------------------------------------ planning

    def next_phrase(self, dims: dict[str, float], *, neutral: bool) -> PhrasePlan:
        started = time.perf_counter()
        telemetry = self.horizons.update(dims, neutral=neutral, phrase_index=self.phrase_index)
        if neutral:
            self.fallbacks["telemetry_unavailable"] += 1
        if self.identity is None or self.state == "CONCLUDED":
            if self.state == "CONCLUDED" and not self.settings.new_compositions:
                self.settings = replace(self.settings, continuous=True)
                self.fallbacks["new_compositions_disabled_continuing"] += 1
            self._new_composition(dims, neutral)
            self._enter_section()
        identity = self.identity
        assert identity is not None and self.form is not None
        info_events: list[str] = []
        # Genre transitions requested through the API.
        transition = self.transition
        preparing = False
        if transition is not None and transition.status == "planned":
            if transition.needs_preparation and self.phrase_index < (
                transition.boundary_phrase or 0
            ):
                preparing = True
                transition.history.append(f"preparação na frase {self.phrase_index}")
                transition.status = "preparing"
            else:
                self._apply_genre_change(transition.target, "pedido explícito")
                transition.status = "effective"
                transition.effective_phrase = self.phrase_index
        elif transition is not None and transition.status == "preparing":
            self._apply_genre_change(transition.target, "após preparação")
            transition.status = "effective"
            transition.effective_phrase = self.phrase_index
        # Section bookkeeping.
        if self.phrase_in_section >= self.section.phrases:
            self._close_section()
            self.section_index += 1
            self.phrase_in_section = 0
            if self.section_index >= len(self.form.sections):
                if self.settings.continuous:
                    self._extend_continuous()
                else:  # pragma: no cover - concluded compositions restart above
                    self.section_index = len(self.form.sections) - 1
            self._enter_section()
        section = self.section
        goals = section.goals
        is_first = self.phrase_in_section == 0
        is_last = self.phrase_in_section == section.phrases - 1
        is_final_section = self.section_index == len(self.form.sections) - 1
        # Structural telemetry may close a section early — never inside a cadence,
        # a modulation transition or the final section.
        if (
            telemetry["level"] == "structural"
            and not is_last
            and not is_first
            and not is_final_section
            and self.modulation_stage is None
        ):
            self.form = FormPlan(
                self.form.kind,
                tuple(
                    shorten_section(s, self.phrase_in_section) if s.index == section.index else s
                    for s in self.form.sections
                ),
                self.form.continuous,
            )
            identity.form = self.form
            section = self.section
            is_last = True
            self.horizons.rebase()
            self.metrics["structural_adaptations"] += 1
            self._decide(
                "adaptive_structural",
                f"mudança persistente confirmada (Δ {telemetry['shift']:.2f}): "
                f"seção {section.label} conclui nesta frase",
            )
        elif telemetry["level"] == "persistent":
            direction = (
                1
                if self.horizons.persistent.get("energy", 0.5)
                > self.horizons.baseline.get("energy", 0.5)
                else -1
            )
            new_offset = max(-0.15, min(0.15, self.intensity_offset + 0.05 * direction))
            if new_offset != self.intensity_offset:
                self.intensity_offset = new_offset
                self.metrics["persistent_adaptations"] += 1
                self._decide("adaptive_section", f"intensidade da seção {new_offset:+.2f}")
        # Auto genre change only at a section boundary (structural decision).
        if (
            is_last
            and not is_final_section
            and self.selector.mode == "auto"
            and self.settings.allow_genre_change
            and transition is None
            and not neutral
        ):
            decision = self.selector.decide(dict(self.horizons.persistent), neutral=False)
            if decision.changed:
                self.transition = GenreTransition(
                    decision.genre,
                    self.phrase_index,
                    identity.genre,
                    genre_compatibility(
                        self.profile,
                        GENRES[decision.genre],
                        identity.current_key,
                        identity.meter,
                        identity.pulse_bpm,
                    ),
                    status="planned",
                    boundary_phrase=self.phrase_index + 1,
                )
                self.transition.history.append("decisão automática em fronteira de seção")
                preparing = True
                info_events.append("genre_transition_prepared")
        profile = self.profile
        measures = self._measures(profile)
        meter = self.section_meter or identity.meter
        key = self.section_key or identity.current_key
        span = max(1, section.phrases)
        position0 = self.phrase_in_section / span
        position1 = (self.phrase_in_section + 1) / span
        structural = section_curve(*goals.tension, (position0 + position1) / 2)
        structural = max(0.0, min(1.0, structural + self.intensity_offset))
        tel = dict(self.horizons.intermediate) if not neutral else {}
        weight = 0.35 if tel else 0.0

        def blend(name: str, target: float) -> float:
            if name in tel:
                return max(0.0, min(1.0, (1 - weight) * target + weight * tel[name]))
            return max(0.0, min(1.0, target))

        dyn0 = section_curve(*goals.dynamics, position0)
        dyn1 = section_curve(*goals.dynamics, position1)
        dims_out = {
            "tension": blend("tension", structural),
            "energy": blend("energy", 0.25 + 0.6 * structural),
            "dynamics": blend("dynamics", (dyn0 + dyn1) / 2),
            "texture_density": blend("texture_density", section_curve(*goals.formation, position1)),
            "melodic_activity": blend(
                "melodic_activity", 0.3 + 0.5 * goals.density + 0.15 * structural
            ),
            "syncopation": blend("syncopation", identity.syncopation * 0.6 + 0.4 * goals.density),
            "harmonic_complexity": max(
                0.0,
                min(1.0, identity.complexity + goals.complexity_offset + 0.2 * (structural - 0.5)),
            ),
            "stability": max(0.0, min(1.0, 1.0 - structural)),
            "novelty": 0.5,
        }
        # Cadence and harmonic goals.
        cadence: str | None = None
        start_degree: int | None = None
        entry_chord: tuple[int, str, str] | None = None
        labels: list[str] = [section.kind.value]
        if self.modulation_stage == "transition" and self.pending_modulation is not None:
            start_degree = self.pending_modulation.start_degree
            entry_chord = self.pending_modulation.entry_chord
            cadence = "authentic"
            labels.append(f"modulation:{self.pending_modulation.strategy}")
            self.modulation_stage = "confirmation"
        elif self.modulation_stage == "confirmation":
            cadence = "authentic"
            labels.append("modulation:confirmation")
            self.metrics["modulations_confirmed"] += 1
            self.modulation_stage = None
            self.pending_modulation = None
        if is_last and cadence is None:
            cadence = goals.end_cadence
            following = self.form.sections[self.section_index + 1] if not is_final_section else None
            if (
                following is not None
                and following.region != section.region
                and following.goals.can_modulate
            ):
                cadence = "half"  # dominant preparation of the next region
        if preparing:
            cadence = "authentic"
            labels.append("genre_transition:preparation")
        if is_last and is_final_section and not self.settings.continuous:
            cadence = "authentic" if goals.end_cadence != "plagal" else "plagal"
        # Themes.
        placements, intended = self._themes_for(section, measures, is_first)
        # Formation bounds and orchestral emphasis.
        low, _pref, high = profile.formation
        f0, f1 = goals.formation
        bounds = (low + round(f0 * (high - low)), max(low, low + round(f1 * (high - low))))
        if preparing:
            bounds = (low, max(low, bounds[0] + 1))
        if self.settings.maximum_roles:
            cap = max(1, self.settings.maximum_roles)
            if bounds[1] > cap:
                self.limits_hit["maximum_roles"] += 1
            bounds = (min(bounds[0], cap), min(bounds[1], cap))
        preferred: tuple[str, ...] = ()
        if is_first:
            self.section_programs = {}
        overrides: dict[str, int] = self.section_programs
        if is_first and section.kind in {
            SectionKind.RECAPITULATION,
            SectionKind.VARIATION,
            SectionKind.CONTRAST,
        }:
            melody_role = profile.role("melody")
            if (
                melody_role
                and len(melody_role.programs) > 1
                and (
                    section.kind is not SectionKind.VARIATION
                    or section.variation_family == "instrumental"
                )
            ):
                current = identity.programs.get("melody")
                alternatives = [p for p in melody_role.programs if p != current]
                if alternatives:
                    overrides["melody"] = self.rng.choice(alternatives)
                    labels.append("timbre_change:melody")
                    self.metrics["timbre_changes"] += 1
        elif (
            not is_first
            and section.kind
            in {
                SectionKind.DEVELOPMENT,
                SectionKind.CLIMAX,
                SectionKind.VARIATION,
                SectionKind.CONTRAST,
            }
            and self.rng.random() < 0.3
        ):
            # Mid-section orchestration change of an accompanying role, at a
            # phrase boundary (program select happens before that role's next
            # note; notes of the previous phrase have already ended).
            candidates = [
                spec
                for spec in profile.roles
                if spec.role not in {"melody", "drums"}
                and spec.role not in overrides
                and len(spec.programs) > 1
            ]
            if candidates:
                spec = self.rng.choice(candidates)
                current = identity.programs.get(spec.role)
                alternatives = [p for p in spec.programs if p != current]
                if alternatives:
                    overrides[spec.role] = self.rng.choice(alternatives)
                    labels.append(f"timbre_change_mid_section:{spec.role}")
                    self.metrics["timbre_changes_mid_section"] += 1
        if section.kind is SectionKind.CONTRAST:
            preferred = tuple(r for r in ("counter", "arpeggio") if profile.role(r))[:1]
        elif section.kind in {SectionKind.DEVELOPMENT, SectionKind.CLIMAX}:
            preferred = tuple(r for r in ("counter",) if profile.role(r))
        # Pedal and counterpoint.
        pedal = key.tonic.pitch_class if goals.pedal and profile.role("bass") else None
        counter_mode = goals.counter_mode
        if counter_mode == "thematic" and len(placements) < 2:
            counter_mode = None
        canon_degrees = -7
        if (
            counter_mode == "imitation"
            and identity.genre in {"classical", "orchestral"}
            and self.rng.random() < 0.4
        ):
            counter_mode = "canon"
            canon_degrees = self.rng.choice((-7, -4))  # at the octave or the fifth below
            labels.append(f"counterpoint:canon_{'octave' if canon_degrees == -7 else 'fifth'}")
            self.metrics["canon_requests"] += 1
        # Swing contrast (binary subdivision only; meaningful only for swing genres).
        swing = True
        if section.kind is SectionKind.CONTRAST and identity.swing and self.rng.random() < 0.4:
            swing = False
            labels.append("rhythm:straight_contrast")
        # Dynamics: velocity (attack) and expression (sustain) curves.
        velocity_curve = (round(0.75 + 0.5 * dyn0, 3), round(0.75 + 0.5 * dyn1, 3))
        expression_curve = (round(70 + 50 * dyn0), round(70 + 50 * dyn1))
        if preparing:
            velocity_curve = (velocity_curve[0], max(0.5, velocity_curve[1] - 0.2))
        # Tempo curve (per bar, monotone ramp limited per bar).
        tempo_curve, pulse = self._tempo_curve(section, meter, measures, is_last, is_final_section)
        rest = 0
        if is_last and is_final_section and not self.settings.continuous:
            rest = max(goals.rest_bars_after, self.settings.rest_bars)
        elif is_last and goals.rest_bars_after:
            rest = 0  # internal sections breathe through the cadence, no gap
        directive = PhraseDirective(
            cadence=cadence,
            start_degree=start_degree,
            entry_chord=entry_chord,
            themes=placements,
            formation_bounds=bounds,
            preferred_roles=preferred,
            allow_solo=section.kind in {SectionKind.VARIATION, SectionKind.DEVELOPMENT},
            swing=swing,
            pedal_pc=pedal,
            counter_mode=counter_mode,
            canon_degrees=canon_degrees,
            velocity_curve=velocity_curve,
            expression_curve=expression_curve,
            program_overrides=dict(overrides),
            tempo_curve=tempo_curve,
            rest_bars_after=rest,
            labels=tuple(labels),
        )
        info = {
            "composition_id": identity.composition_id,
            "phrase_index": self.phrase_index,
            "section": section.label,
            "section_kind": section.kind.value,
            "section_index": section.index,
            "phrase_in_section": self.phrase_in_section,
            "section_phrases": section.phrases,
            "structural_tension": round(structural, 4),
            "telemetry_level": telemetry["level"],
            "telemetry_shift": telemetry["shift"],
            "telemetry_neutral": neutral,
            "cadence": cadence,
            "modulation": None
            if self.pending_modulation is None
            else self.pending_modulation.summary(),
            "modulation_stage": self.modulation_stage,
            "labels": list(labels),
            "events": info_events,
            "rest_bars_after": rest,
            "final": is_last and is_final_section and not self.settings.continuous,
        }
        plan = PhrasePlan(
            identity.genre,
            key,
            meter,
            pulse,
            tempo_curve[-1] if tempo_curve else self._quarter(meter, pulse),
            measures,
            dims_out,
            directive,
            info,
            intended,
        )
        # Advance cursors.
        self.phrase_index += 1
        self.phrase_in_section += 1
        self.state = "DEVELOPING"
        if info["final"]:
            self._close_section()
            self.state = "CONCLUDED"
            self.compositions_completed += 1
            self.compositions_log.append(
                {
                    **{
                        k: v
                        for k, v in identity.summary().items()
                        if k in {"composition_id", "genre", "home_key", "form", "seed"}
                    },
                    "phrases": self.phrase_index - self.composition_start_phrase,
                    "sections": len(self.form.sections),
                    "form_sections": [section.label for section in self.form.sections],
                }
            )
            self._decide(
                "composition_end",
                f"{identity.composition_id} concluída; pausa de {rest} compassos antes da próxima",
            )
        self.last_plan_info = info
        self._time("director_seconds", started)
        return plan

    def _tempo_curve(
        self,
        section: SectionPlan,
        meter: Meter,
        measures: int,
        is_last: bool,
        is_final_section: bool,
    ) -> tuple[tuple[int, ...], int]:
        identity = self.identity
        assert identity is not None
        profile = self.profile
        low, high = profile.tempo_range
        factor = section.goals.tempo_factor
        energy_bias = self.horizons.persistent.get("energy", 0.5) - 0.5
        target_pulse = identity.pulse_bpm * factor * (1 + 0.04 * energy_bias)
        if not self.pinned_pulse:
            target_pulse = max(low, min(high, target_pulse))
        target = self._quarter(meter, round(target_pulse))
        if is_last and is_final_section and not self.settings.continuous:
            target = max(30, round(target * 0.92))  # final ritardando
        current = self.current_quarter_bpm or target
        if self.current_meter is not None and self.current_meter != meter:
            # Pulse-preserving meter change: keep the beat-unit duration.
            pulse_now = self.current_meter.pulse_bpm(current)
            current = self._quarter(meter, round(pulse_now))
        curve = []
        value = float(current)
        for bar in range(measures):
            step = max(1.0, value * MAX_TEMPO_STEP)
            if abs(target - value) <= step:
                value = float(target)
            else:
                value += step if target > value else -step
            bpm = round(value)
            if (
                identity.genre in _RUBATO_GENRES
                and section.kind
                in {SectionKind.INTRODUCTION, SectionKind.RESOLUTION, SectionKind.CODA}
                and 0 < bar < measures - 1
            ):
                bpm += (1, -1)[bar % 2]  # limited rubato around the line
            curve.append(max(30, min(300, bpm)))
        if curve and abs(curve[-1] - current) >= 1:
            self.metrics["tempo_changes"] += 1
        self.current_quarter_bpm = curve[-1] if curve else current
        self.current_meter = meter
        self.tempo_log.extend(curve)
        return tuple(curve), round(target_pulse)

    def _themes_for(
        self, section: SectionPlan, measures: int, is_first: bool
    ) -> tuple[tuple[ThemePlacement, ...], tuple[tuple[str, Motif], ...]]:
        started = time.perf_counter()
        identity = self.identity
        assert identity is not None
        rng = self.rng
        mode = section.goals.theme_mode
        meter = self.section_meter or identity.meter
        entry = self.memory.get(section.theme) or self.memory.get("A")
        if entry is None or mode == "none":
            return (), ()
        source = entry.motif
        placements: list[ThemePlacement] = []
        intended: list[tuple[str, Motif]] = []
        position = self.phrase_in_section

        def add(bar: int, motif: Motif, label: str, **shifts: int) -> None:
            if bar < measures:
                placements.append(ThemePlacement(bar, motif, label, **shifts))
                intended.append((label, motif))

        def add_tail(bar: int, motif: Motif, label: str, ending: str) -> None:
            if bar < measures:
                placements.append(
                    ThemePlacement(bar, motif, label, continue_line=True, ending=ending)
                )
                intended.append((label, motif))

        if mode in {"state", "contrast"}:
            add(0, source, section.theme)
            if measures >= 4:
                antecedent, consequent = period_tails(source, meter)
                if position % 2 == 0:
                    # Four-bar period: cell + open tail | cell + closing tail.
                    add_tail(1, antecedent, f"{section.theme}.ant", "open")
                    add(2, source, section.theme)
                    add_tail(3, consequent, f"{section.theme}.cons", "close")
                    self.metrics["periods"] += 1
                else:
                    add(2, source, section.theme, degree_shift=rng.choice((-1, 1)))
                    self.metrics["sequences"] += 1
        elif mode == "return":
            motif = source
            shifts: dict[str, int] = {}
            if position >= 1:
                if rng.random() < 0.5:
                    shifts["octave_shift"] = rng.choice((-1, 1))
                    self.metrics["register_changes"] += 1
            add(0, motif, section.theme, **shifts)
            if measures >= 4 and position == 0:
                # The return restates the whole period, not just the cell.
                antecedent, consequent = period_tails(source, meter)
                add_tail(1, antecedent, f"{section.theme}.ant", "open")
                add(2, motif, section.theme)
                add_tail(3, consequent, f"{section.theme}.cons", "close")
                self.metrics["periods"] += 1
            self.metrics["theme_returns"] += 1
        elif mode == "fragment":
            fragment = transform(source, "fragmentation", meter, rng)
            add(0, fragment, section.theme)
            self.memory.add(
                f"{section.theme}'",
                "derived",
                fragment,
                phrase_index=self.phrase_index,
                source=entry.key,
                importance=0.6,
            )
        elif mode in {"develop", "vary"}:
            if mode == "vary" and section.variation_family:
                names = _TRANSFORM_FAMILIES[section.variation_family]
            else:
                names = tuple(name for name, _ in identity.development_preferences[:6])
            other = self.memory.get("B")
            chosen = None
            for name in rng.sample(names, k=len(names)):
                candidate = transform(
                    source, name, meter, rng, other=other.motif if other else None
                )
                score = thematic_similarity(source, candidate).containment
                changed = (
                    candidate.intervals != source.intervals or candidate.onsets != source.onsets
                )
                if changed and score >= DEVELOPMENT_CONTAINMENT_FLOOR:
                    chosen = candidate
                    break
                self.limits_hit["transformation_too_distant"] += 1
            if chosen is None:
                chosen = transform(source, "melodic_variation", meter, rng)
            if mode == "develop" and other is not None and rng.random() < 0.25:
                combined = transform(source, "combination", meter, rng, other=other.motif)
                if (
                    thematic_similarity(source, combined).containment
                    >= DEVELOPMENT_CONTAINMENT_FLOOR
                ):
                    chosen = Motif(combined.onsets, combined.intervals, "combination")
            self.metrics[f"transform_{chosen.transformation.split('+')[-1]}"] += 1
            self.memory.add(
                f"{section.theme}~",
                "derived",
                chosen,
                phrase_index=self.phrase_index,
                source=entry.key,
                importance=0.8,
            )
            add(0, chosen, section.theme)
            if mode == "develop" and measures >= 2:
                step = rng.choice((-1, 1, 2))
                add(1, chosen, section.theme, degree_shift=step)  # sequence
                self.metrics["sequences"] += 1
            elif section.variation_family == "harmonic":
                self.metrics["harmonic_variations"] += 1
        if section.goals.counter_mode == "thematic":
            partner = self.memory.get("A" if section.theme != "A" else "B")
            if partner is not None and measures >= 2:
                placements.append(ThemePlacement(1, partner.motif, partner.label))
                self.metrics["theme_combinations"] += 1
        self._time("thematic_development_seconds", started)
        return tuple(placements), tuple(intended)

    # ------------------------------------------------------------------ observation

    def observe(self, plan: PhrasePlan, phrase: Any) -> dict[str, Any]:
        """Record measured outcomes of a planned phrase (themes, tension, cadences)."""
        identity = self.identity
        modulating = plan.info.get("modulation_stage") is not None
        tension = measure_local_tension(phrase, modulating=modulating)
        self.section_tension.append(tension["total"])
        if len(self.section_tension) > 32:
            self.section_tension = self.section_tension[-32:]
        self.tension_log.append(
            {
                "phrase": plan.info["phrase_index"],
                "section": plan.info["section_kind"],
                "structural": plan.info["structural_tension"],
                "local": tension["total"],
            }
        )
        realized = phrase.melody_info.get("themes", []) if phrase.melody_info else []
        for (label, motif), result in zip(plan.intended_themes, realized):
            if not result.get("placed"):
                self.metrics["theme_not_placed"] += 1
                continue
            direct = similarity(motif, result["realized"])
            entry = self.memory.get(label.rstrip("'~")) if identity else None
            original = entry.motif if entry else motif
            to_origin, relation = related_similarity(original, result["realized"])
            thematic = thematic_similarity(original, result["realized"])
            self.similarity_log.append(
                {
                    "phrase": plan.info["phrase_index"],
                    "section": plan.info["section_kind"],
                    "theme": label,
                    "transformation": motif.transformation,
                    "realized_vs_intended": direct,
                    "realized_vs_theme": to_origin,
                    "relation": relation,
                    # Phase 12.1: alignment-based measure (observed, not a gate).
                    "thematic": thematic.as_dict(),
                }
            )
            if plan.info["section_kind"] in {"recapitulation", "resolution"}:
                self.metrics["returns_checked"] += 1
                if direct >= RETURN_FLOOR:
                    self.metrics["returns_recognizable"] += 1
            if entry is not None:
                slot = phrase.slots[0] if phrase.slots else None
                melody_role = GENRES[phrase.genre].role("melody")
                self.memory.record_use(
                    entry,
                    phrase_index=plan.info["phrase_index"],
                    section=plan.info["section_kind"],
                    transformation=motif.transformation,
                    chord=slot.chord.symbol if slot else None,
                    instrument=str(phrase.programs.get("melody")) if melody_role else None,
                    register=melody_role.register if melody_role else None,
                    realized=direct,
                )
        cadence = phrase.harmony_info.get("cadence")
        self.metrics[f"cadence_{cadence}"] += 1
        for item in phrase.reharmonization:
            device = item.get("device") if isinstance(item, dict) else None
            if device:
                self.metrics[f"local_device_{device}"] += 1
        return tension

    # ------------------------------------------------------------------ snapshot

    def snapshot(self) -> dict[str, Any]:
        identity = self.identity
        section = None
        progress = None
        if self.form is not None and identity is not None:
            current = self.form.sections[min(self.section_index, len(self.form.sections) - 1)]
            section = {
                "label": current.label,
                "kind": current.kind.value,
                "theme": current.theme,
                "region": current.region,
                "phrase": self.phrase_in_section,
                "phrases": current.phrases,
                "variation_family": current.variation_family,
                "goals": {
                    "harmonic": current.goals.harmonic_goal,
                    "melodic": current.goals.melodic_goal,
                    "rhythmic": current.goals.rhythmic_goal,
                    "instrumental": current.goals.instrumental_goal,
                    "tension": list(current.goals.tension),
                    "dynamics": list(current.goals.dynamics),
                    "end_cadence": current.goals.end_cadence,
                },
            }
            done = sum(s.phrases for s in self.form.sections[: self.section_index])
            progress = {
                "sections_done": self.section_index,
                "sections_total": len(self.form.sections),
                "phrases_done": done + self.phrase_in_section,
                "phrases_total": self.form.total_phrases,
                "fraction": round(
                    (done + self.phrase_in_section) / max(1, self.form.total_phrases), 3
                ),
            }
        tensions = list(self.tension_log)
        return {
            "state": self.state,
            "settings": {
                "form": self.settings.form,
                "target_minutes": self.settings.target_minutes,
                "section_phrase_bounds": list(self.settings.section_phrase_bounds),
                "allow_modulation": self.settings.allow_modulation,
                "allow_meter_change": self.settings.allow_meter_change,
                "allow_genre_change": self.settings.allow_genre_change,
                "maximum_roles": self.settings.maximum_roles,
                "continuous": self.settings.continuous,
                "new_compositions": self.settings.new_compositions,
                "rest_bars": self.settings.rest_bars,
            },
            "identity": None if identity is None else identity.summary(),
            "section": section,
            "progress": progress,
            "phrase_index": self.phrase_index,
            "last_phrase": self.last_plan_info,
            "modulation": None
            if self.pending_modulation is None
            else {**self.pending_modulation.summary(), "stage": self.modulation_stage},
            "tension": {
                "local": tensions[-1]["local"] if tensions else None,
                "structural": tensions[-1]["structural"] if tensions else None,
                "recent": tensions[-16:],
            },
            "themes": self.memory.snapshot(self.phrase_index),
            "thematic_similarity": list(self.similarity_log)[-16:],
            "transition": None if self.transition is None else self.transition.summary(),
            "recent_transitions": list(self.transitions),
            "telemetry_horizons": self.horizons.snapshot(),
            "adaptive_decisions": list(self.decisions)[-16:],
            "limits_hit": dict(self.limits_hit),
            "fallbacks": dict(self.fallbacks),
            "metrics": dict(self.metrics),
            "sections_log": list(self.sections_log)[-12:],
            "compositions": {
                "started": self.compositions_started,
                "completed": self.compositions_completed,
                "recent": list(self.compositions_log),
            },
            "tempo_recent": list(self.tempo_log)[-16:],
        }

    def confirm_transition(self, phrase_genre: str) -> None:
        transition = self.transition
        if transition is None or transition.status != "effective":
            return
        if phrase_genre == transition.target and (
            transition.effective_phrase is not None
            and self.phrase_index > transition.effective_phrase + 1
        ):
            transition.status = "confirmed"
            transition.confirmed_phrase = self.phrase_index - 1
            transition.history.append("confirmada após uma frase completa no novo gênero")
            self.transitions.append(transition.summary())
            self.transition = None
