"""Independent musical lines for genre composition.

Every generator writes its own rhythm, register and function from the same
harmonic frame; nothing here duplicates another source line. Melody pitches are
classified (chord tone, passing, neighbor, chromatic approach, anticipation,
suspension, enclosure, appoggiatura) and candidate melodies are evaluated, not
sampled blindly from the scale. Counterlines are scored against the melody with
the theory engine's motion classifier.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, replace

from hardware_pulse.music.composition.evaluator import evaluate_candidate, select_ranked
from hardware_pulse.music.genres.harmony import ChordChoice, HarmonySlot
from hardware_pulse.music.genres.profiles import GenreProfile, RoleSpec
from hardware_pulse.music.genres.timing import (
    TICKS_PER_QUARTER,
    Meter,
    polyrhythm,
    swing_tick,
    tuplet_onsets,
)
from hardware_pulse.music.theory import KeyContext, MotionType, motion_type

NEUTRAL = 0.5


@dataclass(frozen=True, slots=True)
class LineNote:
    role: str
    tick: int  # relative to phrase start
    duration: int
    pitch: int
    velocity: int
    articulation: str = "normal"
    tone: str = "chord"  # melodic classification or generator tag

    @property
    def end(self) -> int:
        return self.tick + self.duration


@dataclass(frozen=True, slots=True)
class Motif:
    """Interval/rhythm cell remembered across phrases (bounded by the engine)."""

    onsets: tuple[int, ...]
    intervals: tuple[int, ...]
    transformation: str = "original"


@dataclass(slots=True)
class PhraseFrame:
    genre: GenreProfile
    key: KeyContext
    meter: Meter
    measures: int
    slots: tuple[HarmonySlot, ...]
    dims: dict[str, float]
    rng: random.Random
    swing: bool = True
    polyrhythm: tuple[int, int] | None = None
    stats: dict[str, int] = field(default_factory=dict)
    # Position in the engine's form (set by GenreEngine.begin_phrase)
    phrase_index: int = 0
    section: str = ""
    cache: dict = field(default_factory=dict)  # per-phrase scratch space for engines
    # GM program per role for this phrase (formation changes included), so an
    # engine can phrase for the instrument that will actually play the line
    programs: dict = field(default_factory=dict)

    @property
    def total_ticks(self) -> int:
        return self.measures * self.meter.bar_ticks

    def dim(self, name: str) -> float:
        return self.dims.get(name, NEUTRAL)

    def slot_at(self, tick: int) -> HarmonySlot:
        for slot in self.slots:
            if slot.start_tick <= tick < slot.end_tick:
                return slot
        return self.slots[-1]

    def next_slot(self, slot: HarmonySlot) -> HarmonySlot | None:
        index = self.slots.index(slot)
        return self.slots[index + 1] if index + 1 < len(self.slots) else None

    def scale_pcs(self) -> tuple[int, ...]:
        return self.key.scale.pitch_classes

    def count(self, name: str, amount: int = 1) -> None:
        self.stats[name] = self.stats.get(name, 0) + amount

    def swung(self, tick: int, unit: int | None = None) -> int:
        rhythm = self.genre.rhythm
        if not self.swing or rhythm.swing == 0.5 or self.meter.subdivision != "binary":
            return tick
        bar, inside = divmod(tick, self.meter.bar_ticks)
        moved = swing_tick(inside, rhythm.swing, unit or rhythm.swing_unit)
        return bar * self.meter.bar_ticks + moved


def place(pitch_class: int, register: tuple[int, int], near: float) -> int:
    low, high = register
    options = [
        pitch for pitch in range(max(0, low), min(127, high) + 1) if pitch % 12 == pitch_class
    ]
    if not options:
        options = [pitch for pitch in range(0, 128) if pitch % 12 == pitch_class]
    return min(options, key=lambda pitch: (abs(pitch - near), pitch))


def _scale_pitches(frame: PhraseFrame, register: tuple[int, int]) -> tuple[int, ...]:
    pcs = set(frame.scale_pcs())
    return tuple(pitch for pitch in range(register[0], register[1] + 1) if pitch % 12 in pcs)


def _chord_pitches(chord: ChordChoice, register: tuple[int, int]) -> tuple[int, ...]:
    pcs = chord.structure.pitch_classes
    return tuple(pitch for pitch in range(register[0], register[1] + 1) if pitch % 12 in pcs)


def _velocity(frame: PhraseFrame, base: float, weight: float, spread: int = 14) -> int:
    low, high = frame.genre.dynamics
    dynamic = frame.dim("dynamics") * 0.5 + frame.dim("energy") * 0.5
    value = low + (high - low) * (0.25 + 0.6 * dynamic) * base + spread * (weight - 0.4)
    return max(1, min(127, round(value)))


# --------------------------------------------------------------------------- rhythm helpers


def _grid_for(meter: Meter, preferred: int) -> int:
    for grid in (preferred, meter.unit_ticks // 2, meter.unit_ticks, 240):
        if grid > 0 and meter.bar_ticks % grid == 0:
            return grid
    return 240


def _choose_onsets(
    frame: PhraseFrame,
    count: int,
    grid: int,
    syncopation: float,
    *,
    force_downbeat: bool,
) -> list[int]:
    meter = frame.meter
    positions = list(meter.grid(grid))
    count = max(1, min(len(positions), count))
    weights = []
    for tick in positions:
        accent = meter.accent_weight(tick)
        weights.append(max(0.02, accent * (1.0 - syncopation) + (1.0 - accent) * syncopation * 0.9))
    chosen: set[int] = {0} if force_downbeat else set()
    pool = [(tick, weight) for tick, weight in zip(positions, weights) if tick not in chosen]
    while len(chosen) < count and pool:
        ticks, pool_weights = zip(*pool)
        pick = frame.rng.choices(ticks, weights=pool_weights, k=1)[0]
        chosen.add(pick)
        pool = [item for item in pool if item[0] != pick]
    return sorted(chosen)


def _apply_triplets(frame: PhraseFrame, onsets: list[int], probability: float) -> list[int]:
    """Replace some pulse spans with exact triplets (only in binary subdivision)."""
    meter = frame.meter
    if probability <= 0 or meter.subdivision != "binary":
        return onsets
    result = list(onsets)
    for beat in range(0, meter.bar_ticks, meter.unit_ticks):
        inside = [tick for tick in result if beat <= tick < beat + meter.unit_ticks]
        if len(inside) >= 2 and frame.rng.random() < probability:
            result = [tick for tick in result if tick not in inside]
            result.extend(tuplet_onsets(beat, meter.unit_ticks, 3))
            frame.count("triplet_groups")
    return sorted(set(result))


# --------------------------------------------------------------------------- melody


def _contour(shape: str, position: float, rng_phase: float) -> float:
    if shape == "arch":
        if position < 0.62:
            return math.sin(0.5 * math.pi * position / 0.62)
        return math.cos(0.5 * math.pi * (position - 0.62) / 0.38)
    if shape == "wave":
        return 0.5 + 0.5 * math.sin(2 * math.pi * (position * 1.5 + rng_phase))
    if shape == "riff":
        return 0.25 + 0.15 * math.sin(2 * math.pi * position * 2)
    if shape == "hook":
        return 0.5 + 0.35 * math.sin(2 * math.pi * position * 2 + rng_phase)
    return 1.0 - position


def melody_rhythm(frame: PhraseFrame, previous: Motif | None) -> tuple[list[int], str]:
    language = frame.genre.melody
    meter = frame.meter
    grid = _grid_for(meter, frame.genre.rhythm.melody_grid)
    activity = frame.dim("melodic_activity")
    low, high = language.notes_per_bar
    per_bar = (low + (high - low) * activity) * meter.bar_ticks / 3840
    syncopation = 0.5 * frame.genre.rhythm.syncopation + 0.5 * frame.dim("syncopation")
    bars: list[list[int]] = []
    reuse = frame.rng.random() < language.motif_reuse
    transformation = "new"
    for bar in range(frame.measures):
        source = bar % 2 if language.contour == "hook" else 0
        if source < bar and language.contour in {"riff", "hook"} and bar != frame.measures - 1:
            bars.append(list(bars[source]))  # legitimate riff/hook repetition
            frame.count("melody_repeated_bars")
            continue
        if bar == 2 and reuse and frame.measures >= 4 and language.strategy == "lyrical":
            bars.append(list(bars[0]))  # consequent restates the antecedent rhythm
            continue
        if bar == 0 and previous is not None and reuse:
            onsets = [tick for tick in previous.onsets if tick < meter.bar_ticks]
            if onsets:
                bars.append(onsets)
                transformation = previous.transformation
                continue
        count = max(1, round(per_bar * (1.0 - language.rest_probability * frame.rng.random())))
        onsets = _choose_onsets(
            frame,
            count,
            grid,
            syncopation,
            force_downbeat=language.strategy in {"lyrical", "riff"} or bar == 0,
        )
        onsets = _apply_triplets(frame, onsets, frame.genre.rhythm.triplet_probability)
        bars.append(onsets)
    if language.strategy != "riff" and frame.measures >= 2:
        # Cadential arrival: final bar thins to a structural landing.
        bars[-1] = [tick for tick in bars[-1] if tick <= meter.bar_ticks // 2] or [0]
    absolute = [bar * meter.bar_ticks + tick for bar, ticks in enumerate(bars) for tick in ticks]
    return sorted(set(absolute)), transformation


def _melody_candidate(
    frame: PhraseFrame,
    onsets: list[int],
    register: tuple[int, int],
    previous_pitch: int | None,
    motif: Motif | None,
    phase: float,
) -> list[LineNote]:
    language = frame.genre.melody
    rng = frame.rng
    meter = frame.meter
    scale = _scale_pitches(frame, register)
    total = frame.total_ticks
    low, high = register
    span = high - low
    notes: list[LineNote] = []
    structural_targets: dict[int, int] = {}
    # Pass 1: structural tones on metrically strong onsets and slot starts.
    last = previous_pitch if previous_pitch is not None else (low + high) // 2
    first_slot_onsets = {
        min((t for t in onsets if s.start_tick <= t < s.end_tick), default=-1) for s in frame.slots
    }
    for index, tick in enumerate(onsets):
        weight = meter.accent_weight(tick % meter.bar_ticks)
        is_last = index == len(onsets) - 1
        if weight < 0.5 and tick not in first_slot_onsets and not is_last:
            continue
        slot = frame.slot_at(tick)
        target = low + span * _contour(language.contour, tick / total, phase)
        if motif is not None and index < len(motif.intervals) and tick < meter.bar_ticks:
            target = (last + motif.intervals[index]) * 0.7 + target * 0.3
        candidates = (
            [
                pitch
                for pitch in _chord_pitches(slot.chord, register)
                if abs(pitch - last) <= language.max_leap
            ]
            or list(_chord_pitches(slot.chord, register))
            or list(scale)
        )
        if is_last and slot.chord.function.startswith("T"):
            root_pitches = [
                pitch
                for pitch in candidates
                if pitch % 12
                in {
                    slot.chord.root_pc,
                    (slot.chord.root_pc + 4) % 12,
                    (slot.chord.root_pc + 3) % 12,
                }
            ]
            candidates = root_pitches or candidates
        candidates.sort(key=lambda pitch: (abs(pitch - target) + 0.4 * abs(pitch - last), pitch))
        chosen = rng.choice(candidates[: min(3, len(candidates))])
        structural_targets[index] = chosen
        last = chosen
    # Pass 2: fill weak onsets with classified non-chord or chord tones.
    last = previous_pitch
    allowed = set(language.non_chord_tones)
    for index, tick in enumerate(onsets):
        slot = frame.slot_at(tick)
        next_tick = onsets[index + 1] if index + 1 < len(onsets) else total
        duration = max(
            60, min(next_tick, slot.end_tick if language.strategy == "riff" else next_tick) - tick
        )
        if index in structural_targets:
            pitch = structural_targets[index]
            tone = "chord"
            if (
                "suspension" in allowed
                and last is not None
                and tick == slot.start_tick
                and last % 12 not in slot.chord.structure.pitch_classes
                and any((last - step) % 12 in slot.chord.structure.pitch_classes for step in (1, 2))
                and rng.random() < 0.45
            ):
                pitch, tone = last, "suspension"
            elif (
                "appoggiatura" in allowed
                and last is not None
                and tick == slot.start_tick
                and index + 1 < len(onsets)
                and rng.random() < 0.15
            ):
                upper = [p for p in scale if p > pitch and p - pitch <= 2]
                if upper and upper[0] % 12 not in slot.chord.structure.pitch_classes:
                    pitch, tone = upper[0], "appoggiatura"
        else:
            following = next(
                (
                    structural_targets[j]
                    for j in range(index + 1, len(onsets))
                    if j in structural_targets
                ),
                None,
            )
            pitch, tone = _fill_tone(
                frame, scale, slot, last, following, tick, next_tick, allowed, register
            )
        if notes and notes[-1].tone in {"suspension", "appoggiatura"} and tone == "chord":
            # Resolve the dissonance by step downwards to a chord tone when possible.
            resolution = [
                p for p in _chord_pitches(slot.chord, register) if 1 <= notes[-1].pitch - p <= 2
            ]
            if resolution:
                pitch, tone = resolution[0], "resolution"
        # Same dynamic rule as the other lines, weighted
        # by metric accent; the lead sits slightly above harmony (0.7).
        velocity = _velocity(frame, 0.78, frame.meter.accent_weight(tick % frame.meter.bar_ticks))
        notes.append(LineNote("melody", tick, duration, pitch, velocity, tone=tone))
        last = pitch
    return _limit_repetition(frame, notes, scale, language.repetition_limit)


def _fill_tone(
    frame: PhraseFrame,
    scale: tuple[int, ...],
    slot: HarmonySlot,
    last: int | None,
    following: int | None,
    tick: int,
    next_tick: int,
    allowed: set[str],
    register: tuple[int, int],
) -> tuple[int, str]:
    rng = frame.rng
    language = frame.genre.melody
    chord_pcs = slot.chord.structure.pitch_classes
    nxt = frame.next_slot(slot)
    if last is None:
        last = following if following is not None else (register[0] + register[1]) // 2
    if (
        "anticipation" in allowed
        and nxt is not None
        and next_tick >= nxt.start_tick > tick
        and rng.random() < frame.genre.rhythm.anticipation_probability
    ):
        pitches = _chord_pitches(nxt.chord, register)
        if pitches:
            return min(pitches, key=lambda p: (abs(p - last), p)), "anticipation"
    if following is not None:
        if (
            ("chromatic_approach" in allowed or "enclosure" in allowed)
            and rng.random() < language.chromatic_approach
            and register[0] <= following - 1
        ):
            approach = following - 1 if rng.random() < 0.6 else following + 1
            if register[0] <= approach <= register[1]:
                return approach, "chromatic_approach"
        gap = following - last
        if "passing" in allowed and 2 <= abs(gap) <= 5:
            between = [p for p in scale if min(last, following) < p < max(last, following)]
            if between:
                return between[len(between) // 2], "passing"
        if "neighbor" in allowed and gap == 0:
            direction = 1 if rng.random() < 0.5 else -1
            neighbors = [p for p in scale if 0 < (p - last) * direction <= 2]
            if neighbors:
                return min(neighbors, key=lambda p: abs(p - last)), "neighbor"
    # Stepwise motion toward the next goal, otherwise a nearby chord tone.
    if rng.random() < language.step_preference:
        direction = 1 if following is None or following >= last else -1
        steps = [p for p in scale if 0 < (p - last) * direction <= 2]
        if steps:
            pitch = min(steps, key=lambda p: abs(p - last))
            return pitch, "chord" if pitch % 12 in chord_pcs else "passing"
    options = [
        p for p in _chord_pitches(slot.chord, register) if abs(p - last) <= language.max_leap
    ]
    if options:
        return rng.choice(sorted(options, key=lambda p: abs(p - last))[:3]), "chord"
    return min(scale, key=lambda p: abs(p - last)), "scale_step"


def _limit_repetition(
    frame: PhraseFrame, notes: list[LineNote], scale: tuple[int, ...], limit: int
) -> list[LineNote]:
    """Break involuntary same-pitch runs beyond the genre's idiomatic limit."""
    result: list[LineNote] = []
    run = 0
    for note in notes:
        if result and note.pitch == result[-1].pitch:
            run += 1
        else:
            run = 1
        if run > limit:
            alternatives = [p for p in scale if 0 < abs(p - note.pitch) <= 2]
            if alternatives:
                note = replace(note, pitch=alternatives[0], tone="neighbor")
                frame.count("melody_repetition_breaks")
                run = 1
        result.append(note)
    return result


