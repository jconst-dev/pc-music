"""Deterministic, bounded phrase-level instrument selection and event adaptation."""

from __future__ import annotations

import random
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from typing import Any

from hardware_pulse.config import OrchestrationConfig
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.orchestration.catalog import (
    GM_PERCUSSION_BY_PITCH,
    InstrumentFamily,
)
from hardware_pulse.music.orchestration.channels import ChannelAllocation, MidiChannelAllocator
from hardware_pulse.music.orchestration.percussion import (
    get_percussion_profile,
    shape_percussion_velocity,
)
from hardware_pulse.music.orchestration.profiles import (
    PROFILE_BY_PROGRAM,
    Articulation,
    ArticulationRealization,
    InstrumentProfile,
    MusicalRole,
    fit_pitch,
)
from hardware_pulse.music.theory.counterpoint import MotionType, motion_type
from hardware_pulse.music.theory.voice_leading import score_voice_leading

_ROLE_FOR_SOURCE = {
    "keys": MusicalRole.HARMONIC_ACCOMPANIMENT,
    "pad": MusicalRole.PAD,
    "bass": MusicalRole.BASS,
    "lead": MusicalRole.PRIMARY_MELODY,
    "drums": MusicalRole.PRIMARY_PERCUSSION,
}
_ROLE_PRIORITY = ("lead", "keys", "bass", "pad", "drums")
_LEGACY_PROGRAMS = {"keys": 4, "pad": 89, "bass": 35, "lead": 28, "drums": None}
_FAMILY_AFFINITY: dict[MusicalRole, dict[InstrumentFamily, float]] = {
    MusicalRole.PRIMARY_MELODY: {
        InstrumentFamily.PIANO: 0.55,
        InstrumentFamily.GUITAR: 0.62,
        InstrumentFamily.STRINGS: 0.78,
        InstrumentFamily.ENSEMBLE: 0.58,
        InstrumentFamily.BRASS: 0.55,
        InstrumentFamily.REED: 0.82,
        InstrumentFamily.PIPE: 0.72,
        InstrumentFamily.SYNTH_LEAD: 0.92,
        InstrumentFamily.ETHNIC: 0.72,
        InstrumentFamily.CHROMATIC_PERCUSSION: 0.46,
    },
    MusicalRole.HARMONIC_ACCOMPANIMENT: {
        InstrumentFamily.PIANO: 0.95,
        InstrumentFamily.ORGAN: 0.74,
        InstrumentFamily.GUITAR: 0.8,
        InstrumentFamily.STRINGS: 0.61,
        InstrumentFamily.ENSEMBLE: 0.73,
        InstrumentFamily.SYNTH_PAD: 0.7,
    },
    MusicalRole.BASS: {
        InstrumentFamily.BASS: 1.0,
        InstrumentFamily.PIANO: 0.3,
        InstrumentFamily.SYNTH_LEAD: 0.26,
    },
    MusicalRole.PAD: {
        InstrumentFamily.SYNTH_PAD: 1.0,
        InstrumentFamily.STRINGS: 0.76,
        InstrumentFamily.ENSEMBLE: 0.65,
        InstrumentFamily.ORGAN: 0.55,
    },
}


@dataclass(frozen=True, slots=True)
class InstrumentAssignment:
    source_role: str
    musical_role: str
    instrument_id: str
    program_index_0_based: int | None
    program_number_1_based: int | None
    requested_program_name: str | None
    family: str | None
    channel_index_0_based: int
    channel_number_1_based: int
    availability: str
    score: float
    reason: tuple[str, ...]
    volume: int
    pan: int
    effective_program_index_0_based: int | None = None
    effective_bank: int | None = None
    soundfont_id: int | None = None
    effective_preset_name: str | None = None
    preset_verified: bool = False


@dataclass(frozen=True, slots=True)
class OrchestrationSnapshot:
    enabled: bool
    mode: str
    phrase_index: int
    formation_name: str
    assignments: tuple[InstrumentAssignment, ...]
    available_catalog_programs: int
    unavailable_programs: tuple[int, ...]
    availability_unknown_programs: tuple[int, ...]
    dimensions_used: tuple[str, ...]
    dimensions_rejected: tuple[tuple[str, str], ...]
    changes: int
    candidates_evaluated: int
    candidates_rejected: int
    operations_used: int
    planning_time_ms: float
    planning_time_percentiles_ms: dict[str, float | int]
    candidates_evaluated_total: int
    candidates_rejected_total: int
    operations_total: int
    formation_target_instruments: int
    instruments_dropped_by_limit: int
    events_dropped_by_limits: int
    global_polyphony_drops: int
    profile_limit_hits: int
    profile_polyphony_drops: int
    attack_spacing_drops: int
    duplicate_pitch_drops: int
    percussion_retrigger_drops: int
    voice_crossings_remaining: int
    counterpoint_motion_counts: dict[str, int]
    fallbacks: tuple[str, ...]
    supported_articulations: tuple[str, ...]
    unsupported_articulations: tuple[str, ...]
    global_polyphony_limit: int
    active_projected_notes: int
    muted_roles: tuple[str, ...]
    solo_role: str | None
    role_mix: dict[str, dict[str, int]]
    channel_state: dict[str, object]

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["assignments"] = [asdict(item) for item in self.assignments]
        return value


