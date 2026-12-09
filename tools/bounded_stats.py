"""Bounded measurement structures for long benchmarks (Phase 13).

``LogHistogram``: sparse log-spaced bins (relative resolution ``rel``, default
0.5 %), exact count/min/max/sum. Memory is bounded by the dynamic range, not by
the number of samples (1 µs .. 100 s at 0.5 % is < 4000 bins per sign).
Percentiles are reported as the bin's geometric centre: relative error ≤ rel/2.

``TopK``: the K largest values with their context (e.g. timestamps), bounded.
"""

from __future__ import annotations

import heapq
import math
from typing import Any


class LogHistogram:
    def __init__(self, rel: float = 0.005, floor: float = 1e-9) -> None:
        self.base = math.log1p(rel)
        self.floor = floor
        self.bins: dict[int, int] = {}
        self.zero = 0
        self.n = 0
        self.total = 0.0
        self.min = math.inf
        self.max = -math.inf
        self.negative = 0

    def add(self, value: float) -> None:
        self.n += 1
        self.total += value
        if value < self.min:
            self.min = value
        if value > self.max:
            self.max = value
        magnitude = abs(value)
        if magnitude < self.floor:
            self.zero += 1
            return
        if value < 0:
            self.negative += 1
        key = math.floor(math.log(magnitude / self.floor) / self.base) + 1
        key = key if value > 0 else -key
        self.bins[key] = self.bins.get(key, 0) + 1

    def _value(self, key: int) -> float:
        magnitude = self.floor * math.exp((abs(key) - 0.5) * self.base)
        return magnitude if key > 0 else -magnitude

    def quantile(self, q: float) -> float | None:
        if not self.n:
            return None
        target = max(0, min(self.n - 1, round(q * (self.n - 1))))
        seen = 0
        keys = sorted(self.bins)
        negatives = [k for k in keys if k < 0]
        positives = [k for k in keys if k > 0]
        # negative keys: larger |key| = more negative value -> ascending value order
        ordered = sorted(negatives, key=lambda k: -abs(k)) + [0] + positives
        for key in ordered:
            count = self.zero if key == 0 else self.bins[key]
            seen += count
            if seen > target:
                if key == 0:
                    return 0.0
                return min(self.max, max(self.min, self._value(key)))
        return self.max

    def summary(self, scale: float = 1000.0, digits: int = 3) -> dict[str, Any]:
        if not self.n:
            return {"n": 0, "min": None, "p50": None, "p95": None, "p99": None, "max": None}

        def r(value):
            return None if value is None else round(value * scale, digits)

        return {
            "n": self.n,
            "min": r(self.min),
            "p50": r(self.quantile(0.5)),
            "p95": r(self.quantile(0.95)),
            "p99": r(self.quantile(0.99)),
            "p999": r(self.quantile(0.999)),
            "max": r(self.max),
            "mean": r(self.total / self.n),
        }


class TopK:
    def __init__(self, k: int = 64) -> None:
        self.k = k
        self._heap: list[tuple[float, int, Any]] = []
        self._order = 0

    def add(self, value: float, context: Any = None) -> None:
        self._order += 1
        item = (value, self._order, context)
        if len(self._heap) < self.k:
            heapq.heappush(self._heap, item)
        elif value > self._heap[0][0]:
            heapq.heapreplace(self._heap, item)

    def items(self) -> list[tuple[float, Any]]:
        return [(v, c) for v, _, c in sorted(self._heap, reverse=True)]