def _score_melody(frame: PhraseFrame, notes: list[LineNote], motif: Motif | None) -> tuple:
    language = frame.genre.melody
    meter = frame.meter
    if not notes:
        return (("coerência_harmônica", 0.0),)
    strong = [n for n in notes if meter.accent_weight(n.tick % meter.bar_ticks) >= 0.5]
    chord_fit = sum(
        n.pitch % 12 in frame.slot_at(n.tick).chord.structure.pitch_classes
        or n.tone == "suspension"
        for n in strong
    ) / max(1, len(strong))
    moves = [b.pitch - a.pitch for a, b in zip(notes, notes[1:])]
    steps = sum(abs(m) <= 2 for m in moves) / max(1, len(moves))
    step_fit = 1.0 - abs(steps - language.step_preference)
    recoveries = 0
    leaps = 0
    for first, second in zip(moves, moves[1:]):
        if abs(first) > 4:
            leaps += 1
            recoveries += first * second < 0
    recovery = recoveries / leaps if leaps else 1.0
    peak = max(n.pitch for n in notes)
    climax_count = sum(n.pitch == peak for n in notes)
    climax = 1.0 / climax_count if language.contour != "riff" else 0.8
    longest_run = 1
    run = 1
    for a, b in zip(notes, notes[1:]):
        run = run + 1 if a.pitch == b.pitch else 1
        longest_run = max(longest_run, run)
    repetition = 1.0 if longest_run <= language.repetition_limit else 0.4
    identity = 0.5
    if motif is not None and len(moves) >= 2:
        sample = moves[: len(motif.intervals)]
        identity = 1.0 - min(1.0, sum(abs(a - b) for a, b in zip(sample, motif.intervals)) / 24)
    return (
        ("coerência_harmônica", chord_fit),
        ("continuidade_musical", 0.5 * step_fit + 0.5 * recovery),
        ("identidade_motívica", identity),
        ("desenvolvimento", climax),
        ("variedade", repetition),
    )