@dataclass(frozen=True, slots=True)
class _Candidate:
    profile: InstrumentProfile
    score: float
    components: tuple[tuple[str, float], ...]


class OrchestrationEngine:
    """Selects one GM profile per legacy phrase role without changing phrase planning."""

    def __init__(self, config: OrchestrationConfig, *, seed: int = 0, bpm: int = 80) -> None:
        self.config = config
        self.seed = seed
        self.bpm = bpm
        self.allocator = MidiChannelAllocator()
        self._lock = threading.RLock()
        self._assignments: dict[str, InstrumentAssignment] = {}
        self._selected_profiles: dict[str, InstrumentProfile | None] = {}
        self._changed_phrase = 0
        self._last_phrase = -1
        self._history: deque[tuple[int, tuple[tuple[str, int | None], ...]]] = deque(maxlen=16)
        self._active_until: dict[str, tuple[int, int, float, str]] = {}
        self._last_attack_by_voice: dict[tuple[str, int], float] = {}
        self._last_pitch_by_role: dict[str, int] = {}
        self._events_dropped = 0
        self._global_polyphony_drops = 0
        self._formation_target_instruments = 0
        self._profile_limit_hits = 0
        self._candidates_evaluated = 0
        self._candidates_rejected = 0
        self._operations_used = 0
        self._selection_duration_ms = 0.0
        self._selection_durations_ms: deque[float] = deque(maxlen=1024)
        self._candidates_evaluated_total = 0
        self._candidates_rejected_total = 0
        self._operations_total = 0
        self._profile_polyphony_drops = 0
        self._attack_spacing_drops = 0
        self._duplicate_pitch_drops = 0
        self._percussion_retrigger_drops = 0
        self._drum_hits_by_beat: dict[tuple[int, int], int] = {}
        self._last_used_dimensions: tuple[str, ...] = ()
        self._last_rejected_dimensions: tuple[tuple[str, str], ...] = ()
        self._fallbacks: deque[str] = deque(maxlen=32)
        self._changes = 0
        self._muted_roles: set[str] = set()
        self._solo_role: str | None = None
        self._role_volume: dict[str, int] = {}
        self._role_pan: dict[str, int] = {}
        self._actual_programs: dict[int, dict[str, Any]] = {}
        self._current_dimensions: dict[str, float] = {}
        self._voice_crossings = 0
        self._counterpoint_motions = {item.value: 0 for item in MotionType}
        self._last_step_role_pitches: dict[str, int] = {}
        self._last_motion_step: int | None = None
        self._channel_control_callback = None
        self._channel_mute_callback = None

    def set_audio_callbacks(self, *, controls=None, mute=None) -> None:
        self._channel_control_callback = controls
        self._channel_mute_callback = mute

    def set_role_muted(self, role: str, muted: bool) -> None:
        if role not in _ROLE_FOR_SOURCE or not isinstance(muted, bool):
            raise ValueError("Papel ou estado de mute inválido.")
        with self._lock:
            if muted:
                self._muted_roles.add(role)
            else:
                self._muted_roles.discard(role)
            assignment = self._assignments.get(role)
        if assignment and self._channel_mute_callback:
            self._channel_mute_callback(assignment.channel_index_0_based, muted)

    def set_solo(self, role: str | None) -> None:
        if role is not None and role not in _ROLE_FOR_SOURCE:
            raise ValueError("Papel de solo inválido.")
        with self._lock:
            self._solo_role = role
            assignments = tuple(self._assignments.items())
            muted = set(self._muted_roles)
        if self._channel_mute_callback:
            for source_role, assignment in assignments:
                effective_mute = source_role in muted or (role is not None and source_role != role)
                self._channel_mute_callback(assignment.channel_index_0_based, effective_mute)

    def set_role_mix(self, role: str, *, volume: int | None = None, pan: int | None = None) -> None:
        if role not in _ROLE_FOR_SOURCE:
            raise ValueError("Papel musical desconhecido.")
        for name, value in (("volume", volume), ("pan", pan)):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 127
            ):
                raise ValueError(f"{name} precisa estar entre 0 e 127.")
        with self._lock:
            if volume is not None:
                self._role_volume[role] = volume
            if pan is not None:
                self._role_pan[role] = pan
            assignment = self._assignments.get(role)
        if assignment and self._channel_control_callback:
            self._channel_control_callback(
                assignment.channel_index_0_based,
                self._role_volume.get(role, 100),
                self._role_pan.get(role, 64),
                100,
            )

    def _eligible_dimensions(
        self, snapshot: Any | None, now: float
    ) -> tuple[dict[str, float], tuple[tuple[str, str], ...]]:
        if snapshot is None:
            return {}, (("all", "mapping_snapshot_unavailable"),)
        accepted: dict[str, float] = {}
        rejected = []
        for item in getattr(snapshot, "dimensions", ()):
            reason = None
            if getattr(item, "status", None) != "AVAILABLE":
                reason = f"status:{getattr(item, 'status', 'unknown')}"
            elif not getattr(item, "consumed_by_composer", False):
                reason = "not_consumed_by_composer"
            elif getattr(item, "degraded", True):
                reason = "degraded"
            elif item.value is None:
                reason = "value_missing"
            elif item.confidence < self.config.minimum_confidence:
                reason = "confidence_below_threshold"
            elif item.quality < self.config.minimum_quality:
                reason = "quality_below_threshold"
            elif now - item.updated_at_monotonic > self.config.maximum_dimension_age_seconds:
                reason = "stale"
            if reason is None:
                accepted[item.name] = float(item.value)
            else:
                rejected.append((item.name, reason))
        return accepted, tuple(rejected)

    def _score_profile(
        self,
        profile: InstrumentProfile,
        role: MusicalRole,
        dimensions: dict[str, float],
        pitch_center: float | None,
        recent_ids: set[int],
    ) -> _Candidate:
        affinity = _FAMILY_AFFINITY.get(role, {}).get(profile.family, 0.48)
        components: dict[str, float] = {"role_family_affinity": affinity}
        if pitch_center is not None:
            low, high = profile.comfortable_tessitura
            center = (low + high) / 2
            span = max(1.0, (high - low) / 2)
            components["register_fit"] = max(0.0, 1.0 - abs(center - pitch_center) / (span + 18.0))
        family = profile.family
        energy = dimensions.get("energy")
        if energy is not None:
            active = family in {
                InstrumentFamily.BRASS,
                InstrumentFamily.SYNTH_LEAD,
                InstrumentFamily.GUITAR,
                InstrumentFamily.PERCUSSIVE,
            }
            components["energy_fit"] = energy if active else 1.0 - energy * 0.55
        tension = dimensions.get("tension")
        if tension is not None:
            dramatic = family in {
                InstrumentFamily.STRINGS,
                InstrumentFamily.BRASS,
                InstrumentFamily.SYNTH_LEAD,
                InstrumentFamily.SYNTH_EFFECTS,
            }
            components["tension_fit"] = tension if dramatic else 1.0 - tension * 0.35
        rhythmic_density = dimensions.get("rhythmic_density")
        if rhythmic_density is not None:
            percussive = family in {
                InstrumentFamily.GUITAR,
                InstrumentFamily.BASS,
                InstrumentFamily.PERCUSSIVE,
                InstrumentFamily.PIANO,
            }
            components["rhythm_fit"] = (
                rhythmic_density if percussive else 1.0 - rhythmic_density * 0.6
            )
        melodic_activity = dimensions.get("melodic_activity")
        if melodic_activity is not None:
            melodic = profile.melodic and not profile.harmonic
            components["melodic_fit"] = (
                melodic_activity if melodic else 1.0 - melodic_activity * 0.25
            )
        harmonic_complexity = dimensions.get("harmonic_complexity")
        if harmonic_complexity is not None:
            harmonic = profile.harmonic
            components["harmonic_fit"] = (
                harmonic_complexity if harmonic else 1.0 - harmonic_complexity * 0.5
            )
        brightness = dimensions.get("brightness")
        if brightness is not None:
            bright = family in {
                InstrumentFamily.CHROMATIC_PERCUSSION,
                InstrumentFamily.BRASS,
                InstrumentFamily.SYNTH_LEAD,
            }
            components["brightness_fit"] = brightness if bright else 1.0 - brightness * 0.4
        syncopation = dimensions.get("syncopation")
        if syncopation is not None:
            sync_family = family in {
                InstrumentFamily.GUITAR,
                InstrumentFamily.BASS,
                InstrumentFamily.PERCUSSIVE,
                InstrumentFamily.PIANO,
            }
            components["syncopation_fit"] = syncopation if sync_family else 1.0 - syncopation * 0.5
        novelty = dimensions.get("novelty")
        if profile.program_index_0_based in recent_ids:
            components["recent_use_penalty"] = -(
                0.08 + (0.12 * novelty if novelty is not None else 0.0)
            )
        return _Candidate(
            profile, sum(components.values()) / len(components), tuple(sorted(components.items()))
        )

    def choose_formation(
        self,
        phrase_index: int,
        mapping_snapshot: Any | None,
        *,
        pitch_center: float | None = None,
        harmonic_context: str | None = None,
    ) -> None:
        started = time.perf_counter()
        now = time.monotonic()
        dimensions, rejected = self._eligible_dimensions(mapping_snapshot, now)
        with self._lock:
            self._last_used_dimensions = tuple(sorted(dimensions))
            self._last_rejected_dimensions = rejected
            self._current_dimensions = dict(dimensions)
            if not dimensions and self._assignments:
                self._last_phrase = phrase_index
                self._selection_duration_ms = (time.perf_counter() - started) * 1000
                return

            maximum = min(self.config.maximum_active_instruments, len(_ROLE_PRIORITY))
            texture = dimensions.get("texture_density")
            target_count = (
                maximum
                if texture is None
                else max(1, min(maximum, 1 + round(texture * (maximum - 1))))
            )
            roles = _ROLE_PRIORITY[:target_count]
            old = dict(self._assignments)
            elapsed = phrase_index - self._changed_phrase
            dwell_active = bool(old) and elapsed < self.config.minimum_dwell_phrases
            if dwell_active:
                roles = [role for role in _ROLE_PRIORITY if role in old]
            self._formation_target_instruments = len(roles)

            allowed_families = (
                {InstrumentFamily(name) for name in self.config.allowed_families}
                if self.config.allowed_families
                else set(InstrumentFamily)
            )
            recent_ids = {
                program
                for _, formation in self._history
                for _, program in formation
                if program is not None
            }
            new_assignments: dict[str, InstrumentAssignment] = {}
            new_profiles: dict[str, InstrumentProfile | None] = {}
            selected_program_indices: set[int] = set()
            candidate_count = rejected_count = operations = 0
            legacy_fallback = not dimensions and not old
            for source_role in roles:
                musical_role = _ROLE_FOR_SOURCE[source_role]
                if source_role == "drums":
                    allocation = self.allocator.allocate(
                        "gm:drums", program_index_0_based=None, percussion=True
                    )
                    old_assignment = old.get(source_role)
                    new_assignments[source_role] = InstrumentAssignment(
                        source_role,
                        musical_role.value,
                        "gm:drums",
                        None,
                        None,
                        "GM percussion kit (SoundFont-dependent)",
                        "Percussion",
                        allocation.channel,
                        allocation.channel + 1,
                        "soundfont_dependent_unverified",
                        1.0,
                        ("canal GM de percussão, índice 9",),
                        self._role_volume.get(source_role, 100),
                        self._role_pan.get(source_role, 64),
                    )
                    new_profiles[source_role] = None
                    if old_assignment != new_assignments[source_role]:
                        self._changes += 1
                    continue

                candidates = []
                if not legacy_fallback:
                    for profile in PROFILE_BY_PROGRAM.values():
                        operations += 1
                        if (
                            profile.family not in allowed_families
                            or musical_role not in profile.compatible_roles
                        ):
                            rejected_count += 1
                            continue
                        if profile.program_index_0_based in selected_program_indices:
                            rejected_count += 1
                            continue
                        candidate = self._score_profile(
                            profile, musical_role, dimensions, pitch_center, recent_ids
                        )
                        if harmonic_context:
                            complex_harmony = any(
                                token in harmonic_context.lower()
                                for token in ("7", "dim", "aug", "sus", "add")
                            )
                            bonus = (
                                0.06
                                if complex_harmony and profile.harmonic
                                else 0.02
                                if profile.harmonic
                                else 0.0
                            )
                            candidate = _Candidate(
                                candidate.profile,
                                candidate.score + bonus,
                                (*candidate.components, ("chord_context", bonus)),
                            )
                        candidates.append(candidate)
                candidate_count += len(candidates)
                candidates.sort(key=lambda item: (-item.score, item.profile.program_index_0_based))
                if legacy_fallback:
                    fallback_index = _LEGACY_PROGRAMS[source_role]
                    if fallback_index is None:
                        continue
                    profile = PROFILE_BY_PROGRAM[fallback_index]
                    if (
                        profile.family not in allowed_families
                        or musical_role not in profile.compatible_roles
                        or profile.program_index_0_based in selected_program_indices
                    ):
                        profile = next(
                            (
                                item
                                for item in PROFILE_BY_PROGRAM.values()
                                if item.family in allowed_families
                                and musical_role in item.compatible_roles
                                and item.program_index_0_based not in selected_program_indices
                            ),
                            None,
                        )
                    if profile is None:
                        self._fallbacks.append(
                            f"{source_role}:no_candidate_allowed_by_family_filter"
                        )
                        continue
                    selected = _Candidate(
                        profile,
                        1.0,
                        (("fallback", 1.0),),
                    )
                    self._fallbacks.append(
                        f"{source_role}:no_eligible_real_telemetry_dimensions; "
                        f"GM {profile.program_index_0_based}"
                    )
                elif not candidates:
                    fallback_index = _LEGACY_PROGRAMS[source_role]
                    if fallback_index is None:
                        continue
                    profile = PROFILE_BY_PROGRAM[fallback_index]
                    if (
                        profile.family not in allowed_families
                        or musical_role not in profile.compatible_roles
                    ):
                        self._fallbacks.append(
                            f"{source_role}:no_candidate_allowed_by_family_filter"
                        )
                        continue
                    self._fallbacks.append(
                        f"{source_role}:no_eligible_candidate; legacy GM {fallback_index}"
                    )
                    selected = _Candidate(profile, 0.0, (("fallback", 1.0),))
                else:
                    selected = self._choose_candidate(
                        candidates,
                        source_role,
                        old,
                        dimensions,
                        phrase_index,
                        force_previous=dwell_active,
                    )
                if selected is None:
                    continue
                profile = selected.profile
                instrument_id = profile.profile_id
                allocation = self.allocator.allocate(
                    instrument_id,
                    program_index_0_based=profile.program_index_0_based,
                    bank=0,
                )
                reason = tuple(f"{key}={value:.3f}" for key, value in selected.components) or (
                    "fallback legado",
                )
                assignment = InstrumentAssignment(
                    source_role,
                    musical_role.value,
                    instrument_id,
                    profile.program_index_0_based,
                    profile.program_number_1_based,
                    profile.name,
                    profile.family.value,
                    allocation.channel,
                    allocation.channel + 1,
                    "catalogued_preset_unverified",
                    selected.score,
                    reason,
                    self._role_volume.get(source_role, 100),
                    self._role_pan.get(source_role, 64),
                )
                new_assignments[source_role] = assignment
                new_profiles[source_role] = profile
                selected_program_indices.add(profile.program_index_0_based)
                if old.get(source_role) != assignment:
                    self._changes += 1

            if old and {
                key: value.program_index_0_based for key, value in new_assignments.items()
            } != {key: value.program_index_0_based for key, value in old.items()}:
                self._changed_phrase = phrase_index
            self._assignments = new_assignments
            self._selected_profiles = new_profiles
            signature = tuple(
                sorted(
                    (role, assignment.program_index_0_based)
                    for role, assignment in new_assignments.items()
                )
            )
            self._history.append((phrase_index, signature))
            self._last_phrase = phrase_index
            self._candidates_evaluated = candidate_count
            self._candidates_rejected = rejected_count
            self._operations_used = operations
            self._selection_duration_ms = (time.perf_counter() - started) * 1000
            self._selection_durations_ms.append(self._selection_duration_ms)
            self._candidates_evaluated_total += candidate_count
            self._candidates_rejected_total += rejected_count
            self._operations_total += operations
            if len(new_assignments) < min(
                self.config.maximum_active_instruments, len(_ROLE_PRIORITY)
            ):
                self._fallbacks.append("instrument_count_reduced_by_compatibility_or_family_filter")

            # Apply current channel mix/mute state only from the control thread path.
            if self._channel_control_callback:
                for role, assignment in new_assignments.items():
                    self._channel_control_callback(
                        assignment.channel_index_0_based,
                        assignment.volume,
                        assignment.pan,
                        100,
                    )
            if self._channel_mute_callback:
                for role, assignment in new_assignments.items():
                    muted = role in self._muted_roles or (
                        self._solo_role is not None and self._solo_role != role
                    )
                    self._channel_mute_callback(assignment.channel_index_0_based, muted)

    def _choose_candidate(
        self,
        candidates: list[_Candidate],
        source_role: str,
        old: dict[str, InstrumentAssignment],
        dimensions: dict[str, float],
        phrase_index: int,
        *,
        force_previous: bool = False,
    ) -> _Candidate | None:
        previous = old.get(source_role)
        if force_previous and previous is not None:
            retained = next(
                (
                    item
                    for item in candidates
                    if item.profile.program_index_0_based == previous.program_index_0_based
                ),
                None,
            )
            if retained is not None:
                return retained
        if previous is not None:
            retained = next(
                (
                    item
                    for item in candidates
                    if item.profile.program_index_0_based == previous.program_index_0_based
                ),
                None,
            )
            if (
                retained is not None
                and retained.score + self.config.hysteresis >= candidates[0].score
            ):
                return retained
        novelty = dimensions.get("novelty", 0.0)
        transition_pressure = dimensions.get("transition_pressure", 0.0)
        if previous is not None and transition_pressure < 0.65 and novelty < 0.75:
            retained = next(
                (
                    item
                    for item in candidates
                    if item.profile.program_index_0_based == previous.program_index_0_based
                ),
                None,
            )
            if retained is not None:
                return retained
        top_score = candidates[0].score
        near = [item for item in candidates if top_score - item.score <= 0.18][:8]
        rng = random.Random(self.seed ^ (phrase_index * 0x9E3779B1) ^ sum(source_role.encode()))
        weights = [max(0.01, item.score - (top_score - 0.2) + 0.01) for item in near]
        return rng.choices(near, weights=weights, k=1)[0]

    def transform_step(self, events: list[MusicalEvent], absolute_step: int) -> list[MusicalEvent]:
        beat = absolute_step / 4.0
        self.allocator.advance(beat)
        current_whole_beat = int(beat)
        for hit_key in tuple(self._drum_hits_by_beat):
            if hit_key[1] < current_whole_beat:
                del self._drum_hits_by_beat[hit_key]
        with self._lock:
            for key, (_, _, end, _) in tuple(self._active_until.items()):
                if end <= beat + 1e-9:
                    del self._active_until[key]
            assignments = dict(self._assignments)
            profiles = dict(self._selected_profiles)
            muted = set(self._muted_roles)
            solo_role = self._solo_role
            dimensions = dict(self._current_dimensions)
        transformed: list[MusicalEvent] = []
        seen_simultaneous: set[tuple[int, int, float]] = set()
        simultaneous: dict[float, dict[str, list[int]]] = {}
        role_order = {"bass": 0, "keys": 1, "pad": 2, "lead": 3, "drums": 4}
        ordered_events = sorted(
            events,
            key=lambda item: (item.start_beat, role_order.get(item.instrument, 5), item.pitch),
        )
        for event in ordered_events:
            source_role = event.instrument
            assignment = assignments.get(source_role)
            percussion_key: tuple[int, int] | None = None
            if (
                assignment is None
                or source_role in muted
                or (solo_role is not None and solo_role != source_role)
            ):
                self._events_dropped += 1
                continue
            profile = profiles[source_role]
            if source_role == "drums":
                drum = GM_PERCUSSION_BY_PITCH.get(event.pitch)
                if drum is None:
                    self._events_dropped += 1
                    self._fallbacks.append(f"unknown_gm_drum_pitch:{event.pitch}")
                    continue
                percussion_profile = get_percussion_profile(drum.pitch)
                percussion_key = (drum.pitch, int(event.start_beat))
                if (
                    self._drum_hits_by_beat.get(percussion_key, 0)
                    >= percussion_profile.maximum_retriggers_per_beat
                ):
                    self._percussion_retrigger_drops += 1
                    self._events_dropped += 1
                    continue
                pitch = drum.pitch
                articulation = (
                    Articulation.ACCENT.value
                    if event.velocity >= 100
                    else Articulation.STACCATO.value
                )
                instrument_id = "gm:drums"
                program = None
                duration = event.duration_beats
            else:
                assert profile is not None
                if (
                    event.pitch < profile.recommended_range[0]
                    or event.pitch > profile.recommended_range[1]
                ):
                    self._profile_limit_hits += 1
                previous_pitch = self._last_pitch_by_role.get(source_role)
                pitch = self._fit_pitch_with_voice_leading(profile, event.pitch, previous_pitch)
                role_index = role_order.get(source_role, 5)
                neighbors = simultaneous.setdefault(event.start_beat, {})
                lower = [
                    value
                    for role, values in neighbors.items()
                    if role_order.get(role, 5) < role_index
                    for value in values
                ]
                upper = [
                    value
                    for role, values in neighbors.items()
                    if role_order.get(role, 5) > role_index
                    for value in values
                ]
                if lower and pitch <= max(lower):
                    adjusted = self._pitch_above(profile, event.pitch, max(lower))
                    if adjusted is not None:
                        pitch = adjusted
                    else:
                        self._voice_crossings += 1
                if upper and pitch >= min(upper):
                    adjusted = self._pitch_below(profile, event.pitch, min(upper))
                    if adjusted is not None:
                        pitch = adjusted
                    else:
                        self._voice_crossings += 1
                neighbors.setdefault(source_role, []).append(pitch)
                self._last_pitch_by_role[source_role] = pitch
                articulation, duration = self._articulation_for(profile, event)
                duration = min(
                    profile.maximum_duration_beats,
                    max(profile.minimum_duration_beats, duration),
                )
                instrument_id = profile.profile_id
                program = profile.program_index_0_based

            if len(self._active_until) >= self.config.maximum_polyphony:
                self._events_dropped += 1
                self._global_polyphony_drops += 1
                continue
            if profile is not None:
                profile_active = sum(
                    active_instrument == profile.profile_id
                    for _, _, _, active_instrument in self._active_until.values()
                )
                if profile_active >= profile.maximum_recommended_voices:
                    self._profile_polyphony_drops += 1
                    self._events_dropped += 1
                    continue
                voice_key = (profile.profile_id, pitch)
                previous_attack = self._last_attack_by_voice.get(voice_key)
                if (
                    previous_attack is not None
                    and event.start_beat > previous_attack + 1e-9
                    and event.start_beat - previous_attack
                    < profile.minimum_attack_spacing_beats - 1e-9
                ):
                    self._attack_spacing_drops += 1
                    self._events_dropped += 1
                    continue
            velocity = (
                shape_percussion_velocity(
                    pitch,
                    event.velocity,
                    accented=int(round(event.start_beat * 4)) % 4 == 0,
                )
                if source_role == "drums"
                else self._express_velocity(event, source_role, dimensions)
            )
            if profile is not None:
                velocity = max(profile.velocity_range[0], min(profile.velocity_range[1], velocity))
            mapped = MusicalEvent(
                event_id=event.event_id,
                instrument=instrument_id,
                role=source_role,
                channel=assignment.channel_index_0_based,
                pitch=pitch,
                velocity=velocity,
                start_beat=event.start_beat,
                duration_beats=duration,
                program_index_0_based=program,
                midi_bank=0,
                articulation=articulation,
                channel_volume=assignment.volume,
                channel_pan=assignment.pan,
                channel_expression=100,
            )
            simultaneous_key = (
                mapped.channel,
                mapped.pitch,
                round(mapped.start_beat, 9),
            )
            if simultaneous_key in seen_simultaneous:
                self._duplicate_pitch_drops += 1
                self._events_dropped += 1
                continue
            seen_simultaneous.add(simultaneous_key)
            transformed.append(mapped)
            if percussion_key is not None:
                self._drum_hits_by_beat[percussion_key] = (
                    self._drum_hits_by_beat.get(percussion_key, 0) + 1
                )
            end = event.start_beat + duration
            self._active_until[mapped.event_id] = (
                mapped.channel,
                mapped.pitch,
                end,
                mapped.instrument,
            )
            if profile is not None:
                self._last_attack_by_voice[(profile.profile_id, pitch)] = event.start_beat
            allocation = ChannelAllocation(
                assignment.instrument_id,
                assignment.channel_index_0_based,
                assignment.program_index_0_based,
                0,
                source_role == "drums",
                False,
                False,
                0,
            )
            self.allocator.record_note(allocation, mapped.event_id, mapped.pitch, end)
        self._observe_counterpoint_step(absolute_step, transformed)
        return transformed

    @staticmethod
    def _fit_pitch_with_voice_leading(
        profile: InstrumentProfile, pitch: int, previous_pitch: int | None
    ) -> int:
        low, high = profile.comfortable_tessitura
        candidates = [value for value in range(pitch % 12, 128, 12) if low <= value <= high]
        if not candidates:
            return fit_pitch(profile, pitch, previous_pitch)
        if previous_pitch is None:
            return fit_pitch(profile, pitch, None)
        return min(
            candidates,
            key=lambda value: (
                score_voice_leading((previous_pitch,), (value,)).total,
                abs(value - previous_pitch),
                value,
            ),
        )

    @staticmethod
    def _pitch_above(profile: InstrumentProfile, pitch: int, boundary: int) -> int | None:
        low, high = profile.comfortable_tessitura
        return next(
            (
                value
                for value in range(pitch % 12, 128, 12)
                if max(low, boundary + 1) <= value <= high
            ),
            None,
        )

    @staticmethod
    def _pitch_below(profile: InstrumentProfile, pitch: int, boundary: int) -> int | None:
        low, high = profile.comfortable_tessitura
        candidates = [
            value for value in range(pitch % 12, 128, 12) if low <= value < min(high, boundary)
        ]
        return max(candidates) if candidates else None

    def _observe_counterpoint_step(self, absolute_step: int, events: list[MusicalEvent]) -> None:
        current: dict[str, int] = {}
        for event in events:
            if event.role in {"bass", "keys", "pad", "lead"}:
                current.setdefault(str(event.role), event.pitch)
        if self._last_motion_step is not None and absolute_step == self._last_motion_step + 1:
            names = tuple(current)
            for first_index, first in enumerate(names):
                for second in names[first_index + 1 :]:
                    if (
                        first in self._last_step_role_pitches
                        and second in self._last_step_role_pitches
                    ):
                        movement = motion_type(
                            self._last_step_role_pitches[first],
                            self._last_step_role_pitches[second],
                            current[first],
                            current[second],
                        )
                        self._counterpoint_motions[movement.value] += 1
        self._last_step_role_pitches = current
        self._last_motion_step = absolute_step

    @staticmethod
    def _articulation_for(profile: InstrumentProfile, event: MusicalEvent) -> tuple[str, float]:
        requested = (
            Articulation.STACCATO
            if event.duration_beats <= 0.25
            else (
                Articulation.SUSTAIN
                if profile.sustains and event.duration_beats >= 2.0
                else Articulation.TENUTO
            )
        )
        capability = next(item for item in profile.articulations if item.articulation == requested)
        if (
            capability.supported_by_current_engine
            and capability.realization == ArticulationRealization.MIDI_DURATION_VELOCITY_TIMING
        ):
            if requested == Articulation.STACCATO:
                return requested.value, max(
                    profile.minimum_duration_beats, event.duration_beats * 0.72
                )
            return requested.value, event.duration_beats
        return Articulation.TENUTO.value, event.duration_beats

    @staticmethod
    def _express_velocity(event: MusicalEvent, role: str, dimensions: dict[str, float]) -> int:
        velocity = event.velocity
        dynamics = dimensions.get("dynamics")
        if dynamics is not None:
            velocity = round(velocity * (0.8 + 0.4 * dynamics))
        # A restrained deterministic downbeat accent; no timing jitter or new notes.
        if int(round(event.start_beat * 4)) % 4 == 0 and role in {"lead", "keys", "bass"}:
            velocity = min(127, velocity + 4)
        return max(1, min(127, velocity))

    def set_actual_program(self, channel: int, program: dict[str, Any]) -> None:
        with self._lock:
            self._actual_programs[channel] = dict(program)
            status = program.get("selection_status")
            if status and status != "verified_loaded_preset":
                self._fallbacks.append(f"channel:{channel}:{status}")

    def snapshot(self) -> dict[str, Any]:
        with self._lock:

            def availability(item: InstrumentAssignment) -> str:
                actual = self._actual_programs.get(item.channel_index_0_based, {})
                if not actual.get("verified"):
                    return item.availability
                if (
                    actual.get("program_index_0_based") == item.program_index_0_based
                    and actual.get("bank") == 0
                ):
                    return "verified_loaded_preset"
                return "requested_program_not_effective"

            assignments = tuple(
                InstrumentAssignment(
                    item.source_role,
                    item.musical_role,
                    item.instrument_id,
                    item.program_index_0_based,
                    item.program_number_1_based,
                    item.requested_program_name,
                    item.family,
                    item.channel_index_0_based,
                    item.channel_number_1_based,
                    availability(item),
                    item.score,
                    item.reason,
                    item.volume,
                    item.pan,
                    self._actual_programs.get(item.channel_index_0_based, {}).get(
                        "program_index_0_based"
                    ),
                    self._actual_programs.get(item.channel_index_0_based, {}).get("bank"),
                    self._actual_programs.get(item.channel_index_0_based, {}).get("soundfont_id"),
                    self._actual_programs.get(item.channel_index_0_based, {}).get(
                        "soundfont_preset"
                    ),
                    bool(self._actual_programs.get(item.channel_index_0_based, {}).get("verified")),
                )
                for item in self._assignments.values()
            )
            name = "Solo" if len(assignments) == 1 else f"Ensemble de {len(assignments)} papéis"
            planning_samples = sorted(self._selection_durations_ms)

            def percentile(fraction: float) -> float:
                if not planning_samples:
                    return 0.0
                index = max(
                    0, min(len(planning_samples) - 1, round((len(planning_samples) - 1) * fraction))
                )
                return planning_samples[index]

            return OrchestrationSnapshot(
                enabled=self.config.enabled,
                mode="advanced" if self.config.enabled else "legacy",
                phrase_index=max(0, self._last_phrase),
                formation_name=name,
                assignments=assignments,
                available_catalog_programs=128,
                unavailable_programs=tuple(
                    sorted(
                        program
                        for program in {
                            assignment.program_index_0_based
                            for assignment in assignments
                            if assignment.program_index_0_based is not None
                        }
                        if any(
                            item.program_index_0_based == program
                            and item.effective_program_index_0_based is not None
                            and item.effective_program_index_0_based != program
                            for item in assignments
                        )
                    )
                ),
                availability_unknown_programs=tuple(
                    sorted(
                        assignment.program_index_0_based
                        for assignment in assignments
                        if assignment.program_index_0_based is not None
                        and not assignment.preset_verified
                    )
                ),
                dimensions_used=self._last_used_dimensions,
                dimensions_rejected=self._last_rejected_dimensions,
                changes=self._changes,
                candidates_evaluated=self._candidates_evaluated,
                candidates_rejected=self._candidates_rejected,
                operations_used=self._operations_used,
                planning_time_ms=self._selection_duration_ms,
                planning_time_percentiles_ms={
                    "p50": percentile(0.50),
                    "p95": percentile(0.95),
                    "p99": percentile(0.99),
                    "max": planning_samples[-1] if planning_samples else 0.0,
                    "sample_count": len(planning_samples),
                },
                candidates_evaluated_total=self._candidates_evaluated_total,
                candidates_rejected_total=self._candidates_rejected_total,
                operations_total=self._operations_total,
                formation_target_instruments=self._formation_target_instruments,
                instruments_dropped_by_limit=max(
                    0, self._formation_target_instruments - len(assignments)
                ),
                events_dropped_by_limits=self._events_dropped,
                global_polyphony_drops=self._global_polyphony_drops,
                profile_limit_hits=self._profile_limit_hits,
                profile_polyphony_drops=self._profile_polyphony_drops,
                attack_spacing_drops=self._attack_spacing_drops,
                duplicate_pitch_drops=self._duplicate_pitch_drops,
                percussion_retrigger_drops=self._percussion_retrigger_drops,
                voice_crossings_remaining=self._voice_crossings,
                counterpoint_motion_counts=dict(self._counterpoint_motions),
                fallbacks=tuple(self._fallbacks),
                supported_articulations=(
                    "staccato (duration shaping)",
                    "tenuto (source duration)",
                    "sustain (only profiles that declare sustain)",
                    "accent (velocity shaping; percussion and selected downbeats)",
                ),
                unsupported_articulations=(
                    "legato",
                    "marcato",
                    "portato",
                    "vibrato",
                    "tremolo",
                    "pizzicato",
                    "arpeggio",
                    "glissando",
                    "portamento",
                    "trill",
                    "ornament",
                    "strum",
                    "expressive_rest",
                ),
                global_polyphony_limit=self.config.maximum_polyphony,
                active_projected_notes=len(self._active_until),
                muted_roles=tuple(sorted(self._muted_roles)),
                solo_role=self._solo_role,
                role_mix={
                    role: {
                        "volume": self._role_volume.get(role, 100),
                        "pan": self._role_pan.get(role, 64),
                    }
                    for role in self._assignments
                },
                channel_state=self.allocator.snapshot(),
            ).to_dict()


