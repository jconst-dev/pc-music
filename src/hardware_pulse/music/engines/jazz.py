"""Jazz engine (reference engine).

A tune is played as a jazz performance: chart (``jazz_harmony``), composed
head (``jazz_theme``), improvised solo choruses over rule-based reharmonized
changes, trading fours, horn backgrounds, head out, tag. Rules and sources:
docs/music-research.md §Jazz and docs/music-engine.md §8 (Jazz).

Rhythm section (4/4 and 3/4 jazz waltz):

- Walking bass by beat function: beat 1 states a chord tone (root most
  often), middle beats move by chord/scale step, the last beat before a
  change approaches the next root by a half step or from its fifth; a
  two-feel at low energy. In 3/4: one-feel, alternating or walking in three
  (two-bar groups).
- Piano comping: guide-tone shells (3rd + 7th) at low complexity, rootless
  A/B voicings otherwise, chosen by smallest voice movement; Charleston,
  anticipation, sustained and sparse rhythms (3/4 adds beats 2–3), avoiding
  the melody's attacks (call and response).
- Drums: swung ride, hi-hat foot, feathered kick, varying snare comping,
  triplet fill; jazz waltz ride 1, 2-and, 3-and and variants; drum solo
  bars in trading fours.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from hardware_pulse.music.engines.contracts import EngineInfo, EngineStatus, GenreEngine
from hardware_pulse.music.engines.form import FormPlanner, FormTemplate, Section
from hardware_pulse.music.engines.melodic import Improviser, Vocabulary, chord_tone, develop_motif
from hardware_pulse.music.genres import lines as generic
from hardware_pulse.music.genres.harmony import HarmonySlot, make_choice
from hardware_pulse.music.genres.lines import (
    CRASH,
    HIGH_TOM,
    KICK_SOFT,
    LOW_TOM,
    MID_TOM,
    PEDAL_HAT,
    RIDE,
    SNARE,
    LineNote,
    Motif,
    PhraseFrame,
    place,
)
from hardware_pulse.music.genres.profiles import RoleSpec
from hardware_pulse.music.theory import KeyContext

from .jazz_harmony import DOMINANT_SPECS, JazzChart, make_chart, reharmonize_chorus, tag_ending
from .jazz_theme import HeadComposer, HeadPlan

MINOR_MODES = frozenset({"dorian", "aeolian", "natural_minor", "harmonic_minor", "melodic_minor"})

JAZZ_INFO = EngineInfo(
    style_id="jazz",
    label="Jazz",
    family="jazz",
    version="0.4.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="jazz",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter"),
    techniques=(
        "walking_bass",
        "two_feel",
        "chromatic_approach",
        "dominant_approach",
        "guide_tones",
        "rootless_voicings",
        "voice_leading_min_motion",
        "charleston_comping",
        "anticipation",
        "spang_a_lang",
        "conversational_comping",
        "triplet_fill",
        "chord_scale_improvisation",
        "target_tones",
        "enclosures_2_3_notes",
        "solo_idea_development",
        "instrument_phrasing",
        "composed_head_period_aaba_blues",
        "literal_head_out",
        "rule_based_reharmonization",
        "melody_safe_substitution",
        "guide_tone_smoothness",
        "trading_fours",
        "horn_backgrounds_and_stabs",
        "jazz_waltz_3_4",
        "director_requests_at_chorus_boundaries",
        "deferred_prepared_modulation",
        "head_solos_head_form",
    ),
    limitations=(
        "compassos especializados: 4/4 e 3/4 (jazz waltz); 5/4, 6/8 e outros usam o "
        "compositor genérico com aviso explícito (jazz_meter_unsupported)",
        "sem vassourinhas: o kit GM padrão não tem brush; usa baqueta suave",
        "o diretor longform é atendido na fronteira do coro; um pedido no meio do coro "
        "espera até o fim dele (decisão de projeto)",
    ),
)


COMP_RHYTHMS = ("charleston", "anticipate", "sustain", "sparse", "two_three")
SUPPORTED_METERS = ("4/4", "3/4")


def meter_kind(meter) -> str | None:
    """The meters this engine specializes; anything else is reported, not hidden."""
    kind = f"{meter.numerator}/{meter.denominator}"
    return kind if kind in SUPPORTED_METERS else None


def _tone(chord, degree: int) -> int | None:
    for tone in chord.structure.tones:
        if tone.degree == degree:
            return (chord.root_pc + tone.semitones) % 12
    return None


def _voicing_pcs(chord, kind: str) -> tuple[int, ...]:
    root = chord.root_pc
    third = _tone(chord, 3)
    seventh = _tone(chord, 7)
    fifth = _tone(chord, 5)
    ninth = _tone(chord, 9)
    if third is None:  # sus/power: use 4th as the guide tone
        third = _tone(chord, 4) if _tone(chord, 4) is not None else (root + 5) % 12
    if seventh is None:  # triad/6 chord: the 6th plays the 7th's role
        sixth = _tone(chord, 6)
        seventh = sixth if sixth is not None else (root + 10) % 12
    if kind == "shell":
        return (third, seventh)
    fifth = fifth if fifth is not None else (root + 7) % 12
    ninth = ninth if ninth is not None else (root + 2) % 12
    return (third, fifth, seventh, ninth) if kind == "A" else (seventh, ninth, third, fifth)


def _realize(pcs: tuple[int, ...], low: int, high: int, near: float) -> tuple[int, ...]:
    """Stack pitch classes upward (close position) starting near ``near``."""
    first = place(pcs[0], (low, high), near)
    out = [first]
    for pc in pcs[1:]:
        pitch = out[-1] + ((pc - out[-1]) % 12 or 12)
        out.append(pitch)
    while out[-1] > high and out[0] - 12 >= low:
        out = [p - 12 for p in out]
    return tuple(out)


def resolve_avoid_notes(frame, notes: list[LineNote], low: int, high: int) -> list[LineNote]:
    """Avoid notes "can be used as passing notes, but should not be sat on … do
    ensure that you resolve them" (TJPS "Avoid Notes"): an avoid note over the
    chord under it must move by step (≤ 2 semitones) to the next note, or
    anticipate the next chord; otherwise it becomes the nearest chord tone or
    available tension."""
    from hardware_pulse.music.theory.tensions import available

    ordered = sorted(notes, key=lambda n: n.tick)
    out: list[LineNote] = []
    for i, note in enumerate(ordered):
        chord = frame.slot_at(note.tick).chord
        pcs = chord.pitch_classes
        if available(note.pitch % 12, pcs, chord.root_pc):
            out.append(note)
            continue
        nxt = ordered[i + 1] if i + 1 < len(ordered) else None
        steps = nxt is not None and 0 < abs(nxt.pitch - note.pitch) <= 2
        later = frame.slot_at(note.tick + note.duration - 1).chord
        anticipates = later is not chord and available(
            note.pitch % 12, later.pitch_classes, later.root_pc
        )
        if steps or anticipates:
            out.append(note)
            continue
        options = [
            p
            for p in range(note.pitch - 2, note.pitch + 3)
            if low <= p <= high and available(p % 12, pcs, chord.root_pc)
        ]
        if options:
            pitch = min(options, key=lambda p: (abs(p - note.pitch), p))
            out.append(replace(note, pitch=pitch, tone="resolved_avoid"))
            frame.count("avoid_notes_resolved")
        else:
            out.append(note)
    return out


class _JazzRhythmSection(GenreEngine):
    """Bass, comping and drums."""

    info = JAZZ_INFO

    # ------------------------------------------------------------------- bass
    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        meter = frame.meter
        kind = meter_kind(meter)
        if kind is None:
            frame.count("jazz_meter_unsupported")  # explicit, reported fallback
            return generic.compose_bass(frame, spec, kicks, previous_pitch)
        if kind == "3/4":
            return self._bass_waltz(frame, spec, previous_pitch)
        rng = frame.rng
        low, high = spec.register
        energy = frame.dim("energy")
        two_feel = energy < 0.3 and rng.random() < 0.6
        frame.count("bass_two_feel" if two_feel else "bass_walking")
        last = previous_pitch if previous_pitch is not None else low + 10
        scale = frame.scale_pcs()
        notes: list[LineNote] = []
        beat = meter.unit_ticks
        for slot in frame.slots:
            chord = slot.chord
            nxt = frame.next_slot(slot)
            chord_pcs = sorted(chord.pitch_classes)
            start_pc = chord.bass_pc if rng.random() < 0.8 else (_tone(chord, 3) or chord.bass_pc)
            first = place(start_pc, (low, high), last)
            target = place(nxt.chord.bass_pc, (low, high), first) if nxt else None
            onsets = list(range(slot.start_tick, slot.end_tick, beat * (2 if two_feel else 1)))
            line = [first]
            for index in range(1, len(onsets)):
                remaining = len(onsets) - index
                current = line[-1]
                if remaining == 1 and target is not None:
                    kind = rng.choices(("below", "above", "fifth"), weights=(0.45, 0.3, 0.25))[0]
                    if kind == "fifth":
                        pitch = place((target + 7) % 12, (low, high), target)
                        frame.count("bass_dominant_approaches")
                    else:
                        pitch = target - 1 if kind == "below" else target + 1
                        frame.count("bass_chromatic_approaches")
                    if not low <= pitch <= high or pitch == current:
                        pitch = target - 2 if target - 2 >= low else target + 2
                    line.append(pitch)
                    continue
                if two_feel:
                    line.append(place((chord.root_pc + 7) % 12, (low, high), current))
                    continue
                goal = target if target is not None else first
                direction = 1 if goal >= current else -1
                if abs(goal - current) < 3:
                    direction = rng.choice((1, -1))
                options = [
                    p
                    for p in range(current + direction, current + direction * 5, direction)
                    if low <= p <= high and (p % 12 in chord_pcs or p % 12 in scale)
                ]
                chord_options = [p for p in options if p % 12 in chord_pcs]
                pool = chord_options if (index % 2 == 0 and chord_options) else options
                line.append(pool[0] if pool else max(low, min(high, current + 2 * direction)))
            for index, (tick, pitch) in enumerate(zip(onsets, line)):
                span = (onsets[index + 1] if index + 1 < len(onsets) else slot.end_tick) - tick
                velocity = generic._velocity(
                    frame, 0.75, meter.accent_weight(tick % meter.bar_ticks), 8
                )
                notes.append(
                    LineNote(
                        spec.role, tick, max(120, span - 30), pitch, velocity, "legato", "walk"
                    )
                )
                # occasional swung "skip" ghost note before a beat
                if not two_feel and index == len(onsets) - 2 and rng.random() < 0.12 + 0.2 * energy:
                    skip = (
                        tick + frame.swung(beat // 2, beat // 2)
                        if False
                        else frame.swung(tick + beat // 2)
                    )
                    if skip < tick + span:
                        notes.append(
                            LineNote(
                                spec.role,
                                skip,
                                100,
                                pitch,
                                max(1, velocity - 25),
                                "staccato",
                                "skip",
                            )
                        )
                        frame.count("bass_skip_notes")
            last = line[-1]
        return notes

    # ---------------------------------------------------------------- comping
    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        meter = frame.meter
        if meter_kind(meter) is None:
            frame.count("jazz_meter_unsupported")
            return generic.compose_harmony(frame, spec, melody)
        waltz = meter_kind(meter) == "3/4"
        rng = frame.rng
        low, high = spec.register
        complexity = frame.dim("harmonic_complexity")
        density = frame.dim("rhythmic_density")
        beat = meter.unit_ticks
        melody_onsets = {n.tick for n in melody}
        notes: list[LineNote] = []
        previous: tuple[int, ...] | None = None
        center = (low + high) / 2
        last_rhythm = None
        for slot in frame.slots:
            kind_options = ("shell",) if complexity < 0.35 else ("A", "B")
            best = None
            for kind in kind_options:
                voiced = _realize(
                    _voicing_pcs(slot.chord, kind),
                    low,
                    high,
                    previous[0] if previous else center - 4,
                )
                motion = (
                    sum(abs(a - b) for a, b in zip(sorted(voiced), sorted(previous)))
                    if previous and len(previous) == len(voiced)
                    else abs(sum(voiced) / len(voiced) - center)
                )
                if best is None or motion < best[0]:
                    best = (motion, kind, voiced)
            _, kind, voiced = best
            frame.count(f"voicing_{kind}")
            weights = {
                "charleston": 1.0,  # in 3/4: 1 and the and-of-2
                "anticipate": 0.5 + density,
                "sustain": 1.2 - density,
                "sparse": 0.7,
            }
            if waltz:  # syncopated, leaving space — not a steady "oom-pah-pah"
                weights["two_three"] = 0.6
                weights["sustain"] *= 0.7
            if last_rhythm in weights:
                weights[last_rhythm] *= 0.35
            rhythm = rng.choices(list(weights), weights=list(weights.values()))[0]
            last_rhythm = rhythm
            span = slot.end_tick - slot.start_tick
            if rhythm == "charleston":
                hits = [
                    (slot.start_tick, beat // 2 + 60),
                    (slot.start_tick + beat + beat // 2, beat),
                ]
            elif rhythm == "anticipate":
                hits = [(slot.start_tick + beat // 2, beat), (slot.end_tick - beat // 2, beat // 2)]
            elif rhythm == "sustain":
                hits = [(slot.start_tick, span - 60)]
            elif rhythm == "two_three":
                hits = [
                    (slot.start_tick + beat, beat // 2),
                    (slot.start_tick + 2 * beat, beat // 2),
                ]
            else:
                offs = [t for t in range(slot.start_tick + beat // 2, slot.end_tick, beat)]
                hits = [(rng.choice(offs), beat // 2)] if offs else [(slot.start_tick, beat)]
            placed = []
            for tick, duration in hits:
                tick = frame.swung(tick)
                if (
                    tick in melody_onsets
                    and tick + beat // 2 < slot.end_tick
                    and rhythm != "sustain"
                ):
                    tick += beat // 2  # leave room for the melody (call/response)
                    frame.count("comp_avoided_melody")
                if tick >= slot.end_tick:
                    continue
                placed.append((tick, min(duration, slot.end_tick - tick + beat // 2)))
            frame.count(f"comp_{rhythm}")
            for tick, duration in placed:
                velocity = generic._velocity(frame, 0.6, 0.4, 10)
                for pitch in voiced:
                    notes.append(
                        LineNote(
                            spec.role,
                            tick,
                            max(80, duration),
                            pitch,
                            velocity,
                            "normal",
                            f"comp_{kind}",
                        )
                    )
            previous = voiced
        return notes

    # ------------------------------------------------------------------ drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        meter = frame.meter
        kind = meter_kind(meter)
        if kind is None:
            frame.count("jazz_meter_unsupported")
            return generic.compose_drums(frame, spec)
        if kind == "3/4":
            return self._drums_waltz(frame, spec)
        rng = frame.rng
        energy = frame.dim("energy")
        density = frame.dim("rhythmic_density")
        beat = meter.unit_ticks
        bar_ticks = meter.bar_ticks
        notes: list[LineNote] = []
        kicks: list[int] = []

        def hit(tick: int, pitch: int, base: float, weight: float, tone: str) -> None:
            velocity = generic._velocity(frame, base, weight, 8)
            notes.append(LineNote(spec.role, tick, 100, pitch, velocity, "normal", tone))
            if pitch == KICK_SOFT and tone != "feather":
                kicks.append(tick)

        last_comp: tuple[int, ...] | None = None
        offbeats = [b * beat + beat // 2 for b in range(meter.numerator)]
        for bar in range(frame.measures):
            start = bar * bar_ticks
            last = bar == frame.measures - 1
            fill_from = bar_ticks - beat if last and energy > 0.3 else bar_ticks
            for b in range(meter.numerator):
                tick = b * beat
                if tick >= fill_from:
                    break
                hit(start + tick, RIDE, 0.55, meter.accent_weight(tick), "ride")
                if b % 2 == 1 or meter.numerator == 3:
                    skip = frame.swung(tick + beat // 2)
                    if skip < fill_from:
                        hit(start + skip, RIDE, 0.42, 0.2, "ride_skip")
                if energy > 0.3:  # feathered kick: felt more than heard
                    notes.append(
                        LineNote(
                            spec.role,
                            start + tick,
                            100,
                            KICK_SOFT,
                            12 + rng.randint(0, 8),
                            "normal",
                            "feather",
                        )
                    )
            for b in range(1, meter.numerator, 2):
                hit(start + b * beat, PEDAL_HAT, 0.45, 0.5, "hat_foot")
            # comping: 0-3 snare/kick hits on swung offbeats, never repeating the last bar's
            count = rng.choices(
                (0, 1, 2, 3), weights=(1.0 - density, 1.0, 0.4 + density, 0.3 * energy)
            )[0]
            comp: tuple[int, ...] = ()
            for _ in range(4):
                comp = tuple(sorted(rng.sample(offbeats, min(count, len(offbeats)))))
                if comp != last_comp or count == 0:
                    break
            last_comp = comp
            for tick in comp:
                if tick < fill_from:
                    pitch = SNARE if rng.random() < 0.75 else KICK_SOFT
                    hit(start + frame.swung(tick), pitch, 0.38 + 0.3 * energy, 0.2, "comp")
                    frame.count("drum_comp_hits")
            if fill_from < bar_ticks:
                # triplet figure on the last beat: snare-snare-tom
                third = beat // 3
                for index, pitch in enumerate((SNARE, SNARE, MID_TOM)):
                    hit(start + fill_from + index * third, pitch, 0.55 + 0.1 * index, 0.5, "fill")
                frame.count("triplet_fills")
        return notes, tuple(sorted(set(kicks)))

    # ------------------------------------------------------------ jazz waltz
    def _bass_waltz(self, frame: PhraseFrame, spec: RoleSpec, previous_pitch):
        """Jazz waltz bass (Soundbrenner "Jazz waltz"): "walk in three, play a
        more spacious one-feel, or alternate"; two-bar groups (six beats) shape
        the line. Energy picks the feel; in the alternating feel the first bar
        of each pair is spacious and the second walks into the next pair."""
        rng = frame.rng
        meter = frame.meter
        beat = meter.unit_ticks
        low, high = spec.register
        energy = frame.dim("energy")
        feel = "one" if energy < 0.35 else "alternate" if energy < 0.65 else "walk"
        frame.count(f"waltz_bass_{feel}")
        last = previous_pitch if previous_pitch is not None else low + 10
        scale = frame.scale_pcs()
        notes: list[LineNote] = []
        for slot in frame.slots:
            chord = slot.chord
            nxt = frame.next_slot(slot)
            bar = slot.start_tick // meter.bar_ticks
            walking = feel == "walk" or (feel == "alternate" and bar % 2 == 1)
            first = place(
                chord.bass_pc if rng.random() < 0.85 else (_tone(chord, 5) or chord.bass_pc),
                (low, high),
                last,
            )
            target = place(nxt.chord.bass_pc, (low, high), first) if nxt else None
            span = slot.end_tick - slot.start_tick
            if walking:
                onsets = list(range(slot.start_tick, slot.end_tick, beat))
            else:
                onsets = [slot.start_tick]
                # spacious: one long note, sometimes a pickup approach on beat 3
                if target is not None and span >= 3 * beat and rng.random() < 0.45:
                    onsets.append(slot.start_tick + 2 * beat)
            line = [first]
            for index in range(1, len(onsets)):
                current = line[-1]
                if index == len(onsets) - 1 and target is not None:
                    pitch = target - 1 if rng.random() < 0.5 else target + 1
                    if not low <= pitch <= high or pitch == current:
                        pitch = place((target + 7) % 12, (low, high), target)
                    frame.count("bass_chromatic_approaches")
                    line.append(pitch)
                    continue
                goal = target if target is not None else first
                direction = 1 if goal >= current else -1
                options = [
                    p
                    for p in range(current + direction, current + direction * 5, direction)
                    if low <= p <= high and (p % 12 in chord.pitch_classes or p % 12 in scale)
                ]
                line.append(options[0] if options else current + 2 * direction)
            for index, (tick, pitch) in enumerate(zip(onsets, line)):
                end = onsets[index + 1] if index + 1 < len(onsets) else slot.end_tick
                velocity = generic._velocity(
                    frame, 0.75, meter.accent_weight(tick % meter.bar_ticks), 8
                )
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        max(120, end - tick - 30),
                        pitch,
                        velocity,
                        "legato",
                        "waltz",
                    )
                )
            last = line[-1]
        return notes

    def _drums_waltz(self, frame: PhraseFrame, spec: RoleSpec):
        """Jazz waltz kit: ride on 1, 2-and, 3-and (Soundbrenner's practice
        pattern, "not a rule": variants lift the and-of-2 or beats 2 and 3),
        feathered bass drum, hi-hat foot (project decision: beat 2, plus 3 at
        higher energy — no source consulted gives the placement), sparse snare
        comping on swung off-beats, and the two-bar group marked by a fill at
        the phrase end."""
        rng = frame.rng
        meter = frame.meter
        beat = meter.unit_ticks
        bar_ticks = meter.bar_ticks
        energy = frame.dim("energy")
        density = frame.dim("rhythmic_density")
        notes: list[LineNote] = []
        kicks: list[int] = []

        def hit(tick: int, pitch: int, base: float, weight: float, tone: str) -> None:
            notes.append(
                LineNote(
                    spec.role,
                    tick,
                    100,
                    pitch,
                    generic._velocity(frame, base, weight, 8),
                    "normal",
                    tone,
                )
            )
            if pitch == KICK_SOFT and tone != "feather":
                kicks.append(tick)

        variants = {
            "one_two_and_three_and": (0, beat, -beat, 2 * beat, -(2 * beat)),
            "lift_two_and": (0, beat, -beat, 2 * beat),
            "two_and_three": (0, beat, 2 * beat),
        }
        names = list(variants)
        last_comp = None
        for bar in range(frame.measures):
            start = bar * bar_ticks
            last = bar == frame.measures - 1
            fill_from = 2 * beat if last and energy > 0.25 else bar_ticks
            # the pattern holds for a two-bar group, then may change
            if bar % 2 == 0:
                pattern = variants[names[rng.randrange(len(names))]] if bar else variants[names[0]]
                frame.count("waltz_ride_pattern")
            for position in pattern:
                tick = abs(position) if position >= 0 else frame.swung(-position + beat // 2)
                if tick >= fill_from:
                    continue
                accent = (
                    0.6
                    if position in (beat, 2 * beat) and pattern is variants["two_and_three"]
                    else 0.5
                )
                hit(start + tick, RIDE, accent, meter.accent_weight(tick % bar_ticks), "ride")
            hit(start + beat, PEDAL_HAT, 0.45, 0.5, "hat_foot")
            if energy > 0.55 and 2 * beat < fill_from:
                hit(start + 2 * beat, PEDAL_HAT, 0.4, 0.4, "hat_foot")
            if energy > 0.3:
                notes.append(
                    LineNote(
                        spec.role,
                        start,
                        100,
                        KICK_SOFT,
                        12 + rng.randint(0, 8),
                        "normal",
                        "feather",
                    )
                )
            count = rng.choices((0, 1, 2), weights=(1.0 - density, 1.0, 0.3 + density))[0]
            offbeats = [b * beat + beat // 2 for b in range(3)]
            comp = tuple(sorted(rng.sample(offbeats, count)))
            if comp == last_comp and count:
                comp = tuple(sorted(rng.sample(offbeats, count)))
            last_comp = comp
            for tick in comp:
                swung = frame.swung(tick)
                if swung < fill_from:
                    hit(
                        start + swung,
                        SNARE if rng.random() < 0.75 else KICK_SOFT,
                        0.38 + 0.3 * energy,
                        0.2,
                        "comp",
                    )
                    frame.count("drum_comp_hits")
            if fill_from < bar_ticks:
                third = beat // 3
                for index, pitch in enumerate((SNARE, SNARE, MID_TOM)):
                    hit(start + fill_from + index * third, pitch, 0.55 + 0.1 * index, 0.5, "fill")
                frame.count("triplet_fills")
        return notes, tuple(sorted(set(kicks)))


# ---------------------------------------------------------------- melody / form


_ALTERED = (0, 1, 3, 4, 6, 8, 10)
_MIXOLYDIAN_BEBOP = (0, 2, 4, 5, 7, 9, 10, 11)
_DORIAN = (0, 2, 3, 5, 7, 9, 10)
_LOCRIAN = (0, 1, 3, 5, 6, 8, 10)
_WHOLE_HALF = (0, 2, 3, 5, 6, 8, 9, 11)
_IONIAN = (0, 2, 4, 5, 7, 9, 11)
_LYDIAN = (0, 2, 4, 6, 7, 9, 11)


def jazz_scale(frame, chord) -> tuple[int, ...]:
    """Chord-scale choice from the chord's own structure (not the key)."""
    root = chord.root_pc
    third = chord_tone(chord, 3)
    fifth = chord_tone(chord, 5)
    seventh = chord_tone(chord, 7)
    rel = lambda pc: None if pc is None else (pc - root) % 12  # noqa: E731
    t, f, s = rel(third), rel(fifth), rel(seventh)
    altered = (
        any(a in chord.structure.alterations for a in ("b9", "#9", "#5", "b13"))
        or "alt" in chord.symbol
    )
    if t == 4 and s == 10:
        steps = _ALTERED if altered else _MIXOLYDIAN_BEBOP
    elif t == 3 and s == 9:
        steps = _WHOLE_HALF
    elif t == 3 and f == 6:
        steps = _LOCRIAN
    elif t == 3:
        steps = _DORIAN
    elif "#11" in chord.symbol:
        steps = _LYDIAN
    else:
        steps = _IONIAN
    return tuple((root + step) % 12 for step in steps)


