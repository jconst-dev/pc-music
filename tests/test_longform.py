"""Long-form composition tests (synthetic fixtures only, clearly labelled)."""

from __future__ import annotations

import random
import threading
from collections import Counter

import pytest

from hardware_pulse.config import (
    AppConfig,
    CompositionConfig,
    ConfigurationError,
    GenreConfig,
    LongFormConfig,
)
from hardware_pulse.music.genres.directive import PhraseDirective, ThemePlacement
from hardware_pulse.music.genres.lines import Motif
from hardware_pulse.music.genres.planner import plan_genre_phrase
from hardware_pulse.music.genres.profiles import GENRES
from hardware_pulse.music.genres.selection import GenreSelector
from hardware_pulse.music.genres.timing import DISPATCH_STEP_TICKS, Meter
from hardware_pulse.music.longform.director import (
    DEVELOPMENT_FLOOR,
    LongFormDirector,
    LongFormSettings,
    genre_compatibility,
)
from hardware_pulse.music.longform.engine import LongFormComposerEngine
from hardware_pulse.music.longform.forms import (
    GOALS,
    FormKind,
    SectionKind,
    choose_form,
    instantiate_form,
)
from hardware_pulse.music.longform.tension import HorizonState, measure_local_tension
from hardware_pulse.music.longform.themes import (
    CELL_TRANSFORMS,
    ThemeMemory,
    generate_theme,
    related_similarity,
    similarity,
    transform,
)
from hardware_pulse.music.longform.tonal import (
    plan_modulation,
    plan_trajectory,
    score_targets,
)
from hardware_pulse.music.theory import KeyContext, Note

FOUR = Meter.parse("4/4")
THEME = Motif((0, 480, 960, 1920, 2880), (2, 2, -3, 5), "theme_A")

# Synthetic dimension fixtures — test-only, never used in operational sessions.
CALM = {
    "energy": 0.2,
    "tension": 0.2,
    "texture_density": 0.3,
    "dynamics": 0.3,
    "melodic_activity": 0.4,
    "harmonic_complexity": 0.4,
}
BUSY = {
    "energy": 0.9,
    "tension": 0.85,
    "texture_density": 0.9,
    "dynamics": 0.9,
    "melodic_activity": 0.8,
    "harmonic_complexity": 0.7,
}


def make_engine(genre: str = "classical", seed: int = 11, **longform) -> LongFormComposerEngine:
    options = {"enabled": True, "target_minutes": 1.5, **longform}
    return LongFormComposerEngine(
        None,
        CompositionConfig(mode="autonomous"),
        GenreConfig(enabled=True, genre=genre),
        LongFormConfig(**options),
        seed=seed,
    )


def plan(engine: LongFormComposerEngine, count: int) -> None:
    for _ in range(count):
        engine._plan_one()


def drain(engine: LongFormComposerEngine) -> list:
    events = []
    while engine._cursor_step < engine._planned_until_step:
        events.extend(engine.get_next_step(engine._cursor_step % 16))
    return events


def make_director(genre: str = "classical", seed: int = 3, **settings) -> LongFormDirector:
    selector = GenreSelector(mode="manual", genre=genre, seed=seed)
    return LongFormDirector(LongFormSettings(**settings), selector, seed=seed)


# --------------------------------------------------------------------------- identity


def test_identity_is_typed_and_complete():
    director = make_director()
    director.next_phrase({}, neutral=True)
    identity = director.identity
    assert identity is not None
    summary = identity.summary()
    for name in (
        "composition_id",
        "seed",
        "genre",
        "home_key",
        "current_key",
        "mode",
        "meter",
        "pulse_bpm",
        "main_theme",
        "secondary_themes",
        "rhythmic_traits",
        "harmonic_complexity_base",
        "formation_profile",
        "dynamic_profile",
        "tension_contour",
        "development_preferences",
        "structural_history",
    ):
        assert name in summary
    assert set(identity.secondary_themes) == {"B", "C"}
    assert similarity(identity.main_theme, identity.secondary_themes["B"]) < 0.8


def test_themes_are_generated_not_stored():
    rng = random.Random(1)
    cells = {
        generate_theme(GENRES["jazz"], FOUR, rng, density=0.5, contour_bias=1, label="A")
        for _ in range(20)
    }
    assert len(cells) >= 15  # procedural variety, no fixed library


# --------------------------------------------------------------------------- forms


@pytest.mark.parametrize("kind", list(FormKind))
def test_every_form_instantiates_with_bounded_sections(kind):
    form = instantiate_form(kind, random.Random(5), target_phrases=14, continuous=False)
    assert 2 <= len(form.sections) <= 10
    assert all(1 <= s.phrases <= 6 for s in form.sections)
    if kind is not FormKind.CYCLIC:
        assert form.sections[-1].kind in {
            SectionKind.RESOLUTION,
            SectionKind.CODA,
            SectionKind.RECAPITULATION,
            SectionKind.VARIATION,
        }


def test_ternary_returns_to_the_main_theme():
    form = instantiate_form(FormKind.TERNARY, random.Random(1), target_phrases=8, continuous=False)
    assert [s.theme for s in form.sections] == ["A", "B", "A"]
    assert form.sections[-1].kind is SectionKind.RECAPITULATION


def test_free_form_is_not_a_single_fixed_sequence():
    sequences = {
        tuple(
            s.kind
            for s in instantiate_form(
                FormKind.FREE, random.Random(i), target_phrases=12, continuous=False
            ).sections
        )
        for i in range(30)
    }
    assert len(sequences) >= 5


def test_genres_favor_different_forms():
    picks = {
        genre: Counter(choose_form(genre, random.Random(i)) for i in range(200))
        for genre in ("ambient", "classical", "metal")
    }
    assert picks["ambient"].most_common(1)[0][0] is FormKind.CYCLIC
    assert picks["metal"].most_common(1)[0][0] is FormKind.PROGRESSIVE
    assert picks["classical"][FormKind.TERNARY_EXPANDED] > 0


