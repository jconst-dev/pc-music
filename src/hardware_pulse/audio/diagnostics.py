"""Bounded, immutable runtime diagnostics for PCM rendering and playback."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Iterable


def timing_summary(values: Iterable[float]) -> tuple[int, float, float, float]:
    selected = sorted(value for value in values if math.isfinite(value) and value >= 0)
    if not selected:
        return 0, 0.0, 0.0, 0.0
    p95_index = max(0, math.ceil(len(selected) * 0.95) - 1)
    return len(selected), statistics.fmean(selected), selected[p95_index], selected[-1]


@dataclass(frozen=True, slots=True)
class AudioDiagnosticsSnapshot:
    backend: str
    state: str
    device: str | None
    sample_rate: int
    channels: int
    block_frames: int
    theoretical_block_latency_ms: float
    nominal_queued_audio_ms: float
    device_reported_latency_seconds: float | None
    frames_produced: int
    frames_consumed: int
    queue_occupancy_blocks: int
    queue_capacity_blocks: int
    synthesis_timing_count: int
    synthesis_mean_ms: float
    synthesis_p95_ms: float
    synthesis_max_ms: float
    dsp_timing_count: int
    dsp_mean_ms: float
    dsp_p95_ms: float
    dsp_max_ms: float
    callback_timing_count: int
    callback_mean_ms: float
    callback_p95_ms: float
    callback_max_ms: float
    command_to_render_count: int
    command_to_render_mean_ms: float
    command_to_render_p95_ms: float
    command_to_render_max_ms: float
    block_boundary_quantization_frames: int
    maximum_quantization_error_frames: int
    underruns: int
    silence_frames_from_underrun: int
    buffer_overruns: int
    dropped_blocks: int
    command_queue_overflows: int
    device_underflows: int
    callback_errors: int
    clipped_samples: int
    peak: float
    rms: float
    effects_enabled: bool
    dimensions_used: tuple[str, ...]
    producer_alive: bool
    failure: str | None