@dataclass(frozen=True, slots=True)
class Instrument:
    """How one melody instrument phrases (project decisions, documented in
    docs/music-engine.md §8; ranges are the usual written-for concert ranges,
    not taken from a source consulted in this session)."""

    name: str
    register: tuple[int, int]  # comfortable concert range (MIDI)
    breath_ticks: int  # rest that closes each cell (wind players breathe)
    density: float  # scales the eighth-note density of the line
    triplets: float  # share of triplet figures in solos
    long_articulation: str  # long target notes
    short_articulation: str  # off-beat/short notes
    max_leap: int


INSTRUMENTS = {
    "sax": Instrument("sax", (49, 81), 480, 1.0, 0.08, "vibrato", "legato", 9),
    "trumpet": Instrument("trumpet", (55, 82), 720, 0.82, 0.05, "vibrato", "accent", 7),
    "vibes": Instrument("vibes", (53, 89), 240, 1.0, 0.1, "normal", "staccato", 9),
    "piano": Instrument("piano", (55, 96), 240, 1.12, 0.14, "normal", "normal", 12),
    "guitar": Instrument("guitar", (52, 86), 360, 0.95, 0.1, "normal", "legato", 9),
}
PROGRAM_INSTRUMENT = {
    64: "sax",
    65: "sax",
    66: "sax",
    67: "sax",
    56: "trumpet",
    57: "trumpet",
    11: "vibes",
    12: "vibes",
    0: "piano",
    1: "piano",
    2: "piano",
    4: "piano",
    24: "guitar",
    25: "guitar",
    26: "guitar",
}