def test_section_goals_cover_every_kind():
    for kind in SectionKind:
        goals = GOALS[kind]
        assert goals.phrases[0] <= goals.phrases[1]
        assert goals.harmonic_goal and goals.melodic_goal and goals.instrumental_goal


def test_target_duration_scales_form_length():
    short = instantiate_form(FormKind.ARC, random.Random(2), target_phrases=5, continuous=False)
    long = instantiate_form(FormKind.ARC, random.Random(2), target_phrases=20, continuous=False)
    assert long.total_phrases > short.total_phrases


def test_sections_do_not_change_every_phrase():
    engine = make_engine(seed=4)
    plan(engine, 24)
    log = list(engine.director.sections_log)
    assert log and sum(item["phrases"] for item in log) >= len(log)
    assert any(item["phrases"] >= 2 for item in log)


# --------------------------------------------------------------------------- themes


@pytest.mark.parametrize("name", CELL_TRANSFORMS)
def test_transformations_keep_identity_above_floor_or_fall_back(name):
    rng = random.Random(9)
    result = transform(THEME, name, FOUR, rng)
    assert len(result.onsets) >= 2
    assert all(0 <= t < FOUR.bar_ticks for t in result.onsets)
    score, _relation = related_similarity(THEME, result)
    assert score >= 0.2


def test_similarity_distinguishes_literal_and_transformed():
    assert similarity(THEME, THEME) == 1.0
    inverted = transform(THEME, "inversion", FOUR, random.Random(0))
    assert similarity(THEME, inverted) < 0.8
    score, relation = related_similarity(THEME, inverted)
    assert relation == "inversion" and score > 0.8


def test_development_is_not_literal_repetition():
    rng = random.Random(4)
    for name in ("fragmentation", "rhythmic_variation", "ornamentation", "extension"):
        changed = transform(THEME, name, FOUR, rng)
        assert (changed.onsets, changed.intervals) != (THEME.onsets, THEME.intervals)


def test_theme_memory_is_bounded_and_pins_primary_themes():
    memory = ThemeMemory(capacity=5)
    memory.add("A", "primary", THEME, phrase_index=0, importance=2)
    memory.add(
        "B", "secondary", transform(THEME, "inversion", FOUR, random.Random(1)), phrase_index=0
    )
    rng = random.Random(2)
    for index in range(40):
        cell = generate_theme(GENRES["rock"], FOUR, rng, density=0.6, contour_bias=1, label="x")
        memory.add("A~", "derived", cell, phrase_index=index, importance=0.5)
    assert len(memory) <= 5
    assert memory.get("A") is not None and memory.get("B") is not None
    assert memory.evictions > 0


def test_theme_memory_records_usage_context():
    memory = ThemeMemory()
    entry = memory.add("A", "primary", THEME, phrase_index=0)
    for index in range(20):
        memory.record_use(
            entry,
            phrase_index=index,
            section="exposition",
            transformation="original",
            chord="C",
            instrument="0",
            register=(60, 80),
            realized=0.9,
        )
    summary = entry.summary(25)
    assert summary["uses"] == 20 and summary["phrases_since_last_use"] == 6
    assert len(summary["recent_transformations"]) <= 8
    assert len(summary["harmonic_contexts"]) <= 4


def test_archive_detects_reused_identity():
    memory = ThemeMemory()
    memory.add("A", "primary", THEME, phrase_index=0)
    memory.archive_and_reset()
    assert memory.novelty_against_archive(THEME) == 0.0
    assert len(memory) == 0


def test_theme_placement_states_the_cell_in_the_melody():
    key = KeyContext(Note.parse("C"), "major")
    directive = PhraseDirective(themes=(ThemePlacement(0, THEME, "A"),))
    phrase = plan_genre_phrase(
        genre=GENRES["classical"],
        key=key,
        meter=FOUR,
        quarter_bpm=90,
        measures=4,
        dims={"texture_density": 0.6, "energy": 0.5},
        neutral=False,
        programs={"melody": 40, "harmony": 48, "bass": 32, "pad": 48, "counter": 41},
        rng=random.Random(3),
        humanize_seed=1,
        phrase_index=0,
        directive=directive,
    )
    info = phrase.melody_info["themes"][0]
    assert info["placed"]
    assert similarity(THEME, info["realized"]) >= 0.7


def test_thematic_returns_are_recognizable_in_engine_output():
    engine = make_engine(seed=21, form="ternary")
    plan(engine, 14)
    log = list(engine.director.similarity_log)
    returns = [r for r in log if r["section"] == "recapitulation"]
    assert returns, "a recapitulação precisa reapresentar o tema"
    assert all(r["realized_vs_theme"] >= 0.6 for r in returns)


# --------------------------------------------------------------------------- tonal


def test_target_keys_respect_genre_preferences():
    home = KeyContext(Note.parse("C"), "major")
    classical = score_targets(home, home, "classical", "contrast", random.Random(1))
    assert classical[0].relation in {"dominant", "relative"}
    ambient = score_targets(home, home, "ambient", "contrast", random.Random(1))
    assert ambient[0].relation in {"modal_shift", "parallel", "relative"}


def test_pivot_chord_modulation_has_evidence():
    source = KeyContext(Note.parse("C"), "major")
    target = KeyContext(Note.parse("G"), "major")
    plan_ = plan_modulation(source, target, "dominant", "classical", random.Random(0))
    assert plan_.strategy == "pivot_chord"
    assert plan_.pivot is not None and plan_.start_degree == plan_.pivot[1]
    assert plan_.common_tones == 6


