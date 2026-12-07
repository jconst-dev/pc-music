"""Typed identity of one procedural composition."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from hardware_pulse.music.genres.lines import Motif
from hardware_pulse.music.genres.timing import Meter
from hardware_pulse.music.longform.forms import FormPlan
from hardware_pulse.music.longform.tonal import TonalTrajectory, key_label
from hardware_pulse.music.theory import KeyContext


@dataclass(slots=True)
class CompositionIdentity:
    composition_id: str
    index: int
    seed: int
    genre: str
    home_key: KeyContext
    current_key: KeyContext
    meter: Meter
    home_meter: Meter
    pulse_bpm: int
    form: FormPlan
    trajectory: TonalTrajectory
    main_theme: Motif
    secondary_themes: dict[str, Motif]
    swing: bool
    syncopation: float
    density: float
    complexity: float
    formation: tuple[int, int, int]
    dynamic_profile: tuple[float, float]
    tension_contour: tuple[tuple[float, float], ...]
    development_preferences: tuple[tuple[str, float], ...]
    programs: dict[str, int]
    novelty: float
    history: deque = field(default_factory=lambda: deque(maxlen=32))

    @property
    def mode(self) -> str:
        return self.current_key.mode_name

    def remember(self, event: dict[str, object]) -> None:
        self.history.append(event)

    def summary(self) -> dict[str, object]:
        return {
            "composition_id": self.composition_id,
            "index": self.index,
            "seed": self.seed,
            "genre": self.genre,
            "home_key": key_label(self.home_key),
            "current_key": key_label(self.current_key),
            "mode": self.mode,
            "meter": self.meter.label,
            "grouping": self.meter.grouping_label,
            "home_meter": self.home_meter.label,
            "pulse_bpm": self.pulse_bpm,
            "form": self.form.kind.value,
            "continuous": self.form.continuous,
            "sections": [section.label for section in self.form.sections],
            "tonal_trajectory": self.trajectory.summary(),
            "main_theme": {
                "onsets": list(self.main_theme.onsets),
                "intervals": list(self.main_theme.intervals),
            },
            "secondary_themes": {
                label: {"onsets": list(m.onsets), "intervals": list(m.intervals)}
                for label, m in self.secondary_themes.items()
            },
            "rhythmic_traits": {
                "swing": self.swing,
                "syncopation": round(self.syncopation, 3),
                "density": round(self.density, 3),
            },
            "harmonic_complexity_base": round(self.complexity, 3),
            "formation_profile": list(self.formation),
            "dynamic_profile": list(self.dynamic_profile),
            "tension_contour": [list(item) for item in self.tension_contour],
            "development_preferences": [list(item) for item in self.development_preferences],
            "programs": dict(self.programs),
            "novelty_vs_previous": self.novelty,
            "structural_history": list(self.history)[-12:],
        }