def compose_melody(
    frame: PhraseFrame,
    spec: RoleSpec,
    previous_pitch: int | None,
    previous_motif: Motif | None,
    *,
    candidates: int = 4,
    themes: tuple = (),
) -> tuple[list[LineNote], Motif, dict[str, object]]:
    if themes:
        # A structural plan states a theme: its cell drives the motif identity.
        previous_motif = themes[0].motif
    onsets, inherited = melody_rhythm(frame, previous_motif)
    motif_for_pitches = previous_motif if inherited != "new" else None
    transformation = "new"
    if motif_for_pitches is not None:
        transformation = frame.rng.choice(("repeat", "transpose", "inversion", "retrograde"))
        intervals = motif_for_pitches.intervals
        if transformation == "inversion":
            intervals = tuple(-value for value in intervals)
        elif transformation == "retrograde":
            intervals = tuple(-value for value in reversed(intervals))
        motif_for_pitches = Motif(motif_for_pitches.onsets, intervals, transformation)
    register = spec.register
    evaluated = []
    melodies = {}
    for index in range(candidates):
        phase = frame.rng.random()
        notes = _melody_candidate(frame, onsets, register, previous_pitch, motif_for_pitches, phase)
        components = _score_melody(frame, notes, motif_for_pitches)
        evaluation = evaluate_candidate(f"melody-{index}", components)
        evaluated.append(evaluation)
        melodies[evaluation.candidate] = notes
    chosen = select_ranked(tuple(evaluated), frame.rng)
    notes = melodies[chosen.candidate]
    theme_info: list[dict[str, object]] = []
    for placement in themes:
        notes, info = place_theme(frame, notes, placement, register, previous_pitch)
        theme_info.append(info)
    if themes:
        transformation = themes[0].motif.transformation
    first_bar = [n for n in notes if n.tick < frame.meter.bar_ticks]
    motif = Motif(
        tuple(n.tick for n in first_bar),
        tuple(b.pitch - a.pitch for a, b in zip(first_bar, first_bar[1:])),
        transformation,
    )
    for note in notes:
        frame.count(f"melody_tone_{note.tone}")
    return (
        notes,
        motif,
        {
            "candidates": len(evaluated),
            "score": round(chosen.score, 4),
            "motif_transformation": transformation,
            "components": dict(chosen.components),
            "themes": theme_info,
        },
    )


