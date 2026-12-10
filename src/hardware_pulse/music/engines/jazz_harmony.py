"""Jazz chart: one tune's changes, played chorus after chorus.

In jazz, the *changes* (the chord chart of the tune) are the fixed frame of a
performance: the head states the melody over them, every solo chorus is
played over the same changes, and the head returns at the end (OpenLearn
"Form in instrumental jazz"; Evan Rogers "Form and Structure").

Sources actually read are listed in docs/music-research.md §Jazz:
* forms: 32-bar AABA (MT21C "AABA Form": sections of 8 bars, B = bridge),
  12-bar blues and rhythm changes (Evan Rogers lists AABA, ABAC, 12-bar
  blues; rhythm-changes bridge III7–VI7–II7–V7);
* ii–V–I as the central idiom and its substitutions, secondary dominants,
  passing chords, borrowed chords (backdoor ♭VII7), the Tadd Dameron
  turnaround and the altered dominant (thejazzpianosite.com pages);
* Open Music Theory's jazz chapters could not be read (HTTP 403) and are not
  used as a basis.

The chart is generated once per tune (procedurally, never copied from a real
tune) and remembered; solo choruses receive rule-based reharmonization
(``reharmonize_chorus``) without losing the form.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

# a chord = (semitones above the tonic, spec of genres.harmony.QUALITY_SPECS)
Chord = tuple[int, str]
Bar = tuple[Chord, ...]  # one or two chords per bar


def _ii_v(target: int, minor_target: bool = False) -> Bar:
    """ii–V (or iiø–V7 for a minor target) resolving to ``target`` (offset)."""
    if minor_target:
        return ((target + 2) % 12, "m7b5"), ((target + 7) % 12, "7")
    return ((target + 2) % 12, "m7"), ((target + 7) % 12, "7")


# ----------------------------------------------------------------------------- A sections


def _major_a(rng: random.Random, ending: str) -> list[Bar]:
    """8-bar A section in a major key; ``ending`` = 'half' (to V) or 'tonic'."""
    second = rng.choice(("vi", "IV", "ii_of_IV", "iii", "I7"))
    bars: list[Bar] = [((0, "maj7"),)]
    if second == "vi":
        bars.append(((9, "m7"),))
    elif second == "IV":
        bars.append(((5, "maj7"),))
    elif second == "ii_of_IV":
        bars.append(_ii_v(5))
    elif second == "iii":
        bars.append(((4, "m7"), (9, "7")))  # iii–VI7 (tonicizes ii)
    else:
        bars.append(((0, "7"),))  # I7 → IV
    middle = rng.choice(("ii_V_I", "IV_iv", "tonicize_ii", "backdoor"))
    if middle == "ii_V_I":
        bars += [((2, "m7"),), ((7, "7"),), ((0, "maj7"),)]
    elif middle == "IV_iv":
        bars += [((5, "maj7"),), ((5, "m7"), (10, "7")), ((0, "maj7"),)]  # iv–bVII7 backdoor
    elif middle == "tonicize_ii":
        bars += [_ii_v(2, minor_target=False), ((2, "m7"),), ((7, "7"),)]
    else:
        bars += [((5, "m7"),), ((10, "7"),), ((0, "maj7"),)]
    if len(bars) < 5:
        bars.append(((0, "maj7"),))
    turnaround = rng.choice(
        (((0, "maj7"), (9, "m7")), ((4, "m7"), (9, "7")), ((0, "maj7"), (3, "dim7")))
    )
    if ending == "half":
        bars += [turnaround, _ii_v(0), ((2, "m7"), (7, "7"))]
    else:
        bars += [_ii_v(0), ((0, "maj7"),), turnaround]
    return bars[:8]


def _minor_a(rng: random.Random, ending: str) -> list[Bar]:
    bars: list[Bar] = [((0, "m7"),), ((0, "m7"),)]
    bars += rng.choice(
        (
            [((5, "m7"),), ((5, "m7"),)],
            [((5, "m7"), (10, "7")), ((3, "maj7"),)],
            [((8, "maj7"),), ((7, "7"),)],
        )
    )
    bars += [_ii_v(0, minor_target=True), ((0, "m7"),)]
    if ending == "half":
        bars += [((8, "7"),), ((2, "m7b5"), (7, "7"))]
    else:
        bars += [_ii_v(0, minor_target=True), ((0, "m7"),)]
    return bars[:8]


def _bridge(rng: random.Random, minor: bool) -> list[Bar]:
    kind = rng.choice(
        ("to_IV", "dominant_cycle", "relative") if not minor else ("to_iv", "to_bIII")
    )
    if kind == "to_IV":
        return [
            _ii_v(5),
            ((5, "maj7"),),
            ((5, "maj7"),),
            ((5, "m7"), (10, "7")),
            ((4, "m7"),),
            ((9, "7"),),
            ((2, "m7"),),
            ((7, "7"),),
        ]
    if kind == "dominant_cycle":  # rhythm-changes bridge: III7 VI7 II7 V7, two bars each
        return [
            ((4, "7"),),
            ((4, "7"),),
            ((9, "7"),),
            ((9, "7"),),
            ((2, "7"),),
            ((2, "7"),),
            ((7, "7"),),
            ((7, "7"),),
        ]
    if kind == "relative":
        return [
            _ii_v(9, minor_target=True),
            ((9, "m7"),),
            ((9, "m7"),),
            _ii_v(2),
            ((2, "m7"),),
            ((2, "m7"),),
            ((2, "m7"),),
            ((7, "7"),),
        ]
    if kind == "to_iv":
        return [
            _ii_v(5, minor_target=True),
            ((5, "m7"),),
            ((5, "m7"),),
            ((10, "7"),),
            ((3, "maj7"),),
            ((8, "maj7"),),
            ((2, "m7b5"),),
            ((7, "7"),),
        ]
    return [
        _ii_v(3),
        ((3, "maj7"),),
        ((3, "maj7"),),
        ((8, "7"),),
        ((2, "m7b5"),),
        ((7, "7"),),
        ((2, "m7b5"),),
        ((7, "7"),),
    ]


def _blues(rng: random.Random, minor: bool) -> list[Bar]:
    if minor:
        return [
            ((0, "m7"),),
            ((0, "m7"),),
            ((0, "m7"),),
            ((0, "m7"),),
            ((5, "m7"),),
            ((5, "m7"),),
            ((0, "m7"),),
            ((0, "m7"),),
            ((8, "7"),),
            ((7, "7"),),
            ((0, "m7"),),
            ((2, "m7b5"), (7, "7")),
        ]
    quick = rng.random() < 0.6
    return [
        ((0, "7"),),
        ((5, "7"),) if quick else ((0, "7"),),
        ((0, "7"),),
        _ii_v(5),
        ((5, "7"),),
        ((6, "dim7"),),
        ((0, "7"),),
        ((4, "m7"), (9, "7")),
        ((2, "m7"),),
        ((7, "7"),),
        ((0, "7"), (9, "7")),
        ((2, "m7"), (7, "7")),
    ]


def _rhythm_changes_a(ending: str) -> list[Bar]:
    bars = [
        ((0, "maj7"), (9, "m7")),
        ((2, "m7"), (7, "7")),
        ((0, "maj7"), (9, "m7")),
        ((2, "m7"), (7, "7")),
        ((0, "7"),),
        ((5, "maj7"), (6, "dim7")),
        ((0, "maj7"), (7, "7")) if ending == "tonic" else ((4, "m7"), (9, "7")),
        ((0, "maj7"),) if ending == "tonic" else ((2, "m7"), (7, "7")),
    ]
    return bars


# ----------------------------------------------------------------------------- chart


@dataclass(slots=True)
class JazzChart:
    form: str  # "aaba_32" | "blues_12" | "rhythm_changes"
    bars: list[Bar]
    labels: list[str]  # per bar: "A1", "A2", "B", "A3", "blues"

    @property
    def length(self) -> int:
        return len(self.bars)


def make_chart(rng: random.Random, *, minor: bool, avoid: str | None = None) -> JazzChart:
    forms = ["aaba_32", "blues_12", "rhythm_changes"]
    if minor:
        forms.remove("rhythm_changes")
    if avoid in forms and len(forms) > 1:
        forms.remove(avoid)
    form = rng.choice(forms)
    if form == "blues_12":
        return JazzChart(form, _blues(rng, minor), ["blues"] * 12)
    if form == "rhythm_changes":
        a1, a2 = _rhythm_changes_a("half"), _rhythm_changes_a("tonic")
        # rhythm-changes bridge: III7–VI7–II7–V7, two bars each
        bridge: list[Bar] = [
            ((4, "7"),),
            ((4, "7"),),
            ((9, "7"),),
            ((9, "7"),),
            ((2, "7"),),
            ((2, "7"),),
            ((7, "7"),),
            ((7, "7"),),
        ]
        bars = a1 + a2 + bridge + a2
    else:
        a_make = _minor_a if minor else _major_a
        a1 = a_make(rng, "half")
        # A2/A3 repeat A1's first five bars (the same tune) and close on the tonic
        tonic: Chord = (0, "m7" if minor else "maj7")
        a2 = a1[:5] + [_ii_v(0, minor_target=minor), (tonic,), (tonic,)]
        bars = a1 + a2 + _bridge(rng, minor) + a2
    labels = ["A1"] * 8 + ["A2"] * 8 + ["B"] * 8 + ["A3"] * 8
    return JazzChart(form, bars, labels)


def tag_ending(minor: bool) -> list[Bar]:
    """Coda: a iii–VI–ii–V tag, then the final tonic."""
    tonic = (0, "m9") if minor else (0, "maj9")
    return [((4, "m7"), (9, "7")), ((2, "m7"), (7, "7")), ((2, "m7"), (7, "7")), (tonic,)]


# ----------------------------------------------------------------------------- reharmonization

DOMINANT_SPECS = frozenset({"7", "9", "13", "7b9", "7#9", "7alt", "7b13", "7#11"})
MAJOR_DIATONIC = {0: "maj7", 2: "m7", 4: "m7", 5: "maj7", 7: "7", 9: "m7", 11: "m7b5"}
MINOR_DIATONIC = {0: "m7", 2: "m7b5", 3: "maj7", 5: "m7", 7: "7", 8: "maj7", 10: "7"}

#: device → (source, complexity tier 0 basic / 1 intermediate / 2 advanced)
DEVICES = {
    "secondary_dominant": ("TJPS Secondary Chords", 0),
    "ii_v_insertion": ("TJPS Chord Substitution (ii–V7)", 0),
    "diatonic_substitution": ("TJPS Chord Substitution (median note)", 0),
    "turnaround_VI7": ("TJPS Turnarounds (minor → secondary dominant)", 0),
    "secondary_ii_v": ("TJPS Secondary Chords + ii–V", 1),
    "tritone_substitution": ("TJPS Chord Substitution / ii–V Substitution", 1),
    "passing_diminished": ("TJPS Passing Chords (dim a semitone below)", 1),
    "modal_interchange": ("TJPS Borrowed Chords (minor iv)", 1),
    "backdoor": ("TJPS Borrowed Chords (♭VII7 backdoor)", 1),
    "altered_dominant": ("TJPS Melodic Minor Modes (altered) / Borrowed (V7♭9)", 1),
    "turnaround_dameron": ("TJPS Tadd Dameron turnaround", 2),
    "side_slip": ("TJPS Passing Chords (harmonic side-slip)", 2),
}


def chord_pcs(chord: Chord) -> frozenset[int]:
    from hardware_pulse.music.genres.harmony import build_quality

    root, spec = chord
    structure = build_quality(root % 12, spec)
    return frozenset((root + t.semitones) % 12 for t in structure.tones)


def _guides(chord: Chord) -> tuple[int, ...]:
    from hardware_pulse.music.theory.tensions import guide_tones

    return guide_tones(chord_pcs(chord), chord[0] % 12)


def _flat(bars: list[Bar]) -> list[Chord]:
    return [c for bar in bars for c in bar]


def guide_line_cost(chords: list[Chord]) -> int:
    from hardware_pulse.music.theory.tensions import guide_tone_motion

    return sum(guide_tone_motion(_guides(a), _guides(b)) for a, b in zip(chords, chords[1:]))


def melody_fits(new: Bar, melody: list[tuple[float, int]] | None) -> bool:
    """Key melody notes ("key melody note": the longest, first or on-beat notes
    of the bar — TJPS "How to reharmonize a song") must stay chord tones or
    available tensions of the chord sounding under them. ``melody``: (start as a
    fraction of the bar, pitch class) of the bar's key notes only."""
    from hardware_pulse.music.theory.tensions import available

    for start, pc in melody or ():
        chord = new[0] if len(new) == 1 or start < 0.5 else new[1]
        if not available(pc, chord_pcs(chord), chord[0] % 12):
            return False
    return True


