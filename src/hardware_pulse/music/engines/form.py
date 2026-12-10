"""Genre-specific musical form.

Each engine declares form *templates* (sequences of sections). A composition
is one pass through a template; when it ends, the engine chooses another
template — never the one just used — and builds a new composition. Templates
have optional sections (e.g. a second verse, a longer solo), so consecutive
compositions differ in length and order, not only in notes.

A section tells the line generators *what to do*: state the theme, vary it,
improvise, play the riff, or rest; and how intense it is relative to the
telemetry-driven energy.
"""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Section:
    name: str
    melody: str  # "theme" | "variation" | "solo" | "riff" | "tacet" | "fill"
    intensity: float = 0.0  # added to the energy dimension, clamped to [0, 1]
    optional: float = 0.0  # probability this section is skipped in a composition
    repeat: tuple[int, int] = (1, 1)  # phrases spent in the section (min, max)


@dataclass(frozen=True, slots=True)
class FormTemplate:
    name: str
    sections: tuple[Section, ...]


class FormPlanner:
    """Tracks the current composition's form for one engine (bounded state)."""

    def __init__(self, templates: tuple[FormTemplate, ...]) -> None:
        self.templates = templates
        self.current: tuple[Section, ...] = ()
        self.template: str = ""
        self.position = 0
        self.compositions = 0
        self._last_index: int | None = None
        self._followed_role: str | None = None

    def _new_form(self, rng: random.Random) -> None:
        options = [t for t in self.templates if t.name != self.template] or list(self.templates)
        template = rng.choice(options)
        realized: list[Section] = []
        for section in template.sections:
            if section.optional and rng.random() < section.optional:
                continue
            realized.extend([section] * rng.randint(*section.repeat))
        self.current = tuple(realized)
        self.template = template.name
        self.position = 0
        self.compositions += 1

    def section_named(self, name: str) -> Section | None:
        for template in self.templates:
            for section in template.sections:
                if section.name == name:
                    return section
        return None

    def follow(
        self, phrase_index: int, director_section: str, mapping: dict[str, str]
    ) -> Section | None:
        """Long-form mode: the director owns the form; the engine only translates
        the director's section role into its own idiom (e.g. "climax" → "chorus").

        Returns None if the role has no mapping (the engine then keeps its own form).
        A new composition starts when the director returns to its introduction or
        exposition after having left it.
        """
        name = mapping.get(director_section)
        section = self.section_named(name) if name else None
        if section is None:
            return None
        if self._last_index is not None and phrase_index == self._last_index and self.current:
            return self.current[-1]
        previous = self._followed_role
        restart = (director_section == "introduction" and previous != "introduction") or (
            director_section == "exposition" and previous in ("coda", "resolution")
        )
        if not self.current or restart:
            self.compositions += 1
            self.current = ()
            self.template = "director"
        self._followed_role = director_section
        self._last_index = phrase_index
        self.current = (*self.current[-15:], section)
        self.position = len(self.current)
        return section

    def advance(self, phrase_index: int, rng: random.Random) -> Section:
        # A repeated phrase index (re-planning the same phrase) must not advance.
        if self._last_index is not None and phrase_index == self._last_index and self.current:
            return self.current[max(0, self.position - 1)]
        self._last_index = phrase_index
        self._followed_role = None
        if not self.current or self.position >= len(self.current):
            self._new_form(rng)
        section = self.current[self.position]
        self.position += 1
        return section

    def describe(self) -> dict[str, object]:
        return {
            "template": self.template,
            "position": self.position,
            "length": len(self.current),
            "sections": [s.name for s in self.current],
            "compositions": self.compositions,
        }