def instrument_for(program: int | None) -> Instrument:
    return INSTRUMENTS[PROGRAM_INSTRUMENT.get(program if program is not None else -1, "sax")]


def _instrument(frame) -> Instrument:
    return frame.cache.get("jazz_instrument") or INSTRUMENTS["sax"]


def _jazz_rhythm(frame, mode, rng, intensity):
    """Swung eighth-note language: long lines in solos, sparser statements
    elsewhere. The instrument scales the density; at low intensity a solo
    cell may leave its second half empty (space), at high intensity lines get
    longer (tension build-up)."""
    meter = frame.meter
    beat = meter.unit_ticks
    eighth = beat // 2
    cell = 2 * meter.bar_ticks
    instrument = _instrument(frame)
    out = []
    tick = eighth if rng.random() < 0.55 else 0  # jazz lines often start on an upbeat
    density = 0.45 + 0.45 * intensity if mode == "solo" else 0.25 + 0.3 * intensity
    density = min(0.95, density * instrument.density)
    end = cell - beat
    if mode == "solo" and rng.random() < 0.35 * (1.0 - intensity):
        end = meter.bar_ticks + beat  # space: the idea is stated, then silence
        frame.count("solo_space_cells")
    while tick < end:
        roll = rng.random()
        if mode == "solo" and roll < instrument.triplets and tick % beat == 0 and tick + beat < end:
            third = beat // 3
            out.extend((tick + k * third, third) for k in range(3))  # eighth-note triplet
            tick += beat
            continue
        if roll < density:
            out.append((frame.swung(tick) if tick % beat else tick, eighth))
            tick += eighth
        elif roll < density + 0.25:
            out.append((tick, beat))
            tick += beat
        else:
            tick += eighth  # rest inside the line
    return out


