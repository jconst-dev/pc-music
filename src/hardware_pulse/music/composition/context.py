"""Build composition intent only from eligible real mapper snapshots."""

from __future__ import annotations

import math
import time

from hardware_pulse.config import CompositionConfig
from hardware_pulse.music.composition.models import CompositionContext, MusicalIntent
from hardware_pulse.music.theory import KeyContext, Note
from hardware_pulse.telemetry.models import MetricStatus
from hardware_pulse.telemetry.musical_mapping import DIMENSIONS, MappingSnapshot


def intent_from_snapshot(
    snapshot: MappingSnapshot | None,
    config: CompositionConfig,
    *,
    now_monotonic: float | None = None,
) -> MusicalIntent:
    """Reject unavailable, stale, low-confidence, or provenance-free dimensions."""
    if snapshot is None:
        return MusicalIntent(None, (), (), (("snapshot", "no_mapping_snapshot"),))
    now = time.monotonic() if now_monotonic is None else now_monotonic
    values: list[tuple[str, float]] = []
    sources: list[tuple[str, tuple[str, ...]]] = []
    rejected: list[tuple[str, str]] = []
    known = {dimension.name: dimension for dimension in snapshot.dimensions}
    snapshot_is_future = snapshot.created_monotonic > now
    snapshot_is_stale = now - snapshot.created_monotonic > config.maximum_dimension_age_seconds
    for name in DIMENSIONS:
        dimension = known.get(name)
        if dimension is None:
            rejected.append((name, "dimension_missing"))
        elif snapshot_is_stale:
            rejected.append((name, "mapping_snapshot_stale"))
        elif snapshot_is_future:
            rejected.append((name, "mapping_snapshot_time_in_future"))
        elif snapshot.degraded:
            rejected.append((name, "mapping_snapshot_degraded"))
        elif dimension.degraded:
            rejected.append((name, "dimension_degraded"))
        elif dimension.status != MetricStatus.AVAILABLE.value or dimension.value is None:
            rejected.append((name, f"status_{dimension.status.lower()}"))
        elif dimension.measured_at_monotonic is None:
            rejected.append((name, "measurement_time_missing"))
        elif dimension.measured_at_monotonic > now:
            rejected.append((name, "measurement_time_in_future"))
        elif now - dimension.measured_at_monotonic > config.maximum_dimension_age_seconds:
            rejected.append((name, "measurement_stale"))
        elif dimension.confidence < config.minimum_confidence:
            rejected.append((name, "confidence_below_threshold"))
        elif dimension.quality < config.minimum_quality:
            rejected.append((name, "quality_below_threshold"))
        elif not dimension.sources:
            rejected.append((name, "provenance_missing"))
        else:
            values.append((name, dimension.value))
            sources.append((name, tuple(dimension.sources)))
    if snapshot.degraded:
        rejected.append(("snapshot", "mapper_snapshot_degraded"))
    return MusicalIntent(snapshot.snapshot_id, tuple(values), tuple(sources), tuple(rejected))


def build_context(
    intent: MusicalIntent,
    config: CompositionConfig,
    *,
    bpm: int,
    current_step: int,
    previous_chord_degree: int | None = None,
    previous_voicing: tuple[int, ...] = (),
) -> CompositionContext:
    tonic = Note.parse(config.key)
    key = KeyContext(tonic, config.scale)
    tension = intent.value("tension")
    transition_pressure = intent.value("transition_pressure")
    desired = min(1.0, max(0.0, 0.65 * tension + 0.35 * transition_pressure))
    return CompositionContext(
        key=key,
        bpm=bpm,
        meter_numerator=4,
        meter_denominator=4,
        intent=intent,
        current_step=current_step,
        previous_chord_degree=previous_chord_degree,
        previous_voicing=tuple(previous_voicing),
        tension=desired if not math.isnan(desired) else 0.5,
    )
