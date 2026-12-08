"""Phase 12.1.1: objective checks on WAV renders/recordings (clicks, clipping, dropouts).

Usage:
    python tools/phase12_1_pcm_check.py render_a.wav render_b.wav --block-size 256 --out pcm.json

Writes one JSON object per file plus a pass/fail summary against the Phase 12.1
objective criteria (clipping = 0, dropouts = 0, block-aligned discontinuities = 0).
Discontinuity candidates that are not block-aligned are reported, not failed: hard
instrument attacks can produce them, so compare identical-event renders (A/B,
DSP bypass vs chain) instead of judging a single file. Listening is still required.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hardware_pulse.audio.pcm_analysis import analyze_pcm, read_wav  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("wavs", nargs="+")
    parser.add_argument("--block-size", type=int, default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    results = {}
    failed = False
    for name in args.wavs:
        frames, rate = read_wav(name)
        analysis = analyze_pcm(frames, rate, block_size=args.block_size)
        aligned = (analysis["block_alignment"] or {}).get("aligned", 0)
        verdict = {
            "clipping_ok": analysis["clipped_samples"] == 0,
            "dropouts_ok": analysis["dropouts"] == 0,
            "block_aligned_discontinuities_ok": aligned == 0,
        }
        verdict["pass"] = all(verdict.values())
        failed |= not verdict["pass"]
        analysis["verdict"] = verdict
        results[name] = analysis
        print(
            f"{name}: pass={verdict['pass']} clip={analysis['clipped_samples']} "
            f"dropouts={analysis['dropouts']} candidates={analysis['discontinuity_candidates']} "
            f"block_aligned={aligned}"
        )
    if args.out:
        Path(args.out).write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