def place_theme(
    frame: PhraseFrame,
    notes: list[LineNote],
    placement,
    register: tuple[int, int],
    previous_pitch: int | None,
    role: str = "melody",
) -> tuple[list[LineNote], dict[str, object]]:
    """Replace one bar of ``notes`` with a literal statement of a thematic cell.

    Pitches follow the cell's intervals from an anchor chord tone; diatonic cells
    are snapped to the current scale (chromatic cells keep exact intervals). The
    whole statement is moved by octaves to fit the register, never reshaped.
    """
    meter = frame.meter
    bar = placement.bar
    motif = placement.motif
    start = bar * meter.bar_ticks
    end = start + meter.bar_ticks
    if bar >= frame.measures or not motif.onsets:
        return notes, {"label": placement.label, "bar": bar, "placed": False}
    onsets = [tick for tick in motif.onsets if 0 <= tick < meter.bar_ticks]
    slot = frame.slot_at(start)
    before = [n for n in notes if n.tick < start]
    reference = (
        before[-1].pitch
        if before
        else previous_pitch
        if previous_pitch is not None
        else (register[0] + register[1]) // 2
    )
    anchor = place(slot.chord.root_pc, register, reference)
    options = _chord_pitches(slot.chord, register)
    if options:
        anchor = min(options, key=lambda pitch: (abs(pitch - reference), pitch))
    scale_pcs = set(frame.scale_pcs())
    continues = getattr(placement, "continue_line", False) and (before or previous_pitch)
    if continues:
        # Period tail: start by step from the previous note, not from a chord root.
        first = motif.intervals[0] if motif.intervals else 0
        step = 1 if first >= 0 else -1
        scale_line = _scale_pitches(frame, (register[0] - 12, register[1] + 12))
        nearest = min(scale_line, key=lambda pitch: (abs(pitch - reference), pitch))
        index = scale_line.index(nearest)
        anchor = scale_line[max(0, min(len(scale_line) - 1, index + step))]
    degree_shift = getattr(placement, "degree_shift", 0)
    if degree_shift:
        scale = _scale_pitches(frame, (register[0] - 12, register[1] + 12))
        nearest = min(range(len(scale)), key=lambda i: abs(scale[i] - anchor))
        anchor = scale[max(0, min(len(scale) - 1, nearest + degree_shift))]
    anchor += getattr(placement, "semitone_shift", 0) + 12 * getattr(placement, "octave_shift", 0)
    pitches = [anchor]
    for interval in motif.intervals[: max(0, len(onsets) - 1)]:
        candidate = pitches[-1] + interval
        chromatic = placement.chromatic or getattr(placement, "semitone_shift", 0)
        if not chromatic and candidate % 12 not in scale_pcs:
            direction = 1 if interval >= 0 else -1
            for shift in (direction, -direction):
                if (candidate + shift) % 12 in scale_pcs:
                    candidate += shift
                    break
        pitches.append(candidate)
    ending = getattr(placement, "ending", "free")
    if ending != "free" and len(pitches) >= 2:
        ordered_scale = frame.scale_pcs()
        targets = (
            {ordered_scale[0]}
            if ending == "close"
            else {ordered_scale[1], ordered_scale[4]}
            if len(ordered_scale) >= 5
            else set()
        )
        if targets:
            last = pitches[-1]
            goal = min(
                (p for p in range(last - 7, last + 8) if p % 12 in targets),
                key=lambda p: (abs(p - last), p),
            )
            pitches[-1] = goal
            frame.count(f"period_{ending}_endings")
    slack = 7 if getattr(placement, "octave_shift", 0) else 2
    while max(pitches) > register[1] + slack:
        pitches = [p - 12 for p in pitches]
    while min(pitches) < register[0] - slack:
        pitches = [p + 12 for p in pitches]
    placed: list[LineNote] = []
    for index, (tick, pitch) in enumerate(zip(onsets, pitches)):
        following = onsets[index + 1] if index + 1 < len(onsets) else meter.bar_ticks
        placed.append(
            LineNote(
                role,
                start + tick,
                max(60, following - tick - 10),
                pitch,
                (
                    notes[0].velocity
                    if notes and role != "melody"
                    # Same regression as in _melody_candidate: melody theme
                    # statements were placed at velocity 0. Statements sit a
                    # little above the free melody so the theme is audible.
                    else _velocity(frame, 0.82, meter.accent_weight(tick % meter.bar_ticks))
                ),
                "legato" if role != "melody" else "normal",
                tone=f"theme_{placement.label}",
            )
        )
    kept = [n for n in notes if not start <= n.tick < end]
    result = sorted(kept + placed, key=lambda n: n.tick)
    # Keep the previous bar from sustaining across the statement.
    trimmed = []
    for note in result:
        if note.tick < start < note.end:
            note = replace(note, duration=max(30, start - note.tick))
        trimmed.append(note)
    frame.count("theme_statements")
    realized = Motif(
        tuple(n.tick - start for n in placed),
        tuple(b.pitch - a.pitch for a, b in zip(placed, placed[1:])),
        motif.transformation,
    )
    return trimmed, {
        "label": placement.label,
        "bar": bar,
        "placed": True,
        "transformation": motif.transformation,
        "realized": realized,
    }


# --------------------------------------------------------------------------- voicings


def voice_chord(
    chord: ChordChoice,
    register: tuple[int, int],
    style: str,
    previous: tuple[int, ...],
    voices: int = 4,
) -> tuple[int, ...]:
    tones = [tone.semitones for tone in chord.structure.tones]
    root = chord.root_pc
    low, high = register
    centre = sum(previous) / len(previous) if previous else (low + high) / 2
    if style == "power":
        base = place(root, (low, low + 12), low + 4)
        return tuple(p for p in (base, base + 7, base + 12) if p <= 127)
    if style == "shell":
        thirds = [s for s in tones if s % 12 in {3, 4}]
        sevenths = [s for s in tones if s % 12 in {9, 10, 11}]
        upper = [s for s in tones if s >= 13]
        pcs = [(root + s) % 12 for s in (thirds[:1] + sevenths[:1] + upper[:1])] or [root]
    elif style == "quartal":
        start = (root + (tones[1] if len(tones) > 1 else 0)) % 12
        pcs = [(start + 5 * index) % 12 for index in range(3)]
    elif style == "open":
        bass = place(root, (low, low + 12), low + 3)
        others = [(root + s) % 12 for s in tones[1:]][: voices - 1]
        result = [bass]
        cursor = bass + 7
        for pc in others:
            pitch = place(pc, (cursor, min(127, cursor + 12)), cursor + 4)
            result.append(pitch)
            cursor = pitch + 3
        return tuple(sorted(p for p in result if low <= p <= high + 7))
    else:  # close
        pcs = [(root + s) % 12 for s in tones]
        if len(pcs) > voices:
            # Keep guide tones and colour, omit the fifth first (a conventional omission).
            fifth = (root + 7) % 12
            pcs = [pc for pc in pcs if pc != fifth][:voices] if fifth in pcs else pcs[:voices]
    result: list[int] = []
    for pc in pcs:
        pitch = place(pc, register, centre)
        while pitch in result and pitch + 12 <= high:
            pitch += 12
        result.append(pitch)
    return tuple(sorted(set(result)))


# --------------------------------------------------------------------------- accompaniment