def _jazz_articulation(tone, duration, frame):
    instrument = _instrument(frame)
    if tone == "target" and duration >= frame.meter.unit_ticks:
        return instrument.long_articulation
    if tone in ("enclosure_above", "enclosure_below", "chromatic_approach"):
        return "legato" if instrument.name in ("sax", "guitar") else instrument.short_articulation
    if duration < frame.meter.unit_ticks // 2 + 60:
        return instrument.short_articulation
    return "legato" if tone == "scale" else "normal"


JAZZ_VOCAB = Vocabulary(
    name="jazz",
    cell_rhythm=_jazz_rhythm,
    scale_for=jazz_scale,
    target_degrees=(3, 7, 5, 9, 1),
    connectors={
        "scale": 1.0,
        "chromatic": 0.8,
        "enclosure": 0.55,
        "arpeggio": 0.5,
        "neighbor": 0.2,
    },
    stable_degrees=(3, 5, 1),
    open_degrees=(9, 7, 13),
    max_leap=9,
    articulation=_jazz_articulation,
    swing=True,
)

JAZZ_FORMS = (
    FormTemplate(
        "head_solos_head",
        (
            Section("intro", "tacet", -0.15, optional=0.4),
            Section("head", "theme", 0.0, repeat=(1, 2)),
            Section("solo_horn", "solo", 0.15, repeat=(2, 3)),
            Section("solo_piano", "tacet", 0.05, repeat=(1, 2), optional=0.25),
            Section("head_out", "theme", 0.0),
            Section("coda", "variation", -0.2),
        ),
    ),
    FormTemplate(
        "ballad",
        (
            Section("head", "theme", -0.2),
            Section("head_b", "variation", -0.15),
            Section("solo_piano", "tacet", -0.1),
            Section("solo_horn", "solo", -0.05, repeat=(1, 2)),
            Section("head_out", "theme", -0.2),
        ),
    ),
    FormTemplate(
        "blowing",
        (
            Section("head", "theme", 0.05),
            Section("solo_piano", "tacet", 0.1, repeat=(1, 2)),
            Section("solo_horn", "solo", 0.2, repeat=(2, 4)),
            Section("head_out", "variation", 0.0),
        ),
    ),
)