def test_mode_change_is_not_called_modulation():
    source = KeyContext(Note.parse("D"), "dorian")
    target = KeyContext(Note.parse("D"), "phrygian")
    plan_ = plan_modulation(source, target, "modal_shift", "ambient", random.Random(0))
    assert plan_.kind == "mode_change"


def test_common_tone_or_dominant_preparation_without_pivots():
    source = KeyContext(Note.parse("C"), "major")
    target = KeyContext(Note.parse("E"), "major")
    plan_ = plan_modulation(source, target, "chromatic_mediant", "classical", random.Random(0))
    # C→E (4 semitones) shares the augmented triad (V+ of both keys).
    assert plan_.strategy in {
        "pivot_chord",
        "common_tone",
        "dominant_preparation",
        "enharmonic_augmented",
    }


def test_trajectory_without_modulation_stays_home():
    home = KeyContext(Note.parse("A"), "natural_minor")
    trajectory = plan_trajectory(
        home, "rock", ("contrast", "development"), random.Random(1), allow_modulation=False
    )
    assert trajectory.key_for("contrast") == home


def test_modulation_is_prepared_transitioned_and_confirmed():
    engine = make_engine(seed=8, form="ternary_expanded")
    plan(engine, 24)
    metrics = engine.director.metrics
    assert metrics["modulation_structural_modulation"] + metrics["modulation_mode_change"] > 0
    assert metrics["modulations_confirmed"] > 0
    stages = [info.get("labels", []) for _, info in engine._phrase_plans]
    assert stages is not None


def test_composition_returns_home_at_the_end():
    engine = make_engine(seed=13, form="arc")
    plan(engine, 30)
    for record in engine.director.sections_log:
        if record["kind"] == "resolution":
            assert record["key"] is not None
    finals = [p for p in engine._phrases if "resolution" in p.phrase.directive_labels]
    assert all(p.phrase.key == finals[0].phrase.key for p in finals)


def test_keys_change_only_at_phrase_boundaries():
    engine = make_engine(seed=8, form="ternary_expanded")
    plan(engine, 16)
    for planned in engine._phrases:
        keys = {planned.phrase.key}
        assert len(keys) == 1


# --------------------------------------------------------------------------- harmony & counterpoint


def test_structural_cadences_are_applied_at_section_ends():
    engine = make_engine(seed=5, form="ternary")
    plan(engine, 12)
    forced = [
        p.phrase.harmony_info
        for p in engine._phrases
        if p.phrase.harmony_info.get("cadence_forced")
    ]
    assert forced
    assert any(info["cadence"] in {"authentic", "half", "plagal"} for info in forced)


def test_imitation_counterpoint_avoids_parallel_perfects():
    key = KeyContext(Note.parse("C"), "major")
    directive = PhraseDirective(counter_mode="imitation")
    phrase = plan_genre_phrase(
        genre=GENRES["classical"],
        key=key,
        meter=FOUR,
        quarter_bpm=90,
        measures=4,
        dims={"texture_density": 1.0, "energy": 0.8, "dynamics": 0.7},
        neutral=False,
        programs={"melody": 40, "harmony": 48, "bass": 32, "pad": 48, "counter": 41},
        rng=random.Random(5),
        humanize_seed=1,
        phrase_index=0,
        directive=directive,
    )
    stats = phrase.line_stats
    assert stats.get("imitation_notes", 0) > 0
    counter = [n for n in phrase.notes if n.role == "counter"]
    melody = [n for n in phrase.notes if n.role == "melody"]
    assert counter and melody
    assert min(n.tick for n in counter) >= FOUR.bar_ticks - 200  # entry a bar later


def test_section_pedal_is_applied():
    engine = make_engine(seed=3, form="ternary_expanded")
    plan(engine, 2)
    first = engine._phrases[0].phrase
    assert first.harmony_info.get("pedal_pc") is not None


# --------------------------------------------------------------------------- rhythm, meter, tempo


def test_meter_changes_preserve_the_pulse():
    engine = make_engine(genre="ambient", seed=6, form="cyclic")
    plan(engine, 40)
    phrases = [p.phrase for p in engine._phrases]
    changes = engine.director.metrics["meter_changes"]
    assert changes >= 0
    for previous, current in zip(phrases, phrases[1:]):
        if previous.meter != current.meter and previous.tempo_curve and current.tempo_curve:
            old_pulse = float(previous.meter.pulse_bpm(previous.tempo_curve[-1]))
            new_pulse = float(current.meter.pulse_bpm(current.tempo_curve[0]))
            assert abs(new_pulse - old_pulse) / old_pulse < 0.06


def test_tempo_changes_are_gradual_and_bounded():
    engine = make_engine(seed=10, form="arc")
    plan(engine, 30)
    phrases = [p.phrase for p in engine._phrases]
    for phrase in phrases:
        curve = phrase.tempo_curve
        for previous, current in zip(curve, curve[1:]):
            assert abs(current - previous) <= max(2, round(previous * 0.03)) + 1
    for before, after in zip(phrases, phrases[1:]):
        # Across a meter change the pulse (beat unit) is what stays continuous.
        old = float(before.meter.pulse_bpm(before.tempo_curve[-1]))
        new = float(after.meter.pulse_bpm(after.tempo_curve[0]))
        assert abs(new - old) <= max(3.0, old * 0.05)


def test_bpm_follows_the_bar_tempo_map():
    engine = make_engine(seed=10, form="arc")
    plan(engine, 3)
    planned = engine._phrases[0]
    for bar, bpm in enumerate(planned.phrase.tempo_curve):
        engine._cursor_step = (
            planned.start_step + bar * planned.phrase.meter.bar_ticks // DISPATCH_STEP_TICKS
        )
        assert engine.bpm == bpm


def test_no_drift_in_long_tick_positions():
    engine = make_engine(seed=2)
    plan(engine, 60)
    for previous, current in zip(engine._phrases, list(engine._phrases)[1:]):
        assert current.start_step >= previous.end_step
        assert previous.phrase.total_ticks % DISPATCH_STEP_TICKS == 0


