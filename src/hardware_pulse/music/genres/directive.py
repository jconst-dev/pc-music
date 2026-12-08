"""Optional structural directive passed from a long-form plan to one genre phrase.

Phase 10 plans every phrase from local context only. Phase 11 decides structure
(cadence goals, thematic statements, formation bounds, dynamic curves, pedals,
counterpoint mode) one level above and hands it down through this immutable
record. Every field is optional; ``PhraseDirective()`` reproduces Phase 10.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from hardware_pulse.music.genres.lines import Motif

CADENCES = ("authentic", "half", "plagal", "deceptive", "modal", "phrygian", "open")
COUNTER_MODES = ("imitation", "thematic", "canon")


@dataclass(frozen=True, slots=True)
class ThemePlacement:
    """Write ``motif`` literally (after snapping) starting at ``bar`` of the phrase."""

    bar: int
    motif: Motif
    label: str = "A"
    chromatic: bool = False
    degree_shift: int = 0  # diatonic transposition / sequence step
    semitone_shift: int = 0  # chromatic transposition
    octave_shift: int = 0  # register change
    # Phase 12.1.6 periods: a tail continues from the previous melody note
    # instead of re-anchoring on the chord, and may end open (2nd/5th degree,
    # half-cadence feel) or closed (tonic).
    continue_line: bool = False
    ending: str = "free"  # free | open | close

    def __post_init__(self) -> None:
        if self.ending not in {"free", "open", "close"}:
            raise ValueError("ending deve ser free, open ou close.")


@dataclass(frozen=True, slots=True)
class PhraseDirective:
    cadence: str | None = None
    start_degree: int | None = None
    # Phase 12.1.6: explicit first chord of a modulation transition, as
    # (root pitch class, quality spec, device label) — e.g. an enharmonically
    # reinterpreted diminished seventh. Spelled in the phrase (target) key.
    entry_chord: tuple[int, str, str] | None = None
    themes: tuple[ThemePlacement, ...] = ()
    formation_bounds: tuple[int, int] | None = None
    preferred_roles: tuple[str, ...] = ()
    allow_solo: bool = True
    swing: bool = True
    pedal_pc: int | None = None
    counter_mode: str | None = None
    imitation_delay_bars: int = 1
    imitation_interval: int = -12
    canon_degrees: int = -7  # diatonic transposition of a strict canon (-7 = octave)
    velocity_curve: tuple[float, float] = (1.0, 1.0)
    expression_curve: tuple[int, int] | None = None
    program_overrides: dict[str, int] = field(default_factory=dict)
    tempo_curve: tuple[int, ...] = ()  # quarter BPM per bar; empty = phrase BPM
    rest_bars_after: int = 0
    labels: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.cadence is not None and self.cadence not in CADENCES:
            raise ValueError(f"Cadência desconhecida: {self.cadence}.")
        if self.start_degree is not None and not 1 <= self.start_degree <= 7:
            raise ValueError("start_degree deve estar entre 1 e 7.")
        if self.counter_mode is not None and self.counter_mode not in COUNTER_MODES:
            raise ValueError(f"Modo de contraponto desconhecido: {self.counter_mode}.")
        if self.formation_bounds is not None:
            low, high = self.formation_bounds
            if not 1 <= low <= high:
                raise ValueError("formation_bounds inválido.")
        for value in self.velocity_curve:
            if not 0.3 <= value <= 1.5:
                raise ValueError("velocity_curve deve ficar entre 0,3 e 1,5.")
        if self.expression_curve is not None and not all(
            20 <= value <= 127 for value in self.expression_curve
        ):
            raise ValueError("expression_curve deve ficar entre 20 e 127.")
        if any(not 30 <= bpm <= 300 for bpm in self.tempo_curve):
            raise ValueError("tempo_curve deve ficar entre 30 e 300.")
        if self.entry_chord is not None:
            root, spec, device = self.entry_chord
            if not (isinstance(root, int) and 0 <= root <= 11) or not spec or not device:
                raise ValueError("entry_chord deve ser (classe 0..11, qualidade, dispositivo).")
        if self.pedal_pc is not None and not 0 <= self.pedal_pc <= 11:
            raise ValueError("pedal_pc deve estar entre 0 e 11.")
