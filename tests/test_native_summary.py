"""Phase 12.1: the native-summary tool computes deltas and verdicts (fixture data only)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "native_summary", Path(__file__).resolve().parents[1] / "tools/phase12_1_native_summary.py"
)
summary = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(summary)


def _sample(underruns: int, drops: int, p95_s: float) -> dict:
    return {
        "api/audio/engine": {
            "snapshot": {
                "underruns": underruns,
                "device_underflows": 0,
                "callback_errors": 0,
                "dropped_blocks": 0,
                "buffer_overruns": 0,
                "command_queue_overflows": 0,
                "clipped_samples": 0,
                "theoretical_block_latency_ms": 5.33,
                "nominal_queued_audio_ms": 21.3,
                "device_reported_latency_seconds": 0.01,
                "producer_alive": True,
                "sample_rate": 48000,
                "block_frames": 256,
            }
        },
        "api/performance": {
            "scheduler": {
                "late_note_ons_dropped": drops,
                "p95_dispatch_lateness_seconds": p95_s,
                "max_dispatch_lateness_seconds": 0.002,
                "active_notes": 0,
            }
        },
    }


def test_session_passes_only_when_counters_do_not_grow() -> None:
    clean = summary.summarize_session("ok", [_sample(2, 0, 0.0004)] * 3, _sample(2, 0, 0))
    assert clean["verdict"] == "PASS"
    assert clean["reported_latency_ms"] == 36.63
    bad = summary.summarize_session("bad", [_sample(2, 0, 0.0004), _sample(5, 1, 0.003)], None)
    assert bad["verdict"] == "FAIL"
    assert set(bad["failed"]) == {"no_underruns", "no_dropped_notes", "scheduler_p95_le_1ms"}
    assert bad["checks"]["no_stuck_notes_after_stop"] is None


def test_main_writes_summary_files(tmp_path, monkeypatch) -> None:
    (tmp_path / "session_x.json").write_text(json.dumps([_sample(0, 0, 0.0002)] * 2))
    (tmp_path / "pcm_x.json").write_text(
        json.dumps({"a.wav": {"duration_s": 1, "verdict": {"pass": True}}})
    )
    monkeypatch.setattr("sys.argv", ["x", str(tmp_path)])
    assert summary.main() == 0
    data = json.loads((tmp_path / "summary.json").read_text())
    assert data["sessions"][0]["verdict"] == "PASS"
    assert data["pcm"][0]["verdict"] == "PASS"
    assert (tmp_path / "summary.md").exists()


def test_genre_coverage_requires_all_eight_genres(tmp_path):
    for name in summary.GENRE_NAMES[:7]:
        (tmp_path / f"genre_select_{name}.json").write_text(
            json.dumps({"mode": "manual", "current": name})
        )
    result = summary.summarize_genres(tmp_path)
    assert result["verdict"] == "FAIL" and result["missing"] == ["orchestral"]
    (tmp_path / "genre_select_orchestral.json").write_text(
        json.dumps({"mode": "manual", "current": "orchestral"})
    )
    assert summary.summarize_genres(tmp_path)["verdict"] == "PASS"