class OrchestratedComposerEngine:
    """Compatibility adapter that inserts phrase-level orchestration before scheduler use."""

    def __init__(self, composer: Any, orchestration: OrchestrationEngine) -> None:
        self.composer = composer
        self.orchestration = orchestration
        self._phrase_steps = max(1, composer.config.phrase_measures * 16)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.composer, name)

    def get_next_step(self, step_index: int) -> list[MusicalEvent]:
        events = self.composer.get_next_step(step_index)
        absolute_step = getattr(self.composer, "_cursor_step", step_index + 1) - 1
        if absolute_step % self._phrase_steps == 0:
            mapping_getter = getattr(self.composer, "get_mapping_snapshot", None)
            mapping = mapping_getter() if callable(mapping_getter) else None
            pitches = [event.pitch for event in events if event.instrument == "lead"]
            pitch_center = sum(pitches) / len(pitches) if pitches else None
            composition_getter = getattr(self.composer, "get_state_snapshot", None)
            composition = composition_getter() if callable(composition_getter) else None
            self.orchestration.choose_formation(
                absolute_step // self._phrase_steps,
                mapping,
                pitch_center=pitch_center,
                harmonic_context=(
                    getattr(composition, "current_chord", None) if composition is not None else None
                ),
            )
        return self.orchestration.transform_step(events, absolute_step)

    def get_mapping_snapshot(self) -> Any | None:
        getter = getattr(self.composer, "get_mapping_snapshot", None)
        return getter() if callable(getter) else None

    def set_role_muted(self, role: str, muted: bool) -> None:
        self.orchestration.set_role_muted(role, muted)

    def set_solo(self, role: str | None) -> None:
        self.orchestration.set_solo(role)

    def set_role_mix(self, role: str, *, volume: int | None = None, pan: int | None = None) -> None:
        self.orchestration.set_role_mix(role, volume=volume, pan=pan)

    def get_orchestration_snapshot(self) -> dict[str, Any]:
        return self.orchestration.snapshot()