def _is_dom(chord: Chord) -> bool:
    return chord[1] in DOMINANT_SPECS


def _minor_quality(spec: str) -> bool:
    return spec.startswith("m") and not spec.startswith("maj")


def _candidates(bars: list[Bar], i: int, *, minor: bool, last: int) -> list[tuple[str, Bar, str]]:
    """Every rule-licensed substitution for bar ``i`` (device, new bar, reason)."""
    bar = bars[i]
    nxt = bars[i + 1][0] if i + 1 < len(bars) else None
    prev = bars[i - 1] if i > 0 else None
    diatonic = MINOR_DIATONIC if minor else MAJOR_DIATONIC
    out: list[tuple[str, Bar, str]] = []
    for j, chord in enumerate(bar):
        root, spec = chord
        follow = bar[j + 1] if j + 1 < len(bar) else nxt
        if _is_dom(chord) and follow is not None and (root - follow[0]) % 12 == 7:
            sub = list(bar)
            sub[j] = ((root + 6) % 12, "7")
            out.append(
                ("tritone_substitution", tuple(sub), "V7 que resolve uma 5ª abaixo → subV (½ tom)")
            )
            alt = "7b9" if _minor_quality(follow[1]) else "7alt"
            if spec == "7":
                sub = list(bar)
                sub[j] = (root, alt)
                out.append(("altered_dominant", tuple(sub), f"V7 resolvendo → {alt}"))
    if len(bar) == 1:
        (root, spec) = bar[0]
        if _is_dom(bar[0]):
            target_minor = nxt is not None and _minor_quality(nxt[1])
            ii = ((root + 7) % 12, "m7b5" if target_minor else "m7")
            out.append(
                ("ii_v_insertion", (ii, bar[0]), "dominante de um compasso precedido do seu ii")
            )
        if nxt is not None:
            t_root, t_spec = nxt
            diatonic_target = diatonic.get(t_root % 12) == t_spec and t_root % 12 != 0
            if diatonic_target and t_spec != "m7b5" and (root - t_root) % 12 != 7:
                dom = "7b9" if _minor_quality(t_spec) else "7"
                out.append(
                    (
                        "secondary_dominant",
                        (bar[0], ((t_root + 7) % 12, dom)),
                        "tonicização de um grau diatônico não tônico (V7 secundário)",
                    )
                )
                if prev is not None and prev == bar:  # held chord: room for a full ii–V
                    ii = ((t_root + 2) % 12, "m7b5" if _minor_quality(t_spec) else "m7")
                    out.append(
                        (
                            "secondary_ii_v",
                            (ii, ((t_root + 7) % 12, dom)),
                            "ii–V secundário no acorde mantido",
                        )
                    )
            if (t_root - root) % 12 == 2:
                out.append(
                    (
                        "passing_diminished",
                        (bar[0], ((t_root - 1) % 12, "dim7")),
                        "diminuto de passagem ½ tom abaixo do próximo acorde",
                    )
                )
        if not minor and bar[0] == (0, "maj7") and 0 < i < last - 1:
            out.append(("diatonic_substitution", ((4, "m7"),), "iii por I (contém 3ª e 7ª de I)"))
        if not minor and bar[0] == (5, "maj7"):
            out.append(("modal_interchange", ((5, "m7"),), "iv menor emprestado do modo paralelo"))
        if prev is not None and prev == bar and spec in ("m7", "maj7", "7"):
            out.append(
                (
                    "side_slip",
                    (((root + 1) % 12, spec), bar[0]),
                    "deslize cromático no acorde mantido",
                )
            )
    if (
        not minor
        and len(bar) == 2
        and bar[0][0] == 2
        and bar[1][0] == 7
        and nxt is not None
        and nxt[0] == 0
    ):
        out.append(("backdoor", ((5, "m7"), (10, "7")), "ii–V → iv–♭VII7 (backdoor)"))
    # turnaround of the form's last two bars (I–vi | ii–V or iii–VI | ii–V)
    if i == last - 1 and len(bar) == 2 and not minor and bar[0][0] in (0, 4):
        out.append(
            (
                "turnaround_VI7",
                ((bar[0][0], bar[0][1]), (9, "7")),
                "vi → VI7 (dominante secundária)",
            )
        )
        out.append(
            (
                "turnaround_dameron",
                ((0, "maj7"), (3, "maj7")),
                "Tadd Dameron: I–♭IIImaj7 | ♭VImaj7–♭IImaj7",
            )
        )
    if i == last and len(bar) == 2 and not minor and bar[0][0] == 2 and bar[1][0] == 7:
        if i > 0 and bars[i - 1] == ((0, "maj7"), (3, "maj7")):
            out.append(
                ("turnaround_dameron", ((8, "maj7"), (1, "maj7")), "Tadd Dameron (2ª metade)")
            )
    return out