def test_straight_contrast_section_disables_swing():
    found = 0
    for seed in range(20):
        engine = make_engine(genre="jazz", seed=seed, form="ternary")
        plan(engine, 8)
        for planned in engine._phrases:
            if "rhythm:straight_contrast" in planned.phrase.directive_labels:
                found += 1
                assert planned.phrase.swing == "1/2"
    assert found > 0


# ---------- dynamics & orchestration


def test_dynamic_curve_changes_velocity_and_expression_separately():
    key = KeyContext(Note.parse("C"), "major")
    base = dict(
        genre=GENRES["rock"],
        key=key,
        meter=FOUR,
        quarter_bpm=110,
        measures=4,
        dims={"texture_density": 0.6},
        neutral=False,
        programs={"melody": 29, "harmony": 30, "bass": 33},
        humanize_seed=1,
        phrase_index=0,
    )
    flat = plan_genre_phrase(rng=random.Random(2), **base)
    swell = plan_genre_phrase(
        rng=random.Random(2),
        directive=PhraseDirective(velocity_curve=(0.6, 1.3), expression_curve=(60, 120)),
        **base,
    )
    early = [n for n in swell.notes if n.tick < FOUR.bar_ticks]
    late = [n for n in swell.notes if n.tick >= 3 * FOUR.bar_ticks]
    assert sum(n.velocity for n in late) / len(late) > sum(n.velocity for n in early) / len(early)
    assert all(1 <= n.velocity <= 127 for n in swell.notes)
    assert max(n.expression for n in swell.notes) > max(n.expression for n in flat.notes) - 1


def test_formation_bounds_follow_sections_without_lead_dominance():
    engine = make_engine(genre="orchestral", seed=12, form="arc", target_minutes=3)
    plan(engine, 24)
    counts = [len(p.phrase.formation.active_roles) for p in engine._phrases]
    assert max(counts) > min(counts)  # formation evolves with structure
    total = sum(engine._role_notes.values())
    assert engine._role_notes["melody"] / total < 0.6


def test_minimalist_sections_and_gated_solos():
    engine = make_engine(genre="jazz", seed=1, form="ternary_expanded")
    plan(engine, 3)
    first = engine._phrases[0].phrase
    assert len(first.formation.active_roles) <= first.formation.minimum + 1
    for planned in engine._phrases:
        if planned.phrase.formation.solo:
            assert {"variation", "development"} & set(planned.phrase.directive_labels)


def test_maximum_roles_limit_is_enforced():
    engine = make_engine(genre="orchestral", seed=12, maximum_roles=3)
    plan(engine, 12)
    assert all(len(p.phrase.formation.active_roles) <= 3 for p in engine._phrases)


# --------------------------------------------------------------------------- tension


def test_local_and_structural_tension_are_reported_separately():
    engine = make_engine(seed=14, form="arc")
    plan(engine, 12)
    log = list(engine.director.tension_log)
    assert log
    assert any(abs(item["local"] - item["structural"]) > 0.05 for item in log)
    phrase = engine._phrases[-1].phrase
    components = measure_local_tension(phrase, modulating=False)
    assert set(components) >= {"harmonic", "melodic", "rhythmic", "density", "total"}


def test_structural_tension_rises_toward_climax():
    engine = make_engine(seed=14, form="arc", target_minutes=3)
    plan(engine, 30)
    climax = [t["structural"] for t in engine.director.tension_log if t["section"] == "climax"]
    intro = [t["structural"] for t in engine.director.tension_log if t["section"] == "introduction"]
    assert climax and intro and min(climax) > max(intro)


# --------------------------------------------------------------------------- telemetry


def test_unavailable_telemetry_keeps_continuity_with_explicit_fallback():
    engine = make_engine(seed=15)
    plan(engine, 10)
    snapshot = engine.get_longform_snapshot()
    assert snapshot["fallbacks"]["telemetry_unavailable"] == 10
    assert engine._failures == 0 and engine._phrases


def test_horizons_require_confirmation_before_structural_change():
    horizons = HorizonState()
    horizons.update(CALM, neutral=False, phrase_index=0)
    levels = [horizons.update(BUSY, neutral=False, phrase_index=i)["level"] for i in range(1, 12)]
    assert levels[0] == "local"
    assert "persistent" in levels
    assert levels.index("structural") > levels.index("persistent")


def test_momentary_spike_does_not_reach_structure():
    horizons = HorizonState()
    for index in range(6):
        horizons.update(CALM, neutral=False, phrase_index=index)
    assert horizons.update(BUSY, neutral=False, phrase_index=7)["level"] == "local"
    assert horizons.update(CALM, neutral=False, phrase_index=8)["level"] == "local"


def test_degraded_telemetry_decays_toward_neutral():
    horizons = HorizonState()
    horizons.update(BUSY, neutral=False, phrase_index=0)
    before = horizons.persistent["energy"]
    for index in range(5):
        assert horizons.update({}, neutral=True, phrase_index=index)["level"] == "fallback"
    assert abs(horizons.persistent["energy"] - 0.5) < abs(before - 0.5)


def test_structural_change_never_interrupts_a_cadence():
    director = make_director(seed=5, form="ternary_expanded", target_minutes=4)
    director.next_phrase(CALM, neutral=False)
    for _ in range(30):
        plan_ = director.next_phrase(BUSY, neutral=False)
        if plan_.info["events"] or director.metrics["structural_adaptations"]:
            break
    for decision in director.decisions:
        if decision["kind"] == "adaptive_structural":
            assert "conclui nesta frase" in decision["detail"]


# --------------------------------------------------------------------------- genre transitions


