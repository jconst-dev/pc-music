"""Classic-rock harmony: the engine chooses its own progressions.

Grounded in (docs/music-research.md §Rock — harmonia):
* de Clercq & Temperley (2011), corpus of the Rolling Stone 500: the most
  frequent chords are I, IV, V, ♭VII, vi/VI; IV is more frequent than V;
  root motion by fourth is common in both directions (no strong V→I bias);
* Temperley (2011, MTO 17.1) "The Cadential IV in Rock": plagal IV–I
  sectional cadences are common;
* Everett (2004, MTO 10.4) and Biamonte (2010): modal (Mixolydian/Aeolian)
  systems, double-plagal ♭VII–IV–I and Aeolian ♭VI–♭VII–i progressions;
* loop-based sections (a 2–4 bar progression repeated) and the late
  "truck-driver" step-up modulation (Griffiths 2015; Open Music Theory).

The progression is a *section* property: a song's verse returns with the
same loop (identity) and may vary one chord on return (development); the
chorus has its own loop; a bridge leaves the tonic and ends on a dominant
function to prepare the chorus.
"""

from __future__ import annotations

import random

from ..genres.harmony import HarmonySlot, make_choice
from ..theory import KeyContext

# (semitones above tonic, spec) — chord symbols relative to the tonic
I_MAJ, IV, V, BVII, VI_MIN = (0, "maj"), (5, "maj"), (7, "maj"), (10, "maj"), (9, "min")
II_MIN, III_MIN, BVI, BIII = (2, "min"), (4, "min"), (8, "maj"), (3, "maj")
I_MIN, IV_MIN, V_MIN = (0, "min"), (5, "min"), (7, "min")
IV_DORIAN = (5, "maj")

#: loops per section for major-ish keys (major / ionian / mixolydian)
MAJOR_LOOPS: dict[str, tuple[tuple[tuple[int, str], ...], ...]] = {
    "verse": (
        (I_MAJ, BVII, IV, I_MAJ),  # double plagal
        (I_MAJ, IV, I_MAJ, V),
        (I_MAJ, I_MAJ, IV, IV),
        (I_MAJ, BVII, I_MAJ, IV),
        (I_MAJ, IV, BVII, IV),
        (VI_MIN, IV, I_MAJ, V),
    ),
    "chorus": (
        (I_MAJ, IV, V, IV),
        (I_MAJ, V, VI_MIN, IV),
        (IV, I_MAJ, V, I_MAJ),
        (I_MAJ, BVII, IV, I_MAJ),
        (IV, V, I_MAJ, I_MAJ),
        (I_MAJ, IV, I_MAJ, IV),  # plagal oscillation
    ),
    "bridge": (
        (IV, IV, V, V),
        (VI_MIN, IV, I_MAJ, V),
        (BVI, BVII, IV, V),
        (II_MIN, IV, VI_MIN, V),
        (IV, III_MIN, II_MIN, V),
    ),
    "riff": (
        (I_MAJ, I_MAJ, BVII, IV),
        (I_MAJ, BVII, IV, I_MAJ),
        (I_MAJ, I_MAJ, IV, I_MAJ),
        (I_MAJ, BIII, IV, I_MAJ),
    ),
}
#: loops for minor-ish keys (aeolian / natural minor / dorian / phrygian)
MINOR_LOOPS: dict[str, tuple[tuple[tuple[int, str], ...], ...]] = {
    "verse": (
        (I_MIN, BVII, BVI, BVII),
        (I_MIN, I_MIN, BVI, BVII),
        (I_MIN, IV_MIN, I_MIN, V_MIN),
        (I_MIN, BIII, BVII, IV_DORIAN),
        (I_MIN, BVI, BIII, BVII),
    ),
    "chorus": (
        (BVI, BVII, I_MIN, I_MIN),  # Aeolian cadence
        (I_MIN, BVI, BIII, BVII),
        (BIII, BVII, IV_MIN, I_MIN),
        (IV_MIN, BVI, BVII, I_MIN),
        (BVI, BIII, BVII, I_MIN),
    ),
    "bridge": (
        (BVI, BVII, BVI, V),
        (IV_MIN, IV_MIN, BVI, V),
        (BIII, BVII, BVI, BVII),
        (BVI, IV_MIN, BVII, V),
    ),
    "riff": ((I_MIN, I_MIN, BVII, BVI), (I_MIN, BIII, I_MIN, BVII), (I_MIN, I_MIN, IV_MIN, BVII)),
}
SECTION_LOOP = {
    "verse": "verse",
    "chorus": "chorus",
    "bridge": "bridge",
    "solo": "chorus",
    "intro": "riff",
    "outro": "riff",
    "": "verse",
}
MINORISH = frozenset({"aeolian", "natural_minor", "dorian", "phrygian", "harmonic_minor"})
#: cadence (director goal) → last chords
CADENCE_ENDINGS = {
    "authentic": (V, I_MAJ),
    "half": (IV, V),
    "plagal": (IV, I_MAJ),
    "deceptive": (V, VI_MIN),
}
MINOR_CADENCE_ENDINGS = {
    "authentic": (V, I_MIN),
    "half": (IV_MIN, V),
    "plagal": (IV_MIN, I_MIN),
    "deceptive": (V, BVI),
}


