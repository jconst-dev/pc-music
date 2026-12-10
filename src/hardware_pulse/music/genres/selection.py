"""Manual or opt-in automatic genre selection with hysteresis and minimum dwell.

Automatic selection compares *eligible musical dimensions* (never raw sensors)
with each genre's affinity profile. No metric maps directly to a genre. When no
dimension is eligible, the current genre is kept and the reason is explicit.
Changes are only ever applied at phrase boundaries by the engine.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass

from hardware_pulse.music.genres.profiles import AUTO_GENRES, GENRES, get_genre


@dataclass(frozen=True, slots=True)
class GenreDecision:
    genre: str
    changed: bool
    mode: str
    scores: tuple[tuple[str, float], ...]
    reasons: tuple[str, ...]


class GenreSelector:
    def __init__(
        self,
        *,
        mode: str = "manual",
        genre: str = "lofi",
        allowed: tuple[str, ...] = (),
        minimum_dwell_phrases: int = 4,
        hysteresis: float = 0.08,
        history_size: int = 16,
        seed: int = 0,
    ) -> None:
        if mode not in {"manual", "auto"}:
            raise ValueError("Modo de gênero deve ser manual ou auto.")
        self.mode = mode
        self.current = get_genre(genre).name
        self.allowed = tuple(get_genre(name).name for name in allowed) or AUTO_GENRES
        if self.current not in self.allowed:
            self.allowed = (self.current, *self.allowed)
        self.minimum_dwell_phrases = minimum_dwell_phrases
        self.hysteresis = hysteresis
        self.history: deque[str] = deque(maxlen=history_size)
        self.decisions: deque[GenreDecision] = deque(maxlen=history_size)
        self.dwell = 0
        self._rng = random.Random(seed ^ 0x6E6E)

    def set_manual(self, genre: str) -> None:
        self.mode = "manual"
        name = get_genre(genre).name
        if name != self.current:
            self.current = name
            self.dwell = 0

    def set_auto(self, allowed: tuple[str, ...] = ()) -> None:
        self.mode = "auto"
        if allowed:
            self.allowed = tuple(get_genre(name).name for name in allowed)

    @staticmethod
    def affinity(genre: str, dims: dict[str, float]) -> float | None:
        profile = GENRES[genre]
        shared = [name for name in profile.affinity if name in dims]
        if not shared:
            return None
        distance = sum(abs(dims[name] - profile.affinity[name]) for name in shared) / len(shared)
        return 1.0 - distance

    def decide(self, dims: dict[str, float], *, neutral: bool) -> GenreDecision:
        """Called once per phrase boundary."""
        self.dwell += 1
        reasons: list[str] = []
        scores: list[tuple[str, float]] = []
        changed = False
        if self.mode == "manual":
            reasons.append(f"gênero fixo manual: {self.current}")
        elif neutral:
            reasons.append("sem dimensões elegíveis: mantém o gênero atual (fallback explícito)")
        else:
            novelty = dims.get("novelty", 0.0)
            for name in self.allowed:
                score = self.affinity(name, dims)
                if score is None:
                    continue
                recent = list(self.history)[-4:].count(name)
                score += 0.05 * novelty * (recent == 0) - 0.01 * recent
                scores.append((name, round(score, 4)))
            scores.sort(key=lambda item: (-item[1], item[0]))
            current_score = dict(scores).get(self.current, 0.0)
            if scores:
                best, best_score = scores[0]
                if best == self.current:
                    reasons.append("gênero atual continua o mais compatível")
                elif self.dwell < self.minimum_dwell_phrases:
                    reasons.append(
                        f"permanência mínima: {self.dwell}/{self.minimum_dwell_phrases} frases"
                    )
                elif best_score < current_score + self.hysteresis:
                    reasons.append(
                        f"histerese: {best} ({best_score:.3f}) não supera "
                        f"{self.current} ({current_score:.3f}) + {self.hysteresis:.2f}"
                    )
                else:
                    reasons.append(
                        f"troca para {best}: afinidade {best_score:.3f} vs {current_score:.3f}"
                    )
                    self.current = best
                    self.dwell = 0
                    changed = True
        self.history.append(self.current)
        decision = GenreDecision(self.current, changed, self.mode, tuple(scores), tuple(reasons))
        self.decisions.append(decision)
        return decision