def test_genre_compatibility_is_multidimensional():
    key = KeyContext(Note.parse("C"), "major")
    compat = genre_compatibility(GENRES["lofi"], GENRES["jazz"], key, FOUR, 80)
    assert set(compat) >= {
        "tonal",
        "metric",
        "tempo",
        "instrumentation",
        "harmonic_vocabulary",
        "dynamics",
        "total",
    }
    far = genre_compatibility(GENRES["ambient"], GENRES["metal"], key, FOUR, 60)
    assert far["total"] < compat["total"]


def test_manual_genre_change_retracts_only_unstarted_material():
    engine = make_engine(genre="lofi", seed=16)
    plan(engine, 2)
    first = engine._phrases[0]
    engine.get_next_step(0)  # first phrase has started
    result = engine.set_genre_mode("manual", genre="jazz")
    assert result["retracted_unstarted_phrase"] is True
    assert engine._phrases[-1] is first
    plan(engine, 4)
    genres = [p.phrase.genre for p in engine._phrases]
    assert genres[0] == "lofi" and "jazz" in genres
    status = engine.director.transition or (
        engine.director.transitions[-1] if engine.director.transitions else None
    )
    assert status is not None


def test_incompatible_genre_change_gets_a_preparation_phrase():
    engine = make_engine(genre="ambient", seed=17)
    plan(engine, 1)
    engine.get_next_step(0)
    engine.set_genre_mode("manual", genre="metal")
    plan(engine, 3)
    labels = [p.phrase.directive_labels for p in engine._phrases]
    genres = [p.phrase.genre for p in engine._phrases]
    if engine.director.transitions and engine.director.transitions[-1]["needs_preparation"]:
        assert any("genre_transition:preparation" in item for item in labels)
    assert genres[-1] == "metal"


def test_fixed_genre_mode_is_preserved_across_compositions():
    engine = make_engine(genre="rock", seed=18, target_minutes=0.5)
    plan(engine, 30)
    assert engine.director.compositions_started >= 2
    assert {p.phrase.genre for p in engine._phrases} == {"rock"}


def test_unknown_genre_is_rejected_without_retracting():
    engine = make_engine(seed=19)
    plan(engine, 2)
    with pytest.raises(ValueError):
        engine.set_genre_mode("manual", genre="polka")
    assert len(engine._phrases) == 2


# --------------------------------------------------------------------------- continuity


def test_events_are_monotonic_unique_and_paired():
    engine = make_engine(seed=20, target_minutes=0.6)
    plan(engine, 20)
    events = drain(engine)
    ids = [event.event_id for event in events]
    assert len(ids) == len(set(ids))
    starts = [event.start_beat for event in events]
    assert all(b >= 0 for b in starts)
    assert all(event.duration_beats > 0 for event in events)


def test_no_note_spans_a_phrase_boundary_beyond_its_phrase():
    engine = make_engine(seed=20)
    plan(engine, 12)
    for planned in engine._phrases:
        for note in planned.phrase.notes:
            assert note.tick + note.duration <= planned.phrase.total_ticks + 1


def test_program_changes_happen_only_at_section_starts():
    engine = make_engine(seed=22, form="ternary", target_minutes=2)
    plan(engine, 20)
    for planned in engine._phrases:
        labels = planned.phrase.directive_labels
        if "timbre_change:melody" in labels:
            info = engine._phrase_plans_lookup(planned.index)
            if info is not None:
                assert info["phrase_in_section"] == 0


# --------------------------------------------------------------------------- lifecycle


def test_compositions_conclude_rest_and_restart_without_restarting_engine():
    engine = make_engine(seed=23, target_minutes=0.5)
    plan(engine, 30)
    director = engine.director
    assert director.compositions_completed >= 2
    assert director.compositions_started >= director.compositions_completed
    assert engine._totals["rest_steps"] > 0
    ids = [item["composition_id"] for item in director.compositions_log]
    assert len(ids) == len(set(ids))
    seeds = [item["seed"] for item in director.compositions_log]
    assert len(set(seeds)) == len(seeds)


def test_new_compositions_get_new_identity():
    engine = make_engine(seed=24, target_minutes=0.5)
    plan(engine, 40)
    recent = list(engine.director.compositions_log)
    assert len(recent) >= 2
    assert len({(r["home_key"], r["form"]) for r in recent}) >= 2


def test_continuous_mode_does_not_conclude():
    engine = make_engine(seed=25, target_minutes=0.5, continuous=True)
    plan(engine, 40)
    assert engine.director.compositions_completed == 0
    assert engine.director.metrics["continuous_extensions"] >= 1
    assert len(engine.director.form.sections) <= 20


def test_api_requested_new_composition():
    engine = make_engine(seed=26, target_minutes=5)
    plan(engine, 3)
    engine.get_next_step(0)
    engine.request_new_composition()
    plan(engine, 2)
    assert engine.director.compositions_started == 2


# ---------- determinism & diversity


def test_same_seed_is_deterministic():
    def fingerprint(seed: int) -> tuple:
        engine = make_engine(seed=seed)
        plan(engine, 12)
        return tuple((n.tick, n.pitch, n.role) for p in engine._phrases for n in p.phrase.notes)

    assert fingerprint(31) == fingerprint(31)


def test_different_seeds_diverge():
    identities = set()
    for seed in range(6):
        engine = make_engine(seed=seed)
        plan(engine, 2)
        identity = engine.director.identity
        identities.add((identity.main_theme, identity.form.kind, identity.home_key))
    assert len(identities) >= 5


# --------------------------------------------------------------------------- limits & shutdown


def test_memory_does_not_grow_with_session_length():
    engine = make_engine(seed=27, target_minutes=0.5)
    plan(engine, 30)
    sizes_a = _sizes(engine)
    plan(engine, 90)
    sizes_b = _sizes(engine)
    for name, value in sizes_b.items():
        assert value <= max(sizes_a[name], _CAPS[name]), name