def compose_harmony(frame: PhraseFrame, spec: RoleSpec, melody: list[LineNote]) -> list[LineNote]:
    strategy = spec.strategy
    meter = frame.meter
    notes: list[LineNote] = []
    previous: tuple[int, ...] = ()
    density = frame.dim("rhythmic_density") * spec.density
    melody_onsets = {n.tick for n in melody}
    for slot in frame.slots:
        chord = slot.chord
        start, end = slot.start_tick, slot.end_tick
        if strategy in {"soft_keys", "sustain", "section"}:
            style = "open" if strategy == "section" else "close"
            voicing = voice_chord(chord, spec.register, style, previous)
            onset = start
            if (
                strategy == "soft_keys"
                and start > 0
                and frame.rng.random() < frame.genre.rhythm.anticipation_probability * 0.6
            ):
                onset = max(0, start - meter.unit_ticks // 2)
                frame.count("harmony_anticipations")
            articulation = "strum" if strategy == "soft_keys" else "sustain"
            if strategy == "section" and frame.dim("energy") >= 0.72:
                articulation = "tremolo"
            elif (
                strategy == "section"
                and frame.dim("energy") <= 0.3
                and frame.dim("rhythmic_density") >= 0.35
            ):
                articulation = "pizzicato"
            if articulation == "pizzicato":
                for beat in range(
                    start, end, meter.unit_ticks if meter.denominator == 4 else meter.unit_ticks * 3
                ):
                    for pitch in voicing[:3]:
                        notes.append(
                            LineNote(
                                spec.role,
                                beat,
                                200,
                                pitch,
                                _velocity(frame, 0.7, meter.accent_weight(beat % meter.bar_ticks)),
                                "pizzicato",
                                "pizz",
                            )
                        )
            else:
                for pitch in voicing:
                    notes.append(
                        LineNote(
                            spec.role,
                            onset,
                            end - onset,
                            pitch,
                            _velocity(frame, 0.62, 0.6),
                            articulation,
                            "voicing",
                        )
                    )
            if strategy == "soft_keys" and density >= 0.55 and slot.duration_ticks >= 1920:
                mid = start + slot.duration_ticks // 2
                for pitch in voicing[1:]:
                    notes.append(
                        LineNote(
                            spec.role,
                            frame.swung(mid + meter.unit_ticks // 2),
                            meter.unit_ticks,
                            pitch,
                            _velocity(frame, 0.5, 0.3),
                            "staccato",
                            "comp",
                        )
                    )
            previous = voicing
        elif strategy == "comping":
            voicing = voice_chord(
                chord, spec.register, "shell" if frame.rng.random() < 0.6 else "close", previous, 4
            )
            grid = meter.unit_ticks // 2
            positions = [t for t in range(start, end, grid)]
            hits = max(
                1, round(1 + 2 * density * slot.duration_ticks / 3840 + frame.dim("syncopation"))
            )
            scored = sorted(
                positions,
                key=lambda t: (
                    (t in melody_onsets) * 2
                    + meter.accent_weight(t % meter.bar_ticks) * (1 - frame.dim("syncopation"))
                    - (t % meter.unit_ticks != 0) * 0.6
                    + frame.rng.random() * 0.5
                ),
            )
            for tick in sorted(scored[:hits]):
                long = frame.rng.random() < 0.35
                for pitch in voicing:
                    notes.append(
                        LineNote(
                            spec.role,
                            frame.swung(tick),
                            grid * (3 if long else 1),
                            pitch,
                            _velocity(frame, 0.6, 0.5),
                            "tenuto" if long else "staccato",
                            "comp",
                        )
                    )
            frame.count("comping_hits", hits)
            previous = voicing
        elif strategy in {"power", "palm_riff"}:
            voicing = voice_chord(chord, spec.register, "power", previous)
            step = 240 if strategy == "palm_riff" or density > 0.7 else 480
            groups = [
                g + bar * meter.bar_ticks
                for bar in range(frame.measures)
                for g in meter.group_starts
            ]
            for tick in range(start, end, step):
                accent = tick in groups or tick == start
                if strategy == "palm_riff" and not accent:
                    if frame.rng.random() < 0.15 + 0.6 * (1 - density):
                        continue
                    notes.append(
                        LineNote(
                            spec.role,
                            tick,
                            step - 20,
                            voicing[0],
                            _velocity(frame, 0.7, 0.4),
                            "palm_mute",
                            "chug",
                        )
                    )
                    frame.count("palm_mute_chugs")
                    continue
                if strategy == "power" and not accent and frame.rng.random() < 0.35 * (1 - density):
                    continue
                for pitch in voicing:
                    notes.append(
                        LineNote(
                            spec.role,
                            tick,
                            step * (2 if accent else 1) - 20,
                            pitch,
                            _velocity(frame, 0.85, 1.0 if accent else 0.3),
                            "marcato" if accent else "staccato",
                            "power",
                        )
                    )
            previous = voicing
        elif strategy == "stabs":
            voicing = voice_chord(chord, spec.register, "close", previous, 3)
            for tick in range(start + meter.unit_ticks // 2, end, meter.unit_ticks):
                if frame.rng.random() < 0.25 * (1 - density):
                    continue
                for pitch in voicing:
                    notes.append(
                        LineNote(
                            spec.role,
                            tick,
                            180,
                            pitch,
                            _velocity(frame, 0.6, 0.3),
                            "staccato",
                            "stab",
                        )
                    )
            previous = voicing
        elif strategy == "alberti":
            voicing = voice_chord(chord, spec.register, "close", previous, 3)
            if len(voicing) >= 3:
                order = (voicing[0], voicing[2], voicing[1], voicing[2])
            else:
                order = tuple(voicing) * 2
            grid = (
                240
                if density >= 0.6 and meter.denominator == 4
                else meter.unit_ticks // 2
                if meter.denominator == 4
                else meter.unit_ticks
            )
            for index, tick in enumerate(range(start, end, grid)):
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        grid,
                        order[index % len(order)],
                        _velocity(frame, 0.48, meter.accent_weight(tick % meter.bar_ticks)),
                        "legato",
                        "alberti",
                    )
                )
            previous = voicing
    return notes


def compose_pad(frame: PhraseFrame, spec: RoleSpec) -> list[LineNote]:
    notes: list[LineNote] = []
    previous: tuple[int, ...] = ()
    index = 0
    slots = frame.slots
    while index < len(slots):
        slot = slots[index]
        end = slot.end_tick
        while index + 1 < len(slots) and slots[index + 1].chord.symbol == slot.chord.symbol:
            index += 1
            end = slots[index].end_tick
        voicing = voice_chord(
            slot.chord,
            spec.register,
            "open" if frame.dim("texture_density") > 0.4 else "quartal",
            previous,
            3,
        )
        for pitch in voicing:
            notes.append(
                LineNote(
                    spec.role,
                    slot.start_tick,
                    end - slot.start_tick,
                    pitch,
                    _velocity(frame, 0.45, 0.4, 6),
                    "sustain",
                    "pad",
                )
            )
        previous = voicing
        index += 1
    return notes


# --------------------------------------------------------------------------- bass


def compose_bass(
    frame: PhraseFrame, spec: RoleSpec, kicks: tuple[int, ...], previous_pitch: int | None
) -> list[LineNote]:
    strategy = spec.strategy
    meter = frame.meter
    register = spec.register
    notes: list[LineNote] = []
    last = previous_pitch if previous_pitch is not None else (register[0] + register[1]) // 2 - 6
    density = frame.dim("rhythmic_density") * spec.density
    scale = _scale_pitches(frame, register)
    for slot in frame.slots:
        chord = slot.chord
        start, end = slot.start_tick, slot.end_tick
        nxt = frame.next_slot(slot)
        root = place(chord.bass_pc, register, last)
        if strategy == "walking":
            beats = list(range(start, end, meter.unit_ticks))
            target = place(nxt.chord.bass_pc, register, root) if nxt else root
            line = [root]
            for position in range(1, len(beats)):
                remaining = len(beats) - position
                if remaining == 1 and nxt is not None:
                    approach = target - 1 if frame.rng.random() < 0.55 else target + 1
                    if (target - approach) and register[0] <= approach <= register[1]:
                        line.append(approach)
                        frame.count("bass_chromatic_approaches")
                        continue
                direction = 1 if target >= line[-1] else -1
                options = [
                    p
                    for p in _chord_pitches(chord, register) + scale
                    if 0 < (p - line[-1]) * direction <= 4
                ]
                line.append(
                    min(options, key=lambda p: abs(p - line[-1]))
                    if options
                    else line[-1] + direction * 2
                )
            for tick, pitch in zip(beats, line):
                pitch = max(register[0], min(register[1], pitch))
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        meter.unit_ticks - 30,
                        pitch,
                        _velocity(frame, 0.72, meter.accent_weight(tick % meter.bar_ticks), 8),
                        "legato",
                        "walking",
                    )
                )
            last = line[-1]
        elif strategy in {"economical", "functional", "orchestral_low"}:
            length = slot.duration_ticks
            first = length if density < 0.35 else length // 2
            pitch = root
            if strategy == "functional" and frame.rng.random() < 0.3:
                third = [
                    p for p in _chord_pitches(chord, register) if (p - chord.root_pc) % 12 in {3, 4}
                ]
                if third and abs(third[0] - last) < abs(root - last):
                    pitch = min(third, key=lambda p: abs(p - last))
                    frame.count("bass_inversions")
            notes.append(
                LineNote(
                    spec.role,
                    start,
                    first - 20,
                    pitch,
                    _velocity(frame, 0.75, 1.0, 6),
                    "legato",
                    strategy,
                )
            )
            if first < length:
                second_pc = (chord.root_pc + 7) % 12 if frame.rng.random() < 0.6 else chord.bass_pc
                second = place(second_pc, register, pitch)
                if strategy == "functional" and nxt is not None:
                    goal = place(nxt.chord.bass_pc, register, pitch)
                    steps = [p for p in scale if min(pitch, goal) < p < max(pitch, goal)]
                    if steps:
                        second = steps[len(steps) // 2]
                        frame.count("bass_passing_tones")
                tick = start + first
                if strategy == "economical" and frame.rng.random() < 0.4:
                    tick = frame.swung(tick + meter.unit_ticks // 2)
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        end - tick - 20,
                        second,
                        _velocity(frame, 0.65, 0.5, 6),
                        "legato",
                        strategy,
                    )
                )
                pitch = second
            if (
                strategy == "economical"
                and nxt is not None
                and frame.rng.random() < frame.genre.rhythm.anticipation_probability
            ):
                tick = end - meter.unit_ticks // 2
                if tick > notes[-1].tick:
                    notes[-1] = replace(notes[-1], duration=max(60, tick - notes[-1].tick - 10))
                    notes.append(
                        LineNote(
                            spec.role,
                            tick,
                            meter.unit_ticks // 2,
                            place(nxt.chord.bass_pc, register, pitch),
                            _velocity(frame, 0.6, 0.3, 6),
                            "staccato",
                            "push",
                        )
                    )
                    frame.count("bass_anticipations")
            last = pitch
        elif strategy == "pedal":
            notes.append(
                LineNote(
                    spec.role,
                    start,
                    slot.duration_ticks - 10,
                    place(chord.bass_pc, register, last),
                    _velocity(frame, 0.5, 0.6, 4),
                    "sustain",
                    "pedal",
                )
            )
            frame.count("pedal_bars")
        elif strategy == "riff_lock":
            hits = [k for k in kicks if start <= k < end] or [start]
            for index, tick in enumerate(hits):
                following = hits[index + 1] if index + 1 < len(hits) else end
                pitch = (
                    root
                    if index == 0 or frame.rng.random() < 0.7
                    else root + 12
                    if root + 12 <= register[1]
                    else root + 7
                )
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        max(80, following - tick - 30),
                        pitch,
                        _velocity(frame, 0.85, meter.accent_weight(tick % meter.bar_ticks), 8),
                        "staccato",
                        "riff_lock",
                    )
                )
            frame.count("bass_kick_locks", len(hits))
            last = root
        elif strategy == "synth_ostinato":
            grid = 240 if density >= 0.6 else 480
            pattern = (0, 0, 12, 0) if frame.rng.random() < 0.5 else (0, 12, 7, 12)
            for index, tick in enumerate(range(start, end, grid)):
                offbeat = (tick % meter.unit_ticks) != 0
                if grid == 480 and not offbeat and frame.dim("syncopation") > 0.5:
                    continue
                pitch = root + pattern[index % len(pattern)]
                if pitch > register[1]:
                    pitch -= 12
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        grid - 40,
                        pitch,
                        _velocity(frame, 0.78, 0.6, 6),
                        "staccato",
                        "ostinato",
                    )
                )
            last = root
    return notes


