"""Phase 12.1: controlled evaluation of thematic similarity metrics.

Compares the legacy metrics (``similarity`` direct and ``related_similarity``)
with ``thematic_similarity`` on the *real* theme generator and transformations:

* related pairs: (theme, transform(theme)) for every cell transformation and
  for chained pairs of transformations;
* unrelated pairs: independently generated themes of the same genre and meter
  (hard negatives: same rhythmic and melodic language).

Protocol (declared before looking at results):

1. ROC AUC per transformation (probability that a related pair outscores an
   unrelated one; 0.5 = chance) on all seeds.
2. The threshold of each metric is the value that accepts at most 5 % of the
   unrelated pairs on the *calibration* seeds; true and false acceptance are
   then reported on disjoint *held-out* seeds. No threshold is tuned per
   transformation or to make a test pass.
3. Results are stratified by cell length (number of notes).

Usage: python tools/phase12_1_similarity_eval.py --out sim_eval.json
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import hardware_pulse.config  # noqa: E402,F401  (import order: avoids genres<->config cycle)
from hardware_pulse.music.genres.profiles import GENRES  # noqa: E402
from hardware_pulse.music.longform.thematic_similarity import thematic_similarity  # noqa: E402
from hardware_pulse.music.longform.themes import (  # noqa: E402
    CELL_TRANSFORMS,
    generate_theme,
    related_similarity,
    similarity,
    transform,
)

METRICS = {
    "legacy_direct": lambda a, b: similarity(a, b),
    "legacy_related": lambda a, b: related_similarity(a, b)[0],
    "thematic": lambda a, b: thematic_similarity(a, b).score,
    "thematic_containment": lambda a, b: thematic_similarity(a, b).containment,
}
# Combined decision: related if the whole-cell score OR the containment clears its
# own threshold; each threshold accepts at most 2.5 % of the calibration
# unrelated pairs (Bonferroni split of the 5 % budget, declared in advance).
COMBINED = ("thematic", "thematic_containment")
FALSE_ACCEPTANCE_TARGET = 0.05
KEEP_LEGITIMATE_MISS = 0.01  # development floor may reject at most 1 % of legitimate pairs


def length_band(notes: int) -> str:
    return "3-4" if notes <= 4 else "5-6" if notes <= 6 else "7-8"


def collect(seeds: list[int], themes_per_genre: int) -> dict:
    related: list[dict] = []
    unrelated: list[dict] = []
    for genre in GENRES.values():
        for meter, _weight in genre.meters:
            for seed in seeds:
                rng = random.Random(
                    f"{seed}:{genre.name}:{meter.numerator}/{meter.denominator}{meter.grouping}"
                )
                themes = [
                    generate_theme(
                        genre,
                        meter,
                        rng,
                        density=rng.uniform(0.2, 0.9),
                        contour_bias=rng.choice((-1, 0, 1)),
                        label=f"t{i}",
                    )
                    for i in range(themes_per_genre)
                ]
                for i, a in enumerate(themes):
                    for b in rng.sample(themes[:i] + themes[i + 1 :], 3):
                        unrelated.append(
                            {
                                "band": length_band(len(a.onsets)),
                                "a": a,
                                "b": b,
                                "kind": "unrelated",
                            }
                        )
                    for name in CELL_TRANSFORMS:
                        variant = transform(a, name, meter, rng)
                        related.append(
                            {"band": length_band(len(a.onsets)), "a": a, "b": variant, "kind": name}
                        )
                    first, second = rng.sample(CELL_TRANSFORMS, 2)
                    chained = transform(transform(a, first, meter, rng), second, meter, rng)
                    related.append(
                        {
                            "band": length_band(len(a.onsets)),
                            "a": a,
                            "b": chained,
                            "kind": "chained",
                        }
                    )
    for pair in related + unrelated:
        pair["scores"] = {name: fn(pair["a"], pair["b"]) for name, fn in METRICS.items()}
        pair["identical"] = (
            pair["a"].onsets == pair["b"].onsets and pair["a"].intervals == pair["b"].intervals
        )
    return {"related": related, "unrelated": unrelated}


def auc(positive: list[float], negative: list[float]) -> float | None:
    if not positive or not negative:
        return None
    ordered = sorted([(v, 1) for v in positive] + [(v, 0) for v in negative])
    # Mann-Whitney U with average ranks for ties.
    ranks: list[float] = [0.0] * len(ordered)
    i = 0
    while i < len(ordered):
        j = i
        while j + 1 < len(ordered) and ordered[j + 1][0] == ordered[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j) / 2 + 1
        i = j + 1
    rank_sum = sum(rank for rank, (_, label) in zip(ranks, ordered) if label == 1)
    n1, n0 = len(positive), len(negative)
    return round((rank_sum - n1 * (n1 + 1) / 2) / (n1 * n0), 4)


def threshold_for(negatives: list[float], target: float) -> float:
    ordered = sorted(negatives, reverse=True)
    allowed = int(target * len(ordered))
    # Smallest value strictly above the (allowed+1)-th highest negative.
    return ordered[allowed] + 1e-6 if allowed < len(ordered) else 0.0


def share(values: list[float], floor: float) -> float:
    return round(sum(v >= floor for v in values) / max(1, len(values)), 4)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--calibration-seeds", type=int, nargs="+", default=[1, 2, 3, 4])
    parser.add_argument("--heldout-seeds", type=int, nargs="+", default=[101, 102, 103, 104])
    parser.add_argument("--themes", type=int, default=30)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    calibration = collect(args.calibration_seeds, args.themes)
    heldout = collect(args.heldout_seeds, args.themes)
    kinds = (*CELL_TRANSFORMS, "chained")
    report: dict = {
        "protocol": {
            "false_acceptance_target": FALSE_ACCEPTANCE_TARGET,
            "calibration_seeds": args.calibration_seeds,
            "heldout_seeds": args.heldout_seeds,
            "themes_per_genre_meter_seed": args.themes,
            "pairs": {
                "calibration_related": len(calibration["related"]),
                "calibration_unrelated": len(calibration["unrelated"]),
                "heldout_related": len(heldout["related"]),
                "heldout_unrelated": len(heldout["unrelated"]),
            },
            "note": "pares em que a transformação devolveu a célula idêntica "
            "(fallback degenerado) são excluídos das taxas por transformação",
        },
        "metrics": {},
    }
    both = {
        "related": calibration["related"] + heldout["related"],
        "unrelated": calibration["unrelated"] + heldout["unrelated"],
    }
    for metric in METRICS:
        floor = threshold_for(
            [p["scores"][metric] for p in calibration["unrelated"]], FALSE_ACCEPTANCE_TARGET
        )
        negatives_all = [p["scores"][metric] for p in both["unrelated"]]
        entry: dict = {
            "threshold_at_5pct_calibration": round(floor, 4),
            "heldout_false_acceptance": share(
                [p["scores"][metric] for p in heldout["unrelated"]], floor
            ),
            "auc": {},
            "heldout_true_acceptance": {},
            "auc_by_length": {},
        }
        for kind in kinds:
            positives = [
                p["scores"][metric]
                for p in both["related"]
                if p["kind"] == kind and not p["identical"]
            ]
            entry["auc"][kind] = auc(positives, negatives_all)
            entry["heldout_true_acceptance"][kind] = share(
                [
                    p["scores"][metric]
                    for p in heldout["related"]
                    if p["kind"] == kind and not p["identical"]
                ],
                floor,
            )
        non_identical = [p for p in both["related"] if not p["identical"]]
        entry["auc"]["all"] = auc([p["scores"][metric] for p in non_identical], negatives_all)
        entry["heldout_true_acceptance"]["all"] = share(
            [p["scores"][metric] for p in heldout["related"] if not p["identical"]], floor
        )
        for band in ("3-4", "5-6", "7-8"):
            entry["auc_by_length"][band] = auc(
                [p["scores"][metric] for p in non_identical if p["band"] == band],
                [p["scores"][metric] for p in both["unrelated"] if p["band"] == band],
            )
        # Development-floor rule: keep >= 99 % of legitimate (non-identical)
        # transformations on the calibration seeds; report held-out rates.
        legit = sorted(p["scores"][metric] for p in calibration["related"] if not p["identical"])
        keep_floor = legit[int(KEEP_LEGITIMATE_MISS * len(legit))]
        entry["floor_keeping_99pct_legitimate"] = {
            "floor": round(keep_floor, 4),
            "heldout_true_acceptance": share(
                [p["scores"][metric] for p in heldout["related"] if not p["identical"]],
                keep_floor,
            ),
            "heldout_false_acceptance": share(
                [p["scores"][metric] for p in heldout["unrelated"]], keep_floor
            ),
        }
        report["metrics"][metric] = entry
    floors = {
        m: threshold_for(
            [p["scores"][m] for p in calibration["unrelated"]], FALSE_ACCEPTANCE_TARGET / 2
        )
        for m in COMBINED
    }

    def accepted(pair: dict) -> bool:
        return any(pair["scores"][m] >= floors[m] for m in COMBINED)

    def rate(pairs: list[dict]) -> float:
        return round(sum(accepted(p) for p in pairs) / max(1, len(pairs)), 4)

    report["combined_decision"] = {
        "rule": "score >= T_score OR containment >= T_containment (2,5 % cada)",
        "thresholds": {m: round(v, 4) for m, v in floors.items()},
        "calibration_false_acceptance": rate(calibration["unrelated"]),
        "heldout_false_acceptance": rate(heldout["unrelated"]),
        "heldout_true_acceptance": {
            kind: rate([p for p in heldout["related"] if p["kind"] == kind and not p["identical"]])
            for kind in kinds
        }
        | {"all": rate([p for p in heldout["related"] if not p["identical"]])},
    }
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report["combined_decision"], indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
