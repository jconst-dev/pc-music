"""Phase 13: bounded benchmark statistics keep percentile precision."""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from bounded_stats import LogHistogram, TopK  # noqa: E402


def test_histogram_percentiles_within_resolution_and_bounded():
    rng = random.Random(4)
    values = [rng.expovariate(1 / 0.0003) for _ in range(100_000)] + [-0.002, 0.0]
    hist = LogHistogram()
    for value in values:
        hist.add(value)
    ordered = sorted(values)
    for q in (0.5, 0.95, 0.99):
        exact = ordered[round(q * (len(ordered) - 1))]
        assert abs(hist.quantile(q) - exact) / exact < 0.005
    assert hist.min == -0.002 and hist.max == max(values) and hist.negative == 1
    assert len(hist.bins) < 4000
    assert hist.quantile(0.0) == -0.002 or hist.quantile(0.0) < 0


def test_topk_keeps_largest_with_context():
    top = TopK(3)
    for i, value in enumerate([5, 1, 9, 3, 7]):
        top.add(value, i)
    assert top.items() == [(9, 2), (7, 4), (5, 0)]