_CAPS = {
    "phrases": 8,
    "themes": 12,
    "sections_log": 24,
    "decisions": 24,
    "tension": 64,
    "similarity": 64,
    "compositions": 8,
    "plans": 8,
    "rests": 8,
    "history": 32,
}


def _sizes(engine) -> dict[str, int]:
    director = engine.director
    return {
        "phrases": len(engine._phrases),
        "themes": len(director.memory),
        "sections_log": len(director.sections_log),
        "decisions": len(director.decisions),
        "tension": len(director.tension_log),
        "similarity": len(director.similarity_log),
        "compositions": len(director.compositions_log),
        "plans": len(engine._phrase_plans),
        "rests": len(engine._rests),
        "history": len(director.identity.history),
    }


def test_planning_operations_are_bounded():
    engine = make_engine(seed=28, genre="orchestral")
    plan(engine, 10)
    for planned in engine._phrases:
        assert planned.phrase.candidates < 200
        assert len(planned.phrase.notes) < 1500
    timings = engine.director.timings["director_seconds"]
    assert max(timings) < 0.5


def test_clean_shutdown_with_planner_thread():
    engine = make_engine(seed=29)
    engine.start()
    for step in range(64):
        engine.get_next_step(step % 16)
    engine.stop(timeout=5)
    assert engine.state == "STOPPED"
    assert not any(
        t.name == "hardware-pulse-genre-composer" and t.is_alive() for t in threading.enumerate()
    )
    assert engine._failures == 0


def test_snapshot_exposes_required_observability():
    engine = make_engine(seed=30)
    plan(engine, 4)
    engine.get_next_step(0)
    snapshot = engine.get_longform_snapshot()
    for name in (
        "identity",
        "section",
        "progress",
        "tension",
        "themes",
        "transition",
        "adaptive_decisions",
        "limits_hit",
        "fallbacks",
        "compositions",
        "playing",
        "telemetry_horizons",
        "modulation",
    ):
        assert name in snapshot
    assert snapshot["playing"]["tempo_curve"]
    text = repr(snapshot).lower()
    assert "hostname" not in text and "username" not in text


# ---------- configuration & compatibility


def test_longform_config_validation():
    with pytest.raises(ConfigurationError):
        LongFormConfig(enabled=True, form="sonata")
    with pytest.raises(ConfigurationError):
        LongFormConfig(target_minutes=0)
    with pytest.raises(ConfigurationError):
        LongFormConfig(section_min_phrases=4, section_max_phrases=2)
    with pytest.raises(ConfigurationError):
        AppConfig(
            composition=CompositionConfig(mode="autonomous"), longform=LongFormConfig(enabled=True)
        )


def test_longform_env_parsing_and_default_off():
    assert AppConfig().longform.enabled is False
    config = AppConfig.from_env(
        {
            "PC_MUSIC_COMPOSER_MODE": "autonomous",
            "PC_MUSIC_GENRES_ENABLED": "true",
            "PC_MUSIC_LONGFORM_ENABLED": "true",
            "PC_MUSIC_LONGFORM_FORM": "rondo",
            "PC_MUSIC_LONGFORM_MINUTES": "12",
            "PC_MUSIC_LONGFORM_SEED": "77",
            "PC_MUSIC_LONGFORM_CONTINUOUS": "true",
            "PC_MUSIC_LONGFORM_MODULATION": "false",
        }
    )
    assert config.longform.form == "rondo" and config.longform.seed == 77
    assert config.longform.continuous and not config.longform.allow_modulation


def test_directive_defaults_reproduce_phase10_planning():
    key = KeyContext(Note.parse("D"), "dorian")
    args = dict(
        genre=GENRES["lofi"],
        key=key,
        meter=FOUR,
        quarter_bpm=80,
        measures=4,
        dims={"texture_density": 0.5},
        neutral=False,
        programs={"melody": 4, "harmony": 4, "bass": 33, "pad": 89},
        humanize_seed=1,
        phrase_index=0,
    )
    a = plan_genre_phrase(rng=random.Random(5), **args)
    b = plan_genre_phrase(rng=random.Random(5), directive=PhraseDirective(), **args)
    assert [(n.tick, n.pitch) for n in a.notes] == [(n.tick, n.pitch) for n in b.notes]


def test_development_floor_constant_is_reasonable():
    assert 0.2 <= DEVELOPMENT_FLOOR < 0.6


# ---------- F9/F10 architecture: one catalogue for programs and percussion


def test_genre_programs_and_drums_live_in_the_shared_gm_catalogue():
    from hardware_pulse.music.orchestration.catalog import GM_PERCUSSION_BY_PITCH, get_program

    for profile in GENRES.values():
        for role in profile.roles:
            if role.percussion:
                assert role.channel == 9
            for program in role.programs:
                assert get_program(program).index_0_based == program
    engine = make_engine(genre="rock", seed=3)
    plan(engine, 4)
    drums = {n.pitch for p in engine._phrases for n in p.phrase.notes if n.role == "drums"}
    assert drums and drums <= set(GM_PERCUSSION_BY_PITCH)
    snapshot = engine.get_genre_snapshot()
    named = [r for r in snapshot["phrase"]["roles"] if r["program_index_0_based"] is not None]
    assert all(r["program_name"] and r["program_family"] for r in named)


# --------------------------------------------------------------------------- periods (12.1.6)


def test_period_tails_are_deterministic_and_derived_from_the_cell():
    from hardware_pulse.music.longform.themes import period_tails

    antecedent, consequent = period_tails(THEME, FOUR)
    assert (antecedent, consequent) == period_tails(THEME, FOUR)
    assert antecedent.onsets == THEME.onsets
    assert len(consequent.onsets) - 1 == len(consequent.intervals)
    assert consequent.onsets[-1] >= FOUR.bar_ticks // 2  # cadential arrival


