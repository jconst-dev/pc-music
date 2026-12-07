"""Offline DSP/callback benchmark using a mathematical sine, never telemetry or device audio."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time

import numpy as np
import psutil

from hardware_pulse.audio.buffer import BoundedPCMBuffer
from hardware_pulse.audio.effects import StatefulEffects
from hardware_pulse.audio.output import PCMOutputCallback
from hardware_pulse.audio.pcm import AudioControls, AudioFormat
from hardware_pulse.audio.processor import PCMProcessor


def summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "mean_ms": None, "p95_ms": None, "max_ms": None}
    ordered = sorted(values)
    return {
        "count": len(values),
        "mean_ms": statistics.fmean(values),
        "p95_ms": ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)],
        "max_ms": ordered[-1],
    }


def run_block_size(
    sample_rate: int, block_frames: int, duration_seconds: float
) -> dict[str, object]:
    audio_format = AudioFormat(sample_rate=sample_rate)
    effects = StatefulEffects(sample_rate)
    processor = PCMProcessor(audio_format, effects)
    buffer = BoundedPCMBuffer(capacity_blocks=1)
    callback = PCMOutputCallback(audio_format, buffer)
    dsp_times: list[float] = []
    total_times: list[float] = []
    callback_frames = np.zeros((block_frames, audio_format.channels), dtype=np.float32)
    frame_index = np.arange(block_frames, dtype=np.float64)
    sine = (0.25 * np.sin(2 * np.pi * 440 * frame_index / sample_rate)).astype(np.float32)
    interleaved = np.column_stack((sine, sine)).reshape(-1)
    source = np.rint(interleaved * 32_767).astype(np.int16)
    process = psutil.Process()
    process_time_start = time.process_time()
    wall_start = time.monotonic()
    deadline = wall_start + duration_seconds
    sequence = 0
    peaks: list[float] = []
    rms_values: list[float] = []
    clipped_samples = 0

    while time.monotonic() < deadline:
        block_started = time.perf_counter()
        result = processor.process_s16(
            source,
            block_frames,
            AudioControls(master_volume=0.25),
            sequence=sequence,
            generated_at_monotonic=time.monotonic(),
            synthesis_ms=0.0,
        )
        dsp_times.append(result.dsp_ms)
        peaks.append(result.peak)
        rms_values.append(result.rms)
        clipped_samples += result.clipped_samples
        buffer.push(result.block)
        callback(callback_frames, block_frames, None, None)
        total_times.append((time.perf_counter() - block_started) * 1000.0)
        sequence += 1

    wall_elapsed = time.monotonic() - wall_start
    process_cpu_seconds = time.process_time() - process_time_start
    frames = sequence * block_frames
    return {
        "block_frames": block_frames,
        "sample_rate": sample_rate,
        "theoretical_block_duration_ms": block_frames / sample_rate * 1000.0,
        "blocks_processed": sequence,
        "frames_processed": frames,
        "synthesis_ms": None,
        "dsp_ms": summary(dsp_times),
        "callback_ms": summary(list(callback.callback_durations_ms)),
        "total_per_block_ms": summary(total_times),
        "cpu_percent_one_core": 0.0
        if wall_elapsed == 0
        else process_cpu_seconds / wall_elapsed * 100,
        "rss_bytes": process.memory_info().rss,
        "underruns": callback.underruns,
        "overruns": buffer.overruns,
        "clipped_samples": clipped_samples,
        "peak_max": max(peaks, default=0.0),
        "rms_mean": statistics.fmean(rms_values) if rms_values else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample-rate", type=int, default=44_100)
    parser.add_argument("--duration-seconds", type=float, default=2.0)
    parser.add_argument("--block-sizes", type=int, nargs="+", default=[128, 256, 512, 1024])
    args = parser.parse_args()
    if not 8_000 <= args.sample_rate <= 192_000:
        parser.error("--sample-rate deve estar entre 8000 e 192000 Hz")
    if not 0.1 <= args.duration_seconds <= 600:
        parser.error("--duration-seconds deve estar entre 0.1 e 600")
    if any(block not in {128, 256, 512, 1024} for block in args.block_sizes):
        parser.error("--block-sizes aceita 128, 256, 512 ou 1024")
    report = {
        "scope": (
            "offline DSP and Python callback; mathematical sine input; "
            "no telemetry, FluidSynth, or device"
        ),
        "results": [
            run_block_size(args.sample_rate, block, args.duration_seconds)
            for block in args.block_sizes
        ],
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