def reharmonize_chorus(
    bars: list[Bar],
    rng: random.Random,
    *,
    complexity: float,
    minor: bool,
    melody: dict[int, list[tuple[float, int]]] | None = None,
    previous: frozenset[tuple[int, str]] = frozenset(),
) -> tuple[list[Bar], list[dict[str, object]]]:
    """Reharmonize one chorus of a chart by rule, not at random.

    * every substitution has a precondition (``_candidates``) and a source;
    * a substitution is kept only if the guide-tone line stays smooth (total
      3rd/7th motion grows by at most 2 semitones) and the key melody notes
      remain chord tones / available tensions (``melody_fits``);
    * the number of substitutions grows with ``complexity`` (≈ 1 per 8 bars at
      0, 1 per 3 bars at 1); the device tier follows complexity (basic →
      intermediate → advanced); bars changed in the previous chorus are
      penalized, so choruses differ; ``rng`` only breaks ties.
    """
    out = list(bars)
    last = len(bars) - 1
    budget = max(1, round(len(bars) * (0.12 + 0.22 * complexity)))
    preferred_tier = 0 if complexity < 0.35 else 1 if complexity < 0.7 else 2
    scored = []
    for i in range(len(bars)):
        for device, new, reason in _candidates(out, i, minor=minor, last=last):
            if device == "turnaround_dameron" and i == last:
                continue  # applied together with its first half
            window_old = _flat(out[max(0, i - 1) : i + 2])
            window_new = _flat(out[max(0, i - 1) : i] + [new] + out[i + 1 : i + 2])
            tolerance = 4 if device in ("backdoor", "side_slip") else 2  # chromatic by nature
            if guide_line_cost(window_new) > guide_line_cost(window_old) + tolerance:
                continue
            if not melody_fits(new, (melody or {}).get(i)):
                continue
            tier = DEVICES[device][1]
            score = -abs(tier - preferred_tier) - (1.0 if (i, device) in previous else 0.0)
            score += 0.3 * (guide_line_cost(window_old) - guide_line_cost(window_new)) / 4
            scored.append((score, rng.random(), i, device, new, reason))
    scored.sort(reverse=True)
    decisions: list[dict[str, object]] = []
    used: set[int] = set()
    for score, _tie, i, device, new, reason in scored:
        if len(decisions) >= budget:
            break
        if i in used or (i - 1) in used or (i + 1) in used:
            continue  # spread the changes; the chart stays recognizable
        if sum(d["device"] == device for d in decisions) >= max(1, budget // 3):
            continue  # vary the devices inside one chorus
        before = out[i]
        out[i] = new
        used.add(i)
        if device == "turnaround_dameron" and i + 1 <= last:
            out[i + 1] = ((8, "maj7"), (1, "maj7"))
            used.add(i + 1)
        decisions.append(
            {
                "bar": i,
                "device": device,
                "before": before,
                "after": new,
                "reason": reason,
                "source": DEVICES[device][0],
            }
        )
    return out, decisions
