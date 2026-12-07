"""Multi-horizon tension model and telemetry horizons.

Structural tension is a planned curve over sections; local tension is
*measured* from each planned phrase (harmony, melody, rhythm, density,
register, dynamics, tonal instability). The two are reported separately: a
phrase may resolve locally while the structure is still rising to a climax.
Hardware utilisation never maps directly onto tension; it only nudges
structural targets through the bounded telemetry horizons below.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

TENSION_WEIGHTS = {
    "harmonic": 0.25,
    "melodic": 0.15,
    "rhythmic": 0.15,
    "density": 0.15,
    "register": 0.1,
    "dynamics": 0.1,
    "tonal_instability": 0.1,
}


def measure_local_tension(phrase, *, modulating: bool) -> dict[str, float]:
    """Objective components from a planned :class:`GenrePhrase`."""
    notes = phrase.notes
    meter = phrase.meter
    functions = [slot.chord.function for slot in phrase.slots]
    dominant = sum(f.startswith("D") or f.startswith("PD") for f in functions) / max(
        1, len(functions)
    )
    devices = sum(slot.chord.is_chromatic_device for slot in phrase.slots)
    extensions = sum(len(slot.chord.extensions) for slot in phrase.slots) / max(
        1, len(phrase.slots)
    )
    harmonic = min(1.0, 0.55 * dominant + 0.08 * devices + 0.1 * extensions)
    melody = [n for n in notes if n.role == "melody"]
    if len(melody) >= 2:
        leaps = sum(abs(b.pitch - a.pitch) > 4 for a, b in zip(melody, melody[1:]))
        melodic = min(1.0, leaps / (len(melody) - 1) * 1.5)
        register = min(1.0, max(0.0, (sum(n.pitch for n in melody) / len(melody) - 60) / 24))
    else:
        melodic, register = 0.0, 0.3
    pitched = [n for n in notes if n.role != "drums"] or list(notes)
    offbeat = sum(meter.accent_weight(n.tick % meter.bar_ticks) < 0.5 for n in pitched)
    rhythmic = offbeat / max(1, len(pitched))
    density = min(1.0, len(notes) / max(1, phrase.measures) / 40.0)
    dynamics = sum(n.velocity for n in notes) / max(1, len(notes)) / 127.0
    components = {
        "harmonic": round(harmonic, 4),
        "melodic": round(melodic, 4),
        "rhythmic": round(rhythmic, 4),
        "density": round(density, 4),
        "register": round(register, 4),
        "dynamics": round(dynamics, 4),
        "tonal_instability": 0.8 if modulating else 0.0,
    }
    total = sum(TENSION_WEIGHTS[name] * value for name, value in components.items())
    components["total"] = round(total, 4)
    return components


def section_curve(start: float, end: float, position: float) -> float:
    position = min(1.0, max(0.0, position))
    return start + (end - start) * position


# --------------------------------------------------------------------------- telemetry


@dataclass(slots=True)
class HorizonState:
    """Fast / intermediate / persistent / structural telemetry horizons.

    * fast — the phrase's own dimensions (local execution: velocity, density);
    * intermediate — EMA over phrases (phrase-level targets);
    * persistent — slow EMA confirmed for ``confirm_phrases`` (section targets);
    * structural — a large persistent shift confirmed for twice as long, which
      may close a section early or open a new direction, never mid-cadence.
    """

    fast_alpha: float = 0.6
    slow_alpha: float = 0.15
    confirm_phrases: int = 3
    persistent_threshold: float = 0.18
    structural_threshold: float = 0.3
    intermediate: dict[str, float] = field(default_factory=dict)
    persistent: dict[str, float] = field(default_factory=dict)
    baseline: dict[str, float] = field(default_factory=dict)
    streak: int = 0
    structural_streak: int = 0
    fallback_phrases: int = 0
    events: deque = field(default_factory=lambda: deque(maxlen=16))

    def update(self, dims: dict[str, float], *, neutral: bool, phrase_index: int) -> dict:
        if neutral or not dims:
            # Explicit fallback: decay remembered context toward neutral 0.5,
            # never inventing activity from missing metrics.
            self.fallback_phrases += 1
            for store in (self.intermediate, self.persistent):
                for name, value in store.items():
                    store[name] = value + (0.5 - value) * 0.1
            self.streak = max(0, self.streak - 1)
            self.structural_streak = 0
            return {"level": "fallback", "shift": 0.0}
        for name, value in dims.items():
            old = self.intermediate.get(name, value)
            self.intermediate[name] = old + (value - old) * self.fast_alpha
            slow = self.persistent.get(name, value)
            self.persistent[name] = slow + (value - slow) * self.slow_alpha
            self.baseline.setdefault(name, value)
        shift = self.persistent_shift()
        level = "local"
        if shift >= self.persistent_threshold:
            self.streak += 1
            if self.streak >= self.confirm_phrases:
                level = "persistent"
        else:
            self.streak = 0
        if shift >= self.structural_threshold:
            self.structural_streak += 1
            if self.structural_streak >= 2 * self.confirm_phrases:
                level = "structural"
        else:
            self.structural_streak = 0
        if level != "local":
            self.events.append({"phrase": phrase_index, "level": level, "shift": round(shift, 3)})
        return {"level": level, "shift": round(shift, 4)}

    def persistent_shift(self) -> float:
        keys = [
            k
            for k in ("energy", "tension", "texture_density", "dynamics")
            if k in self.persistent and k in self.baseline
        ]
        if not keys:
            return 0.0
        return sum(abs(self.persistent[k] - self.baseline[k]) for k in keys) / len(keys)

    def rebase(self) -> None:
        """Accept the current persistent state as the new structural baseline."""
        self.baseline = dict(self.persistent)
        self.streak = 0
        self.structural_streak = 0

    def snapshot(self) -> dict[str, object]:
        return {
            "intermediate": {k: round(v, 3) for k, v in self.intermediate.items()},
            "persistent": {k: round(v, 3) for k, v in self.persistent.items()},
            "baseline": {k: round(v, 3) for k, v in self.baseline.items()},
            "persistent_shift": round(self.persistent_shift(), 4),
            "streak": self.streak,
            "structural_streak": self.structural_streak,
            "fallback_phrases": self.fallback_phrases,
            "recent_events": list(self.events),
        }