# --------------------------------------------------------------------------- counterlines


def compose_imitation(
    frame: PhraseFrame,
    spec: RoleSpec,
    melody: list[LineNote],
    *,
    delay_bars: int = 1,
    interval: int = -12,
) -> list[LineNote]:
    """Imitative entry: the counterline answers the melody a bar later.

    Each imitated pitch is shifted by ``interval`` (default an octave below),
    snapped to the scale, kept in register, and rejected when it would create a
    parallel fifth/octave or a unison collision with the sounding melody.
    Only bounded imitation is claimed; this is not a canon or fugue generator.
    """
    meter = frame.meter
    delay = max(1, delay_bars) * meter.bar_ticks
    register = spec.register
    scale_pcs = set(frame.scale_pcs())
    notes: list[LineNote] = []
    previous: tuple[int, int] | None = None  # (melody pitch, counter pitch)
    by_time = sorted(melody, key=lambda n: n.tick)
    for source in by_time:
        tick = source.tick + delay
        if tick >= frame.total_ticks:
            break
        pitch = source.pitch + interval
        if pitch % 12 not in scale_pcs:
            pitch += -1 if (pitch - 1) % 12 in scale_pcs else 1
        while pitch > register[1]:
            pitch -= 12
        while pitch < register[0]:
            pitch += 12
        sounding = [n for n in by_time if n.tick <= tick < n.end]
        melody_pitch = sounding[-1].pitch if sounding else None
        if melody_pitch is not None:
            if pitch == melody_pitch:
                frame.count("imitation_unison_skipped")
                continue
            if previous is not None:
                motion = motion_type(previous[0], previous[1], melody_pitch, pitch)
                if motion == MotionType.PARALLEL and abs(melody_pitch - pitch) % 12 in {0, 7}:
                    frame.count("imitation_parallel_rejected")
                    continue
                frame.count(f"counter_motion_{motion.value}")
            previous = (melody_pitch, pitch)
        duration = min(source.duration, frame.total_ticks - tick)
        notes.append(
            LineNote(
                spec.role,
                tick,
                max(60, duration),
                pitch,
                _velocity(frame, 0.5, 0.45),
                "legato",
                "imitation",
            )
        )
    frame.count("imitation_notes", len(notes))
    return notes


CANON_MAX_STRONG_DISSONANCE = 1 / 3


def compose_canon(
    frame: PhraseFrame,
    spec: RoleSpec,
    melody: list[LineNote],
    *,
    delay_bars: int = 1,
    degrees: int = -7,
) -> tuple[list[LineNote], dict[str, float]]:
    """Strict canon: every melody note, same rhythm, delayed.

    Each pitch is moved ``degrees`` scale steps (diatonic transposition, so the
    answer stays in the key and keeps the melodic shape); no note is skipped or
    altered, which is what distinguishes it from ``compose_imitation``. The
    strong-beat dissonance ratio against the sounding melody is measured and
    returned; the caller falls back to bounded imitation above
    ``CANON_MAX_STRONG_DISSONANCE`` instead of claiming a canon that clashes.
    Fugue and invertible counterpoint are not generated.
    """
    meter = frame.meter
    delay = max(1, delay_bars) * meter.bar_ticks
    scale = _scale_pitches(frame, (0, 127))
    by_time = sorted(melody, key=lambda n: n.tick)
    notes: list[LineNote] = []
    for source in by_time:
        tick = source.tick + delay
        if tick >= frame.total_ticks:
            break
        nearest = min(range(len(scale)), key=lambda i: abs(scale[i] - source.pitch))
        target = nearest + degrees
        if not 0 <= target < len(scale):
            return [], {"strong": 0, "dissonant": 0, "ratio": 1.0}
        pitch = scale[target]
        duration = min(source.duration, frame.total_ticks - tick)
        notes.append(
            LineNote(
                spec.role,
                tick,
                max(60, duration),
                pitch,
                _velocity(frame, 0.5, 0.45),
                "legato",
                "canon",
            )
        )
    # Whole-canon octave placement keeps the shape (never per-note folding).
    if notes:
        low, high = spec.register
        while max(n.pitch for n in notes) > high + 2:
            notes = [replace(n, pitch=n.pitch - 12) for n in notes]
        while min(n.pitch for n in notes) < low - 2:
            notes = [replace(n, pitch=n.pitch + 12) for n in notes]
    strong = dissonant = 0
    for note in notes:
        if meter.accent_weight(note.tick % meter.bar_ticks) < 0.72:
            continue
        sounding = [n for n in by_time if n.tick <= note.tick < n.end]
        if not sounding:
            continue
        strong += 1
        if abs(sounding[-1].pitch - note.pitch) % 12 in {1, 2, 6, 10, 11}:
            dissonant += 1
    ratio = dissonant / strong if strong else 0.0
    return notes, {"strong": strong, "dissonant": dissonant, "ratio": round(ratio, 3)}