def _intensity(frame, section) -> float:
    return max(0.0, min(1.0, frame.dim("energy") + section.intensity))


#: section objects (the chart decides which one a phrase is in)
SECTIONS = {
    "intro": Section("intro", "tacet", -0.15),
    "head": Section("head", "theme", 0.0),
    "head_b": Section("head_b", "theme", 0.0),
    "solo_horn": Section("solo_horn", "solo", 0.15),
    "solo_piano": Section("solo_piano", "tacet", 0.05),
    "trading": Section("trading", "solo", 0.2),
    "head_out": Section("head_out", "theme", 0.0),
    "coda": Section("coda", "theme", -0.2),
}
SOLO_SECTIONS = frozenset({"solo_horn", "solo_piano", "trading"})
HEAD_SECTIONS = frozenset({"head", "head_b", "head_out"})
#: head mf, solos build, trading peaks, head out settles, tag fades (project
#: decision: relative levels only — Evan Rogers: the energy "ramps back up"
#: after the first 16 bars; trading is a tension-building device)
SECTION_DYNAMICS = {
    "intro": (0.85, 0.88),
    "head": (0.9, 0.93),
    "head_b": (0.92, 0.95),
    "solo_horn": (0.92, 1.04),
    "solo_piano": (0.85, 0.92),
    "trading": (1.0, 1.02),
    "head_out": (0.95, 0.93),
    "coda": (0.95, 0.7),
}
TRADE_BARS = 4
MAX_TUNE_BARS = 192  # a tune may be extended by solo choruses up to this length
HEAD_REGISTER = (62, 79)  # composition register of the head, relative to C
#: director role → what it asks of the tune (applied at the next chorus
#: boundary; the chorus form itself is never cut)
DIRECTOR_REQUESTS = {
    "introduction": "new_tune",
    "exposition": None,
    "contrast": None,
    "development": "keep_soloing",
    "variation": "keep_soloing",
    "transition": "keep_soloing",
    "climax": "trade",
    "recapitulation": "head_out",
    "resolution": "head_out",
    "coda": "end",
}
#: solo-development operations between phrases (MT21C "Melodic Alteration")
SOLO_DEVELOPMENTS = ("inversion", "fragment", "augmentation", "diminution", "retrograde")


def _chart_device(offset: int, spec: str, minor: bool) -> str:
    """Names what a chart chord does locally (no key change): a dominant on a
    degree other than V tonicizes its target; in a major tune a chord on a flat
    degree is borrowed from the parallel minor."""
    if spec in DOMINANT_SPECS and offset != 7:
        return "tritone_substitution" if offset in (1, 6) else "secondary_dominant"
    if not minor and offset in (3, 8, 10):
        return "modal_borrowing"
    return "diatonic"