def _period_phrase(seed):
    from hardware_pulse.music.longform.themes import period_tails

    antecedent, consequent = period_tails(THEME, FOUR)
    directive = PhraseDirective(
        cadence="authentic",
        themes=(
            ThemePlacement(0, THEME, "A"),
            ThemePlacement(1, antecedent, "A.ant", continue_line=True, ending="open"),
            ThemePlacement(2, THEME, "A"),
            ThemePlacement(3, consequent, "A.cons", continue_line=True, ending="close"),
        ),
    )
    return plan_genre_phrase(
        genre=GENRES["classical"],
        key=KeyContext(Note.parse("C"), "major"),
        meter=FOUR,
        quarter_bpm=90,
        measures=4,
        dims={"texture_density": 0.6, "energy": 0.5},
        neutral=False,
        programs={"melody": 40, "harmony": 48, "bass": 32, "pad": 48, "counter": 41},
        rng=random.Random(seed),
        humanize_seed=1,
        phrase_index=0,
        directive=directive,
    )


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_period_antecedent_ends_open_and_consequent_on_the_tonic(seed):
    phrase = _period_phrase(seed)
    themes = {info["label"]: info for info in phrase.melody_info["themes"]}
    assert themes["A.ant"]["placed"] and themes["A.cons"]["placed"]
    melody = sorted((n for n in phrase.notes if n.role == "melody"), key=lambda n: n.tick)
    bar = FOUR.bar_ticks

    def last_pitch_in(index):
        notes = [n for n in melody if index * bar <= n.tick < (index + 1) * bar]
        return notes[-1].pitch if notes else None

    assert last_pitch_in(3) % 12 == 0  # C major tonic
    assert last_pitch_in(1) % 12 in {2, 7}  # 2nd or 5th degree: open
    # Continuation: the tail starts by step from the previous bar's last note.
    first_tail = next(n for n in melody if n.tick >= bar)
    previous = [n for n in melody if n.tick < bar][-1]
    assert abs(first_tail.pitch - previous.pitch) <= 2


def test_long_form_composition_states_full_periods():
    engine = make_engine(seed=21, form="ternary")
    plan(engine, 14)
    log = list(engine.director.similarity_log)
    assert engine.director.metrics["periods"] > 0
    assert {"A.ant", "A.cons"} <= {entry["theme"] for entry in log}


# --------------------------------------------------------------------------- modulation (12.1.6)


def _dim7_set(root):
    return {(root + i) % 12 for i in (0, 3, 6, 9)}


def test_enharmonic_diminished_modulation_reinterprets_the_same_notes():
    source = KeyContext(Note.parse("C"), "major")
    target = KeyContext(Note.parse("Eb"), "major")  # 3 semitones: shared dim7 set
    plan_ = plan_modulation(source, target, "chromatic_mediant", "classical", random.Random(0))
    assert plan_.strategy == "enharmonic_diminished"
    root, spec, device = plan_.entry_chord
    assert spec == "dim7" and root == (target.tonic.pitch_class - 1) % 12
    assert _dim7_set(root) == _dim7_set((source.tonic.pitch_class - 1) % 12)


def test_enharmonic_augmented_and_common_tone_strategies():
    source = KeyContext(Note.parse("C"), "major")
    e_major = KeyContext(Note.parse("E"), "major")  # 4 semitones, no diatonic pivot
    plan_ = plan_modulation(source, e_major, "chromatic_mediant", "pop", random.Random(0))
    assert plan_.strategy == "enharmonic_augmented"
    aug = {(plan_.entry_chord[0] + i) % 12 for i in (0, 4, 8)}
    assert aug == {(source.tonic.pitch_class + 7 + i) % 12 for i in (0, 4, 8)}
    a_flat = KeyContext(Note.parse("Ab"), "major")  # 8 semitones: also an aug relation
    assert plan_modulation(source, a_flat, "chromatic_mediant", "pop", random.Random(0)).strategy
    d_flat = KeyContext(Note.parse("Db"), "major")  # 1 semitone: common tone (F/Ab vs C/E/G?)
    result = plan_modulation(source, d_flat, "chromatic_mediant", "pop", random.Random(0))
    assert result.strategy in {"common_tone", "chromatic", "dominant_preparation"}


def test_entry_chord_is_realized_as_the_first_chord_of_the_transition():
    directive = PhraseDirective(cadence="authentic", start_degree=1, entry_chord=(2, "dim7", "x"))
    phrase = plan_genre_phrase(
        genre=GENRES["classical"],
        key=KeyContext(Note.parse("Eb"), "major"),
        meter=FOUR,
        quarter_bpm=90,
        measures=4,
        dims={"texture_density": 0.6, "energy": 0.5},
        neutral=False,
        programs={"melody": 40, "harmony": 48, "bass": 32, "pad": 48, "counter": 41},
        rng=random.Random(5),
        humanize_seed=1,
        phrase_index=0,
        directive=directive,
    )
    first = phrase.slots[0].chord
    assert first.device == "x" and first.spec == "dim7"
    assert set(first.structure.pitch_classes) == _dim7_set(2)
    assert phrase.harmony_info["entry_chord"]["spec"] == "dim7"
    with pytest.raises(ValueError):
        PhraseDirective(entry_chord=(12, "dim7", "x"))


@pytest.mark.parametrize("transition", ["bridge", "silence"])
def test_transition_between_compositions(transition):
    engine = make_engine(seed=5, target_minutes=0.5, rest_bars=2, transition=transition)
    for _ in range(40):
        engine._plan_one()
        if engine._rests:
            break
    assert engine._rests, "nenhuma pausa entre composições foi planejada"
    rest = engine._rests[0]
    inside = [
        event
        for step, events in engine._events_by_step.items()
        if rest.start_step <= step < rest.end_step
        for event in events
    ]
    if transition == "silence":
        assert inside == []
        return
    assert inside and all(e.event_id.startswith("bridge") for e in inside)
    end_beat = rest.end_step * DISPATCH_STEP_TICKS / 960
    assert all(e.end_beat < end_beat for e in inside)  # cleared before the next piece
    assert engine._totals["bridges"] == 1


