"""Contracts for genre composition engines.

A genre engine owns the *generation strategy* of the lines it specializes. The
phrase planner (``genres/planner.py``) keeps the shared pipeline — harmonic
skeleton, melody candidates, reharmonization, articulation realization, limits
and humanization — and asks the engine for each line. Lines an engine does not
specialize fall back to the generic genre generators, and the engine reports
that honestly through :class:`EngineInfo` (``specialized_roles``): an engine is
never listed as implemented just because the class exists.
"""

from __future__ import annotations

import enum
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from hardware_pulse.music.genres import lines as generic

if TYPE_CHECKING:
    from hardware_pulse.music.genres.lines import LineNote, PhraseFrame
    from hardware_pulse.music.genres.profiles import RoleSpec


class EngineStatus(str, enum.Enum):
    """Progress states of the sequential engine strategy.

    TECHNICALLY_COMPLETE only when every applicable requirement has
    functional evidence; AUDITIVELY_VALIDATED only after a human listening
    evaluation (never inferred from tests).
    """

    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    TECHNICALLY_COMPLETE = "technically_complete"
    AUDITIVELY_VALIDATED = "auditively_validated"


ROLE_CAPABILITIES = ("drums", "bass", "harmony", "melody", "counter", "pad", "arpeggio")


@dataclass(frozen=True, slots=True)
class EngineInfo:
    """Registry metadata. ``status`` is earned by tests, not declared by hope."""

    style_id: str
    label: str
    family: str
    version: str
    status: EngineStatus
    runtime_genre: str | None  # existing GENRES profile used for the shared pipeline
    specialized_roles: tuple[str, ...] = ()
    techniques: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    @property
    def playable(self) -> bool:
        return self.runtime_genre is not None

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.style_id,
            "label": self.label,
            "family": self.family,
            "version": self.version,
            "status": self.status.value,
            "runtime_genre": self.runtime_genre,
            "playable": self.playable,
            "specialized_roles": list(self.specialized_roles),
            "generic_roles": [r for r in ROLE_CAPABILITIES if r not in self.specialized_roles],
            "techniques": list(self.techniques),
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class TechniqueSupport:
    """How far an instrumental technique reaches, stage by stage. A future
    instrument engine (e.g. a guitar engine) replaces ``midi`` with a richer
    realization keyed by the same ``articulation`` name the line generators
    already write, so the composition layer does not change.

    * ``known`` — the engine decides where the technique belongs;
    * ``articulation`` — the LineNote articulation name it writes (None =
      written as real notes, e.g. gallop / tremolo picking);
    * ``midi`` — how it is represented in the MIDI events;
    * ``synth`` — what the synthesizer is expected to reproduce, and the
      external limit (SoundFont / GM) that applies.
    """

    technique: str
    known: bool
    articulation: str | None
    midi: str
    synth: str


@dataclass(slots=True)
class EngineMemory:
    """Bounded cross-phrase memory (anti-repetition). Never grows past ``size``."""

    size: int = 8
    grooves: deque = field(default_factory=deque)
    riffs: deque = field(default_factory=deque)
    fills: deque = field(default_factory=deque)
    licks: deque = field(default_factory=deque)  # improvised interval 4-grams

    def remember(self, bucket: str, value: object) -> None:
        store: deque = getattr(self, bucket)
        store.append(value)
        while len(store) > self.size:
            store.popleft()

    def recent(self, bucket: str, count: int | None = None) -> tuple:
        store: deque = getattr(self, bucket)
        items = tuple(store)
        return items if count is None else items[-count:]


class GenreEngine:
    """Base engine: every line delegates to the generic genre generator.

    Concrete engines override the lines they specialize and list them in
    ``info.specialized_roles``. Engines are instantiated per composer, so the
    bounded memory is never shared between concurrent composers.
    """

    info: EngineInfo

    def __init__(self, info: EngineInfo | None = None) -> None:
        if info is not None:
            self.info = info
        self.memory = EngineMemory()

    # -- lines ---------------------------------------------------------------
    def drums(self, frame: PhraseFrame, spec: RoleSpec) -> tuple[list[LineNote], tuple[int, ...]]:
        return generic.compose_drums(frame, spec)

    def bass(
        self,
        frame: PhraseFrame,
        spec: RoleSpec,
        kicks: tuple[int, ...],
        previous_pitch: int | None,
    ) -> list[LineNote]:
        return generic.compose_bass(frame, spec, kicks, previous_pitch)

    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody: list[LineNote]) -> list[LineNote]:
        return generic.compose_harmony(frame, spec, melody)

    def melody(
        self,
        frame: PhraseFrame,
        spec: RoleSpec,
        previous_pitch: int | None,
        previous_motif,
        *,
        themes: tuple = (),
    ):
        return generic.compose_melody(frame, spec, previous_pitch, previous_motif, themes=themes)

    def counter(self, frame: PhraseFrame, spec: RoleSpec, melody: list[LineNote]) -> list[LineNote]:
        return generic.compose_counter(frame, spec, melody)

    def pad(self, frame: PhraseFrame, spec: RoleSpec) -> list[LineNote]:
        return generic.compose_pad(frame, spec)

    # -- form ----------------------------------------------------------------
    #: long-form director section role → this engine's section name
    DIRECTOR_SECTIONS: dict[str, str] = {}

    def begin_phrase(
        self,
        phrase_index: int,
        dims: dict[str, float],
        rng,
        director_section: str | None = None,
        key=None,
        labels: tuple[str, ...] = (),
    ) -> str:
        """Return the section name for this phrase ('' = no engine form).

        ``director_section`` is the long-form director's section role when a
        director owns the form; engines then translate it instead of running
        their own form (one form authority per composition).
        """
        return ""

    def required_roles(self, section: str) -> tuple[str, ...]:
        return ()

    #: True when the engine decides the chord progression itself (otherwise the
    #: shared functional skeleton of the genre profile is used)
    OWNS_PROGRESSION = False

    def phrase_key(self, key, section: str, *, directed: bool):
        """Key for this phrase (an engine may modulate, e.g. a late step-up).
        Never called to override a long-form director's tonal plan (``directed``)."""
        return key

    def phrase_meter(self, meter, section: str, *, directed: bool):
        """Meter for this phrase. An engine may change it at its own section
        boundaries (e.g. a new movement in another meter); never under a
        long-form director, which owns meter changes. The beat unit and tempo
        stay the caller's (bar sizes differ, the beat stays constant)."""
        return meter

    def dynamics_curve(self, section: str) -> tuple[float, float] | None:
        """Velocity scale at phrase start/end for a section (None = flat).
        Ignored when a long-form director supplies its own curve."""
        return None

    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        """(slots, info) for engines that own the progression; None = shared skeleton."""
        return None

    def specializes(self, role: str) -> bool:
        return role in self.info.specialized_roles
