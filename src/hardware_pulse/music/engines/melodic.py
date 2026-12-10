"""Contextual melody and improvisation infrastructure.

A line is built *target to target*, not by sampling a scale:

1. The phrase is cut into cells (question/answer pairs). Each cell has a
   rhythm from the genre vocabulary and ends with a breath (rest).
2. Strong positions are **targets**: chord tones of the chord sounding there
   (the vocabulary ranks which tones — guide tones in jazz, roots/fifths in
   rock, …), chosen near a contour goal that rises to a climax and falls.
   Question cells end on an open tone, answers on a stable one.
3. Weak positions are **connectors** toward the next target, using the
   genre's operations: scale run, chromatic approach, enclosure, arpeggio,
   neighbor, repeated note / tremolo, bend into the target.
4. The first cell is the **motif**. Later cells restate it by sequence
   (transposed to fit the harmony), vary it (rhythmic displacement,
   fragmentation, new ending) or improvise new material, depending on the
   section. Interval 4-grams of improvised cells are remembered (bounded) and
   reused licks are rejected, so solos do not loop.

Everything is deterministic for a given RNG and bounded in time: at most a
few candidate cells are tried per cell.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from hardware_pulse.music.genres.lines import LineNote, Motif, PhraseFrame

CONNECTORS = (
    "scale",
    "chromatic",
    "enclosure",
    "arpeggio",
    "neighbor",
    "repeat",
    "bend",
)


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """Genre knowledge consumed by the improviser."""

    name: str
    # rhythm: function(frame, mode, rng) -> list of (offset_ticks, duration_ticks) for one cell
    cell_rhythm: Callable
    # pitch classes available over a chord: function(frame, chord) -> tuple[int, ...]
    scale_for: Callable
    # ranked chord-tone degrees used as targets (e.g. (3, 7, 5, 1) for jazz)
    target_degrees: tuple[int, ...]
    connectors: dict[str, float]
    cell_bars: int = 2
    breath_ticks: int = 480
    stable_degrees: tuple[int, ...] = (1, 3)
    open_degrees: tuple[int, ...] = (5, 9, 2)
    max_leap: int = 7
    articulation: Callable | None = None  # function(note, context) -> articulation
    swing: bool = False
    solo_register_lift: int = 5


@dataclass(slots=True)
class LineResult:
    notes: list[LineNote]
    motif: Motif
    info: dict[str, object] = field(default_factory=dict)


def chord_tone(chord, degree: int) -> int | None:
    for tone in chord.structure.tones:
        if tone.degree == degree:
            return (chord.root_pc + tone.semitones) % 12
    if degree == 1:
        return chord.root_pc
    return None


def _near(pc: int, near: float, low: int, high: int) -> int:
    options = [p for p in range(low, high + 1) if p % 12 == pc]
    if not options:
        return int(max(low, min(high, near)))
    return min(options, key=lambda p: (abs(p - near), p))


def _step(pitch: int, direction: int, pcs: tuple[int, ...], low: int, high: int) -> int:
    candidate = pitch + direction
    for _ in range(12):
        if low <= candidate <= high and candidate % 12 in pcs:
            return candidate
        candidate += direction
    return max(low, min(high, pitch + direction * 2))


CANDIDATES = 3

MOTIF_DEVELOPMENTS = ("inversion", "retrograde", "fragment", "augmentation", "diminution")


def develop_motif(motif, op: str, cell_ticks: int):
    """Motivic development on the engine motif (onsets + intervals), mirroring
    ``theory.melody.develop`` for the line generator's representation."""
    from hardware_pulse.music.genres.lines import Motif

    onsets, intervals = tuple(motif.onsets), tuple(motif.intervals)
    if not onsets:
        return motif
    if op == "inversion":
        intervals = tuple(-i for i in intervals)
    elif op == "retrograde":
        span = max(onsets) + (onsets[-1] - onsets[-2] if len(onsets) > 1 else 480)
        onsets = tuple(sorted(span - o for o in onsets))
        onsets = tuple(o - onsets[0] for o in onsets)
        intervals = tuple(-i for i in reversed(intervals))
    elif op == "fragment":
        keep = max(2, (len(onsets) + 1) // 2)
        onsets, intervals = onsets[:keep], intervals[: keep - 1]
    elif op == "augmentation":
        pairs = [(o * 2, i) for o, i in zip(onsets, (0, *intervals)) if o * 2 < cell_ticks]
        onsets = tuple(o for o, _ in pairs)
        intervals = tuple(i for _, i in pairs[1:])
    elif op == "diminution":
        onsets = tuple(o // 2 for o in onsets)
    else:
        raise ValueError(f"Desenvolvimento de motivo desconhecido: {op!r}.")
    return Motif(onsets, intervals, op)


def evaluate_cell(frame, cell, last, goal, low, high, recent_licks=frozenset()) -> float:
    """Cost of a candidate cell (lower is better). Explicit, documented criteria:

    * strong-beat chord tones (harmonic coherence),
    * leaps recovered by step in the opposite direction (gap-fill),
    * distance of the cell's peak to the contour goal,
    * smooth connection from the previous phrase pitch,
    * staying inside the register (hard penalty),
    * a solo lick already played recently (novelty).
    """
    if not cell:
        return 1e9
    meter = frame.meter
    starts, acc = set(), 0
    for group in meter.grouping:
        starts.add(acc * meter.unit_ticks)
        acc += group
    cost = 0.0
    strong = [c for c in cell if any(abs(c[0] % meter.bar_ticks - s) < 40 for s in starts)]
    if strong:
        miss = 0
        for tick, _d, pitch, *_rest in strong:
            chord = frame.slot_at(tick).chord
            pcs = {chord_tone(chord, d) for d in (1, 3, 5, 7)} - {None}
            miss += (pitch % 12) not in pcs
        cost += 2.0 * miss / len(strong)
    pitches = [c[2] for c in cell]
    for a, b, c in zip(pitches, pitches[1:], pitches[2:]):
        if abs(b - a) > 4 and not (0 < abs(c - b) <= 2 and (c - b) * (b - a) < 0):
            cost += 0.4
    cost += abs(max(pitches) - goal) / 12
    cost += max(0, abs(pitches[0] - last) - 7) / 6
    cost += 5.0 * sum(1 for p in pitches if not low <= p <= high)
    if recent_licks and Improviser._signature(cell) in recent_licks:
        cost += 3.0
    return cost


class Improviser:
    def __init__(self, vocabulary: Vocabulary, memory) -> None:
        self.vocab = vocabulary
        self.memory = memory  # EngineMemory (bounded); uses bucket "licks"

    # ------------------------------------------------------------------ public
    def line(
        self,
        frame: PhraseFrame,
        role: str,
        register: tuple[int, int],
        previous_pitch: int | None,
        previous_motif: Motif | None,
        mode: str,
        intensity: float,
        *,
        develop: bool = False,
    ) -> LineResult:
        """``develop``: in a solo, the first cell restates ``previous_motif`` (already
        developed by the caller — sequence, inversion, fragment…), so ideas carry
        from one phrase to the next instead of every phrase starting anew."""
        rng = frame.rng
        vocab = self.vocab
        low, high = register
        if mode == "solo":
            low, high = low + vocab.solo_register_lift // 2, high
        total = frame.total_ticks
        cell_ticks = vocab.cell_bars * frame.meter.bar_ticks
        cells = max(1, total // cell_ticks)
        center = (low + high) / 2
        last = int(previous_pitch) if previous_pitch is not None else round(center) - 2
        notes: list[LineNote] = []
        stats: dict[str, int] = {}
        motif_rhythm: list[tuple[int, int]] | None = None
        motif_intervals: tuple[int, ...] = ()
        carries = mode in ("theme", "variation") or (mode == "solo" and develop)
        if previous_motif is not None and previous_motif.onsets and carries:
            motif_rhythm = [
                (o, max(120, b - o))
                for o, b in zip(previous_motif.onsets, previous_motif.onsets[1:] + (cell_ticks,))
            ]
            motif_intervals = previous_motif.intervals
        climax_cell = max(0, round((cells - 1) * (0.6 + 0.15 * rng.random())))
        for index in range(cells):
            start = index * cell_ticks
            answer = index % 2 == 1
            position = (index + 0.5) / cells
            # contour goal: rises to the climax cell, then falls
            if index <= climax_cell:
                lift = (index + 1) / (climax_cell + 1)
            else:
                lift = max(0.0, 1.0 - (index - climax_cell) / max(1, cells - climax_cell))
            goal = low + (high - low) * (0.3 + 0.45 * lift * (0.6 + 0.4 * intensity))
            use_motif = motif_rhythm is not None and (
                mode == "theme"
                or (mode == "variation" and index % 2 == 0)
                or (mode == "solo" and develop and index == 0)
            )
            if use_motif:
                rhythm = [
                    (o, d) for o, d in motif_rhythm if o < cell_ticks - vocab.breath_ticks // 2
                ]
                if mode == "variation":
                    rhythm = self._vary_rhythm(rhythm, frame, rng, cell_ticks)
                    stats["motif_variations"] = stats.get("motif_variations", 0) + 1
                else:
                    stats["motif_restatements"] = stats.get("motif_restatements", 0) + 1
            else:
                rhythm = vocab.cell_rhythm(frame, mode, rng, intensity)
            rhythm = [(start + o, d) for o, d in rhythm if o < cell_ticks]
            if not rhythm:
                continue
            # candidate generation + evaluation: several cells are proposed and
            # judged by explicit musical criteria; failures fall back safely
            candidates = []
            for _attempt in range(CANDIDATES):
                try:
                    cell = self._cell(
                        frame,
                        rhythm,
                        last,
                        goal,
                        low,
                        high,
                        answer,
                        index == cells - 1,
                        motif_intervals if use_motif else (),
                        stats,
                    )
                except (ValueError, IndexError):
                    stats["cell_failures"] = stats.get("cell_failures", 0) + 1
                    continue
                if cell:
                    candidates.append(cell)
                if use_motif and mode in ("theme", "solo"):
                    break  # a restated/developed idea is not re-chosen: identity first
            if not candidates:
                candidates = [self._fallback_cell(frame, rhythm, last, low, high)]
                stats["cell_fallbacks"] = stats.get("cell_fallbacks", 0) + 1
            recent = set(self.memory.recent("licks")) if mode == "solo" else set()
            scored = sorted(
                candidates,
                key=lambda c: evaluate_cell(frame, c, last, goal, low, high, recent),
            )
            best = scored[0]
            if mode == "solo" and self._signature(best) in recent:
                stats["licks_rejected"] = stats.get("licks_rejected", 0) + 1
            if len(candidates) > 1:
                stats["cells_evaluated"] = stats.get("cells_evaluated", 0) + len(candidates)
            if mode == "solo":
                self.memory.remember("licks", self._signature(best))
            notes.extend(LineNote(role, t, d, p, v, a, tone) for t, d, p, v, a, tone in best)
            last = best[-1][2]
            if use_motif and mode == "solo":
                stats["developed_ideas"] = stats.get("developed_ideas", 0) + 1
            if motif_rhythm is None and index == 0:
                motif_rhythm = [(t - start, d) for t, d, *_ in best]
                motif_intervals = tuple(b[2] - a[2] for a, b in zip(best, best[1:]))
                stats["motif_created"] = 1
            if index == climax_cell:
                stats["climax_pitch"] = max(n[2] for n in best)
            del position
        notes = self._limit_repetition(frame, notes, low, high)
        self._classify(frame, notes)
        first_bar = [n for n in notes if n.tick < frame.meter.bar_ticks]
        motif = Motif(
            tuple(n.tick for n in first_bar),
            tuple(b.pitch - a.pitch for a, b in zip(first_bar, first_bar[1:])),
            mode,
        )
        for name, value in stats.items():
            frame.count(f"{self.vocab.name}_{name}", value)
        return LineResult(notes, motif, {"mode": mode, "cells": cells, **stats})

    # ----------------------------------------------------------------- helpers
    def _fallback_cell(self, frame, rhythm, last, low, high):
        """Safe cell: chord tones nearest the previous pitch on each onset."""
        out = []
        prev = last
        for tick, duration in rhythm:
            chord = frame.slot_at(tick).chord
            pcs = [chord_tone(chord, d) for d in (1, 3, 5)]
            pcs = [p for p in pcs if p is not None] or [chord.root_pc]
            pitch = min((_near(pc, prev, low, high) for pc in pcs), key=lambda q: abs(q - prev))
            out.append(
                (tick, duration, pitch, self._velocity(frame, 0.7, "chord"), "normal", "chord")
            )
            prev = pitch
        return out

    @staticmethod
    def _limit_repetition(frame, notes, low, high):
        """Respect the profile's same-pitch run limit: break long runs by a scale step."""
        limit = max(2, frame.genre.melody.repetition_limit)
        pcs = frame.scale_pcs()
        out = []
        run = 0
        for note in notes:
            if out and note.pitch == out[-1].pitch:
                run += 1
            else:
                run = 1
            if run > limit and note.duration > 120:  # tremolo 16ths are a technique, not a run
                moved = _step(note.pitch, 1 if note.pitch < high - 2 else -1, pcs, low, high)
                note = LineNote(
                    note.role,
                    note.tick,
                    note.duration,
                    moved,
                    note.velocity,
                    note.articulation,
                    "neighbor",
                )
                frame.count("melody_repetition_breaks")
                run = 1
            out.append(note)
        return out

    @staticmethod
    def _classify(frame, notes):
        """Count note classes from the actual pitches (chord / passing / neighbor / chromatic)."""
        scale = set(frame.scale_pcs())
        ordered = sorted(notes, key=lambda n: n.tick)
        for i, note in enumerate(ordered):
            chord = frame.slot_at(note.tick).chord
            pc = note.pitch % 12
            prev = ordered[i - 1].pitch if i else None
            nxt = ordered[i + 1].pitch if i + 1 < len(ordered) else None
            if pc in chord.pitch_classes:
                kind = "chord"
            elif pc not in scale and nxt is not None and abs(nxt - note.pitch) == 1:
                kind = "chromatic_approach"
            elif (
                prev is not None
                and nxt is not None
                and (prev - note.pitch) * (note.pitch - nxt) > 0
            ):
                kind = "passing"
            else:
                kind = "neighbor"
            frame.count(f"melody_tone_{kind}")
        # bars whose rhythm and interval pattern restate an earlier bar (riffs, hooks)
        bar = frame.meter.bar_ticks
        patterns = []
        for b in range(frame.measures):
            inside = [n for n in ordered if b * bar <= n.tick < (b + 1) * bar]
            if len(inside) < 2:
                continue
            pattern = tuple(
                (round((n.tick - b * bar) / 120), m.pitch - n.pitch)
                for n, m in zip(inside, inside[1:])
            )
            if pattern in patterns:
                frame.count("melody_repeated_bars")
            patterns.append(pattern)

    @staticmethod
    def _signature(cell) -> tuple[int, ...]:
        pitches = [c[2] for c in cell]
        return tuple(b - a for a, b in zip(pitches, pitches[1:]))[:4]

    @staticmethod
    def _vary_rhythm(rhythm, frame, rng, cell_ticks):
        if not rhythm:
            return rhythm
        op = rng.choice(("displace", "fragment", "extend"))
        unit = frame.meter.unit_ticks // 2
        if op == "displace":
            out = [(o + unit, d) for o, d in rhythm if o + unit < cell_ticks - unit]
        elif op == "fragment":
            half = max(1, len(rhythm) // 2)
            frag = rhythm[:half]
            span = (frag[-1][0] + frag[-1][1]) if frag else unit
            out = frag + [(o + span, d) for o, d in frag if o + span < cell_ticks - unit]
        else:
            out = list(rhythm)
            last_o, last_d = out[-1]
            if last_o + last_d + unit < cell_ticks - unit:
                out.append((last_o + last_d, unit))
        frame.count(f"motif_{op}")
        return out or rhythm

    def _target(self, frame, tick, near, low, high, degrees) -> int:
        chord = frame.slot_at(tick).chord
        options = []
        for rank, degree in enumerate(degrees):
            pc = chord_tone(chord, degree)
            if pc is None:
                continue
            pitch = _near(pc, near, low, high)
            options.append((abs(pitch - near) + rank * 1.5, pitch))
        if not options:
            return _near(chord.root_pc, near, low, high)
        return min(options)[1]

    def _cell(self, frame, rhythm, last, goal, low, high, answer, final, intervals, stats):
        rng = frame.rng
        vocab = self.vocab
        meter = frame.meter
        targets: dict[int, int] = {}
        strong = [
            i
            for i, (t, _) in enumerate(rhythm)
            if meter.accent_weight(t % meter.bar_ticks) >= 0.5 or i == len(rhythm) - 1
        ] or [len(rhythm) - 1]
        near = float(last)
        for k, i in enumerate(strong):
            tick = rhythm[i][0]
            weight = (k + 1) / len(strong)
            aim = near + (goal - near) * weight
            if i == len(rhythm) - 1:
                degrees = vocab.stable_degrees if (answer or final) else vocab.open_degrees
                degrees = degrees + vocab.target_degrees
            else:
                degrees = vocab.target_degrees
            pitch = self._target(frame, tick, aim, low, high, degrees)
            if abs(pitch - near) > vocab.max_leap + 5:
                pitch = self._target(frame, tick, near, low, high, degrees)
            targets[i] = pitch
            near = pitch
        if intervals:
            # sequence: restate the motif's intervals from the first target, then
            # bend toward the harmony's targets where they disagree
            base = (
                targets[strong[0]]
                if strong[0] == 0
                else _near(frame.slot_at(rhythm[0][0]).chord.root_pc, last, low, high)
            )
            seq = [base]
            for step in intervals[: len(rhythm) - 1]:
                seq.append(max(low, min(high, seq[-1] + step)))
            for i, pitch in enumerate(seq):
                if i not in targets and i < len(rhythm):
                    targets[i] = pitch
            stats["sequence_cells"] = stats.get("sequence_cells", 0) + 1
        out = []
        current = last
        weights = vocab.connectors
        i = 0
        while i < len(rhythm):
            tick, duration = rhythm[i]
            chord = frame.slot_at(tick).chord
            pcs = vocab.scale_for(frame, chord)
            if i in targets:
                pitch, tone = targets[i], "target"
            else:
                nxt = next((j for j in range(i + 1, len(rhythm)) if j in targets), None)
                target = targets[nxt] if nxt is not None else current
                gap = (nxt - i) if nxt is not None else 1
                op = rng.choices(list(weights), weights=list(weights.values()))[0]
                if op == "enclosure" and gap >= 2:
                    # enclosure types (JMI "How to solo on a jazz blues" pt. 3):
                    # diatonic/chromatic above–below, one above–two below, two
                    # above–one below; the target lands on the strong position
                    above = _step(target, 1, pcs, low, high)
                    patterns = [
                        ((above, "enclosure_above"), (target - 1, "enclosure_below")),
                        ((target + 1, "enclosure_above"), (target - 1, "enclosure_below")),
                    ]
                    if gap >= 3:
                        below = _step(target, -1, pcs, low, high)
                        patterns += [
                            (
                                (above, "enclosure_above"),
                                (below, "enclosure_below"),
                                (target - 1, "enclosure_below"),
                            ),
                            (
                                (_step(above, 1, pcs, low, high), "enclosure_above"),
                                (above, "enclosure_above"),
                                (target - 1, "enclosure_below"),
                            ),
                        ]
                    pattern = patterns[rng.randrange(len(patterns))]
                    pattern = pattern[-min(len(pattern), gap) :]
                    for pitch_e, tone_e in pattern:
                        if i >= len(rhythm) or i in targets:
                            break
                        t_e, d_e = rhythm[i]
                        out.append((t_e, d_e, max(low, min(high, pitch_e)), tone_e))
                        i += 1
                    stats["enclosures"] = stats.get("enclosures", 0) + 1
                    stats[f"enclosure_{len(pattern)}"] = (
                        stats.get(f"enclosure_{len(pattern)}", 0) + 1
                    )
                    current = out[-1][2]
                    continue
                if op == "chromatic" and gap == 1:
                    pitch = target - 1 if current < target else target + 1
                    tone = "chromatic_approach"
                elif op == "arpeggio":
                    chord_pcs = sorted(chord.structure.pitch_classes)
                    direction = 1 if target >= current else -1
                    pitch = _step(current, direction, tuple(chord_pcs), low, high)
                    tone = "arpeggio"
                elif op == "neighbor":
                    pitch = _step(current, rng.choice((1, -1)), pcs, low, high)
                    tone = "neighbor"
                elif op == "repeat":
                    pitch = current
                    tone = "repeat"
                elif op == "bend" and gap == 1:
                    pitch = _step(target, -1, pcs, low, high)
                    tone = "bend_from"
                else:
                    direction = (
                        1 if target > current else -1 if target < current else rng.choice((1, -1))
                    )
                    pitch = _step(current, direction, pcs, low, high)
                    tone = "scale"
                stats[f"conn_{tone}"] = stats.get(f"conn_{tone}", 0) + 1
            pitch = int(max(low, min(high, pitch)))
            out.append((tick, duration, pitch, tone))
            current = pitch
            i += 1
        # breath: shorten the last note so the cell ends with a rest
        if out:
            t, d, p, tone = out[-1]
            out[-1] = (t, max(120, d - vocab.breath_ticks // 2), p, tone)
        result = []
        for t, d, p, tone in out:
            weight = meter.accent_weight(t % meter.bar_ticks)
            velocity = self._velocity(frame, weight, tone)
            articulation = vocab.articulation(tone, d, frame) if vocab.articulation else "normal"
            result.append((t, d, p, velocity, articulation, tone))
        return result

    @staticmethod
    def _velocity(frame, weight: float, tone: str) -> int:
        from hardware_pulse.music.genres import lines as generic

        base = 0.85 if tone == "target" else 0.72
        if tone.startswith("enclosure") or tone == "chromatic_approach":
            base = 0.66  # approach tones are lighter than their targets
        return generic._velocity(frame, base, weight, 12)
