"""Phase 13.1: independent style features, new engines vs generic Phase 10 lines.

Usage: python tools/phase13_1_style_report.py [--seeds N] [--measures M]
Prints per-genre mean features and the separation matrix (between-style
centroid distance / within-style spread). Analysis never reads generator tags.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hardware_pulse.music.engines import analysis  # noqa: E402
from hardware_pulse.music.engines.contracts import EngineInfo, EngineStatus, GenreEngine  # noqa: E402
from hardware_pulse.music.engines.registry import engine_for  # noqa: E402
from hardware_pulse.music.genres.planner import plan_genre_phrase  # noqa: E402
from hardware_pulse.music.genres.profiles import GENRES  # noqa: E402
from hardware_pulse.music.theory import KeyContext, Note  # noqa: E402

DIMS = (
    "energy",
    "tension",
    "rhythmic_density",
    "harmonic_complexity",
    "texture_density",
    "dynamics",
    "syncopation",
    "stability",
    "novelty",
    "brightness",
)


def generic_engine(name: str) -> GenreEngine:
    return GenreEngine(EngineInfo(name, name, "legacy", "0", EngineStatus.PLANNED, name))


def sample(genre: str, seed: int, level: float, measures: int, engine: GenreEngine):
    profile = GENRES[genre]
    meter = profile.meters[0][0]
    phrase = plan_genre_phrase(
        genre=profile,
        key=KeyContext(Note.parse("C"), profile.modes[0][0]),
        meter=meter,
        quarter_bpm=110,
        measures=measures,
        dims={d: level for d in DIMS},
        neutral=False,
        programs={r.role: r.programs[0] for r in profile.roles},
        rng=random.Random(seed),
        humanize_seed=seed * 31,
        phrase_index=seed,
        engine=engine,
    )
    return analysis.features(phrase.notes, meter.bar_ticks, phrase.total_ticks)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=12)
    parser.add_argument("--measures", type=int, default=8)
    parser.add_argument("--genres", default="rock,jazz,lofi,metal")
    args = parser.parse_args()
    genres = args.genres.split(",")
    report = {}
    for label, make in (("generic", generic_engine), ("engines", engine_for)):
        groups = {}
        for genre in genres:
            engine = make(genre)
            groups[genre] = [
                sample(genre, seed, level, args.measures, engine)
                for seed in range(args.seeds)
                for level in (0.2, 0.5, 0.85)
            ]
        report[label] = {
            "means": {
                g: {k: round(v, 3) for k, v in analysis.mean_features(s).items()}
                for g, s in groups.items()
            },
            "separation": {k: round(v, 2) for k, v in analysis.separation(groups).items()},
        }
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