def _function(offset: int) -> str:
    return {0: "T", 9: "T", 3: "T", 4: "T", 5: "PD", 2: "PD", 8: "PD", 7: "D", 10: "D"}.get(
        offset, "C"
    )


class RockHarmonist:
    """Chooses, remembers and varies a loop per section (bounded state)."""

    def __init__(self) -> None:
        self.loops: dict[str, tuple[tuple[int, str], ...]] = {}
        self.uses: dict[str, int] = {}
        self.last_loop: tuple[tuple[int, str], ...] | None = None

    def reset(self) -> None:
        self.loops.clear()
        self.uses.clear()

    def progression(
        self,
        key: KeyContext,
        meter,
        measures: int,
        section: str,
        rng: random.Random,
        *,
        energy: float,
        next_section: str | None,
        cadence: str | None,
        entry_chord: tuple[int, str, str] | None,
        power: bool = False,
    ) -> tuple[tuple[HarmonySlot, ...], dict[str, object]]:
        """``power``: the section is voiced in power chords, so its symbols carry
        no third (the melody then treats only root and fifth as chord tones)."""
        minor = key.mode_name in MINORISH
        table = MINOR_LOOPS if minor else MAJOR_LOOPS
        kind = SECTION_LOOP.get(section, "verse")
        reused = kind in self.loops
        if not reused:
            options = [loop for loop in table[kind] if loop != self.last_loop] or list(table[kind])
            # a solo plays over the song's chorus loop if it exists (same changes)
            self.loops[kind] = rng.choice(options)
        loop = list(self.loops[kind])
        self.last_loop = tuple(loop)
        uses = self.uses.get(section, 0)
        self.uses[section] = uses + 1
        varied = False
        if reused and uses >= 1 and rng.random() < 0.35:
            # development on return: one chord changes function-preserving
            index = rng.randrange(len(loop))
            swap = {I_MAJ: VI_MIN, IV: II_MIN, V: BVII, BVII: V, I_MIN: BVI, BVI: IV_MIN}
            if loop[index] in swap:
                loop[index] = swap[loop[index]]
                varied = True
        chords = [loop[i % len(loop)] for i in range(measures)]
        ending = "loop"
        endings = MINOR_CADENCE_ENDINGS if minor else CADENCE_ENDINGS
        if cadence in endings and measures >= 2:
            chords[-2:] = list(endings[cadence])
            ending = cadence
        elif kind == "bridge" and measures >= 2:
            chords[-1] = V  # the bridge prepares the return with a dominant
            ending = "half"
        elif next_section == "chorus" and kind == "verse" and measures >= 2 and rng.random() < 0.5:
            chords[-1] = IV_MIN if minor and rng.random() < 0.3 else (IV if not minor else BVII)
            ending = "pre_chorus"
        elif kind == "chorus" and next_section not in ("chorus", "solo") and measures >= 2:
            chords[-2:] = [IV_MIN, I_MIN] if minor else [IV, I_MAJ]  # plagal sectional cadence
            ending = "plagal"
        # harmonic rhythm: a high-energy chorus may push the last chord a half bar early
        split = kind == "chorus" and energy > 0.7 and rng.random() < 0.5 and measures >= 2
        tonic = key.tonic.pitch_class
        slots: list[HarmonySlot] = []
        bar = meter.bar_ticks
        if power:
            chords = [(o, "power" if sp in ("maj", "min") else sp) for o, sp in chords]
        for index, (offset, spec) in enumerate(chords):
            root = (tonic + offset) % 12
            choice = make_choice(
                key, root, spec, degree=None, function=_function(offset), device="rock_loop"
            )
            if split and index == len(chords) - 2:
                half = bar // 2
                nxt_offset, nxt_spec = chords[index + 1]
                nxt = make_choice(
                    key,
                    (tonic + nxt_offset) % 12,
                    nxt_spec,
                    degree=None,
                    function=_function(nxt_offset),
                    device="rock_push",
                )
                slots.append(HarmonySlot(index * bar, half, choice, reasons=(f"loop {kind}",)))
                slots.append(HarmonySlot(index * bar + half, half, nxt, reasons=("antecipação",)))
                continue
            slots.append(HarmonySlot(index * bar, bar, choice, reasons=(f"loop {kind}",)))
        entry_info = None
        if entry_chord is not None and slots:
            root_pc, spec, device = entry_chord
            chord = make_choice(key, root_pc, spec, degree=None, function="D-prep", device=device)
            slots[0] = HarmonySlot(
                slots[0].start_tick,
                slots[0].duration_ticks,
                chord,
                reasons=(f"preparação da modulação: {device}",),
            )
            entry_info = {"symbol": chord.symbol, "device": device, "spec": spec}
        degrees = tuple(o for o, _ in chords)
        return tuple(slots), {
            "entry_chord": entry_info,
            "cadence": ending,
            "cadence_forced": cadence is not None,
            "chords_per_bar": 2 if split else 1,
            "skeleton": degrees,
            "candidates": 1,
            "selected_score": 1.0,
            "rock_loop": kind,
            "rock_loop_reused": reused,
            "rock_loop_varied": varied,
        }
