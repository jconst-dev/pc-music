"""Generative harmony: tonal, modal and chromatic progressions, cadences,
reharmonization and modulation plans (universal; genres pick strategies).

Works on a light symbol (`ChordSymbol`: root pitch class + quality) so that
generators stay fast and key-relative; ``ChordSymbol.structure`` spells it as
a full :class:`ChordStructure` when needed.

Sources (see docs/music-research.md §Teoria): Open Music Theory (Gotham et
al.), parts "Diatonic harmony", "Chromaticism" (Neapolitan, augmented
sixths, modal mixture, common-tone chords, chromatic mediants,
Neo-Riemannian), "Jazz" (ii–V, tritone substitution, backdoor); modal
harmony as practised in rock/jazz (characteristic degree, avoidance of the
leading-tone cadence).
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from .chords import ChordStructure, build_chord
from .notes import spell_pitch_class
from .scales import SCALE_FORMULAS

# ----------------------------------------------------------------------------- symbols

_TRIAD_INTERVALS = {
    (4, 7): "major",
    (3, 7): "minor",
    (3, 6): "diminished",
    (4, 8): "augmented",
}
_SEVENTH_INTERVALS = {
    (4, 7, 11): "maj7",
    (4, 7, 10): "dominant7",
    (3, 7, 10): "m7",
    (3, 7, 11): "mMaj7",
    (3, 6, 10): "half_diminished7",
    (3, 6, 9): "diminished7",
    (4, 8, 10): "augmented7",
    (4, 8, 11): "maj7",  # maj7#5 approximated (no dedicated quality)
}


@dataclass(frozen=True, slots=True)
class ChordSymbol:
    root: int  # pitch class 0-11
    quality: str  # a QUALITY_FORMULAS key
    extensions: tuple[int, ...] = ()
    alterations: tuple[str, ...] = ()
    bass: int | None = None  # slash bass pitch class
    function: str = ""  # analytic label (e.g. "V/ii", "N6", "Ger+6", "bVI")

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", self.root % 12)
        if self.bass is not None:
            object.__setattr__(self, "bass", self.bass % 12)

    def structure(self, *, prefer_flats: bool = True) -> ChordStructure:
        return build_chord(
            spell_pitch_class(self.root, prefer_flats=prefer_flats),
            self.quality,
            extensions=self.extensions,
            alterations=self.alterations,
            bass=None if self.bass is None else spell_pitch_class(self.bass, prefer_flats=True),
        )

    @property
    def pitch_classes(self) -> frozenset[int]:
        return self.structure().pitch_classes

    def transpose(self, semitones: int) -> ChordSymbol:
        return replace(
            self,
            root=self.root + semitones,
            bass=None if self.bass is None else self.bass + semitones,
        )


def diatonic_chords(tonic: int, scale: str, *, sevenths: bool = False) -> tuple[ChordSymbol, ...]:
    """Tertian chords on each degree of a heptatonic scale."""
    formula = SCALE_FORMULAS[scale]
    if len(formula) != 7:
        raise ValueError("Harmonização diatônica exige escala heptatônica.")
    out = []
    for i in range(7):
        root = formula[i]
        third = (formula[(i + 2) % 7] - root) % 12
        fifth = (formula[(i + 4) % 7] - root) % 12
        if sevenths:
            seventh = (formula[(i + 6) % 7] - root) % 12
            quality = _SEVENTH_INTERVALS.get((third, fifth, seventh), "major")
        else:
            quality = _TRIAD_INTERVALS.get((third, fifth), "major")
        out.append(ChordSymbol(tonic + root, quality, function=str(i + 1)))
    return tuple(out)


# ----------------------------------------------------------------------------- tonal

#: phrase-model progressions (T – PD – D – T) by Roman degree, major/minor
TONAL_PHRASE_MODELS: dict[str, tuple[tuple[int, ...], ...]] = {
    "basic": ((1, 4, 5, 1), (1, 2, 5, 1), (1, 6, 4, 5), (1, 6, 2, 5)),
    "expanded": ((1, 4, 1, 5), (1, 5, 6, 4), (1, 3, 4, 5), (1, 6, 2, 5, 1)),
    "circle": ((1, 4, 7, 3, 6, 2, 5, 1),),
    "pop": ((1, 5, 6, 4), (6, 4, 1, 5), (1, 4, 6, 5), (1, 6, 4, 5)),
}


def degrees_to_chords(
    tonic: int, scale: str, degrees: Sequence[int], *, sevenths: bool = False
) -> list[ChordSymbol]:
    chords = diatonic_chords(tonic, scale, sevenths=sevenths)
    out = []
    for d in degrees:
        chord = chords[(d - 1) % 7]
        # harmonic minor dominant in minor-mode tonal cadences
        if d == 5 and scale in ("natural_minor", "aeolian"):
            chord = ChordSymbol(chord.root, "dominant7" if sevenths else "major", function="V")
        out.append(chord)
    return out


# ----------------------------------------------------------------------------- cadences

CADENCES = (
    "authentic",
    "half",
    "plagal",
    "deceptive",
    "phrygian_half",
    "ii_v_i",
    "backdoor",
    "modal_bvii_i",
    "modal_iv_i",
    "picardy",
)


def cadence(
    kind: str, tonic: int, *, minor: bool = False, sevenths: bool = False
) -> list[ChordSymbol]:
    """The closing chords of a phrase for a cadence type, in the given key."""
    t = tonic
    I = ChordSymbol(  # noqa: E741 — Roman numeral name is the clearest here
        t,
        ("m7" if sevenths else "minor") if minor else ("maj7" if sevenths else "major"),
        function="i" if minor else "I",
    )
    V = ChordSymbol(t + 7, "dominant7" if sevenths else "major", function="V")
    IV = ChordSymbol(t + 5, "minor" if minor else "major", function="iv" if minor else "IV")
    ii = ChordSymbol(
        t + 2,
        "half_diminished7" if minor else ("m7" if sevenths else "minor"),
        function="iiø" if minor else "ii",
    )
    if kind == "authentic":
        return [IV if not sevenths else ii, V, I]
    if kind == "half":
        return [I, IV, V]
    if kind == "plagal":
        return [V, I, IV, I] if not minor else [IV, I]
    if kind == "deceptive":
        vi = (
            ChordSymbol(t + 8, "major", function="VI")
            if minor
            else ChordSymbol(t + 9, "minor", function="vi")
        )
        return [ii, V, vi]
    if kind == "phrygian_half":  # iv6 – V in minor
        return [ChordSymbol(t + 5, "minor", bass=t + 8, function="iv6"), V]
    if kind == "ii_v_i":
        return [
            ChordSymbol(t + 2, "half_diminished7" if minor else "m7", function="ii"),
            ChordSymbol(t + 7, "dominant7", function="V7"),
            ChordSymbol(t, "m7" if minor else "maj7", function="I"),
        ]
    if kind == "backdoor":  # iv7 – bVII7 – I
        return [
            ChordSymbol(t + 5, "m7", function="iv7"),
            ChordSymbol(t + 10, "dominant7", function="bVII7"),
            I,
        ]
    if kind == "modal_bvii_i":  # rock / mixolydian & aeolian
        return [
            ChordSymbol(t + 8, "major", function="bVI"),
            ChordSymbol(t + 10, "major", function="bVII"),
            I,
        ]
    if kind == "modal_iv_i":  # dorian IV – i
        return [ChordSymbol(t + 5, "major", function="IV"), I]
    if kind == "picardy":  # minor piece ending on major tonic
        return [IV, V, ChordSymbol(t, "major", function="I (picardia)")]
    raise ValueError(f"Cadência desconhecida: {kind!r}.")


# ----------------------------------------------------------------------------- modal

#: characteristic degree (semitones from tonic) that distinguishes each mode
#: from its nearest major/minor; modal progressions should feature it.
MODAL_CHARACTERISTIC = {
    "dorian": 9,  # natural 6
    "phrygian": 1,  # b2
    "lydian": 6,  # #4
    "mixolydian": 10,  # b7
    "aeolian": 8,  # b6
    "locrian": 6,  # b5
    "phrygian_dominant": 1,
    "lydian_dominant": 6,
}


def modal_progression(
    tonic: int, mode: str, rng: random.Random, length: int = 4
) -> list[ChordSymbol]:
    """A modal vamp: tonic chord alternating with chords that contain the
    characteristic degree, avoiding a functional V–I (leading-tone) cadence."""
    if mode not in MODAL_CHARACTERISTIC:
        raise ValueError(f"Modo sem harmonia modal definida: {mode!r}.")
    chords = diatonic_chords(tonic, mode)
    char = (tonic + MODAL_CHARACTERISTIC[mode]) % 12
    colour = [c for c in chords[1:] if char in c.pitch_classes and c.quality != "diminished"]
    if not colour:
        colour = [c for c in chords[1:] if c.quality != "diminished"]
    out = []
    for i in range(length):
        out.append(chords[0] if i % 2 == 0 else rng.choice(colour))
    return out


# ----------------------------------------------------------------------------- chromatic


def neapolitan(tonic: int) -> ChordSymbol:
    """bII in first inversion (N6), a chromatic predominant resolving to V."""
    return ChordSymbol(tonic + 1, "major", bass=tonic + 5, function="N6")


def augmented_sixth(tonic: int, kind: str = "german") -> tuple[int, ...]:
    """Pitch classes of It+6 / Fr+6 / Ger+6 (b6 bass, #4 upper), resolving to V."""
    b6, one, sharp4 = tonic + 8, tonic, tonic + 6
    extra = {"italian": (), "french": (tonic + 2,), "german": (tonic + 3,)}[kind]
    return tuple(p % 12 for p in (b6, one, *extra, sharp4))


def chromatic_mediants(root: int, quality: str = "major") -> tuple[ChordSymbol, ...]:
    """Chords a third away sharing one common tone and the same quality."""
    return tuple(
        ChordSymbol(root + d, quality, function=f"CM{'+' if d < 6 else '-'}{min(d, 12 - d)}")
        for d in (3, 4, 8, 9)
    )


def neo_riemannian(chord: ChordSymbol, op: str) -> ChordSymbol:
    """P, L, R transformations on major/minor triads."""
    major = chord.quality == "major"
    if chord.quality not in ("major", "minor"):
        raise ValueError("Transformações P/L/R exigem tríade maior ou menor.")
    if op == "P":
        return ChordSymbol(chord.root, "minor" if major else "major", function="P")
    if op == "L":
        return ChordSymbol(
            chord.root + (4 if major else 8), "minor" if major else "major", function="L"
        )
    if op == "R":
        return ChordSymbol(
            chord.root + (9 if major else 3), "minor" if major else "major", function="R"
        )
    raise ValueError("Operação deve ser P, L ou R.")


def common_tone_diminished(target_root: int) -> ChordSymbol:
    """ct°7: a diminished seventh sharing the target's root (embellishes I or V)."""
    return ChordSymbol(target_root + 3, "diminished7", function="ct°7")


def modal_mixture(tonic: int, degree: str) -> ChordSymbol:
    """Borrowed chords from the parallel minor in a major key."""
    table = {
        "iv": (5, "minor"),
        "bVI": (8, "major"),
        "bVII": (10, "major"),
        "bIII": (3, "major"),
        "ii°": (2, "diminished"),
        "v": (7, "minor"),
    }
    offset, quality = table[degree]
    return ChordSymbol(tonic + offset, quality, function=degree)


# ----------------------------------------------------------------------------- reharmonization


@dataclass(slots=True)
class Reharmonizer:
    """Applies named reharmonization techniques to a chord list.

    Each technique only fires where its musical precondition holds (e.g. a
    secondary dominant only before a non-diminished target), never blindly.
    """

    rng: random.Random
    applied: list[str] = field(default_factory=list)

    def secondary_dominants(self, chords: list[ChordSymbol], chance: float) -> list[ChordSymbol]:
        out = list(chords)
        for i in range(len(out) - 1):
            target = out[i + 1]
            if target.quality in ("diminished", "diminished7", "half_diminished7"):
                continue
            if self.rng.random() < chance:
                out[i] = ChordSymbol(
                    target.root + 7, "dominant7", function=f"V/{target.function or target.root}"
                )
                self.applied.append("secondary_dominant")
        return out

    def ii_v_insert(self, chords: list[ChordSymbol], chance: float) -> list[ChordSymbol]:
        """Precede a dominant with its related ii (doubling the harmonic rhythm)."""
        out: list[ChordSymbol] = []
        for chord in chords:
            if chord.quality == "dominant7" and self.rng.random() < chance:
                out.append(ChordSymbol(chord.root + 7, "m7", function=f"ii/{chord.function}"))
                self.applied.append("ii_v")
            out.append(chord)
        return out

    def tritone_substitution(self, chords: list[ChordSymbol], chance: float) -> list[ChordSymbol]:
        out = list(chords)
        for i, chord in enumerate(out[:-1]):
            nxt = out[i + 1]
            if (
                chord.quality == "dominant7"
                and (chord.root - nxt.root) % 12 == 7
                and self.rng.random() < chance
            ):
                out[i] = ChordSymbol(chord.root + 6, "dominant7", function="subV")
                self.applied.append("tritone_sub")
        return out

    def passing_diminished(self, chords: list[ChordSymbol], chance: float) -> list[ChordSymbol]:
        """Insert a #i°7 between chords a whole step apart (I – #I°7 – ii)."""
        out: list[ChordSymbol] = []
        for a, b in zip(chords, chords[1:]):
            out.append(a)
            if (b.root - a.root) % 12 == 2 and self.rng.random() < chance:
                out.append(ChordSymbol(a.root + 1, "diminished7", function="passing°7"))
                self.applied.append("passing_diminished")
        out.append(chords[-1])
        return out

    def modal_interchange(
        self, chords: list[ChordSymbol], tonic: int, chance: float
    ) -> list[ChordSymbol]:
        out = list(chords)
        for i, chord in enumerate(out):
            rel = (chord.root - tonic) % 12
            if rel == 5 and chord.quality == "major" and self.rng.random() < chance:
                out[i] = modal_mixture(tonic, "iv")
                self.applied.append("modal_interchange")
        return out

    def pedal(self, chords: list[ChordSymbol], bass_pc: int) -> list[ChordSymbol]:
        self.applied.append("pedal")
        return [replace(c, bass=bass_pc) for c in chords]

    def extend(self, chords: list[ChordSymbol]) -> list[ChordSymbol]:
        """Triads → sevenths keeping each chord's diatonic quality family."""
        seventh = {
            "major": "maj7",
            "minor": "m7",
            "diminished": "half_diminished7",
            "augmented": "augmented7",
        }
        self.applied.append("sevenths")
        return [replace(c, quality=seventh.get(c.quality, c.quality)) for c in chords]


# ----------------------------------------------------------------------------- modulation


def modulation_plan(
    source_tonic: int, target_tonic: int, kind: str, *, target_minor: bool = False
) -> list[ChordSymbol]:
    """Transition chords from one key to another.

    * pivot      — a chord diatonic to both (found by pitch-class identity),
                   then ii–V of the target;
    * direct     — phrase-boundary change: target V then I (no preparation);
    * chromatic  — chromatic voice-leading via the target's secondary dominant;
    * common_tone— hold a shared pitch class: chord containing it in both keys;
    * sequence   — move a ii–V pattern down by whole step until arrival;
    * truck      — "truck-driver" step up: last chord of old key, then new I.
    """
    tq = "minor" if target_minor else "major"
    t_scale = "natural_minor" if target_minor else "major"
    target_I = ChordSymbol(target_tonic, tq, function="I'")
    target_V = ChordSymbol(target_tonic + 7, "dominant7", function="V'")
    if kind == "pivot":
        src = diatonic_chords(source_tonic, "major")
        tgt = diatonic_chords(target_tonic, t_scale)
        tsets = {c.pitch_classes: c for c in tgt if c.quality != "diminished"}
        pivots = [c for c in src[1:] if c.pitch_classes in tsets]
        pivot = pivots[0] if pivots else src[3]
        return [
            replace(pivot, function="pivot"),
            ChordSymbol(target_tonic + 2, "m7", function="ii'"),
            target_V,
            target_I,
        ]
    if kind == "direct":
        return [target_V, target_I]
    if kind == "chromatic":
        return [ChordSymbol(target_tonic + 2, "dominant7", function="V/V'"), target_V, target_I]
    if kind == "common_tone":
        shared = set(diatonic_chords(source_tonic, "major")[0].pitch_classes)
        cands = [
            c
            for c in diatonic_chords(target_tonic, t_scale)
            if shared & set(c.pitch_classes) and c.quality != "diminished"
        ]
        return [replace(cands[0], function="common_tone"), target_V, target_I]
    if kind == "sequence":
        # descending whole-step ii–V chain (one half step if the distance is odd)
        root, out = source_tonic, []
        remaining = (source_tonic - target_tonic) % 12
        while remaining > 2:
            step = 1 if remaining % 2 else 2
            root -= step
            remaining -= step
            out += [
                ChordSymbol(root + 2, "m7", function="ii"),
                ChordSymbol(root + 7, "dominant7", function="V"),
            ]
        return out + [ChordSymbol(target_tonic + 2, "m7", function="ii'"), target_V, target_I]
    if kind == "truck":
        return [ChordSymbol(source_tonic + 7, "dominant7", function="V"), target_I]
    raise ValueError(f"Modulação desconhecida: {kind!r}.")


MODULATIONS = ("pivot", "direct", "chromatic", "common_tone", "sequence", "truck")
