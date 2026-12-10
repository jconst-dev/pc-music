"""Instrumentation policy: which roles sound and on which instruments.

* ``auto`` — the genre profile chooses the roles and programs;
* ``custom`` — only the roles the user selected sound, each on the chosen
  GM program (percussion roles take no program);
* ``solo`` — a single instrument; it covers the roles its nature allows
  (keyboards and harp: melody, harmony and bass; guitars: melody and harmony;
  everything else: the melody alone).
"""

from __future__ import annotations

from dataclasses import dataclass

from hardware_pulse.music.instruments import instrument
from hardware_pulse.music.orchestration.catalog import InstrumentFamily

MODES = ("auto", "custom", "solo")
ROLES = ("melody", "harmony", "bass", "drums", "counter", "pad")
PERCUSSION_ROLES = frozenset({"drums"})
FULL_RANGE_FAMILIES = frozenset(
    {InstrumentFamily.PIANO, InstrumentFamily.ORGAN, InstrumentFamily.CHROMATIC_PERCUSSION}
)
HARP = 46


@dataclass(frozen=True, slots=True)
class Instrumentation:
    mode: str = "auto"
    roles: tuple[tuple[str, int | None], ...] = ()
    program: int | None = None

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError("Modo de instrumentação deve ser auto, custom ou solo.")
        if self.mode == "custom":
            if not self.roles:
                raise ValueError("A instrumentação personalizada exige ao menos um instrumento.")
            seen = set()
            for role, program in self.roles:
                if role not in ROLES:
                    raise ValueError(f"Papel desconhecido: {role}.")
                if role in seen:
                    raise ValueError(f"Papel repetido: {role}.")
                seen.add(role)
                if role in PERCUSSION_ROLES:
                    if program is not None:
                        raise ValueError("A bateria não usa programa GM.")
                else:
                    instrument(program)  # validates 0..127
        if self.mode == "solo":
            instrument(self.program)

    @classmethod
    def from_dict(cls, data: dict) -> Instrumentation:
        if not isinstance(data, dict) or set(data) - {"mode", "roles", "program"}:
            raise ValueError("Use mode, roles e program.")
        roles = data.get("roles") or {}
        if not isinstance(roles, dict):
            raise ValueError("roles deve ser um objeto papel → programa.")
        return cls(
            str(data.get("mode", "auto")),
            tuple((str(role), program) for role, program in roles.items()),
            data.get("program"),
        )

    def solo_roles(self) -> tuple[str, ...]:
        family = instrument(self.program).family
        if family in FULL_RANGE_FAMILIES or self.program == HARP:
            return ("melody", "harmony", "bass")
        if family is InstrumentFamily.GUITAR:
            return ("melody", "harmony")
        return ("melody",)

    def ensemble(self, profile) -> dict[str, int | None] | None:
        """Role → program for ``profile``; None means automatic instrumentation."""
        if self.mode == "auto":
            return None
        present = {spec.role for spec in profile.roles}
        if self.mode == "solo":
            chosen = {role: self.program for role in self.solo_roles() if role in present}
            return chosen or {"melody": self.program}
        chosen = {role: program for role, program in self.roles if role in present}
        if not chosen:  # none of the chosen roles exists in this genre
            role, program = next(((r, p) for r, p in self.roles if p is not None), ("melody", None))
            chosen = {"melody": program} if program is not None else {}
        return chosen or None

    def to_dict(self) -> dict[str, object]:
        """Canonical form, accepted back by ``from_dict``."""
        data: dict[str, object] = {"mode": self.mode}
        if self.mode == "custom":
            data["roles"] = {role: program for role, program in self.roles}
        if self.mode == "solo":
            data["program"] = self.program
        return data

    def as_dict(self) -> dict[str, object]:
        """Canonical form plus derived, read-only details for display."""
        data = self.to_dict()
        if self.mode == "solo":
            data["solo_roles"] = list(self.solo_roles())
            data["instrument"] = instrument(self.program).name
        return data
