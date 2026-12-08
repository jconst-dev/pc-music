"""Phase 12.1 regression: /api/telemetry/history must not materialise every row.

With the dashboard open, building a view object for every metric of every
history entry held the GIL for ~350 ms every 5 s and raised scheduler lateness.
"""

from hardware_pulse.api.dashboard import telemetry_history
from hardware_pulse.telemetry.sampler import HistorySample, HistorySnapshot


class CountingRows(tuple):
    reads = 0

    def __getitem__(self, index):
        CountingRows.reads += 1
        return super().__getitem__(index)

    def __iter__(self):
        for item in super().__iter__():
            CountingRows.reads += 1
            yield item


def _entries(count=600, metrics=800, counting=False):
    entries = []
    for i in range(count):
        rows = [(f"m{j}", None, "%", "AVAILABLE", float(i + j)) for j in range(metrics)]
        rows.append(("disk.busy", "sda", "%", "UNAVAILABLE", None))
        rows = CountingRows(rows) if counting else tuple(rows)
        entries.append((i + 1, float(i), rows))
    return tuple(entries)


def test_raw_entries_and_views_give_identical_series():
    raw = _entries(count=50, metrics=20)
    views = tuple(
        HistorySnapshot(sid, created, tuple(HistorySample(*r) for r in rows))
        for sid, created, rows in raw
    )
    names = ["m3", "m19", "disk.busy@sda", "missing.metric"]
    assert telemetry_history(raw, names, 20, 60.0) == telemetry_history(views, names, 20, 60.0)


def test_history_reads_are_bounded_by_selected_points_not_by_all_rows():
    raw = _entries(counting=True)
    CountingRows.reads = 0
    result = telemetry_history(raw, ["m5", "m700", "absent.a", "absent.b"], 300, 600.0)
    assert len(result["series"]["m5"]["points"]) == 300
    assert result["series"]["absent.a"]["points"][0]["v"] is None
    # Full materialisation would read 600 x 801 rows (~480k). One initial scan
    # per series, then O(1) per selected snapshot, is a few thousand.
    assert CountingRows.reads < 20_000, CountingRows.reads
