"""Per-window instrumentation for the Phase 12.1 long-session degradation study.

Used only by ``phase12_1_scheduler_probe.py --windows N`` (investigation runs, not the
final benchmarks). Each window records, without tracemalloc:

- ``calibration_ms``: wall time of a fixed pure-Python workload run in the sampling
  thread. The workload never changes, so if it slows down over the session the
  *environment* (CPU frequency, contention, hypervisor) slowed down; if it stays flat
  while the app's costs grow, the growth is in the app.
- host CPU split (user/system/steal/iowait %) since the previous window; ``steal`` is
  time the hypervisor gave to other guests (WSL2/VM contention evidence).
- process CPU % and per-thread CPU % (named via ``threading.enumerate()``).
- GC pauses per generation inside the window and ``gc.get_count()``.
- dispatch lateness inside the window.
- every ``scan_every`` windows: the largest live containers (type, len, sample keys),
  to catch structures that grow in size without growing the tracked-object count.
"""

from __future__ import annotations

import gc
import threading
import time
from typing import Any

import psutil


def _calibration() -> float:
    """Minimum of three runs (robust to a single preemption)."""
    return min(_calibration_once() for _ in range(3))


def _calibration_once() -> float:
    started = time.perf_counter()
    total = 0
    for index in range(200_000):
        total += index * index % 7
    data = [str(i) for i in range(20_000)]
    data.sort()
    return (time.perf_counter() - started) * 1000.0


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * (len(ordered) - 1) + 0.5))], 3)


def _largest_containers(limit: int = 8) -> list[dict[str, Any]]:
    rows = []
    for obj in gc.get_objects():
        kind = type(obj)
        if (
            kind in (list, dict, set, tuple)
            or hasattr(obj, "__len__")
            and kind.__module__ in ("collections",)
        ):
            try:
                size = len(obj)
            except Exception:
                continue
            if size >= 500:
                rows.append((size, kind.__name__, obj))
    rows.sort(key=lambda row: row[0], reverse=True)
    result = []
    for size, name, obj in rows[:limit]:
        hint = None
        if isinstance(obj, dict):
            hint = [repr(k)[:40] for k in list(obj)[:3]]
        elif isinstance(obj, (list, tuple)) or name == "deque":
            try:
                hint = [type(item).__name__ for item in list(obj)[:3]]
            except Exception:
                hint = None
        result.append({"type": name, "len": size, "sample": hint})
    return result


class WindowRecorder:
    def __init__(
        self,
        process: psutil.Process,
        gc_pauses: list[tuple[int, float]],
        lateness_marks: list[tuple[float, float]],
        scan_every: int,
    ) -> None:
        self.process = process
        self.gc_pauses = gc_pauses
        self.lateness_marks = lateness_marks
        self.scan_every = scan_every
        self._gc_index = 0
        self._late_index = 0
        self._count = 0
        self._last_wall = time.monotonic()
        self._last_proc = process.cpu_times()
        self._last_host = psutil.cpu_times()
        self._last_threads = self._thread_times()

    def _thread_times(self) -> dict[str, float]:
        names = {t.native_id: t.name for t in threading.enumerate()}
        result: dict[str, float] = {}
        for thread in self.process.threads():
            name = names.get(thread.id, f"native-{thread.id}")
            result[name] = result.get(name, 0.0) + thread.user_time + thread.system_time
        return result

    def sample(self, elapsed: float) -> dict[str, Any]:
        now = time.monotonic()
        span = max(1e-9, now - self._last_wall)
        proc = self.process.cpu_times()
        host = psutil.cpu_times()
        threads = self._thread_times()
        host_total = sum(host) - sum(self._last_host)

        def host_pct(field: str) -> float | None:
            if not hasattr(host, field) or host_total <= 0:
                return None
            return round(
                100 * (getattr(host, field) - getattr(self._last_host, field)) / host_total, 2
            )

        pauses = self.gc_pauses[self._gc_index :]
        self._gc_index = len(self.gc_pauses)
        late = [value for _, value in self.lateness_marks[self._late_index :]]
        self._late_index = len(self.lateness_marks)
        window: dict[str, Any] = {
            "t_s": round(elapsed, 1),
            "calibration_ms": round(_calibration(), 3),
            "process_cpu_pct": round(
                100
                * ((proc.user - self._last_proc.user) + (proc.system - self._last_proc.system))
                / span,
                2,
            ),
            "host_user_pct": host_pct("user"),
            "host_system_pct": host_pct("system"),
            "host_steal_pct": host_pct("steal"),
            "host_iowait_pct": host_pct("iowait"),
            "threads_cpu_pct": {
                name: round(100 * (value - self._last_threads.get(name, 0.0)) / span, 2)
                for name, value in sorted(threads.items())
            },
            "rss_mb": round(self.process.memory_info().rss / 2**20, 2),
            "gc_count": gc.get_count(),
            "gc": {
                str(gen): {
                    "n": len(values := [p * 1000 for g, p in pauses if g == gen]),
                    "p50_ms": _pct(values, 0.5),
                    "max_ms": _pct(values, 1.0),
                }
                for gen in (0, 1, 2)
            },
            "lateness": {
                "n": len(late),
                "p95_ms": _pct([v * 1000 for v in late], 0.95),
                "max_ms": _pct([v * 1000 for v in late], 1.0),
            },
        }
        self._count += 1
        if self.scan_every and self._count % self.scan_every == 0:
            started = time.perf_counter()
            window["largest_containers"] = _largest_containers()
            window["tracked_objects"] = len(gc.get_objects())
            window["scan_ms"] = round((time.perf_counter() - started) * 1000, 2)
        self._last_wall, self._last_proc, self._last_host, self._last_threads = (
            now,
            proc,
            host,
            threads,
        )
        return window


