"""Genre-aware harmony built on the chord/scale theory engine.

The planner produces a functional skeleton per phrase from a bounded weighted
grammar, decorates qualities per genre (sevenths, extensions, alterations,
power/sus/add chords) and proposes *reharmonization alternatives* per slot
(secondary dominants, tonicizations, tritone substitutions, modal borrowing,
passing diminished chords, chromatic approach chords, deceptive cadences, pedals).
Alternatives are only accepted after :func:`reharmonize` scores them against the
melody actually written over each slot. Local tonicization never changes the
phrase key; structural modulation belongs to the long-form layer.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace

from hardware_pulse.music.composition.evaluator import evaluate_candidate
from hardware_pulse.music.composition.selection import select_ranked
from hardware_pulse.music.genres.timing import Meter
from hardware_pulse.music.theory import (
    ChordStructure,
    KeyContext,
    add_chord,
    build_chord,
    harmonize_scale,
    spell_pitch_class,
)

# --------------------------------------------------------------------------- qualities

#: Quality specification -> (base quality, keyword arguments, use add_chord extension)
QUALITY_SPECS: dict[str, tuple[str, dict[str, tuple], int | None]] = {
    "maj": ("major", {}, None),
    "min": ("minor", {}, None),
    "dim": ("diminished", {}, None),
    "aug": ("augmented", {}, None),
    "power": ("major", {"omissions": ("3",)}, None),
    "sus2": ("sus2", {}, None),
    "sus4": ("sus4", {}, None),
    "maj7": ("maj7", {}, None),
    "m7": ("m7", {}, None),
    "7": ("dominant7", {}, None),
    "m7b5": ("half_diminished7", {}, None),
    "dim7": ("diminished7", {}, None),
    "mMaj7": ("mMaj7", {}, None),
    "6": ("major", {"extensions": (6,)}, None),
    "m6": ("minor", {"extensions": (6,)}, None),
    "69": ("major", {"extensions": (6,)}, 9),
    "m69": ("minor", {"extensions": (6,)}, 9),
    "add9": ("major", {}, 9),
    "madd9": ("minor", {}, 9),
    "maj9": ("maj7", {"extensions": (9,)}, None),
    "m9": ("m7", {"extensions": (9,)}, None),
    "9": ("dominant7", {"extensions": (9,)}, None),
    "m11": ("m7", {"extensions": (11,)}, None),
    "13": ("dominant7", {"extensions": (13,), "omissions": ("11",)}, None),
    "7b9": ("dominant7", {"alterations": ("b9",)}, None),
    "7#9": ("dominant7", {"alterations": ("#9",)}, None),
    "7#11": ("dominant7", {"alterations": ("#11",)}, None),
    "7b13": ("dominant7", {"alterations": ("b13",)}, None),
    "7alt": ("dominant7", {"alterations": ("#5", "b9")}, None),
    "maj7#11": ("maj7", {"alterations": ("#11",)}, None),
}
SYMBOL_SUFFIX = {
    "maj": "",
    "min": "m",
    "dim": "°",
    "aug": "+",
    "power": "5",
    "m7b5": "ø7",
    "dim7": "°7",
    "mMaj7": "m(maj7)",
    "69": "6/9",
    "m69": "m6/9",
}
EXTENDED_SPECS = frozenset(
    {"69", "m69", "add9", "madd9", "maj9", "m9", "9", "m11", "13", "maj7#11", "6", "m6"}
)
ALTERED_SPECS = frozenset({"7b9", "7#9", "7#11", "7b13", "7alt"})
_ROMAN = ("I", "bII", "II", "bIII", "III", "IV", "#IV", "V", "bVI", "VI", "bVII", "VII")
_DEGREE_FUNCTION = {1: "T", 2: "PD", 3: "T", 4: "PD", 5: "D", 6: "T", 7: "D"}


def build_quality(root_pc: int, spec: str, *, prefer_flats: bool = False) -> ChordStructure:
    """Build one chord formula through the theory engine, validating its spelling."""
    base, kwargs, added = QUALITY_SPECS[spec]
    root = spell_pitch_class(root_pc, prefer_flats=prefer_flats)
    if added is None:
        return build_chord(root, base, **kwargs)
    return add_chord(root, base, added, **kwargs)


def chord_symbol_name(root_pc: int, spec: str, bass_pc: int | None, *, prefer_flats: bool) -> str:
    name = spell_pitch_class(root_pc, prefer_flats=prefer_flats).name
    symbol = name + SYMBOL_SUFFIX.get(spec, spec)
    if bass_pc is not None and bass_pc != root_pc:
        symbol += "/" + spell_pitch_class(bass_pc, prefer_flats=prefer_flats).name
    return symbol


MINOR_SPECS = frozenset({"min", "m7", "m9", "m11", "m6", "m69", "madd9", "mMaj7"})


def is_minor_spec(spec: str) -> bool:
    return spec in MINOR_SPECS or spec in {"m7b5", "dim", "dim7"}


def roman_label(offset: int, spec: str) -> str:
    numeral = _ROMAN[offset % 12]
    if is_minor_spec(spec):
        numeral = numeral.replace("I", "i").replace("V", "v")
    special = {"dim": "°", "dim7": "°7", "m7b5": "ø7", "aug": "+", "power": "5"}
    if spec in special:
        return numeral + special[spec]
    if spec in {"maj", "min"}:
        return numeral
    return numeral + (spec[1:] if spec in MINOR_SPECS else spec)


@dataclass(frozen=True, slots=True)
class ChordChoice:
    root_pc: int
    spec: str
    structure: ChordStructure
    symbol: str
    roman: str
    function: str
    degree: int | None
    device: str | None
    bass_pc: int
    fallback: str | None = None

    @property
    def pitch_classes(self) -> frozenset[int]:
        return self.structure.pitch_classes | {self.bass_pc}

    @property
    def extensions(self) -> tuple[str, ...]:
        return tuple(tone.label for tone in self.structure.tones if tone.degree >= 9)

    @property
    def is_chromatic_device(self) -> bool:
        return self.device is not None and self.device not in {"pedal", "diatonic"}


@dataclass(frozen=True, slots=True)
class HarmonySlot:
    start_tick: int
    duration_ticks: int
    chord: ChordChoice
    alternatives: tuple[ChordChoice, ...] = ()
    split_alternatives: tuple[tuple[ChordChoice, ChordChoice], ...] = ()
    reasons: tuple[str, ...] = ()

    @property
    def end_tick(self) -> int:
        return self.start_tick + self.duration_ticks


@dataclass(frozen=True, slots=True)
class HarmonicLanguage:
    """Per-genre harmonic vocabulary and grammar; every field is used by the planner."""

    transitions: dict[int, tuple[tuple[int, float], ...]]
    start_degrees: tuple[tuple[int, float], ...]
    cadences: tuple[tuple[str, float], ...]
    qualities: dict[str, tuple[str, ...]]  # diatonic base -> specs ordered simple→rich
    chords_per_bar: tuple[tuple[int, float], ...]
    devices: dict[str, float]  # reharmonization device -> genre affinity 0..1
    pedal_probability: float
    repetition_tolerance: float  # 1.0 = loops/riffs are idiomatic


def _diatonic_base(key: KeyContext, degree: int) -> tuple[int, str]:
    sevenths = harmonize_scale(key.scale, voices=4)
    chord = sevenths[degree - 1]
    intervals = chord.interval_classes
    base = {
        (0, 4, 7, 11): "maj7",
        (0, 4, 7, 10): "7",
        (0, 3, 7, 10): "m7",
        (0, 3, 6, 10): "m7b5",
        (0, 3, 6, 9): "dim7",
        (0, 3, 7, 11): "mMaj7",
        (0, 4, 8, 11): "aug",
    }.get(intervals, "maj7")
    return chord.root.pitch_class, base


_BASE_FAMILY = {
    "maj7": "major",
    "7": "dominant",
    "m7": "minor",
    "m7b5": "half_diminished",
    "dim7": "diminished",
    "mMaj7": "minor",
    "aug": "major",
}


def _choose_spec(
    language: HarmonicLanguage, base: str, complexity: float, rng: random.Random
) -> str:
    family = _BASE_FAMILY.get(base, "major")
    options = language.qualities.get(family) or language.qualities.get("major") or ("maj",)
    # Complexity selects a window over the simple→rich list; rng picks inside it.
    centre = complexity * (len(options) - 1)
    weights = [1.0 / (1.0 + abs(index - centre)) for index in range(len(options))]
    return rng.choices(options, weights=weights, k=1)[0]


def make_choice(
    key: KeyContext,
    root_pc: int,
    spec: str,
    *,
    degree: int | None,
    function: str,
    device: str | None,
    bass_pc: int | None = None,
) -> ChordChoice:
    offset_from_tonic = (root_pc - key.tonic.pitch_class) % 12
    prefer_flats = (
        key.tonic.accidental < 0 or key.tonic.name == "F" or offset_from_tonic in {1, 3, 8, 10}
    )
    fallback = None
    try:
        structure = build_quality(root_pc, spec, prefer_flats=prefer_flats)
    except ValueError:
        # An unsupported spelling (double accidentals) falls back to the triad.
        fallback = f"spelling_fallback:{spec}"
        spec = "min" if spec.startswith("m") and not spec.startswith("maj") else "maj"
        structure = build_quality(root_pc, spec, prefer_flats=not prefer_flats)
    offset = (root_pc - key.tonic.pitch_class) % 12
    bass = root_pc if bass_pc is None else bass_pc
    return ChordChoice(
        root_pc,
        spec,
        structure,
        chord_symbol_name(root_pc, spec, bass, prefer_flats=prefer_flats),
        roman_label(offset, spec),
        function,
        degree,
        device,
        bass,
        fallback,
    )


def diatonic_choice(
    key: KeyContext,
    degree: int,
    language: HarmonicLanguage,
    complexity: float,
    rng: random.Random,
) -> ChordChoice:
    root_pc, base = _diatonic_base(key, degree)
    spec = _choose_spec(language, base, complexity, rng)
    return make_choice(
        key, root_pc, spec, degree=degree, function=_DEGREE_FUNCTION[degree], device="diatonic"
    )


# --------------------------------------------------------------------------- skeleton


def _slot_boundaries(meter: Meter, measures: int, per_bar: int) -> tuple[tuple[int, int], ...]:
    slots: list[tuple[int, int]] = []
    for bar in range(measures):
        start = bar * meter.bar_ticks
        if per_bar <= 1 or len(meter.group_starts) < 2:
            slots.append((start, meter.bar_ticks))
            continue
        # Split at the group start closest to the middle: 3+2 in 5/4, 2+2|3 in 7/8.
        middle = min(meter.group_starts[1:], key=lambda tick: abs(tick - meter.bar_ticks / 2))
        slots.append((start, middle))
        slots.append((start + middle, meter.bar_ticks - middle))
    return tuple(slots)


def _cadence_degrees(cadence: str, minorish: bool) -> tuple[int, ...]:
    return {
        "authentic": (5, 1),
        "half": (2, 5) if not minorish else (4, 5),
        "plagal": (4, 1),
        "deceptive": (5, 6),
        "modal": (7, 1),
        "phrygian": (2, 1),
        "open": (4, 6),
    }[cadence]


def _walk(
    language: HarmonicLanguage,
    length: int,
    ending: tuple[int, ...],
    rng: random.Random,
    start: int | None,
) -> tuple[int, ...]:
    if length <= len(ending):
        return ending[-length:]
    degrees = [start or rng.choices(*zip(*language.start_degrees), k=1)[0]]
    while len(degrees) < length - len(ending):
        options = language.transitions.get(degrees[-1]) or ((1, 1.0),)
        names, weights = zip(*options)
        degrees.append(rng.choices(names, weights=weights, k=1)[0])
    return tuple(degrees) + ending


def plan_skeleton(
    key: KeyContext,
    meter: Meter,
    measures: int,
    language: HarmonicLanguage,
    *,
    complexity: float,
    tension: float,
    previous_degrees: tuple[int, ...],
    phrase_role: str,
    rng: random.Random,
    candidates: int = 6,
    cadence: str | None = None,
    start_degree: int | None = None,
    entry_chord: tuple[int, str, str] | None = None,
) -> tuple[tuple[HarmonySlot, ...], dict[str, object]]:
    """Evaluate bounded functional skeletons and decorate the winner."""
    names, weights = zip(*language.chords_per_bar)
    per_bar = rng.choices(names, weights=weights, k=1)[0]
    boundaries = _slot_boundaries(meter, measures, per_bar)
    minorish = key.scale.pitch_classes[2] - key.scale.pitch_classes[0] == 3
    cadence_names, cadence_weights = zip(*language.cadences)
    evaluated = []
    walks: dict[str, tuple[tuple[int, ...], str]] = {}
    forced_cadence = cadence
    for index in range(candidates):
        cadence = rng.choices(cadence_names, weights=cadence_weights, k=1)[0]
        if phrase_role == "antecedent" and "half" in cadence_names:
            cadence = "half" if rng.random() < 0.7 else cadence
        if cadence == "deceptive" and phrase_role == "antecedent":
            cadence = "authentic"
        if forced_cadence is not None:  # structural goal from a long-form plan
            cadence = forced_cadence
        ending = _cadence_degrees(cadence, minorish)
        walk = _walk(language, len(boundaries), ending, rng, start_degree)
        functions = [_DEGREE_FUNCTION[degree] for degree in walk]
        tension_ratio = sum(item in {"D", "PD"} for item in functions) / len(functions)
        roots = [_diatonic_base(key, degree)[0] for degree in walk]
        sevenths = harmonize_scale(key.scale, voices=3)
        common = [
            len(sevenths[a - 1].pitch_classes & sevenths[b - 1].pitch_classes) / 3
            for a, b in zip(walk, walk[1:])
        ]
        repeats = sum(a == b for a, b in zip(walk, walk[1:])) / max(1, len(walk) - 1)
        same_as_previous = 1.0 if walk == previous_degrees else 0.0
        components = (
            ("coerência_harmônica", 1.0 if walk[-1] in {1, 5, 6} else 0.6),
            ("continuidade_musical", sum(common) / max(1, len(common))),
            ("adequação_telemetria", 1.0 - abs(tension_ratio - (0.35 + 0.4 * tension))),
            (
                "variedade",
                max(
                    0.0,
                    1.0
                    - 0.6 * repeats
                    - (1.0 - language.repetition_tolerance) * 0.4 * same_as_previous,
                ),
            ),
            ("identidade_motívica", 0.5 + 0.5 * language.repetition_tolerance * same_as_previous),
        )
        evaluation = evaluate_candidate(
            f"skeleton-{index}",
            components,
            explanation=(f"Cadência {cadence}; raízes {roots}.",),
        )
        evaluated.append(evaluation)
        walks[evaluation.candidate] = (walk, cadence)
    selected = select_ranked(tuple(evaluated), rng)
    walk, cadence = walks[selected.candidate]
    slots: list[HarmonySlot] = []
    for position, ((start, duration), degree) in enumerate(zip(boundaries, walk, strict=True)):
        chord = diatonic_choice(key, degree, language, complexity, rng)
        slots.append(HarmonySlot(start, duration, chord, reasons=(f"grau {degree}",)))
    slots = list(_attach_alternatives(key, slots, language, complexity, cadence, rng))
    entry_info = None
    if entry_chord is not None and slots:
        root_pc, spec, device = entry_chord
        first = slots[0]
        chord = make_choice(key, root_pc, spec, degree=None, function="D-prep", device=device)
        # Decorations of the replaced chord no longer apply to the entry chord.
        slots[0] = replace(
            first,
            chord=chord,
            alternatives=(),
            split_alternatives=(),
            reasons=(f"preparação da modulação: {device}",),
        )
        entry_info = {"symbol": chord.symbol, "device": device, "spec": spec}
    return tuple(slots), {
        "entry_chord": entry_info,
        "cadence": cadence,
        "cadence_forced": forced_cadence is not None,
        "chords_per_bar": per_bar,
        "skeleton": walk,
        "candidates": len(evaluated),
        "selected_score": round(selected.score, 4),
    }


# --------------------------------------------------------------------------- devices


def _dominant_of(key: KeyContext, target_pc: int, spec: str, device: str) -> ChordChoice:
    return make_choice(
        key, (target_pc + 7) % 12, spec, degree=None, function="D-sec", device=device
    )


def _attach_alternatives(
    key: KeyContext,
    slots: list[HarmonySlot],
    language: HarmonicLanguage,
    complexity: float,
    cadence: str,
    rng: random.Random,
) -> tuple[HarmonySlot, ...]:
    devices = language.devices
    tonic = key.tonic.pitch_class
    major_mode = key.scale.pitch_classes[2] - key.scale.pitch_classes[0] == 4
    result: list[HarmonySlot] = []
    for index, slot in enumerate(slots):
        alternatives: list[ChordChoice] = []
        splits: list[tuple[ChordChoice, ChordChoice]] = []
        chord = slot.chord
        following = slots[index + 1].chord if index + 1 < len(slots) else None
        dominant_options = tuple(
            spec
            for spec in language.qualities.get("dominant", ("7",))
            if spec not in {"power", "sus2", "sus4", "maj"}
        ) or ("7",)
        dominant_spec = dominant_options[0]
        if complexity >= 0.55 and devices.get("altered_dominant", 0) > 0:
            dominant_spec = rng.choice(("7b9", "13", "7alt", "9"))
        if following is not None and following.spec not in {"dim", "dim7", "m7b5"}:
            target = following.root_pc
            if devices.get("secondary_dominant", 0) > 0 and target != tonic:
                alternatives.append(_dominant_of(key, target, dominant_spec, "secondary_dominant"))
            if devices.get("secondary_leading_tone", 0) > 0 and target != tonic:
                alternatives.append(
                    make_choice(
                        key,
                        (target - 1) % 12,
                        "dim7",
                        degree=None,
                        function="D-sec",
                        device="secondary_leading_tone",
                    )
                )
            long_slot = slot.duration_ticks >= 960
            if devices.get("tonicization", 0) > 0 and long_slot and target != tonic:
                minor_target = is_minor_spec(following.spec)
                predominant = make_choice(
                    key,
                    (target + 2) % 12,
                    "m7b5" if minor_target else "m7",
                    degree=None,
                    function="PD-sec",
                    device="tonicization",
                )
                splits.append(
                    (
                        predominant,
                        _dominant_of(key, target, dominant_spec, "tonicization"),
                    )
                )
            if devices.get("chromatic_approach", 0) > 0 and (chord.root_pc - target) % 12 not in {
                1,
                11,
            }:
                splits.append(
                    (
                        chord,
                        make_choice(
                            key,
                            (target + 1) % 12,
                            "7",
                            degree=None,
                            function="D-sub",
                            device="chromatic_approach",
                        ),
                    )
                )
            if devices.get("passing_diminished", 0) > 0 and (target - chord.root_pc) % 12 == 2:
                splits.append(
                    (
                        chord,
                        make_choice(
                            key,
                            (chord.root_pc + 1) % 12,
                            "dim7",
                            degree=None,
                            function="pass",
                            device="passing_diminished",
                        ),
                    )
                )
        if (
            devices.get("tritone_substitution", 0) > 0
            and chord.function == "D"
            and following is not None
            and (following.root_pc - chord.root_pc) % 12 == 5
        ):
            alternatives.append(
                make_choice(
                    key,
                    (chord.root_pc + 6) % 12,
                    "7" if complexity < 0.7 else "7#11",
                    degree=None,
                    function="D-sub",
                    device="tritone_substitution",
                )
            )
        if devices.get("modal_borrowing", 0) > 0 and chord.degree is not None:
            offset = (chord.root_pc - tonic) % 12
            borrowed = None
            if major_mode and offset == 5:
                borrowed = (chord.root_pc, _choose_spec(language, "m7", complexity, rng))
            elif major_mode and offset == 9:
                borrowed = ((tonic + 8) % 12, _choose_spec(language, "maj7", complexity, rng))
            elif major_mode and offset == 7 and chord.function == "D":
                borrowed = ((tonic + 10) % 12, _choose_spec(language, "maj7", complexity, rng))
            elif not major_mode and offset == 5:
                borrowed = (chord.root_pc, _choose_spec(language, "maj7", complexity, rng))
            elif not major_mode and offset == 7:
                borrowed = (chord.root_pc, dominant_spec)
            if borrowed is not None:
                alternatives.append(
                    make_choice(
                        key,
                        borrowed[0],
                        borrowed[1],
                        degree=None,
                        function=chord.function,
                        device="modal_borrowing",
                    )
                )
        is_last = index == len(slots) - 1
        if (
            is_last
            and devices.get("deceptive_cadence", 0) > 0
            and cadence == "authentic"
            and chord.degree == 1
        ):
            root_pc, base = _diatonic_base(key, 6)
            alternatives.append(
                make_choice(
                    key,
                    root_pc,
                    _choose_spec(language, base, complexity, rng),
                    degree=6,
                    function="T-deceptive",
                    device="deceptive_cadence",
                )
            )
        if chord.function == "D" and devices.get("suspension_chord", 0) > 0:
            suspended = make_choice(
                key,
                chord.root_pc,
                "sus4",
                degree=chord.degree,
                function="D",
                device="suspension_chord",
            )
            splits.append((suspended, chord))
        result.append(
            replace(slot, alternatives=tuple(alternatives), split_alternatives=tuple(splits))
        )
    return tuple(result)


def apply_pedal(
    key: KeyContext, slots: tuple[HarmonySlot, ...], pedal_pc: int
) -> tuple[HarmonySlot, ...]:
    """Hold one bass pitch class under the progression, producing slash chords."""
    pedalled = []
    for slot in slots:
        chord = slot.chord
        pedalled.append(
            replace(
                slot,
                chord=make_choice(
                    key,
                    chord.root_pc,
                    chord.spec,
                    degree=chord.degree,
                    function=chord.function,
                    device="pedal" if chord.device in {None, "diatonic"} else chord.device,
                    bass_pc=pedal_pc,
                ),
                reasons=(*slot.reasons, "pedal"),
            )
        )
    return tuple(pedalled)


# --------------------------------------------------------------------------- reharmonization


def _available_tensions(chord: ChordChoice) -> frozenset[int]:
    """Pitch classes usable as unresolved tensions over this chord (heuristic)."""
    root = chord.root_pc
    if chord.spec in {"7", "9", "13", "7b9", "7#9", "7#11", "7b13", "7alt"}:
        offsets = {2, 9, 1, 3, 6, 8}
    elif chord.spec.startswith("m") and chord.spec not in {"m7b5", "maj7"}:
        offsets = {2, 5, 9}
    elif chord.spec in {"m7b5", "dim", "dim7"}:
        offsets = {5, 8, 2}
    elif chord.spec == "power":
        offsets = {2, 3, 4, 5, 9, 10}
    else:
        offsets = {2, 9, 6}
    return frozenset((root + item) % 12 for item in offsets)


def melodic_compatibility(chord: ChordChoice, notes: tuple[tuple[int, int, float], ...]) -> float:
    """Weighted fit of (tick, pitch, metric weight) melody notes over a chord."""
    if not notes:
        return 0.75
    tensions = _available_tensions(chord)
    total = 0.0
    weight_sum = 0.0
    for _, pitch, weight in notes:
        pitch_class = pitch % 12
        if pitch_class in chord.pitch_classes:
            fit = 1.0
        elif pitch_class in tensions:
            fit = 0.65
        else:
            fit = 0.35 if weight < 0.5 else 0.0
        total += fit * (0.4 + weight)
        weight_sum += 0.4 + weight
    return total / weight_sum


def reharmonize(
    slots: tuple[HarmonySlot, ...],
    melody: tuple[tuple[int, int, float], ...],
    language: HarmonicLanguage,
    *,
    complexity: float,
    rng: random.Random,
) -> tuple[tuple[HarmonySlot, ...], list[dict[str, object]], int]:
    """Choose per slot between the skeleton chord and each device alternative.

    Returns the final slots, explainable decision records, and candidate count.
    Alternatives that clash with strong melody notes are rejected, so devices are
    never inserted just because the genre allows them.
    """
    final: list[HarmonySlot] = []
    decisions: list[dict[str, object]] = []
    visited = 0
    # Bounded colour: at most this many chromatic devices per phrase.
    budget = max(1, round(len(slots) * (0.12 + 0.33 * complexity)))
    used = 0
    for index, slot in enumerate(slots):
        inside = tuple(item for item in melody if slot.start_tick <= item[0] < slot.end_tick)
        base_fit = melodic_compatibility(slot.chord, inside)
        options: list[tuple[str, tuple[HarmonySlot, ...], float, str]] = [
            ("skeleton", (slot,), base_fit, "diatonic")
        ]
        opening_tonic = index == 0 and slot.chord.degree == 1
        if opening_tonic or used >= budget:
            final.append(replace(slot, alternatives=(), split_alternatives=()))
            visited += 1
            decisions.append(
                {
                    "tick": slot.start_tick,
                    "skeleton": slot.chord.symbol,
                    "chosen": [slot.chord.symbol],
                    "device": "diatonic",
                    "melodic_fit": round(base_fit, 3),
                    "options": 1,
                    "rejected_for_melody": 0,
                    "reason": "tônica de abertura" if opening_tonic else "orçamento de cor",
                }
            )
            continue

        def gate(device: str | None) -> bool:
            affinity = language.devices.get(device or "", 0.0)
            return rng.random() < affinity * (0.3 + 0.7 * complexity)

        for alternative in slot.alternatives:
            if not gate(alternative.device):
                continue
            fit = melodic_compatibility(alternative, inside)
            options.append(
                (
                    alternative.device or "alt",
                    (replace(slot, chord=alternative, alternatives=(), split_alternatives=()),),
                    fit,
                    alternative.device or "alt",
                )
            )
        half = slot.duration_ticks // 2
        if half >= 240:
            for first, second in slot.split_alternatives:
                split_device = second.device if second.device != "diatonic" else first.device
                if not gate(split_device):
                    continue
                first_slot = replace(
                    slot, duration_ticks=half, chord=first, alternatives=(), split_alternatives=()
                )
                second_slot = replace(
                    slot,
                    start_tick=slot.start_tick + half,
                    duration_ticks=slot.duration_ticks - half,
                    chord=second,
                    alternatives=(),
                    split_alternatives=(),
                )
                first_notes = tuple(item for item in inside if item[0] < first_slot.end_tick)
                second_notes = tuple(item for item in inside if item[0] >= second_slot.start_tick)
                fit = 0.5 * (
                    melodic_compatibility(first, first_notes)
                    + melodic_compatibility(second, second_notes)
                )
                device = second.device if second.device != "diatonic" else first.device
                label = device or "split"
                options.append((label, (first_slot, second_slot), fit, label))
        visited += len(options)
        evaluations = []
        for index, (label, _, fit, device) in enumerate(options):
            affinity = 0.5 if device == "diatonic" else language.devices.get(device, 0.0)
            complexity_fit = 1.0 - abs(complexity - (0.2 if device == "diatonic" else 0.75))
            accepted = fit >= 0.55 or device == "diatonic"
            evaluation = evaluate_candidate(
                f"{index}-{label}",
                (
                    ("coerência_harmônica", min(1.0, fit)),
                    ("adequação_telemetria", max(0.0, complexity_fit)),
                    ("identidade_motívica", affinity),
                ),
                explanation=(f"compatibilidade melódica {fit:.2f}",),
            )
            evaluations.append(replace(evaluation, accepted=accepted))
        accepted = tuple(item for item in evaluations if item.accepted)
        chosen = select_ranked(accepted, rng)
        chosen_index = int(chosen.candidate.split("-", 1)[0])
        label, chosen_slots, fit, device = options[chosen_index]
        used += device != "diatonic"
        final.extend(chosen_slots)
        decisions.append(
            {
                "tick": slot.start_tick,
                "skeleton": slot.chord.symbol,
                "chosen": [item.chord.symbol for item in chosen_slots],
                "device": device,
                "melodic_fit": round(fit, 3),
                "options": len(options),
                "rejected_for_melody": sum(not item.accepted for item in evaluations),
            }
        )
    return tuple(final), decisions, visited