class JazzEngine(_JazzRhythmSection):
    """Reference engine built around a tune: a chart played chorus after chorus
    (intro, head, solo choruses, trading fours, head out, tag). The head is
    *composed* (``jazz_theme.HeadComposer``) and returns literally; solos are
    *improvised* over the same changes, rule-based reharmonized per chorus."""

    #: kept for the catalog/documentation: how the director's roles are read
    DIRECTOR_SECTIONS = {
        "introduction": "intro",
        "exposition": "head",
        "contrast": "head_b",
        "development": "solo_horn",
        "climax": "trading",
        "variation": "solo_piano",
        "transition": "solo_piano",
        "recapitulation": "head_out",
        "resolution": "head_out",
        "coda": "coda",
    }
    OWNS_PROGRESSION = True

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(JAZZ_FORMS)
        self._improvisers: dict[str, Improviser] = {}
        self._section = SECTIONS["head"]
        self.chart: JazzChart | None = None
        self._choruses: list[str] = []  # section of each chorus (head … head_out)
        self._intro = False
        self._pos = 0  # bar of the performance (negative = intro)
        self._window: tuple[int, int] = (0, 0)  # (first chart bar, measures)
        self.head: HeadPlan | None = None
        self._head_idea = None
        self._reharm: dict[int, tuple[list, list[dict]]] = {}  # chorus → (bars, decisions)
        self._last_index: int | None = None
        self._last_role: str | None = None
        self._request: str | None = None
        self._tunes = 0
        self._previous_form: str | None = None
        self._minor = False
        self._key_offset = 0  # semitones of the current tune from the session key
        self._tune_key: KeyContext | None = None
        self._pending_key: KeyContext | None = None
        self._deferring = False
        self._at_boundary = True
        self._solo_motif: Motif | None = None
        self._coda_done = False
        self.director_log: list[dict[str, object]] = []

    # ------------------------------------------------------------------ form
    def _new_tune(self, rng, minor: bool, *, intro: bool | None = None) -> None:
        self.chart = make_chart(rng, minor=minor, avoid=self._previous_form)
        self._previous_form = self.chart.form
        solo_choruses = rng.randint(2, 4) if self.chart.length == 32 else rng.randint(3, 6)
        solos = []
        for i in range(solo_choruses):
            # trading fours usually come after the individual solos (Evan Rogers)
            if i == solo_choruses - 1 and solo_choruses >= 2 and rng.random() < 0.5:
                solos.append("trading")
            elif i > 0 and rng.random() < 0.3:
                solos.append("solo_piano")
            else:
                solos.append("solo_horn")
        self._intro = rng.random() < 0.5 if intro is None else intro
        self._choruses = ["head", *solos, "head_out"]
        self._pos = -4 if self._intro else 0  # an intro plays the last 4 bars (turnaround)
        self.head = None
        self._head_idea = None
        self._reharm = {}
        self._solo_motif = None
        self._coda_done = False
        self._tunes += 1
        self.memory.remember("riffs", self.chart.form)
        # a set moves between keys: each later tune may be called in another key
        self._key_offset = 0 if self._tunes == 1 else rng.choice((0, 5, 7, 3, 10))

    def _chorus(self) -> int:
        assert self.chart is not None
        return self._pos // self.chart.length if self._pos >= 0 else -1

    def _plan_section(self) -> str:
        assert self.chart is not None
        if self._pos < 0:
            return "intro"
        index = self._chorus()
        if index >= len(self._choruses):
            return "coda"
        name = self._choruses[index]
        if name == "head" and self.chart.labels[self._pos % self.chart.length] == "B":
            return "head_b"
        return name

    def _apply_request(self) -> None:
        """Director requests take effect at a chorus boundary only: the engine
        decides how the tune answers (more solos, trading, head out, ending)."""
        request, self._request = self._request, None
        if request is None or self.chart is None:
            return
        index = self._chorus()
        upcoming = self._choruses[index:] if index >= 0 else self._choruses
        done = self._choruses[: max(0, index)]
        if request == "keep_soloing" and index >= 1 and upcoming[:1] == ["head_out"]:
            if (len(self._choruses) + 1) * self.chart.length <= MAX_TUNE_BARS:
                self._choruses.insert(index, "solo_horn")
        elif request == "trade" and index >= 1 and upcoming and upcoming[0] in SOLO_SECTIONS:
            self._choruses[index] = "trading"
        elif (
            request in ("head_out", "end") and index >= 1 and upcoming and upcoming[0] != "head_out"
        ):
            self._choruses = done + ["head_out"]
        elif request == "end" and index == 0:
            self._choruses = ["head", "head_out"]
        self.director_log.append(
            {"request": request, "chorus": index, "plan": list(self._choruses)}
        )

    def begin_phrase(
        self, phrase_index, dims, rng, director_section=None, key=None, labels=()
    ) -> str:
        if self._last_index == phrase_index and self.chart is not None:
            return self._section.name  # re-planning the same phrase does not advance
        self._last_index = phrase_index
        minor = key is not None and key.mode_name in MINOR_MODES
        restart = False
        if director_section is not None:
            self.form.template = "director"
            restart = director_section == "introduction" and self._last_role not in (
                None,
                "introduction",
            )
            request = DIRECTOR_REQUESTS.get(director_section)
            if request and request != "new_tune":
                self._request = request
            # a key change the director does not label as a modulation is a new
            # composition (new home key): the set moves on to a new tune now
            modulating = any(str(label).startswith("modulation") for label in labels)
            if (
                key is not None
                and self._tune_key is not None
                and key != self._tune_key
                and key != self._pending_key
                and not modulating
            ):
                restart = True
                self.director_log.append({"new_composition_key": str(key.tonic.name)})
        self._last_role = director_section
        new = self.chart is None or restart or self._coda_done
        if new:
            self._new_tune(rng, minor, intro=True if director_section == "introduction" else None)
        self._minor = minor
        self._at_boundary = new or (self._pos >= 0 and self._pos % self.chart.length == 0)
        if self._at_boundary:
            self._apply_request()
        name = self._plan_section()
        self._section = SECTIONS[name]
        self.form.compositions = self._tunes
        return name

    def phrase_key(self, key, section, *, directed):
        """Each tune has one key; the chorus form never modulates mid-chorus.
        Under the director a requested key change is *deferred* to the next
        chorus boundary (and prepared by a ii–V of the new key on the
        chorus's last bar); without a director, later tunes of a set may be
        called in another key."""
        self._deferring = False
        if directed:
            if self._tune_key is None or self._at_boundary or key == self._tune_key:
                self._tune_key = key
                self._pending_key = None
                return key
            self._pending_key = key
            self._deferring = True
            return self._tune_key
        if self._key_offset:
            tonic = key.tonic.transpose_semitones(self._key_offset, prefer_flats=True)
            key = KeyContext(tonic, key.mode_name)
        self._tune_key = key
        return key

    def required_roles(self, section: str) -> tuple[str, ...]:
        roles = (
            ("melody",)
            if section in ("head", "head_b", "solo_horn", "trading", "head_out", "coda")
            else ()
        )
        if section == "solo_horn" and self._chorus() >= 2:
            roles += ("counter",)  # horn backgrounds on a later solo chorus
        return roles

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    # ------------------------------------------------------------- harmony
    def _middle(self, meter) -> int:
        bar_ticks = meter.bar_ticks
        groups = [t for t in meter.group_starts[1:]] or [bar_ticks // 2]
        return min(groups, key=lambda t: abs(t - bar_ticks / 2))

    def _ensure_head(self, meter, register, rng) -> HeadPlan:
        if self.head is None:
            composer = HeadComposer(
                rng,
                self.chart,
                bar_ticks=meter.bar_ticks,
                beat=meter.unit_ticks,
                middle=self._middle(meter),
                register=register,
                minor=self._minor,
            )
            self.head = composer.compose()
            self._head_idea = composer.idea
        return self.head

    def _chorus_bars(self, chorus: int, section: str, rng, dims, meter) -> tuple[list, list[dict]]:
        """The chart for one chorus: heads play the tune's own changes; each solo
        chorus is reharmonized once, by rule, compatible with the head melody."""
        chart = self.chart
        if section not in SOLO_SECTIONS:
            return list(chart.bars), []
        if chorus not in self._reharm:
            head = self._ensure_head(meter, HEAD_REGISTER, rng)
            previous = self._reharm.get(chorus - 1, (None, []))[1]
            bars, decisions = reharmonize_chorus(
                chart.bars,
                rng,
                complexity=dims.get("harmonic_complexity", 0.5),
                minor=self._minor,
                melody=head.key_notes(meter.bar_ticks, meter.unit_ticks),
                previous=frozenset((d["bar"], d["device"]) for d in previous),
            )
            self._reharm[chorus] = (bars, decisions)
        return self._reharm[chorus]

    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        chart = self.chart
        assert chart is not None
        decisions: list[dict] = []
        changed: dict[int, str] = {}
        cadence_used = None
        prepared = False
        if section == "coda":
            tag = tag_ending(self._minor)
            bars = [tag[min(i, len(tag) - 1)] for i in range(measures)]
            start = -1
        elif self._pos < 0:  # intro: the chart's last bars (turnaround), looped
            tail = chart.bars[-4:]
            bars = [tail[i % 4] for i in range(measures)]
            start = -1
        else:
            start = self._pos % chart.length
            chorus_bars, chorus_decisions = self._chorus_bars(
                self._chorus(), section, rng, dims, meter
            )
            bars = [chorus_bars[(start + i) % chart.length] for i in range(measures)]
            for d in chorus_decisions:
                rel = (d["bar"] - start) % chart.length
                if rel < measures and start + rel < chart.length:
                    decisions.append(d)
                    changed[rel] = d["device"]
            # director cadence: honored where the tune has a section end
            section_len = 4 if chart.form == "blues_12" else 8
            end = start + measures
            if cadence is not None:
                if end % section_len == 0:
                    tonic = (0, "m7" if self._minor else "maj7")
                    if cadence == "authentic" and measures >= 2:
                        bars[-2:] = [((2, "m7b5" if self._minor else "m7"), (7, "7")), (tonic,)]
                    elif cadence == "half":
                        bars[-1] = ((2, "m7b5" if self._minor else "m7"), (7, "7"))
                    cadence_used = cadence
                else:
                    self.director_log.append({"cadence_deferred": cadence, "bar": start})
            # deferred modulation: prepare the new key at the end of the chorus
            if self._pending_key is not None and end >= chart.length:
                offset = (self._pending_key.tonic.pitch_class - key.tonic.pitch_class) % 12
                new_minor = self._pending_key.mode_name in MINOR_MODES
                bars[-1] = (
                    ((offset + 2) % 12, "m7b5" if new_minor else "m7"),
                    ((offset + 7) % 12, "7b9" if new_minor else "7"),
                )
                changed[measures - 1] = "modulation_preparation"
                prepared = True
        self._window = (start, measures)
        tonic_pc = key.tonic.pitch_class
        bar_ticks = meter.bar_ticks
        middle = self._middle(meter)
        slots: list[HarmonySlot] = []
        for i, bar in enumerate(bars):
            starts = [0] if len(bar) == 1 else [0, middle]
            for j, (offset, spec) in enumerate(bar):
                begin = i * bar_ticks + starts[j]
                end_tick = i * bar_ticks + (starts[j + 1] if j + 1 < len(bar) else bar_ticks)
                device = changed.get(i) or _chart_device(offset, spec, self._minor)
                choice = make_choice(
                    key,
                    (tonic_pc + offset) % 12,
                    spec,
                    degree=None,
                    function="D" if spec in DOMINANT_SPECS else "T" if offset == 0 else "PD",
                    device=device,
                )
                slots.append(HarmonySlot(begin, end_tick - begin, choice, reasons=(chart.form,)))
        if entry_chord is not None and slots and not self._deferring and self._at_boundary:
            root_pc, spec, device = entry_chord
            first = slots[0]
            slots[0] = HarmonySlot(
                first.start_tick,
                first.duration_ticks,
                make_choice(key, root_pc, spec, degree=None, function="D-prep", device=device),
                reasons=(f"preparação da modulação: {device}",),
            )
        chorus = self._chorus()
        if section == "coda":
            self._coda_done = True
        else:
            self._pos += measures
        return tuple(slots), {
            "entry_chord": None,
            "cadence": cadence_used or ("tag" if section == "coda" else "chart"),
            "cadence_forced": cadence_used is not None,
            "chords_per_bar": 2 if any(len(b) == 2 for b in bars) else 1,
            "skeleton": tuple(b[0][0] for b in bars),
            "candidates": 1,
            "selected_score": 1.0,
            "jazz_form": chart.form,
            "jazz_chorus": chorus,
            "jazz_chart_bar": start,
            "jazz_reharmonized_bars": len(decisions),
            "jazz_reharm": tuple(
                {k: v for k, v in d.items() if k in ("bar", "device", "reason", "source")}
                for d in decisions
            ),
            "jazz_key_deferred": self._deferring,
            "jazz_modulation_prepared": prepared,
            "jazz_meter": meter_kind(meter) or "unsupported",
        }

    # ------------------------------------------------------------- trading
    def _drum_solo_bars(self, frame) -> set[int]:
        """Bars (phrase-relative) where the drummer takes the 4 (trading fours)."""
        if self._section.name != "trading":
            return set()
        start, measures = self._window
        return {m for m in range(measures) if ((start + m) // TRADE_BARS) % 2 == 1}

    def drums(self, frame, spec):
        notes, kicks = super().drums(frame, spec)
        solo_bars = self._drum_solo_bars(frame)
        if not solo_bars:
            return notes, kicks
        bar = frame.meter.bar_ticks
        keep = [n for n in notes if n.tick // bar not in solo_bars]
        rng = frame.rng
        triplet = frame.meter.unit_ticks // 3
        for m in sorted(solo_bars):
            start = m * bar
            keep.append(LineNote(spec.role, start, 100, CRASH, 96, "accent", "drum_solo"))
            tick = start
            while tick < start + bar:
                drum = rng.choice((SNARE, SNARE, HIGH_TOM, MID_TOM, LOW_TOM, KICK_SOFT))
                velocity = 60 + rng.randint(0, 40)
                keep.append(LineNote(spec.role, tick, 90, drum, velocity, "normal", "drum_solo"))
                tick += triplet * rng.choice((1, 2, 2, 3))
        frame.count("trading_drum_bars", len(solo_bars))
        kicks = tuple(k for k in kicks if k // bar not in solo_bars)
        return keep, kicks

    def bass(self, frame, spec, kicks, previous_pitch):
        notes = super().bass(frame, spec, kicks, previous_pitch)
        solo_bars = self._drum_solo_bars(frame)
        bar = frame.meter.bar_ticks
        return [n for n in notes if n.tick // bar not in solo_bars]

    # -------------------------------------------------------------- melody
    def _improviser(self, instrument: Instrument) -> Improviser:
        if instrument.name not in self._improvisers:
            vocab = replace(
                JAZZ_VOCAB,
                name=f"jazz_{instrument.name}" if instrument.name != "sax" else "jazz",
                breath_ticks=instrument.breath_ticks,
                max_leap=instrument.max_leap,
            )
            self._improvisers[instrument.name] = Improviser(vocab, self.memory)
        return self._improvisers[instrument.name]

    @property
    def improviser(self) -> Improviser:
        return self._improviser(INSTRUMENTS["sax"])

    def _register(self, spec_register, instrument: Instrument) -> tuple[int, int]:
        low = max(spec_register[0], instrument.register[0])
        high = min(spec_register[1], instrument.register[1])
        return (low, high) if high - low >= 14 else spec_register

    def _solo_intensity(self, frame) -> float:
        """Tension builds across the chorus (and the solo), with contrast:
        every other phrase breathes a little (intensity contrast)."""
        base = _intensity(frame, self._section)
        start, measures = self._window
        if start < 0 or self.chart is None:
            return base
        progress = (start + measures / 2) / self.chart.length
        solos_done = sum(
            1 for s in self._choruses[1 : max(1, self._chorus())] if s in SOLO_SECTIONS
        )
        contrast = -0.12 if (start // measures) % 2 else 0.0
        return max(0.0, min(1.0, base + 0.25 * progress + 0.05 * solos_done + contrast))

    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        section = self._section
        instrument = instrument_for(frame.programs.get(spec.role))
        frame.cache["jazz_instrument"] = instrument
        frame.count(f"jazz_instrument_{instrument.name}")
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": section.name}
        if section.name in HEAD_SECTIONS or section.name == "coda":
            return self._head_melody(frame, spec, previous_motif)
        register = self._register(spec.register, instrument)
        improviser = self._improviser(instrument)
        develop = self._solo_motif is not None and frame.rng.random() < 0.75
        seed = None
        if develop:
            op = SOLO_DEVELOPMENTS[frame.rng.randrange(len(SOLO_DEVELOPMENTS))]
            seed = develop_motif(self._solo_motif, op, 2 * frame.meter.bar_ticks)
            frame.count(f"solo_development_{op}")
        result = improviser.line(
            frame,
            spec.role,
            register,
            previous_pitch,
            seed,
            "solo",
            self._solo_intensity(frame),
            develop=develop,
        )
        self._solo_motif = result.motif if result.motif.onsets else self._solo_motif
        notes = resolve_avoid_notes(frame, list(result.notes), *register)
        info = {
            **result.info,
            "section": section.name,
            "candidates": 3,
            "instrument": instrument.name,
        }
        solo_bars = self._drum_solo_bars(frame)
        if solo_bars:
            bar = frame.meter.bar_ticks
            notes = [n for n in notes if n.tick // bar not in solo_bars]
            info["trading_bars"] = len(solo_bars)
        return notes, result.motif, info

    def _head_melody(self, frame, spec, previous_motif):
        """The composed head, played literally; the tag replays the head's
        cadence idea over the coda's changes."""
        instrument = frame.cache["jazz_instrument"]
        register = self._register(spec.register, instrument)
        # the head is composed relative to C in a fixed register; one octave
        # choice per phrase (the same for the whole tune) places it on the
        # instrument — notes are never clamped individually (contour kept)
        tonic = frame.key.tonic.pitch_class
        head = self._ensure_head(frame.meter, HEAD_REGISTER, frame.rng)
        shift = min(
            (tonic, tonic - 12),
            key=lambda sh: (
                sum(
                    not register[0] <= n.pitch + sh <= register[1]
                    for ns in head.bars.values()
                    for n in ns
                ),
                abs(sh),
            ),
        )
        bar = frame.meter.bar_ticks
        start, measures = self._window
        out: list[LineNote] = []
        if self._section.name == "coda":
            plan = self._tag_melody(frame, HEAD_REGISTER, measures)
        else:
            plan = {m: head.bars.get((start + m) % self.chart.length, []) for m in range(measures)}
        for m, notes in plan.items():
            for n in notes:
                pitch = n.pitch + shift
                while pitch > register[1]:
                    pitch -= 12  # octave fold only for an instrument too small
                while pitch < register[0]:
                    pitch += 12
                articulation = n.articulation
                if articulation == "vibrato":
                    articulation = instrument.long_articulation
                elif articulation == "accent":
                    articulation = (
                        instrument.short_articulation if instrument.name == "vibes" else "accent"
                    )
                out.append(
                    LineNote(
                        spec.role,
                        m * bar + n.tick,
                        n.duration,
                        pitch,
                        n.velocity,
                        articulation,
                        f"head_{n.tone}",
                    )
                )
        out = resolve_avoid_notes(frame, out, *register)
        frame.count("head_composed_bars", measures)
        Improviser._classify(frame, out)  # same note classes as improvised lines
        first_bar = [n for n in out if n.tick < bar]
        motif = Motif(
            tuple(n.tick for n in first_bar),
            tuple(b.pitch - a.pitch for a, b in zip(first_bar, first_bar[1:])),
            "theme",
        )
        info = {
            "mode": "composed_head",
            "section": self._section.name,
            "instrument": instrument.name,
            **head.info,
        }
        return out, motif, info

    def _tag_melody(self, frame, register, measures) -> dict[int, list]:
        from .jazz_harmony import JazzChart as _Chart

        tag = tag_ending(self._minor)
        bars = [tag[min(i, len(tag) - 1)] for i in range(measures)]
        composer = HeadComposer(
            frame.rng,
            _Chart("tag", bars, ["tag"] * len(bars)),
            bar_ticks=frame.meter.bar_ticks,
            beat=frame.meter.unit_ticks,
            middle=self._middle(frame.meter),
            register=register,
            minor=self._minor,
        )
        idea = self._head_idea or composer.basic_idea()
        frame.count("tag_from_head_idea", int(self._head_idea is not None))
        return composer.tag(idea, measures)

    # --------------------------------------------------------- backgrounds
    def counter(self, frame, spec, melody):
        """Horn backgrounds behind a soloist (Evan Rogers "Solos & Backgrounds":
        they begin after the first A of the chorus; unison lines; at the climax,
        stabs that leave gaps for the soloist). The line is a guide-tone line
        (3rds/7ths moving by the smallest step — LearnJazzStandards / JMI)."""
        if self._section.name != "solo_horn":
            return []
        start, measures = self._window
        bar = frame.meter.bar_ticks
        beat = frame.meter.unit_ticks
        low, high = spec.register
        # the solo's climax: the chorus's last 8 bars at high intensity
        late = start >= 0 and self.chart is not None and start + measures > self.chart.length - 8
        climax = late and self._solo_intensity(frame) > 0.7
        melody_onsets = sorted(n.tick for n in melody)
        out: list[LineNote] = []
        previous = (low + high) // 2
        for slot in frame.slots:
            chart_bar = (start + slot.start_tick // bar) if start >= 0 else 0
            if self.chart is not None and chart_bar % self.chart.length < 8:
                continue  # the first A: rhythm section and soloist only
            options = [t for t in (_tone(slot.chord, 3), _tone(slot.chord, 7)) if t is not None]
            if not options:
                continue
            pitch = min(
                (place(pc, (low, high), previous) for pc in options),
                key=lambda p: abs(p - previous),
            )
            previous = pitch
            if climax:
                # stabs on off-beats where the soloist rests
                for tick in range(slot.start_tick + beat // 2, slot.end_tick, beat):
                    busy = any(abs(o - tick) < beat // 2 for o in melody_onsets)
                    if not busy:
                        frame.count("background_stabs")
                        out.append(
                            LineNote(
                                spec.role,
                                frame.swung(tick),
                                beat // 3,
                                pitch,
                                generic._velocity(frame, 0.65, 0.6, 6),
                                "accent",
                                "stab",
                            )
                        )
                        break
                continue
            out.append(
                LineNote(
                    spec.role,
                    slot.start_tick,
                    slot.duration_ticks - 40,
                    pitch,
                    generic._velocity(frame, 0.5, 0.6, 6),
                    "legato",
                    "guide_tone",
                )
            )
        frame.count("horn_background_notes", len(out))
        return out

    # --------------------------------------------------------- piano solo
    def harmony(self, frame, spec, melody):
        comp = super().harmony(frame, spec, melody)
        solo_bars = self._drum_solo_bars(frame)
        if solo_bars:
            bar = frame.meter.bar_ticks
            comp = [n for n in comp if n.tick // bar not in solo_bars]
        if self._section.name != "solo_piano":
            return comp
        # piano solo: the left hand keeps the low shells, the right hand improvises
        low, high = spec.register
        split = (low + high) // 2
        shells = [n for n in comp if n.pitch < split]
        frame.cache["jazz_instrument"] = INSTRUMENTS["piano"]
        line = self._improviser(INSTRUMENTS["piano"]).line(
            frame,
            spec.role,
            (split, min(96, high + 7)),
            None,
            None,
            "solo",
            self._solo_intensity(frame),
        )
        frame.count("piano_solo_phrases")
        return shells + resolve_avoid_notes(frame, line.notes, split, min(96, high + 7))