def compose_counter(frame: PhraseFrame, spec: RoleSpec, melody: list[LineNote]) -> list[LineNote]:
    strategy = spec.strategy
    meter = frame.meter
    register = spec.register
    notes: list[LineNote] = []
    if strategy == "response":
        busy = sorted((n.tick, n.end) for n in melody)
        gaps = []
        cursor = 0
        for begin, finish in busy:
            if begin - cursor >= meter.unit_ticks:
                gaps.append((cursor, begin))
            cursor = max(cursor, finish)
        if frame.total_ticks - cursor >= meter.unit_ticks:
            gaps.append((cursor, frame.total_ticks))
        last_melody = melody[0].pitch if melody else (register[0] + register[1]) // 2
        for begin, finish in gaps:
            fragment = [n for n in melody if n.tick < begin][-3:]
            intervals = [b.pitch - a.pitch for a, b in zip(fragment, fragment[1:])] or [2, -1]
            pitch = place(frame.slot_at(begin).chord.root_pc, register, last_melody - 7)
            step = max(meter.unit_ticks // 2, min(meter.unit_ticks, (finish - begin) // 3))
            for index, tick in enumerate(range(begin, finish - step // 2, step)):
                if index >= 4:
                    break
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        step - 20,
                        max(register[0], min(register[1], pitch)),
                        _velocity(frame, 0.5, 0.4),
                        "legato",
                        "response",
                    )
                )
                pitch -= intervals[index % len(intervals)]  # inverted answer
            frame.count("counter_responses")
        return notes
    # contrary / guide_tones: slower independent line judged against the melody.
    previous_counter: int | None = None
    previous_melody: int | None = None
    melody_by_time = sorted(melody, key=lambda n: n.tick)
    for slot in frame.slots:
        rate = (
            slot.duration_ticks
            if strategy == "guide_tones" or frame.dim("melodic_activity") < 0.4
            else max(meter.unit_ticks, slot.duration_ticks // 2)
        )
        for tick in range(slot.start_tick, slot.end_tick, rate):
            sounding = [n for n in melody_by_time if n.tick <= tick < n.end]
            melody_pitch = sounding[-1].pitch if sounding else None
            pcs = slot.chord.structure.pitch_classes
            if strategy == "guide_tones":
                guide = [(slot.chord.root_pc + s) % 12 for s in (3, 4, 10, 11)]
                pcs = frozenset(pc for pc in guide if pc in pcs) or pcs
            options = [p for p in range(register[0], register[1] + 1) if p % 12 in pcs]
            if melody_pitch is not None:
                options = [p for p in options if p < melody_pitch - 2] or options
            if not options:
                continue

            def cost(pitch: int) -> float:
                value = 0.0
                if previous_counter is not None:
                    value += abs(pitch - previous_counter) * 0.25
                if (
                    melody_pitch is not None
                    and previous_melody is not None
                    and previous_counter is not None
                ):
                    motion = motion_type(previous_melody, previous_counter, melody_pitch, pitch)
                    value += {
                        MotionType.CONTRARY: 0.0,
                        MotionType.OBLIQUE: 0.6,
                        MotionType.SIMILAR: 1.6,
                        MotionType.PARALLEL: 3.0,
                    }.get(motion, 1.0)
                    interval = abs(melody_pitch - pitch) % 12
                    if motion == MotionType.PARALLEL and interval in {0, 7}:
                        value += 6.0
                if melody_pitch is not None:
                    interval = abs(melody_pitch - pitch) % 12
                    value += 0.0 if interval in {3, 4, 8, 9} else 0.8
                return value + frame.rng.random() * 0.3

            pitch = min(options, key=cost)
            if (
                melody_pitch is not None
                and previous_melody is not None
                and previous_counter is not None
            ):
                motion = motion_type(previous_melody, previous_counter, melody_pitch, pitch)
                frame.count(f"counter_motion_{motion.value}")
            notes.append(
                LineNote(
                    spec.role,
                    tick,
                    rate - 30,
                    pitch,
                    _velocity(frame, 0.52, 0.5),
                    "legato",
                    strategy,
                )
            )
            previous_counter = pitch
            previous_melody = melody_pitch if melody_pitch is not None else previous_melody
    return notes


# --------------------------------------------------------------------------- arpeggios / accents


def compose_arpeggio(frame: PhraseFrame, spec: RoleSpec) -> list[LineNote]:
    strategy = spec.strategy
    notes: list[LineNote] = []
    density = frame.dim("rhythmic_density") * spec.density
    for slot in frame.slots:
        tones = _chord_pitches(slot.chord, spec.register)
        if not tones:
            continue
        if strategy == "arp_up":
            grid = 240 if density >= 0.45 else 480
            pattern = list(tones[:6])
            if frame.rng.random() < 0.5:
                pattern = pattern + pattern[-2:0:-1]
            cell = 3 if frame.polyrhythm == (3, 2) else len(pattern)
            for index, tick in enumerate(range(slot.start_tick, slot.end_tick, grid)):
                pitch = pattern[(index % cell) % len(pattern)]
                accent = index % cell == 0
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        grid - 30,
                        pitch,
                        _velocity(frame, 0.55, 0.8 if accent else 0.2, 10),
                        "staccato",
                        "arp",
                    )
                )
            if cell == 3:
                frame.count("hemiola_cells")
        elif strategy == "shimmer":
            if frame.polyrhythm is not None:
                count = frame.polyrhythm[0]
                stream, _ = polyrhythm(
                    count, frame.polyrhythm[1], slot.duration_ticks, slot.start_tick
                )
                tag = "poly_%d:%d" % frame.polyrhythm
                frame.count("polyrhythm_cells")
            else:
                stream = tuple(range(slot.start_tick, slot.end_tick, frame.meter.unit_ticks * 2))
                count, tag = len(stream), "shimmer"
            for index, tick in enumerate(stream):
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        slot.duration_ticks // max(1, count),
                        tones[(index * 2) % len(tones)],
                        _velocity(frame, 0.35, 0.3, 4),
                        "legato",
                        tag,
                    )
                )
        elif strategy == "harp":
            sweep = list(tones[: min(8, len(tones))])
            for index, pitch in enumerate(sweep):
                notes.append(
                    LineNote(
                        spec.role,
                        slot.start_tick + index * 120,
                        min(slot.duration_ticks - index * 120 - 20, 2 * TICKS_PER_QUARTER),
                        pitch,
                        _velocity(frame, 0.45, 0.3, 4),
                        "glissando" if index == 0 else "legato",
                        "harp_sweep",
                    )
                )
    return notes


def compose_reinforcement(
    frame: PhraseFrame, spec: RoleSpec, melody: list[LineNote]
) -> list[LineNote]:
    """Selective brass reinforcement at the climax bar and the cadence only."""
    notes: list[LineNote] = []
    if not melody:
        return notes
    climax = max(melody, key=lambda n: (n.pitch, -n.tick))
    meter = frame.meter
    bars = {climax.tick // meter.bar_ticks, frame.measures - 1}
    for bar in sorted(bars):
        start = bar * meter.bar_ticks
        for pulse in meter.group_starts:
            tick = start + pulse
            slot = frame.slot_at(tick)
            for pitch in voice_chord(slot.chord, spec.register, "close", (), 3):
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        meter.unit_ticks - 40,
                        pitch,
                        _velocity(frame, 0.9, 1.0),
                        "marcato",
                        "reinforcement",
                    )
                )
    frame.count("reinforcement_bars", len(bars))
    return notes


