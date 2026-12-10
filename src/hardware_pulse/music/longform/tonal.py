"""Long-range tonal planning and contextual modulation.

Reuses the theory engine's ``compare_keys`` (common tones and pivot chords) and
``modulation_from_pivot``. Distinguishes four kinds of tonal events:

* local tonicization / modal borrowing — genre harmony devices inside a
  phrase (counted from phrase output, never planned here);
* mode change — same tonic, different mode (parallel/modal shift);
* structural modulation — a new key region for a section, prepared,
  transitioned and confirmed over phrase boundaries.

Keys only change at phrase boundaries, so notes already planned (in the old
key) are never invalidated.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from hardware_pulse.music.theory import KeyContext, Note
from hardware_pulse.music.theory.modulation import compare_keys, modulation_from_pivot

_MINORISH = {"natural_minor", "harmonic_minor", "melodic_minor", "dorian", "phrygian", "locrian"}

# Relation → (semitones from home tonic, mode transform)
RELATIONS = (
    "relative",
    "parallel",
    "dominant",
    "subdominant",
    "mediant",
    "submediant",
    "chromatic_mediant",
    "modal_shift",
    "supertonic",
)

GENRE_RELATIONS: dict[str, dict[str, float]] = {
    "lofi": {"relative": 1.2, "subdominant": 1.0, "parallel": 0.8, "supertonic": 0.6},
    "jazz": {
        "subdominant": 1.0,
        "supertonic": 1.0,
        "mediant": 0.8,
        "relative": 0.8,
        "chromatic_mediant": 0.5,
    },
    "ambient": {"modal_shift": 1.3, "parallel": 1.0, "mediant": 0.8, "relative": 0.7},
    "rock": {"relative": 1.0, "subdominant": 1.0, "dominant": 0.8, "supertonic": 0.6},
    "metal": {"relative": 1.0, "chromatic_mediant": 1.0, "parallel": 0.7, "supertonic": 0.6},
    # plagal / Mixolydian orientation (I–bVII–IV): subdominant first; design choice
    "hard_rock": {"subdominant": 1.0, "relative": 0.8, "dominant": 0.6, "supertonic": 0.6},
    "progressive_metal": {"chromatic_mediant": 1.0, "relative": 0.6, "supertonic": 0.5},
    "symphonic_metal": {"relative": 1.0, "supertonic": 0.7, "chromatic_mediant": 0.5},
    "power_metal": {"supertonic": 1.0, "relative": 0.8, "dominant": 0.6},
    "pop_rock": {"relative": 1.0, "subdominant": 0.9, "dominant": 0.8, "supertonic": 0.6},
    "blues_rock": {"subdominant": 1.0, "relative": 0.6, "dominant": 0.6},
    "alternative_rock": {"relative": 1.0, "mediant": 0.8, "supertonic": 0.6, "subdominant": 0.6},
    "progressive_rock": {"dominant": 1.0, "relative": 0.8, "mediant": 0.6, "supertonic": 0.6},
    "electronic": {"relative": 1.2, "modal_shift": 0.8, "submediant": 0.7},
    "classical": {"dominant": 1.4, "relative": 1.2, "subdominant": 0.9, "parallel": 0.6},
    "orchestral": {
        "relative": 1.0,
        "dominant": 1.0,
        "chromatic_mediant": 0.9,
        "parallel": 0.8,
        "mediant": 0.6,
    },
}

REGION_DISTANCE = {"home": 0.0, "contrast": 0.35, "development": 0.65, "climax": 0.5}


def _related(home: KeyContext, relation: str, rng: random.Random) -> KeyContext | None:
    minorish = home.mode_name in _MINORISH
    tonic = home.tonic

    def at(semitones: int, mode: str) -> KeyContext:
        note = tonic.transpose_semitones(semitones, prefer_flats=semitones in {1, 3, 8, 10})
        return KeyContext(Note(note.letter, note.accidental), mode)

    if relation == "relative":
        return at(9, "natural_minor") if not minorish else at(3, "major")
    if relation == "parallel":
        return KeyContext(tonic, "natural_minor" if not minorish else "major")
    if relation == "dominant":
        return at(7, home.mode_name if home.mode_name in {"major", "natural_minor"} else "major")
    if relation == "subdominant":
        return at(5, home.mode_name if home.mode_name in {"major", "natural_minor"} else "major")
    if relation == "mediant":
        return at(4, "natural_minor") if not minorish else at(3, "major")
    if relation == "submediant":
        return at(9, "natural_minor") if not minorish else at(8, "major")
    if relation == "chromatic_mediant":
        return at(rng.choice((8, 4)), "major")
    if relation == "supertonic":
        return at(2, "dorian" if not minorish else "natural_minor")
    if relation == "modal_shift":
        options = ["lydian", "mixolydian"] if not minorish else ["dorian", "phrygian"]
        options = [mode for mode in options if mode != home.mode_name] or ["major"]
        return KeyContext(tonic, rng.choice(options))
    return None


@dataclass(frozen=True, slots=True)
class KeyCandidate:
    key: KeyContext
    relation: str
    common_tones: int
    pivots: int
    distance: int
    score: float


def key_label(key: KeyContext) -> str:
    return f"{key.tonic.name} {key.mode_name}"


def score_targets(
    home: KeyContext,
    current: KeyContext,
    genre: str,
    region: str,
    rng: random.Random,
) -> list[KeyCandidate]:
    """Rank target keys by genre affinity, common tones, pivots and region distance."""
    preference = GENRE_RELATIONS.get(genre, {"relative": 1.0})
    wanted_distance = REGION_DISTANCE.get(region, 0.35)
    results: list[KeyCandidate] = []
    for relation in RELATIONS:
        weight = preference.get(relation, 0.2)
        target = _related(home, relation, rng)
        if target is None or target == current:
            continue
        info = compare_keys(current, target)
        common = len(info.common_tones)
        distance = 7 - common
        closeness = 1.0 - abs(distance / 7.0 - wanted_distance)
        score = 0.45 * weight + 0.3 * closeness + 0.15 * min(1.0, len(info.pivot_chords) / 3)
        score += 0.1 * (common / 7.0)
        results.append(
            KeyCandidate(
                target, relation, common, len(info.pivot_chords), distance, round(score, 4)
            )
        )
    results.sort(key=lambda item: (-item.score, item.relation))
    return results


@dataclass(frozen=True, slots=True)
class ModulationPlan:
    source: KeyContext
    target: KeyContext
    relation: str
    kind: str  # structural_modulation | mode_change
    strategy: str  # pivot_chord | common_tone | dominant_preparation | modal_shift | chromatic
    start_degree: int | None
    pivot: tuple[int, int] | None
    common_tones: int
    evidence: tuple[str, ...]
    entry_chord: tuple[int, str, str] | None = None  # (root pc, spec, device) in target key

    def summary(self) -> dict[str, object]:
        return {
            "source": key_label(self.source),
            "target": key_label(self.target),
            "relation": self.relation,
            "kind": self.kind,
            "strategy": self.strategy,
            "start_degree": self.start_degree,
            "pivot_degrees": None if self.pivot is None else list(self.pivot),
            "common_tones": self.common_tones,
            "evidence": list(self.evidence),
            "entry_chord": None if self.entry_chord is None else list(self.entry_chord),
        }


def plan_modulation(
    source: KeyContext, target: KeyContext, relation: str, genre: str, rng: random.Random
) -> ModulationPlan:
    """Choose a preparation strategy for moving between two key regions."""
    info = compare_keys(source, target)
    common = len(info.common_tones)
    if source.tonic.pitch_class == target.tonic.pitch_class:
        return ModulationPlan(
            source,
            target,
            relation,
            "mode_change",
            "modal_shift",
            1,
            None,
            common,
            ("mesma tônica, modo diferente: mudança de modo, não modulação",),
        )
    shift = (target.tonic.pitch_class - source.tonic.pitch_class) % 12
    chromatic_genre = genre in {"classical", "orchestral", "jazz", "metal"}
    # Enharmonic diminished seventh: only three dim7 sets exist; vii°7 of the
    # source and of the target are the same notes when the tonics differ by a
    # multiple of 3 semitones, so the chord is respelled toward the new tonic.
    if shift % 3 == 0 and (not info.pivot_chords or (chromatic_genre and rng.random() < 0.35)):
        root = (target.tonic.pitch_class - 1) % 12
        source_root = (source.tonic.pitch_class - 1) % 12
        return ModulationPlan(
            source,
            target,
            relation,
            "structural_modulation",
            "enharmonic_diminished",
            1,
            None,
            common,
            (
                f"vii°7 da origem (raiz {source_root}) = vii°7 do destino (raiz {root}) "
                "por enarmonia; resolve na tônica nova",
                "confirmação por cadência autêntica na frase seguinte",
            ),
            (root, "dim7", "enharmonic_dim7"),
        )
    # Enharmonic augmented triad: four sets; V+ of source and target coincide
    # when the tonics differ by a multiple of 4 semitones.
    if shift % 4 == 0 and not info.pivot_chords:
        root = (target.tonic.pitch_class + 7) % 12
        return ModulationPlan(
            source,
            target,
            relation,
            "structural_modulation",
            "enharmonic_augmented",
            1,
            None,
            common,
            (
                f"V+ da origem e V+ do destino (raiz {root}) têm as mesmas notas; "
                "reinterpretação enarmônica",
            ),
            (root, "aug", "enharmonic_aug"),
        )
    if relation == "chromatic_mediant" or not info.pivot_chords:
        source_triad = {
            source.tonic.pitch_class,
            source.scale.pitch_classes[2],
            source.scale.pitch_classes[4],
        }
        target_triad = {
            target.tonic.pitch_class,
            target.scale.pitch_classes[2],
            target.scale.pitch_classes[4],
        }
        held = sorted(source_triad & target_triad)
        if held:
            minor_target = target.scale.pitch_classes[2] - target.tonic.pitch_class in {3, -9}
            return ModulationPlan(
                source,
                target,
                relation,
                "structural_modulation",
                "common_tone",
                1,
                None,
                common,
                (
                    f"nota comum sustentada entre as tônicas: classe {held[0]}",
                    "entrada direta na tônica nova ligada pela nota comum",
                ),
                (target.tonic.pitch_class, "min" if minor_target else "maj", "common_tone_tonic"),
            )
    if info.pivot_chords:
        # Prefer pivots that function as predominants in the target (ii, IV, vi).
        ranked = sorted(
            info.pivot_chords,
            key=lambda p: ({2: 0, 4: 0, 6: 1, 1: 2}.get(p.target_degree, 3), p.source_degree),
        )
        pivot = ranked[0]
        record = modulation_from_pivot(source, target, pivot)
        return ModulationPlan(
            source,
            target,
            relation,
            "structural_modulation",
            "pivot_chord",
            pivot.target_degree,
            (pivot.source_degree, pivot.target_degree),
            common,
            (
                f"acorde pivô: grau {pivot.source_degree} da origem = grau "
                f"{pivot.target_degree} do destino",
                *record.evidence,
            ),
        )
    if common >= 5:
        return ModulationPlan(
            source,
            target,
            relation,
            "structural_modulation",
            "common_tone",
            5,
            None,
            common,
            (f"{common} notas comuns; entrada pela dominante do destino",),
        )
    if genre in {"metal", "electronic", "orchestral", "jazz"} and rng.random() < 0.5:
        return ModulationPlan(
            source,
            target,
            relation,
            "structural_modulation",
            "chromatic",
            1,
            None,
            common,
            ("transição cromática direta, idiomática no gênero",),
        )
    return ModulationPlan(
        source,
        target,
        relation,
        "structural_modulation",
        "dominant_preparation",
        5,
        None,
        common,
        ("dominante preparatória do destino antes da confirmação",),
    )


@dataclass(slots=True)
class TonalTrajectory:
    """Key regions chosen per section; home is always the anchor for return."""

    home: KeyContext
    regions: dict[str, KeyContext]
    relations: dict[str, str]

    def key_for(self, region: str) -> KeyContext:
        return self.regions.get(region, self.home)

    def summary(self) -> dict[str, object]:
        return {
            "home": key_label(self.home),
            "regions": {name: key_label(key) for name, key in self.regions.items()},
            "relations": dict(self.relations),
        }


def plan_trajectory(
    home: KeyContext,
    genre: str,
    regions: tuple[str, ...],
    rng: random.Random,
    *,
    allow_modulation: bool,
) -> TonalTrajectory:
    chosen: dict[str, KeyContext] = {"home": home}
    relations: dict[str, str] = {"home": "tonic"}
    if not allow_modulation:
        return TonalTrajectory(home, chosen, relations)
    used: set[KeyContext] = {home}
    for region in regions:
        if region in chosen:
            continue
        ranked = [c for c in score_targets(home, home, genre, region, rng) if c.key not in used]
        if not ranked:
            continue
        top = ranked[: min(3, len(ranked))]
        pick = rng.choices(top, weights=[max(0.01, c.score) for c in top], k=1)[0]
        chosen[region] = pick.key
        relations[region] = pick.relation
        used.add(pick.key)
    return TonalTrajectory(home, chosen, relations)