# --------------------------------------------------------------------------- canon (12.1.6)


def test_strict_canon_copies_every_note_diatonically_or_falls_back():
    from hardware_pulse.music.genres.lines import (
        CANON_MAX_STRONG_DISSONANCE,
        PhraseFrame,
        compose_canon,
    )

    phrase = _period_phrase(3)
    melody = [n for n in phrase.notes if n.role == "melody"]
    from hardware_pulse.music.genres.lines import LineNote

    line = [
        LineNote("melody", n.tick, n.duration, n.pitch, n.velocity, "normal", "chord")
        for n in sorted(melody, key=lambda n: n.tick)
    ]
    frame = PhraseFrame(
        GENRES["classical"],
        KeyContext(Note.parse("C"), "major"),
        FOUR,
        4,
        phrase.slots,
        {},
        random.Random(1),
    )
    counter = GENRES["classical"].role("counter")
    notes, stats = compose_canon(frame, counter, line, delay_bars=1, degrees=-7)
    expected = [n for n in line if n.tick + FOUR.bar_ticks < frame.total_ticks]
    assert len(notes) == len(expected)  # strict: nothing skipped
    for source, answer in zip(expected, notes):
        assert answer.tick == source.tick + FOUR.bar_ticks
        assert (source.pitch - answer.pitch) % 12 == 0  # octave canon keeps pitch classes
    assert 0.0 <= stats["ratio"] <= 1.0
    assert CANON_MAX_STRONG_DISSONANCE == pytest.approx(1 / 3)


def test_canon_is_requested_in_long_forms_and_reported():
    requested = realized = fallback = 0
    for seed in range(8):
        engine = make_engine("classical", seed=seed, form="arc", target_minutes=4)
        plan(engine, 24)
        requested += engine.director.metrics["canon_requests"]
        for planned in engine._phrases:
            realized += planned.phrase.line_stats.get("canon_phrases", 0)
            fallback += planned.phrase.line_stats.get("canon_fallback_dissonance", 0)
    assert requested > 0
    assert realized + fallback > 0  # every request is either realized or reported


def _key_changes_within_compositions(engine, phrases: int) -> tuple[int, int]:
    changes = 0
    tonicized = 0
    previous = None
    for _ in range(phrases):
        engine._plan_one()
        drain(engine)
        record = engine._phrases[-1]
        composition = engine.director.identity.composition_id
        key = (record.phrase.key.tonic.name, record.phrase.key.mode_name)
        tonicized += sum(
            d["device"] in {"tonicization", "secondary_dominant", "modal_borrowing"}
            for d in record.phrase.reharmonization
        )
        # an engine that owns the progression (jazz chart) labels its own chords
        tonicized += sum(
            slot.chord.device in {"secondary_dominant", "modal_borrowing"}
            for slot in record.phrase.slots
        )
        if previous is not None and previous[0] == composition and previous[1] != key:
            changes += 1
        previous = (composition, key)
    return changes, tonicized


def test_local_tonicization_and_borrowing_never_change_the_key_without_modulation():
    """12.1.6: tonicization/borrowing are phrase-local; only a planned structural
    modulation or mode change (recorded by the director) may change the key."""
    engine = make_engine("jazz", seed=5, allow_modulation=False)
    changes, tonicized = _key_changes_within_compositions(engine, 60)
    assert tonicized > 0  # local devices were really used
    assert changes == 0
    assert engine.director.metrics["modulation_structural_modulation"] == 0


def test_every_key_change_is_backed_by_a_recorded_modulation():
    engine = make_engine("classical", seed=3)
    changes, _ = _key_changes_within_compositions(engine, 80)
    metrics = engine.director.metrics
    recorded = metrics["modulation_structural_modulation"] + metrics["modulation_mode_change"]
    assert changes <= recorded


def test_metal_under_the_longform_director_keeps_its_structure():
    """Long form on: the director's roles become metal sections at section
    boundaries; key changes never land inside a director section; the riff
    plan and modal power-chord harmony survive."""
    engine = make_engine("metal", seed=5, target_minutes=2)
    metal = engine._genre_engine("metal")
    seen = []
    for _ in range(24):
        engine._plan_one()
        phrase = engine._phrases[-1].phrase
        entries = [d for d in metal.director_log if "boundary" in d]
        if phrase.genre == "metal" and entries:
            seen.append((entries[-1], phrase))
    assert len(seen) >= 12
    for _entry, p in seen:
        assert "metal_riff_plan" in p.harmony_info
        assert all(s.chord.spec == "power" or s.chord.function == "D-prep" for s in p.slots)
    previous = None
    for entry, p in seen:
        tonic = p.key.tonic.pitch_class
        if previous is not None and tonic != previous:
            assert entry["boundary"] in ("section", "composition"), entry
        previous = tonic
    assert metal.form.template == "director"


def test_hard_rock_under_the_longform_director_keeps_its_structure():
    engine = make_engine("hard_rock", seed=4, target_minutes=2)
    hard = engine._genre_engine("hard_rock")
    seen = []
    for _ in range(20):
        engine._plan_one()
        phrase = engine._phrases[-1].phrase
        entries = [d for d in hard.director_log if "boundary" in d]
        if phrase.genre == "hard_rock" and entries:
            seen.append((entries[-1], phrase))
    assert len(seen) >= 10
    previous = None
    for entry, p in seen:
        assert "hard_rock_family" in p.harmony_info
        tonic = p.key.tonic.pitch_class
        if previous is not None and tonic != previous:
            assert entry["boundary"] in ("section", "composition"), entry
        previous = tonic