# --------------------------------------------------------------------------- memory study
class _MallInfo2:
    """glibc mallinfo2 (Linux): separates native heap in use from free-but-retained."""

    def __init__(self) -> None:
        import ctypes
        import ctypes.util

        self._ok = False
        try:
            libc = ctypes.CDLL(ctypes.util.find_library("c"))
            fields = [
                (name, ctypes.c_size_t)
                for name in (
                    "arena",
                    "ordblks",
                    "smblks",
                    "hblks",
                    "hblkhd",
                    "usmblks",
                    "fsmblks",
                    "uordblks",
                    "fordblks",
                    "keepcost",
                )
            ]
            self._struct = type("mallinfo2", (ctypes.Structure,), {"_fields_": fields})
            self._fn = libc.mallinfo2
            self._fn.restype = self._struct
            self._ok = True
        except (OSError, AttributeError):
            pass

    def read(self) -> dict[str, float] | None:
        if not self._ok:
            return None
        info = self._fn()
        mb = 2**20
        return {
            "arena_mb": round(info.arena / mb, 3),  # sbrk heap obtained from the OS
            "in_use_mb": round(info.uordblks / mb, 3),  # malloc'd and not freed
            "free_retained_mb": round(info.fordblks / mb, 3),  # freed, kept by allocator
            "mmap_mb": round(info.hblkhd / mb, 3),  # large blocks via mmap
            "free_chunks": info.ordblks,
            "top_releasable_mb": round(info.keepcost / mb, 3),
        }


class MemoryRecorder:
    """Low-rate memory study: Python vs allocator vs native, with bounded-structure fill."""

    def __init__(
        self, process: psutil.Process, structures: dict[str, Any], diff_every: int
    ) -> None:
        import sys
        import tracemalloc

        self.process = process
        self.structures = structures
        self.diff_every = diff_every
        self.mallinfo = _MallInfo2()
        self._sys = sys
        self._tracemalloc = tracemalloc
        self._count = 0
        self._previous_snapshot = None

    def sample(self, elapsed: float) -> dict[str, Any]:
        memory = self.process.memory_full_info()
        traced, peak = self._tracemalloc.get_traced_memory()
        window: dict[str, Any] = {
            "t_s": round(elapsed, 1),
            "rss_mb": round(memory.rss / 2**20, 3),
            "uss_mb": round(getattr(memory, "uss", 0) / 2**20, 3),
            "python_traced_mb": round(traced / 2**20, 3),
            "pymalloc_blocks": self._sys.getallocatedblocks(),
            "gc_tracked": len(gc.get_objects()),
            "malloc": self.mallinfo.read(),
            "structures": {},
        }
        for name, getter in self.structures.items():
            try:
                window["structures"][name] = getter()
            except Exception as exc:  # pragma: no cover - diagnostic only
                window["structures"][name] = f"erro: {exc}"
        self._count += 1
        if self.diff_every and self._count % self.diff_every == 0:
            snapshot = self._tracemalloc.take_snapshot().filter_traces(
                (self._tracemalloc.Filter(False, self._tracemalloc.__file__),)
            )
            if self._previous_snapshot is not None:
                window["growth_top"] = [
                    str(stat)
                    for stat in snapshot.compare_to(self._previous_snapshot, "lineno")[:12]
                ]
            self._previous_snapshot = snapshot
        return window
