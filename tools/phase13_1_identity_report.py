"""Phase 13.1: style identity / variety / coherence / repetition report.

Calibrates the nearest-centroid classifier on one set of seeds and evaluates
on *independent* seeds (different keys, humanization and RNG streams), then
prints the confusion matrix and the separate scores per style.

Usage:
  python tools/phase13_1_identity_report.py [--calib 10] [--test 10]
      [--genres rock,jazz,metal,...] [--legacy] [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hardware_pulse.music.engines import analysis, identity  # noqa: E402
from hardware_pulse.music.engines.registry import engine_for  # noqa: E402
from hardware_pulse.music.engines.sampling import compose, legacy_engine  # noqa: E402
from hardware_pulse.music.genres.profiles import GENRES  # noqa: E402

CALIB_BASE = 0
TEST_BASE = 10_000


def vectors(
    genre: str, seeds: range, legacy: bool, shift: float = 0.0
) -> tuple[list[dict], list[dict], list[dict]]:
    out, reps, coh = [], [], []
    for seed in seeds:
        engine = legacy_engine(genre) if legacy else engine_for(genre)
        comp = compose(genre, seed, engine=engine, level_shift=shift)
        out.append(identity.style_vector(comp.notes, comp.bar_ticks, comp.total_ticks))
        views = analysis.view(comp.notes)
        reps.append(identity.repetition_profile(views, comp.bar_ticks))
        coh.append(
            {
                **identity.coherence_profile(views, comp.bar_ticks),
                **identity.repetition_intent(views, comp.bar_ticks),
                **identity.riff_development(views, comp.bar_ticks),
            }
        )
    return out, reps, coh


def mean(rows: list[dict]) -> dict:
    return {k: round(sum(r[k] for r in rows) / len(rows), 3) for k in rows[0]} if rows else {}


def run(genres: list[str], calib: int, test: int, legacy: bool) -> dict:
    cal = {g: vectors(g, range(CALIB_BASE, CALIB_BASE + calib), legacy)[0] for g in genres}
    clf = identity.Classifier.calibrate(cal)
    tst, rep, coh = {}, {}, {}
    for g in genres:
        tst[g], rep[g], coh[g] = vectors(g, range(TEST_BASE, TEST_BASE + test), legacy)
    matrix = identity.confusion(clf, tst)
    per_style = {}
    for g in genres:
        wrong = [s for s in tst[g] if clf.classify(s)[0] != g]
        per_style[g] = {
            "recall": round(matrix[g][g] / len(tst[g]), 3),
            "variety": {k: round(v, 3) for k, v in identity.variety(clf, tst[g]).items()},
            "repetition": mean(rep[g]),
            "coherence": mean(coh[g]),
            "misclassified_top_features": [
                [(f, round(v, 1)) for f, v in clf.explain(s, g, 3)] for s in wrong[:2]
            ],
        }
    # robustness: the same calibration judged on low/high-energy compositions
    shifted = {}
    for shift in (-0.25, 0.2):
        groups = {
            g: vectors(g, range(TEST_BASE, TEST_BASE + test), legacy, shift)[0] for g in genres
        }
        shifted[str(shift)] = round(identity.accuracy(identity.confusion(clf, groups)), 3)
    # ablation: accuracy without each feature group (identity must not hinge on one)
    ablation = {}
    for group, feats in identity.FEATURE_GROUPS.items():
        kept = {g: [{k: v for k, v in s.items()} for s in rows] for g, rows in tst.items()}
        sub = identity.Classifier.calibrate(cal, exclude=feats)
        ablation[group] = round(identity.accuracy(identity.confusion(sub, kept)), 3)
    return {
        "mode": "legacy" if legacy else "engines",
        "energy_shift_accuracy": shifted,
        "ablation_accuracy": ablation,
        "calibration_seeds": [CALIB_BASE, CALIB_BASE + calib - 1],
        "test_seeds": [TEST_BASE, TEST_BASE + test - 1],
        "accuracy": round(identity.accuracy(matrix), 3),
        "confusion": {g: dict(matrix[g]) for g in genres},
        "styles": per_style,
    }


def engine_vs_legacy(genres: list[str], calib: int, test: int) -> dict:
    """Per genre with a specialized engine: can the engine be told apart from the
    generic composer of the *same* genre? (two-class nearest centroid, independent
    test seeds). Also reports which feature groups separate them most."""
    out = {}
    for g in genres:
        if engine_for(g).info.status.value == "planned":
            continue
        cal = {
            "engine": vectors(g, range(CALIB_BASE, CALIB_BASE + calib), False)[0],
            "legacy": vectors(g, range(CALIB_BASE, CALIB_BASE + calib), True)[0],
        }
        tst = {
            "engine": vectors(g, range(TEST_BASE, TEST_BASE + test), False)[0],
            "legacy": vectors(g, range(TEST_BASE, TEST_BASE + test), True)[0],
        }
        clf = identity.Classifier.calibrate(cal)
        matrix = identity.confusion(clf, tst)
        gap = {}
        for group, feats in identity.FEATURE_GROUPS.items():
            gap[group] = round(
                sum(
                    abs(clf.centroids["engine"][f] - clf.centroids["legacy"][f]) / clf.scale[f]
                    for f in feats
                )
                / len(feats),
                2,
            )
        out[g] = {
            "accuracy": round(identity.accuracy(matrix), 3),
            "confusion": {k: dict(v) for k, v in matrix.items()},
            "group_separation": gap,
        }
    return out


def print_matrix(report: dict) -> None:
    genres = list(report["confusion"])
    width = max(len(g) for g in genres) + 1
    print(f"[{report['mode']}] accuracy={report['accuracy']}")
    print(" " * width + " ".join(g[:6].rjust(6) for g in genres))
    for g in genres:
        row = report["confusion"][g]
        print(g.ljust(width) + " ".join(str(row.get(h, 0)).rjust(6) for h in genres))
    print("energia deslocada:", report["energy_shift_accuracy"])
    print("ablação:", report["ablation_accuracy"])
    for g, st in report["styles"].items():
        print(
            f"  {g:11} recall={st['recall']} variedade={st['variety']} "
            f"rep={st['repetition']} coer={st['coherence']}"
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--calib", type=int, default=10)
    parser.add_argument("--test", type=int, default=10)
    parser.add_argument("--genres", default=",".join(GENRES))
    parser.add_argument("--legacy", action="store_true", help="também medir o compositor genérico")
    parser.add_argument("--json")
    args = parser.parse_args()
    genres = args.genres.split(",")
    reports = [run(genres, args.calib, args.test, False)]
    if args.legacy:
        reports.append(run(genres, args.calib, args.test, True))
    for r in reports:
        print_matrix(r)
    versus = engine_vs_legacy(genres, args.calib, args.test)
    print("motor × genérico (mesmo gênero):")
    for g, r in versus.items():
        print(f"  {g:8} acurácia={r['accuracy']} separação por grupo={r['group_separation']}")
    reports.append({"engine_vs_legacy": versus})
    if args.json:
        Path(args.json).write_text(json.dumps(reports, indent=1, ensure_ascii=False), "utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