def compose_timpani(frame: PhraseFrame, spec: RoleSpec) -> list[LineNote]:
    notes: list[LineNote] = []
    meter = frame.meter
    tonic = frame.key.tonic.pitch_class
    for bar in range(frame.measures):
        if bar not in {0, frame.measures - 1} and frame.dim("tension") < 0.6:
            continue
        tick = bar * meter.bar_ticks
        pitch_class = tonic if bar != frame.measures - 2 else (tonic + 7) % 12
        articulation = (
            "tremolo" if bar == frame.measures - 2 and frame.dim("energy") > 0.6 else "accent"
        )
        notes.append(
            LineNote(
                spec.role,
                tick,
                meter.unit_ticks,
                place(pitch_class, spec.register, 45),
                _velocity(frame, 0.8, 1.0),
                articulation,
                "timpani",
            )
        )
    return notes


# --------------------------------------------------------------------------- percussion

KICK, KICK_SOFT, SIDE_STICK, SNARE, CLAP = 36, 35, 37, 38, 39
CLOSED_HAT, PEDAL_HAT, OPEN_HAT, CRASH, RIDE, RIDE_BELL = 42, 44, 46, 49, 51, 53
LOW_TOM, MID_TOM, HIGH_TOM, MARACAS, CLAVES, CHINA = 41, 45, 48, 70, 75, 52


def compose_drums(frame: PhraseFrame, spec: RoleSpec) -> tuple[list[LineNote], tuple[int, ...]]:
    style = spec.strategy
    meter = frame.meter
    notes: list[LineNote] = []
    kicks: list[int] = []
    density = frame.dim("rhythmic_density")
    energy = frame.dim("energy")
    groups = meter.group_starts
    unit = meter.unit_ticks
    backbeats: tuple[int, ...]
    if meter.denominator == 4 and meter.numerator in {2, 4}:
        backbeats = tuple(index * unit for index in range(1, meter.numerator, 2))
    elif meter.numerator == 3 and meter.denominator == 4:
        backbeats = (unit * 2,) if style != "swing" else (unit, unit * 2)
    else:
        backbeats = groups[1::2] or groups[-1:]

    def hit(tick: int, pitch: int, base: float, weight: float, tone: str = "drum") -> None:
        notes.append(
            LineNote(
                spec.role, tick, 100, pitch, _velocity(frame, base, weight, 10), "normal", tone
            )
        )
        if pitch in {KICK, KICK_SOFT}:
            kicks.append(tick)

    for bar in range(frame.measures):
        start = bar * meter.bar_ticks
        last_bar = bar == frame.measures - 1
        if style == "none":
            break
        if style in {"rock", "lofi", "metal"}:
            for group in groups:
                hit(start + group, KICK, 0.85, 1.0)
            if (
                style != "metal"
                and density > 0.5
                and meter.numerator == 4
                and meter.denominator == 4
            ):
                hit(start + frame.swung(unit * 2 + unit // 2), KICK, 0.7, 0.4)
            snare = SIDE_STICK if style == "lofi" and energy < 0.35 else SNARE
            for tick in backbeats:
                hit(
                    start + tick + (frame.genre.laid_back_ticks if style == "lofi" else 0),
                    snare,
                    0.8,
                    0.9,
                )
            hat_grid = (
                240
                if (style == "metal" or density > 0.75) and meter.denominator == 4
                else meter.subdivision_ticks
            )
            hat = RIDE if style == "metal" and energy > 0.7 else CLOSED_HAT
            for tick in range(0, meter.bar_ticks, hat_grid):
                hit(start + frame.swung(tick), hat, 0.5, meter.accent_weight(tick))
            if style == "metal" and energy > 0.65:
                burst = (
                    range(0, meter.bar_ticks, 240)
                    if energy > 0.85
                    else range(groups[-1], meter.bar_ticks, 240)
                )
                for tick in burst:
                    hit(start + tick, KICK, 0.75, 0.5, "double_kick")
                frame.count("double_kick_bars")
            if style == "lofi" and frame.rng.random() < 0.3:
                hit(start + frame.swung(meter.bar_ticks - unit // 2), OPEN_HAT, 0.45, 0.2)
        elif style == "swing":
            for beat in range(0, meter.bar_ticks, unit):
                hit(start + beat, RIDE, 0.55, meter.accent_weight(beat))
                if (beat // unit) % 2 == 1 or meter.numerator == 3:
                    hit(start + frame.swung(beat + unit // 2), RIDE, 0.45, 0.2)
            for tick in backbeats:
                hit(start + tick, PEDAL_HAT, 0.45, 0.5)
            if frame.rng.random() < 0.4 + 0.4 * density:
                hit(
                    start + frame.swung(frame.rng.choice(range(unit // 2, meter.bar_ticks, unit))),
                    SNARE,
                    0.35,
                    0.1,
                    "comp",
                )
            hit(start, KICK_SOFT, 0.3, 0.3, "feather")
        elif style == "electronic":
            for pulse in meter.pulse_starts:
                hit(start + pulse, KICK, 0.9, 1.0)
            for tick in backbeats:
                hit(start + tick, CLAP, 0.75, 0.8)
            for pulse in meter.pulse_starts:
                hit(start + pulse + unit // 2, OPEN_HAT if density < 0.5 else CLOSED_HAT, 0.5, 0.3)
            if density >= 0.6:
                for tick in range(240, meter.bar_ticks, 480):
                    hit(start + tick, CLOSED_HAT, 0.35, 0.1)
            if frame.polyrhythm is not None:
                stream, _ = polyrhythm(
                    frame.polyrhythm[0], frame.polyrhythm[1], meter.bar_ticks, start
                )
                for tick in stream:
                    hit(tick, CLAVES, 0.4, 0.3, f"poly_{frame.polyrhythm[0]}:{frame.polyrhythm[1]}")
                frame.count("polyrhythm_bars")
        elif style == "ambient":
            if bar % 2 == 0:
                hit(start, KICK_SOFT, 0.35, 0.5)
            if frame.polyrhythm is not None:
                stream, _ = polyrhythm(*frame.polyrhythm, meter.bar_ticks, start)
                for tick in stream:
                    hit(tick, MARACAS, 0.25, 0.2, "poly_%d:%d" % frame.polyrhythm)
                frame.count("polyrhythm_bars")
            else:
                for pulse in meter.pulse_starts:
                    hit(start + pulse, MARACAS, 0.22, 0.2, "shaker")
        elif style == "orchestral":
            if bar == 0 or last_bar:
                hit(start, KICK_SOFT, 0.7, 1.0, "gran_cassa")
            if last_bar or (energy > 0.65 and bar == frame.measures // 2):
                hit(start, CRASH, 0.7, 1.0, "piatti")
        if style in {"rock", "metal"} and last_bar and energy > 0.4:
            fill_start = start + meter.bar_ticks - unit
            notes[:] = [
                n
                for n in notes
                if not (n.tick >= fill_start and n.pitch in {CLOSED_HAT, RIDE, SNARE})
            ]
            for index, tick in enumerate(
                range(fill_start, start + meter.bar_ticks, 240 if unit >= 480 else 120)
            ):
                hit(tick, (HIGH_TOM, MID_TOM, LOW_TOM, SNARE)[index % 4], 0.75, 0.6, "fill")
            frame.count("drum_fills")
        if style in {"rock", "metal", "electronic"} and bar == 0:
            hit(start, CRASH, 0.75, 1.0, "crash")
    return notes, tuple(sorted(set(kicks)))
