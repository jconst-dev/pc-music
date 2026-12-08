"""Phase 12.1: transformation-aware thematic similarity (procedural)."""

import random
import sys
from pathlib import Path

import hardware_pulse.config  # noqa: F401  (import order: avoids genres<->config cycle)
from hardware_pulse.music.genres.lines import Motif
from hardware_pulse.music.genres.profiles import GENRES
from hardware_pulse.music.longform.thematic_similarity import thematic_similarity
from hardware_pulse.music.longform.themes import (
    CELL_TRANSFORMS,
    generate_theme,
    related_similarity,
    transform,
)

THEME = Motif((0, 480, 720, 960, 1440, 1920), (2, 2, -1, -3, 5))


def test_identity_and_bounds():
    match = thematic_similarity(THEME, THEME)
    assert match.score == 1.0 and match.relation == "direct" and match.containment == 1.0


def test_transposition_and_register_are_invisible_to_interval_cells():
    # Placement-level transposition/register change keeps the interval cell.
    moved = Motif(THEME.onsets, THEME.intervals, "register_change")
    assert thematic_similarity(THEME, moved).score == 1.0


def test_uniform_augmentation_and_diminution_keep_rhythmic_proportions():
    slower = Motif(tuple(t * 2 for t in THEME.onsets), THEME.intervals)
    faster = Motif(tuple(t // 2 for t in THEME.onsets), THEME.intervals)
    assert thematic_similarity(THEME, slower).score == 1.0
    assert thematic_similarity(THEME, faster).score == 1.0


def test_mirror_relations_are_identified():
    meter = (
        GENRES["classical"].meters[0][0]
        if "classical" in GENRES
        else next(iter(GENRES.values())).meters[0][0]
    )
    cell = Motif((0, 480, 720, 960, 1440), (2, 2, -1, -3))
    inverted = transform(cell, "inversion", meter, random.Random(1))
    retro = transform(cell, "retrograde", meter, random.Random(1))
    retro_inv = Motif(retro.onsets, tuple(-v for v in retro.intervals))
    assert thematic_similarity(cell, inverted).relation == "inversion"
    assert thematic_similarity(cell, inverted).score == 1.0
    # The first retrograde step's duration (the source's last note) is not
    # observable from the source cell, so the match is near, not exactly, 1.
    for variant, relation in ((retro, "retrograde"), (retro_inv, "retrograde_inversion")):
        match = thematic_similarity(cell, variant)
        assert match.relation == relation and match.score >= 0.95


def test_fragment_is_fully_contained_but_not_the_whole_cell():
    fragment = Motif(THEME.onsets[:4], THEME.intervals[:3])
    match = thematic_similarity(THEME, fragment)
    assert match.containment == 1.0
    assert match.coverage < 1.0 and match.score < 1.0
    assert match.evidence_steps == 3


def test_ornament_note_merges_back_into_the_interval():
    ornamented = Motif((0, 240, 480, 720, 960, 1440, 1920), (1, 1, 2, -1, -3, 5))
    assert thematic_similarity(THEME, ornamented).containment >= 0.85


def test_new_metric_ranks_transformations_above_independent_themes_better_than_legacy():
    # Small fixed sample of the evaluation in tools/phase12_1_similarity_eval.py:
    # probability that a transformation outranks an independent theme (AUC).
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from phase12_1_similarity_eval import auc

    related_new, related_old, unrelated_new, unrelated_old = [], [], [], []
    for genre in list(GENRES.values())[:4]:
        meter = genre.meters[0][0]
        rng = random.Random(f"regression:{genre.name}")
        themes = [
            generate_theme(genre, meter, rng, density=0.6, contour_bias=0, label=str(i))
            for i in range(12)
        ]
        for a, b in zip(themes, themes[1:]):
            unrelated_new.append(thematic_similarity(a, b).containment)
            unrelated_old.append(related_similarity(a, b)[0])
        for theme in themes:
            for name in CELL_TRANSFORMS:
                variant = transform(theme, name, meter, rng)
                if variant.intervals == theme.intervals and variant.onsets == theme.onsets:
                    continue
                related_new.append(thematic_similarity(theme, variant).containment)
                related_old.append(related_similarity(theme, variant)[0])
    new, old = auc(related_new, unrelated_new), auc(related_old, unrelated_old)
    assert new > old
    assert new >= 0.8


def test_development_floor_keeps_legitimate_transformations_and_rejects_many_unrelated():
    # Seeds disjoint from the calibration (1-4) and held-out (101-104) sets.
    from hardware_pulse.music.longform.director import DEVELOPMENT_CONTAINMENT_FLOOR

    kept = total = unrelated_accepted = unrelated_total = 0
    for genre in GENRES.values():
        meter = genre.meters[0][0]
        rng = random.Random(f"floor:{genre.name}:907")
        themes = [
            generate_theme(
                genre, meter, rng, density=rng.uniform(0.2, 0.9), contour_bias=0, label=str(i)
            )
            for i in range(10)
        ]
        for a, b in zip(themes, themes[1:]):
            unrelated_total += 1
            unrelated_accepted += (
                thematic_similarity(a, b).containment >= DEVELOPMENT_CONTAINMENT_FLOOR
            )
        for theme in themes:
            for name in CELL_TRANSFORMS:
                variant = transform(theme, name, meter, rng)
                if variant.intervals == theme.intervals and variant.onsets == theme.onsets:
                    continue
                total += 1
                kept += thematic_similarity(theme, variant).containment >= (
                    DEVELOPMENT_CONTAINMENT_FLOOR
                )
    assert kept / total >= 0.97
    assert unrelated_accepted / unrelated_total <= 0.4
