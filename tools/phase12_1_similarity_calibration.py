"""Phase 12.1.6: evidence for the thematic similarity floors (development 0.3, return 0.7).

A floor is useful only if it separates *related* material (transformations of the same
theme) from *unrelated* material (independently generated themes of the same genre and
meter). This tool measures both distributions with the real generator, transformations
and similarity functions, and reports for each floor:

- true acceptance: share of transformations at or above the floor;
- false acceptance: share of unrelated pairs at or above the floor.

Usage: python tools/phase12_1_similarity_calibration.py --seeds 1 2 3 4 --out sim.json
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import hardware_pulse.config  # noqa: E402,F401  (import order: avoids genres<->config cycle)
from hardware_pulse.music.genres.profiles import GENRES  # noqa: E402
from hardware_pulse.music.longform.director import (  # noqa: E402
    DEVELOPMENT_FLOOR,
    RETURN_FLOOR,
)
from hardware_pulse.music.longform.themes import (  # noqa: E402
    generate_theme,
    related_similarity,
    similarity,
    transform,
)

TRANSFORMS = (
    "inversion",
    "retrograde",
    "augmentation",
    "diminution",
    "fragmentation",
    "extension",
    "rhythmic_variation",
    "melodic_variation",
    "metric_displacement",
    "ornamentation",
)
LIGHT = ("rhythmic_variation", "melodic_variation", "ornamentation", "metric_displacement")


def share(values: list[float], floor: float) -> float:
    return round(sum(1 for v in values if v >= floor) / max(1, len(values)), 3)


def describe(values: list[float]) -> dict:
    if not values:
        return {}
    ordered = sorted(values)
    return {
        "n": len(values),
        "p10": round(ordered[int(0.1 * (len(ordered) - 1))], 3),
        "p50": round(statistics.median(ordered), 3),
        "p90": round(ordered[int(0.9 * (len(ordered) - 1))], 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4])
    parser.add_argument("--themes", type=int, default=40)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    related: dict[str, list[float]] = {name: [] for name in TRANSFORMS}
    related_direct: dict[str, list[float]] = {name: [] for name in TRANSFORMS}
    unrelated_related: list[float] = []
    unrelated_direct: list[float] = []
    for genre in GENRES.values():
        meter = genre.meters[0][0]
        for seed in args.seeds:
            rng = random.Random(seed * 7919 + hash(genre.name) % 1000)
            themes = [
                generate_theme(
                    genre,
                    meter,
                    rng,
                    density=rng.uniform(0.3, 0.8),
                    contour_bias=rng.choice((-1, 0, 1)),
                    label=f"t{i}",
                )
                for i in range(args.themes)
            ]
            for a, b in zip(themes, themes[1:]):
                unrelated_related.append(related_similarity(a, b)[0])
                unrelated_direct.append(similarity(a, b))
            for theme in themes:
                for name in TRANSFORMS:
                    variant = transform(theme, name, meter, rng)
                    related[name].append(related_similarity(theme, variant)[0])
                    related_direct[name].append(similarity(theme, variant))
    all_related = [v for values in related.values() for v in values]
    light_direct = [v for name in LIGHT for v in related_direct[name]]
    result = {
        "floors": {"development": DEVELOPMENT_FLOOR, "return": RETURN_FLOOR},
        "development_floor": {
            "metric": "related_similarity (transform-aware)",
            "true_acceptance_all_transforms": share(all_related, DEVELOPMENT_FLOOR),
            "false_acceptance_unrelated": share(unrelated_related, DEVELOPMENT_FLOOR),
            "per_transform_true_acceptance": {
                name: share(values, DEVELOPMENT_FLOOR) for name, values in related.items()
            },
            "related": describe(all_related),
            "unrelated": describe(unrelated_related),
        },
        "return_floor": {
            "metric": "similarity (direct)",
            "true_acceptance_light_variations": share(light_direct, RETURN_FLOOR),
            "false_acceptance_unrelated": share(unrelated_direct, RETURN_FLOOR),
            "light": describe(light_direct),
            "unrelated": describe(unrelated_direct),
        },
        "sweep": {
            f"{floor:.2f}": {
                "dev_true": share(all_related, floor),
                "dev_false": share(unrelated_related, floor),
                "return_true": share(light_direct, floor),
                "return_false": share(unrelated_direct, floor),
            }
            for floor in (0.2, 0.25, 0.3, 0.35, 0.4, 0.5, 0.6, 0.7, 0.8)
        },
    }
    args.out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "sweep"}, indent=1))
    print(json.dumps(result["sweep"], indent=0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
