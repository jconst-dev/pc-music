"""Shared explainable preference scoring and deterministic candidate selection."""

from __future__ import annotations

import random

from hardware_pulse.music.composition.models import CandidateEvaluation

DEFAULT_WEIGHTS = (
    ("coerência_harmônica", 0.30),
    ("continuidade_musical", 0.20),
    ("adequação_telemetria", 0.15),
    ("identidade_motívica", 0.15),
    ("desenvolvimento", 0.10),
    ("variedade", 0.10),
)


def evaluate_candidate(
    candidate: str,
    components: tuple[tuple[str, float], ...],
    *,
    weights: tuple[tuple[str, float], ...] | None = None,
    explanation: tuple[str, ...] = (),
) -> CandidateEvaluation:
    """Return a normalized heuristic score; it is not an artistic-quality measure."""
    selected_weights = dict(DEFAULT_WEIGHTS)
    if weights is not None:
        selected_weights.update(weights)
    if any(not 0.0 <= value <= 1.0 for _, value in components):
        raise ValueError("Componentes de avaliação devem estar normalizados entre 0 e 1.")
    denominator = sum(selected_weights.get(name, 0.0) for name, _ in components)
    score = (
        sum(value * selected_weights.get(name, 0.0) for name, value in components) / denominator
        if denominator
        else 0.0
    )
    return CandidateEvaluation(candidate, score, components, explanation)


def select_ranked(
    candidates: tuple[CandidateEvaluation, ...],
    rng: random.Random,
    *,
    exploration: float = 0.25,
) -> CandidateEvaluation:
    """Select among the top tier using only the provided local random generator."""
    valid = [item for item in candidates if item.accepted]
    if not valid:
        raise ValueError("A seleção requer pelo menos um candidato válido.")
    valid.sort(key=lambda item: (-item.score, item.candidate))
    top = valid[: min(3, len(valid))]
    if len(top) == 1 or exploration <= 0:
        return top[0]
    weights = [max(0.01, item.score) for item in top]
    weights[0] *= max(0.0, 1.0 - exploration) + 0.5
    return rng.choices(top, weights=weights, k=1)[0]
