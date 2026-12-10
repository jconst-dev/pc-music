"""Style identity, variety, coherence and repetition.

Everything here is computed from performed notes only (role, tick, pitch,
velocity, duration). No generator tag, engine counter, genre id, program
number, tempo or scale name is read, so a sample is classified by what it
*sounds like structurally*, not by labels that would reveal the answer.

The classifier is deliberately simple and interpretable: every feature is a
documented ratio in [0, 1] (or a normalized mean), features are standardized
with the calibration set's pooled within-style deviation, and a sample is
assigned to the nearest style centroid. Each decision can be explained by the
per-feature contributions (``explain``). No machine-learning model is trained.

Separate scores (never merged into a single "quality" number):

* identity   — leave-out classification accuracy / confusion matrix;
* variety    — mean pairwise distance between compositions of one style;
* similarity — nearest-neighbour distance between compositions (too low =
  near duplicates);
* coherence  — melody/harmony agreement on strong beats and consonance;
* repetition — exact vs. transposed (developed) recurrence of melodic bars.

Variety is reported, never penalized: a style with a large spread is not
"worse", it only makes classification harder, which is why identity and
variety are kept apart.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from . import analysis
from .analysis import QUARTER, NoteView

SIXTEENTH = QUARTER // 4


# ----------------------------------------------------------------------------- helpers


def _by(notes: Sequence[NoteView], role: str) -> list[NoteView]:
    return sorted((n for n in notes if n.role == role), key=lambda n: (n.tick, n.pitch))


def _monophonic(notes: Sequence[NoteView]) -> list[NoteView]:
    """Top voice per onset (melody may carry double stops)."""
    out: list[NoteView] = []
    for n in notes:
        if out and abs(n.tick - out[-1].tick) <= analysis.CHORD_WINDOW:
            if n.pitch > out[-1].pitch:
                out[-1] = n
            continue
        out.append(n)
    return out


def _sounding_pcs(notes: Sequence[NoteView], tick: int, roles: tuple[str, ...]) -> set[int]:
    return {
        n.pitch % 12
        for n in notes
        if n.role in roles and n.tick - analysis.CHORD_WINDOW <= tick < n.tick + n.duration
    }


def _entropy(counter: Counter, size: int) -> float:
    total = sum(counter.values())
    if not total or size < 2:
        return 0.0
    h = -sum((c / total) * math.log(c / total) for c in counter.values() if c)
    return h / math.log(size)


def _safe(num: float, den: float) -> float:
    return num / den if den else 0.0


# ----------------------------------------------------------------------------- features


def melodic_features(notes: Sequence[NoteView], bar_ticks: int) -> dict[str, float]:
    mel = _monophonic(_by(notes, "melody"))
    if len(mel) < 3:
        return {
            "mel_density": 0.0,
            "mel_step": 0.0,
            "mel_chromatic": 0.0,
            "mel_leap": 0.0,
            "mel_interval_entropy": 0.0,
            "mel_strong_chord_tone": 0.0,
            "mel_syncopation": 0.0,
            "mel_range": 0.0,
            "mel_legato": 0.0,
            "mel_rest": 1.0,
        }
    ints = [b.pitch - a.pitch for a, b in zip(mel, mel[1:])]
    absints = [abs(i) for i in ints]
    span = mel[-1].tick + mel[-1].duration - mel[0].tick
    strong = [n for n in mel if analysis._grid(n.tick % bar_ticks, QUARTER) is not None]
    agree = sum(
        1 for n in strong if n.pitch % 12 in _sounding_pcs(notes, n.tick, ("harmony", "bass"))
    )
    offbeat = sum(
        1
        for n in mel
        if analysis._grid(n.tick, QUARTER // 2) is None or (analysis._grid(n.tick, QUARTER) is None)
    )
    gaps = [b.tick - (a.tick + a.duration) for a, b in zip(mel, mel[1:])]
    iois = [b.tick - a.tick for a, b in zip(mel, mel[1:]) if b.tick > a.tick]
    legato = [min(1.0, a.duration / ioi) for a, ioi in zip(mel, iois)]
    return {
        # onsets per beat, saturating at 4 (sixteenth runs)
        "mel_density": min(1.0, len(mel) / max(1, span / QUARTER) / 4),
        "mel_step": _safe(sum(1 for d in absints if 1 <= d <= 2), len(absints)),
        "mel_chromatic": _safe(sum(1 for d in absints if d == 1), len(absints)),
        "mel_leap": _safe(sum(1 for d in absints if d >= 5), len(absints)),
        "mel_interval_entropy": _entropy(Counter(min(d, 12) for d in absints), 13),
        "mel_strong_chord_tone": _safe(agree, len(strong)),
        "mel_syncopation": _safe(offbeat, len(mel)),
        "mel_range": min(1.0, (max(n.pitch for n in mel) - min(n.pitch for n in mel)) / 36),
        "mel_legato": sum(legato) / len(legato) if legato else 0.0,
        "mel_rest": _safe(sum(1 for g in gaps if g >= QUARTER // 2), len(gaps)),
    }


def rhythm_features(notes: Sequence[NoteView], bar_ticks: int) -> dict[str, float]:
    drums = [n for n in notes if n.role == "drums"]
    end = max((n.tick + n.duration for n in notes), default=0)
    beats = max(1, end // QUARTER)
    # sixteenth-level pulse in the accompaniment (riffs, tremolo, hats)
    comp = [n for n in notes if n.role in ("bass", "harmony")]
    comp_onsets = {analysis._grid(n.tick, SIXTEENTH) for n in comp}
    comp_onsets.discard(None)
    odd16 = sum(1 for o in comp_onsets if o % 2)
    vel = [n.velocity for n in notes if n.role != "drums"]
    mean_v = sum(vel) / len(vel) if vel else 0.0
    sd_v = math.sqrt(sum((v - mean_v) ** 2 for v in vel) / len(vel)) if vel else 0.0
    return {
        "drum_density": min(1.0, len(drums) / beats / 6),
        "comp_sixteenths": _safe(odd16, len(comp_onsets)),
        "comp_density": min(1.0, len(comp_onsets) / beats / 4),
        "dynamics_spread": min(1.0, sd_v / 30),
    }


def bass_features(notes: Sequence[NoteView]) -> dict[str, float]:
    bass = _by(notes, "bass")
    if not bass:
        return {"bass_pedal": 0.0, "bass_leap": 0.0, "bass_chord_root": 0.0}
    pcs = Counter(n.pitch % 12 for n in bass)
    ints = [abs(b.pitch - a.pitch) for a, b in zip(bass, bass[1:]) if b.tick > a.tick]
    roots = 0
    for n in bass:
        sounding = sorted(
            p
            for p in (
                m.pitch
                for m in notes
                if m.role == "harmony"
                and m.tick - analysis.CHORD_WINDOW <= n.tick < m.tick + m.duration
            )
        )
        if sounding and sounding[0] % 12 == n.pitch % 12:
            roots += 1
    return {
        "bass_pedal": pcs.most_common(1)[0][1] / len(bass),
        "bass_leap": _safe(sum(1 for d in ints if d >= 5), len(ints)),
        "bass_chord_root": _safe(roots, len(bass)),
    }


def voice_features(notes: Sequence[NoteView]) -> dict[str, float]:
    """Relations between voices: contrary motion melody/bass, parallel melody/counter."""
    mel = _monophonic(_by(notes, "melody"))
    bass = _by(notes, "bass")
    counter = _monophonic(_by(notes, "counter"))

    def pitch_at(line: Sequence[NoteView], tick: int) -> int | None:
        current = None
        for n in line:
            if n.tick > tick:
                break
            current = n.pitch
        return current

    contrary = moves = 0
    for a, b in zip(mel, mel[1:]):
        m = b.pitch - a.pitch
        pa, pb = pitch_at(bass, a.tick), pitch_at(bass, b.tick)
        if m and pa is not None and pb is not None and pb != pa:
            moves += 1
            contrary += (m > 0) != (pb > pa)
    parallel = shared = 0
    for n in counter:
        p = pitch_at(mel, n.tick + analysis.CHORD_WINDOW)
        if p is not None:
            shared += 1
            parallel += (p - n.pitch) % 12 in (3, 4, 8, 9)
    return {
        "voice_contrary": _safe(contrary, moves),
        "counter_thirds": _safe(parallel, shared),
    }


def pitch_class_features(notes: Sequence[NoteView]) -> dict[str, float]:
    """Key-invariant: chromatic saturation and distribution flatness of pitch classes."""
    pitched = [n for n in notes if n.role != "drums"]
    pcs = Counter(n.pitch % 12 for n in pitched)
    total = sum(pcs.values())
    top7 = sum(c for _, c in pcs.most_common(7))
    return {
        "pc_outside7": _safe(total - top7, total),
        "pc_entropy": _entropy(pcs, 12),
    }


def melodic_bars(notes: Sequence[NoteView], bar_ticks: int) -> list[tuple]:
    """Per bar: (pitches, onset slots) of the melody top voice."""
    bars: dict[int, list[NoteView]] = {}
    for n in _monophonic(_by(notes, "melody")):
        bars.setdefault(n.tick // bar_ticks, []).append(n)
    out = []
    for _, bar in sorted(bars.items()):
        if len(bar) < 2:
            continue
        slots = tuple(analysis._grid(n.tick % bar_ticks, SIXTEENTH // 2) for n in bar)
        out.append((tuple(n.pitch for n in bar), slots))
    return out


def repetition_profile(notes: Sequence[NoteView], bar_ticks: int) -> dict[str, float]:
    """Exact recurrence vs. motivic development, per melodic bar.

    * exact        — bar pitches + rhythm already heard;
    * sequence     — same intervals and rhythm, transposed;
    * inversion    — same rhythm, mirrored contour (every direction reversed);
    * augmentation — rhythm scaled ×2 or ×½ (augmentation/diminution), same contour;
    * fragment     — the bar's interval pattern is a proper prefix of one heard;
    * rhythmic     — same rhythm, new pitches (variation);
    * new          — the rest.

    Contour (interval *direction*) is used for inversion/augmentation because a
    diatonic inversion changes interval sizes.
    """

    def contour(intervals):
        return tuple((i > 0) - (i < 0) for i in intervals)

    def rel(slots):
        if not slots or any(x is None for x in slots):
            return None
        return tuple(x - slots[0] for x in slots)

    seen_exact, seen_int, seen_rhy = set(), set(), set()
    seen_shapes: list[tuple] = []  # (contour, relative slots, intervals)
    counts = Counter()
    for pitches, slots in melodic_bars(notes, bar_ticks):
        intervals = tuple(b - a for a, b in zip(pitches, pitches[1:]))
        shape = contour(intervals)
        r = rel(slots)
        if (pitches, slots) in seen_exact:
            counts["exact"] += 1
        elif (intervals, slots) in seen_int:
            counts["sequence"] += 1
        elif r is not None and any(
            r == pr and shape == tuple(-c for c in pc) and any(shape) for pc, pr, _ in seen_shapes
        ):
            counts["inversion"] += 1
        elif (
            r is not None
            and len(r) > 1
            and any(
                shape == pc
                and pr is not None
                and len(pr) == len(r)
                and (r == tuple(2 * x for x in pr) or pr == tuple(2 * x for x in r))
                for pc, pr, _ in seen_shapes
            )
        ):
            counts["augmentation"] += 1
        elif len(intervals) >= 2 and any(
            len(pi) > len(intervals) and pi[: len(intervals)] == intervals
            for _, _, pi in seen_shapes
        ):
            counts["fragment"] += 1
        elif slots in seen_rhy:
            counts["rhythmic"] += 1
        else:
            counts["new"] += 1
        seen_exact.add((pitches, slots))
        seen_int.add((intervals, slots))
        seen_rhy.add(slots)
        seen_shapes.append((shape, r, intervals))
        del seen_shapes[:-64]  # bounded
    total = sum(counts.values())
    return {k: _safe(counts[k], total) for k in REPETITION_KINDS}


REPETITION_KINDS = ("exact", "sequence", "inversion", "augmentation", "fragment", "rhythmic", "new")
DEVELOPED_KINDS = ("sequence", "inversion", "augmentation", "fragment", "rhythmic")


def _bare_fifth_root(pcs) -> int | None:
    """Root of a bare power chord (root + fifth only), else None."""
    pcs = set(pcs)
    if len(pcs) != 2:
        return None
    a, b = sorted(pcs)
    if (b - a) % 12 == 7:
        return a
    if (a - b) % 12 == 7:
        return b
    return None


def _is_pedal(notes: Sequence[NoteView], pc: int, tick: int, bar_ticks: int) -> bool:
    """A lone sounding pitch class is a *pedal* only if the accompaniment keeps
    it as a basis: repeated (>= 3 attacks) or held (>= half a bar) in harmony
    or bass within the bar around ``tick``. A single passing note is not."""
    low, high = tick - bar_ticks // 2, tick + bar_ticks // 2
    held = 0
    attacks = 0
    for n in notes:
        if n.role in ("harmony", "bass") and n.pitch % 12 == pc and low <= n.tick < high:
            attacks += 1
            held += n.duration
    return attacks >= 3 or held >= bar_ticks // 2


def coherence_profile(
    notes: Sequence[NoteView], bar_ticks: int, trace: list | None = None
) -> dict[str, float]:
    """Melody/harmony relation (not a style feature).

    Kept unchanged from earlier reports (comparable across versions):

    * ``strong_beat_agreement`` — strong-beat melody notes that are sounding
      chord tones (harmony + bass);
    * ``strong_beat_clash`` — strong-beat melody notes a semitone from a
      sounding harmony note.

    Note classes (every melody note, ``theory.tensions`` rules). The chord is
    the *implied* harmony: the harmony notes sounding, or — when the comping is
    silent (short stabs) — the last harmony attack within the previous bar,
    which the ear keeps until the next chord; plus the bass. Its root is the
    lowest sounding bass note:

    * ``tone_chord`` / ``tone_tension`` — chord tone / available tension;
    * ``tone_approach`` — any other note on a weak position that moves by step
      (≤ 2 semitones) to a chord tone or tension (passing, neighbor, chromatic
      approach, enclosure);
    * ``tone_intentional_dissonance`` — such a note on a strong position that
      resolves by step (appoggiatura / suspension);
    * ``tone_anticipation`` — an off-beat note that is not available now but is
      over the next chord (it arrives early; it "belongs to that chord");
    * ``tone_unjustified`` — a non-available note that neither resolves by step
      nor anticipates the next chord;
    * ``resolution_rate`` — resolved dissonances / all dissonances.

    The classes separate tension that a style uses on purpose from clashes;
    they do not reward a style for using more or fewer tensions.
    """
    from hardware_pulse.music.theory.tensions import available

    mel = _monophonic(_by(notes, "melody"))
    strong = [n for n in mel if analysis._grid(n.tick % bar_ticks, QUARTER) is not None]
    agree = sum(
        1 for n in strong if n.pitch % 12 in _sounding_pcs(notes, n.tick, ("harmony", "bass"))
    )
    clash = 0
    for n in strong:
        pcs = _sounding_pcs(notes, n.tick, ("harmony",))
        if any((n.pitch - p) % 12 in (1, 11) for p in pcs):
            clash += 1
    bass = _by(notes, "bass")

    def root_at(tick: int) -> int | None:
        sounding = [b for b in bass if b.tick - analysis.CHORD_WINDOW <= tick < b.tick + b.duration]
        return min(sounding, key=lambda b: b.pitch).pitch % 12 if sounding else None

    harmony = _by(notes, "harmony")
    attacks: list[tuple[int, frozenset[int]]] = []
    for h in harmony:
        if attacks and h.tick - attacks[-1][0] <= analysis.CHORD_WINDOW:
            attacks[-1] = (attacks[-1][0], attacks[-1][1] | {h.pitch % 12})
        else:
            attacks.append((h.tick, frozenset({h.pitch % 12})))

    half = bar_ticks // 2

    lowest: dict[int, int] = {}
    for h in harmony:
        key = next((t for t, _ in attacks if 0 <= h.tick - t <= analysis.CHORD_WINDOW), h.tick)
        lowest[key] = min(lowest.get(key, 128), h.pitch)

    def arpeggio(tick: int) -> set[int]:
        """Broken-chord comping is heard as its chord. In this half bar, when
        the harmony part is (a) ≥3 successive single-note attacks or (b) a riff
        of ≥3 dyads/chords over one common lowest pitch class (boogie 1–5,
        1–6, 1–b7), the chord is the union of the notes played there, plus the
        bass notes attacked in the same half bar (a walking/boogie bass spells
        the same chord). Only notes actually played; nothing inferred. Block
        chords on different roots are never merged."""
        start = tick - tick % half
        segment = [a for a in attacks if start <= a[0] < start + half]
        if len(segment) < 3:
            return set()
        single = all(len(a[1]) == 1 for a in segment)
        roots = {lowest.get(a[0], 128) % 12 for a in segment}
        if not single and len(roots) != 1:
            return set()
        pcs = set().union(*(a[1] for a in segment))
        if not single:
            pcs |= {b.pitch % 12 for b in bass if start <= b.tick < start + half}
        return pcs if len(pcs) >= 3 else set()

    def implied(tick: int) -> set[int]:
        pcs = _sounding_pcs(notes, tick, ("harmony",)) | arpeggio(tick)
        if not pcs:
            before = [
                a for a in attacks if tick - bar_ticks <= a[0] <= tick + analysis.CHORD_WINDOW
            ]
            if before:
                pcs = set(before[-1][1])
        return pcs | _sounding_pcs(notes, tick, ("bass",))

    def power_root(tick: int, pcs: set[int]) -> tuple[int, bool] | None:
        """(root, over_pedal) when the implied harmony is a bare power chord or
        a pedal tone; None for any other harmony (no inference then)."""
        root = _bare_fifth_root(pcs)
        if root is not None:
            return root, False
        if len(pcs) == 1:
            # a lone note (a bass note while the comping rests, or a pedal)
            # implies its own fifth; it counts as a pedal only if kept as a basis
            (only,) = pcs
            return only, _is_pedal(notes, only, tick, bar_ticks)
        return None

    def power_tensions(root: int, third: int | None) -> set[int]:
        """Over an indeterminate power chord the minor-pentatonic colours are
        idiomatic tensions (Wikipedia, "Heavy metal music": pentatonic and
        blues-derived features): 9 and b7 always, 4 (11) unless the context
        made the third major. b2, b5, b6 and maj7 are never included."""
        extra = {(root + 2) % 12, (root + 10) % 12}
        if third != (root + 4) % 12:
            extra.add((root + 5) % 12)
        return extra

    def inferred_third(tick: int, root: int) -> int | None:
        """The third the context supplies (a power chord is indeterminate): the
        third quality the melody itself uses most over this root within one bar
        either side. Only that one is read as a chord tone; the other third is
        classified like any non-chord note. None if the melody uses neither."""
        minor = major = 0
        for m in mel:
            if abs(m.tick - tick) <= bar_ticks:
                rel = (m.pitch - root) % 12
                minor += rel == 3
                major += rel == 4
        if not minor and not major:
            return None
        return (root + (3 if minor >= major else 4)) % 12

    def heard(tick: int) -> set[int]:
        """Implied harmony with a power chord / pedal read in context."""
        pcs = implied(tick)
        power = power_root(tick, pcs)
        if power is None:
            return pcs
        third = inferred_third(tick, power[0])
        return {power[0], (power[0] + 7) % 12} | ({third} if third is not None else set())

    def fits(pc: int, tick: int) -> bool:
        """Chord tone or available tension of the harmony heard at ``tick``."""
        pcs = implied(tick)
        power = power_root(tick, pcs)
        if power is not None:
            third = inferred_third(tick, power[0])
            if pc in power_tensions(power[0], third):
                return True
        pcs = heard(tick)
        return bool(pcs) and (pc in pcs or available(pc, pcs, root_at(tick)))

    def ok(note: NoteView) -> bool | None:
        if not heard(note.tick):
            return None
        return fits(note.pitch % 12, note.tick)

    counts: Counter = Counter()
    detail: Counter = Counter()
    for i, n in enumerate(mel):
        pcs = implied(n.tick)
        if not pcs:
            continue
        root = root_at(n.tick)
        pc = n.pitch % 12
        power = power_root(n.tick, pcs)
        pentatonic: set[int] = set()
        if power is not None:
            proot, pedal = power
            third = inferred_third(n.tick, proot)
            pcs = {proot, (proot + 7) % 12} | ({third} if third is not None else set())
            pentatonic = power_tensions(proot, third)
            detail["over_pedal" if pedal else "over_power_chord"] += 1
            if pc == proot:
                detail["root"] += 1
            elif pc == (proot + 7) % 12:
                detail["fifth"] += 1
            elif pc == third:
                detail["inferred_third"] += 1
        if pc in pcs:
            counts["chord"] += 1
            continue
        if pc in pentatonic:
            counts["tension"] += 1
            detail["pentatonic_tension"] += 1
            continue
        if available(n.pitch % 12, pcs, root):
            counts["tension"] += 1
            continue
        nxt = mel[i + 1] if i + 1 < len(mel) else None
        resolves = (
            nxt is not None
            and 0 < abs(nxt.pitch - n.pitch) <= 2
            and nxt.tick - (n.tick + n.duration) <= QUARTER
            and ok(nxt)
        )
        on_strong = (
            analysis._grid(n.tick % bar_ticks, QUARTER) is not None and n.duration >= QUARTER // 2
        )
        later = n.tick + n.duration - analysis.CHORD_WINDOW
        anticipates = n.tick % QUARTER != 0 and heard(later) != pcs and fits(pc, later)
        if resolves:
            counts["intentional_dissonance" if on_strong else "approach"] += 1
        elif anticipates:
            counts["anticipation"] += 1
        else:
            counts["unjustified"] += 1
            if trace is not None:  # audit only: never changes a count
                prev = mel[i - 1] if i else None
                trace.append(
                    {
                        "note": n,
                        "prev": prev,
                        "next": nxt,
                        "implied": frozenset(implied(n.tick)),
                        "heard": frozenset(pcs),
                        "power": power,
                        "root": root,
                        "before": frozenset(implied(max(0, n.tick - bar_ticks // 2))),
                        "after": frozenset(implied(n.tick + n.duration)),
                        "on_strong": on_strong,
                    }
                )
    total = sum(counts.values())
    dissonant = (
        counts["approach"]
        + counts["intentional_dissonance"]
        + counts["anticipation"]
        + counts["unjustified"]
    )
    return {
        "strong_beat_agreement": _safe(agree, len(strong)),
        "strong_beat_clash": _safe(clash, len(strong)),
        **{f"tone_{k}": _safe(counts[k], total) for k in TONE_CLASSES},
        "resolution_rate": _safe(dissonant - counts["unjustified"], dissonant),
        "classified_notes": float(total),
        # power-chord / pedal reading (shares of all classified notes): what the
        # contextual interpretation contributed, so it can be audited
        **{f"power_{k}": _safe(detail[k], total) for k in POWER_DETAIL},
    }


POWER_DETAIL = (
    "over_power_chord",
    "over_pedal",
    "root",
    "fifth",
    "inferred_third",
    "pentatonic_tension",
)
TONE_CLASSES = (
    "chord",
    "tension",
    "approach",
    "intentional_dissonance",
    "anticipation",
    "unjustified",
)


def riff_line(notes: Sequence[NoteView], role: str = "harmony") -> list[NoteView]:
    """The accompaniment's riff as a line: the lowest pitch of each attack of
    ``role`` (power chord root or pedal), as melody-role views, so the same
    repetition analysis that reads a melody can read a riff."""
    attacks: dict[int, NoteView] = {}
    for n in notes:
        if n.role != role:
            continue
        key = round(n.tick / analysis.CHORD_WINDOW)
        if key not in attacks or n.pitch < attacks[key].pitch:
            attacks[key] = n
    return [
        NoteView("melody", n.tick, n.duration, n.pitch, n.velocity)
        for n in sorted(attacks.values(), key=lambda n: n.tick)
    ]


def riff_development(notes: Sequence[NoteView], bar_ticks: int) -> dict[str, float]:
    """Repetition kinds of the riff line (see ``repetition_profile``), prefixed
    ``riff_``. Riff-based styles develop in the accompaniment, where the
    melodic analysis does not look."""
    line = riff_line(notes)
    if not line:
        return {f"riff_{k}": 0.0 for k in REPETITION_KINDS}
    return {f"riff_{k}": v for k, v in repetition_profile(line, bar_ticks).items()}


def repetition_intent(notes: Sequence[NoteView], bar_ticks: int) -> dict[str, float]:
    """Intentional thematic repetition vs. excessive repetition (melodic bars).

    * ``thematic_return`` — a bar that recurs exactly *after something else*
      (non-adjacent: a theme coming back — head out, A sections, hooks);
    * ``immediate_repeat`` — a bar identical to the bar just before it;
    * ``excessive_loop`` — bars inside a run of ≥ 4 identical consecutive bars
      (a loop longer than a riff statement + answer).

    Exact = same pitches and onsets on a 32nd grid, as in
    ``repetition_profile``. Rests are bars without melody and break runs.
    """
    bars = melodic_bars(notes, bar_ticks)
    total = len(bars)
    seen: set = set()
    thematic = immediate = 0
    run = 1
    runs: list[int] = []
    for i, bar in enumerate(bars):
        previous = bars[i - 1] if i else None
        if previous is not None and bar == previous:
            immediate += 1
            run += 1
        else:
            if run:
                runs.append(run)
            run = 1
            if bar in seen:
                thematic += 1
        seen.add(bar)
    runs.append(run)
    excessive = sum(r for r in runs if r >= 4)
    return {
        "thematic_return": _safe(thematic, total),
        "immediate_repeat": _safe(immediate, total),
        "excessive_loop": _safe(excessive, total),
        "melodic_bars": float(total),
    }


def style_vector(notes: Iterable, bar_ticks: int, total_ticks: int) -> dict[str, float]:
    views = analysis.view(notes)
    vec = dict(analysis.features(views, bar_ticks, total_ticks))
    vec.update(melodic_features(views, bar_ticks))
    vec.update(rhythm_features(views, bar_ticks))
    vec.update(bass_features(views))
    vec.update(voice_features(views))
    vec.update(pitch_class_features(views))
    rep = repetition_profile(views, bar_ticks)
    vec["rep_exact"] = rep["exact"]
    vec["rep_developed"] = sum(rep[k] for k in DEVELOPED_KINDS)
    return vec


#: grouped for documentation and per-group contribution reports
FEATURE_GROUPS: dict[str, tuple[str, ...]] = {
    "ritmo": (
        "backbeat",
        "drum_variety",
        "offbeat",
        "drum_density",
        "comp_sixteenths",
        "comp_density",
    ),
    "harmonia": ("harmony_thirds", "harmony_size", "pc_outside7", "pc_entropy"),
    "baixo": ("walking", "bass_steps", "kick_bass", "bass_pedal", "bass_leap", "bass_chord_root"),
    "melodia": (
        "mel_density",
        "mel_step",
        "mel_chromatic",
        "mel_leap",
        "mel_interval_entropy",
        "mel_range",
        "mel_syncopation",
        "mel_strong_chord_tone",
    ),
    "articulacao": ("mel_legato", "mel_rest", "dynamics_spread"),
    "vozes": ("voice_contrary", "counter_thirds"),
    "desenvolvimento": ("rep_exact", "rep_developed"),
}
FEATURES: tuple[str, ...] = tuple(f for group in FEATURE_GROUPS.values() for f in group)


# ----------------------------------------------------------------------------- classifier


@dataclass(slots=True)
class Classifier:
    """Nearest standardized centroid. ``scale`` = pooled within-style deviation."""

    centroids: dict[str, dict[str, float]]
    scale: dict[str, float]
    features: tuple[str, ...] = FEATURES

    @classmethod
    def calibrate(
        cls, groups: dict[str, Sequence[dict[str, float]]], exclude: Iterable[str] = ()
    ) -> Classifier:
        skip = set(exclude)
        feats = tuple(f for f in FEATURES if f not in skip)
        centroids = {
            g: {f: sum(s[f] for s in samples) / len(samples) for f in FEATURES}
            for g, samples in groups.items()
        }
        scale = {}
        for f in FEATURES:
            sq = n = 0
            for g, samples in groups.items():
                for s in samples:
                    sq += (s[f] - centroids[g][f]) ** 2
                    n += 1
            # floor: a feature constant inside every style must not dominate
            scale[f] = max(math.sqrt(sq / max(1, n)), 0.03)
        return cls(centroids, scale, feats)

    def contributions(self, sample: dict[str, float], style: str) -> dict[str, float]:
        c = self.centroids[style]
        return {f: ((sample[f] - c[f]) / self.scale[f]) ** 2 for f in self.features}

    def distance(self, sample: dict[str, float], style: str) -> float:
        return math.sqrt(sum(self.contributions(sample, style).values()) / len(self.features))

    def classify(self, sample: dict[str, float]) -> tuple[str, dict[str, float]]:
        dists = {g: self.distance(sample, g) for g in self.centroids}
        return min(dists, key=dists.get), dists

    def explain(self, sample: dict[str, float], style: str, top: int = 5) -> list[tuple]:
        contrib = self.contributions(sample, style)
        return sorted(contrib.items(), key=lambda kv: -kv[1])[:top]

    def sample_distance(self, a: dict[str, float], b: dict[str, float]) -> float:
        return math.sqrt(
            sum(((a[f] - b[f]) / self.scale[f]) ** 2 for f in self.features) / len(self.features)
        )


def confusion(
    classifier: Classifier, groups: dict[str, Sequence[dict[str, float]]]
) -> dict[str, Counter]:
    return {g: Counter(classifier.classify(s)[0] for s in samples) for g, samples in groups.items()}


def accuracy(matrix: dict[str, Counter]) -> float:
    total = sum(sum(c.values()) for c in matrix.values())
    return _safe(sum(c[g] for g, c in matrix.items()), total)


def variety(classifier: Classifier, samples: Sequence[dict[str, float]]) -> dict[str, float]:
    """Within-style spread (mean pairwise) and nearest-neighbour distance."""
    if len(samples) < 2:
        return {"mean_pairwise": 0.0, "min_nearest": 0.0}
    nearest = []
    pairs = []
    for i, a in enumerate(samples):
        d = [classifier.sample_distance(a, b) for j, b in enumerate(samples) if j != i]
        nearest.append(min(d))
        pairs.extend(d)
    return {"mean_pairwise": sum(pairs) / len(pairs), "min_nearest": min(nearest)}
