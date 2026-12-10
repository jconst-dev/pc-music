"""Classic Rock engine (first specialized engine).

Rules implemented (common-practice rock drumming/arranging, see
``docs/music-research.md``):

- Drums: backbeat on 2 and 4 is a hard constraint in 4/4 (half-time keeps it
  on 3). The kick plays a *cell* chosen per phrase from an idiomatic
  vocabulary (always on beat 1); bars follow a riff-like form A A A' B where
  A' varies one kick and B carries the fill. Ghost notes, hi-hat openings and
  ride/hat choice depend on complexity and energy. Fills come from five
  procedural types; the bounded memory avoids repeating the last fill type.
- Bass: locks to the kick (notes where the kick plays), root-centered with
  fifth/octave moves, and a scale-step or chromatic approach into every chord
  change.
- Rhythm guitar (``harmony`` role): power-chord voicings (root, fifth,
  octave) — never thirds — played with a per-phrase strum cell: ringing,
  palm-muted eighth chug, or syncopated stabs.

Meters other than 4/4 fall back to the generic generators (documented).
"""

from __future__ import annotations

from hardware_pulse.music.engines.contracts import EngineInfo, EngineStatus, GenreEngine
from hardware_pulse.music.engines.form import FormPlanner, FormTemplate, Section
from hardware_pulse.music.engines.melodic import (
    Improviser,
    Vocabulary,
    _near,
    _step,
    chord_tone,
    develop_motif,
)
from hardware_pulse.music.genres import lines as generic
from hardware_pulse.music.genres.lines import (
    CLOSED_HAT,
    CRASH,
    HIGH_TOM,
    KICK,
    LOW_TOM,
    MID_TOM,
    OPEN_HAT,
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

from .rock_harmony import RockHarmonist

QUARTER = 960
EIGHTH = 480
SIXTEENTH = 240
FLOOR_TOM = 43

# Kick cells in eighth positions of a 4/4 bar (0 = beat 1, 4 = beat 3).
KICK_CELLS: tuple[tuple[int, ...], ...] = (
    (0, 4),
    (0, 4, 5),
    (0, 3, 4),
    (0, 2, 4),
    (0, 4, 7),
    (0, 3, 5),
    (0, 1, 4, 5),
    (0, 4, 5, 7),
)
FILL_TYPES = ("snare_run", "tom_descent", "stab_crash", "unison", "half_bar_toms")
GROOVES = ("straight", "driving", "halftime", "floor_tom")
STRUM_CELLS = ("ring", "chug", "stabs", "push")

ROCK_INFO = EngineInfo(
    style_id="classic_rock",
    label="Classic Rock",
    family="rock",
    version="0.3.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="rock",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter", "pad"),
    techniques=(
        "own_progressions_I_IV_V_bVII_vi",
        "plagal_and_double_plagal_cadences",
        "aeolian_bVI_bVII_i",
        "section_loops_with_return_and_variation",
        "bridge_half_cadence",
        "truck_driver_modulation",
        "backbeat",
        "kick_cells",
        "ghost_notes",
        "procedural_fills",
        "half_time",
        "compound_12_8_groove",
        "kick_locked_bass",
        "approach_notes",
        "power_chords",
        "palm_mute",
        "strummed_and_arpeggiated_triads",
        "pentatonic_blues_melody",
        "literal_hook_returns",
        "motivic_development",
        "answer_fills_counter",
        "organ_per_song_lineup",
        "guitar_solo",
        "bend_scoop",
        "whole_step_bend",
        "vibrato",
        "section_dynamics",
        "verse_chorus_bridge_solo_form",
        "melodic_bass",
    ),
    limitations=(
        "palm mute = nota curta + velocidade menor (GM não tem amostra própria)",
        "bend: scoop de 1 ou 2 semitons para cima até o alvo (faixa GM ±2); sem bend "
        "de liberação nem pré-bend",
        "timbre de guitarra = programas GM 29/30 da SoundFont; sem amp/cabinet",
        "compassos além de 4/4 e 12/8 (não usados no perfil rock) usam o gerador genérico",
        "sem avaliação auditiva humana",
    ),
)


def _kick_cell_variant(cell: tuple[int, ...], rng) -> tuple[int, ...]:
    """A' bar: add or move one non-downbeat kick, keep beat 1 and beat 3 anchors."""
    free = [p for p in range(1, 8) if p not in cell and p not in (2, 6)]
    if free and (len(cell) < 4 or rng.random() < 0.5):
        return tuple(sorted(cell + (rng.choice(free),)))
    movable = [p for p in cell if p not in (0, 4)]
    if movable:
        moved = rng.choice(movable)
        target = [p for p in free if abs(p - moved) == 1] or free
        if target:
            return tuple(sorted(set(cell) - {moved} | {rng.choice(target)}))
    return cell


class _RockRhythmSection(GenreEngine):
    """Drums, kick-locked bass and power-chord guitar (first pass)."""

    info = ROCK_INFO

    # ------------------------------------------------- compound meters (12/8, 6/8)
    # Rock in 12/8 (ballads, slow blues-rock shuffles): the eighth-note triplet
    # pulse is played on hi-hat/ride, kick on beat 1 (and 3), snare backbeat on
    # the 2nd and 4th dotted-quarter beats; fills in triplets.
    def _drums_compound(self, frame: PhraseFrame, spec: RoleSpec):
        rng = frame.rng
        meter = frame.meter
        energy = frame.dim("energy")
        unit = meter.unit_ticks  # eighth note
        beats = [i * 3 * unit for i in range(len(meter.grouping))]
        bar = meter.bar_ticks
        timekeeper = RIDE if energy > 0.65 and rng.random() < 0.6 else CLOSED_HAT
        notes: list[LineNote] = []
        kicks: list[int] = []

        def hit(tick, pitch, base, weight, tone="drum"):
            velocity = generic._velocity(frame, base, weight, 10)
            notes.append(LineNote(spec.role, tick, 100, pitch, velocity, "normal", tone))
            if pitch == KICK:
                kicks.append(tick)

        kick_offsets = [0] + ([beats[2]] if len(beats) > 2 else [])
        if energy > 0.5:
            kick_offsets.append(beats[1] - unit)  # pickup into the backbeat
        fill_bar = frame.measures - 1 if frame.section != "intro" else -1
        for m in range(frame.measures):
            start = m * bar
            if m == fill_bar:
                # triplet fill over the last two beats: snare → toms
                for k, tick in enumerate(range(start + bar // 2, start + bar, unit)):
                    drum = (SNARE, HIGH_TOM, MID_TOM, LOW_TOM, LOW_TOM, SNARE)[k % 6]
                    hit(tick, drum, 0.7 + 0.04 * k, 0.8, "fill")
                for off in (0,):
                    hit(start + off, KICK, 0.8, 1.0)
                hit(start + beats[1], SNARE, 0.85, 1.0, "backbeat")
                frame.count("fill_triplet_toms")
                continue
            for tick in range(start, start + bar, unit):
                accent = (tick - start) in beats
                hit(tick, timekeeper, 0.62 if accent else 0.42, 0.5)
            for off in kick_offsets:
                hit(start + off, KICK, 0.8, 1.0)
            for b in beats[1::2]:
                hit(start + b, SNARE, 0.9, 1.0, "backbeat")
            if m == 0 and frame.phrase_index % 2 == 0:
                hit(start, CRASH, 0.75, 0.8)
        frame.count("rock_compound_groove")
        return notes, tuple(sorted(kicks))

    def _bass_compound(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        low, high = spec.register
        meter = frame.meter
        unit = meter.unit_ticks
        energy = frame.dim("energy")
        notes: list[LineNote] = []
        anchor = previous_pitch if previous_pitch is not None else (low + high) // 2 - 5
        for slot in frame.slots:
            root = place(slot.chord.root_pc, (low, high), anchor)
            anchor = root
            nxt = frame.next_slot(slot)
            step = 3 * unit if energy > 0.45 else 6 * unit
            for tick in range(slot.start_tick, slot.end_tick, step):
                pitch = root
                if (tick - slot.start_tick) // step % 2 == 1 and energy > 0.45:
                    pitch = root + 7 if root + 7 <= high else root - 5  # root–fifth sway
                dur = min(step, slot.end_tick - tick) - 30
                velocity = generic._velocity(frame, 0.8, 1.0, 8)
                notes.append(LineNote(spec.role, tick, dur, pitch, velocity, "normal", "root"))
            if nxt is not None and nxt.chord.root_pc != slot.chord.root_pc:
                target = place(nxt.chord.root_pc, (low, high), root)
                approach = target - 1 if target - 1 >= low else target + 1
                tick = slot.end_tick - unit
                if notes and notes[-1].tick + notes[-1].duration > tick:
                    last = notes[-1]
                    notes[-1] = LineNote(
                        last.role,
                        last.tick,
                        max(60, tick - last.tick - 20),
                        last.pitch,
                        last.velocity,
                        last.articulation,
                        last.tone,
                    )
                velocity = generic._velocity(frame, 0.7, 1.0, 8)
                notes.append(
                    LineNote(spec.role, tick, unit - 30, approach, velocity, "normal", "approach")
                )
        frame.count("rock_compound_bass")
        return notes

    def _harmony_compound(self, frame: PhraseFrame, spec: RoleSpec):
        """Triplet arpeggios (ballad) in triad sections; one sustained power chord
        per dotted-quarter beat elsewhere."""
        low, high = spec.register
        meter = frame.meter
        unit = meter.unit_ticks
        anchor = (low + high) // 2
        triad_section = SECTION_VOICING.get(self._section.name) == "triad"
        notes: list[LineNote] = []
        for slot in frame.slots:
            chord = slot.chord
            root = place(chord.root_pc, (low, high - 12), anchor)
            if triad_section:
                third = chord_tone(chord, 3)
                if third is None:
                    third = _diatonic_third(frame, chord.root_pc)
                tones = [root, root + (third - chord.root_pc) % 12, root + 7, root + 12]
                order = (0, 1, 2, 3, 2, 1)
                for k, tick in enumerate(range(slot.start_tick, slot.end_tick, unit)):
                    pitch = tones[order[k % len(order)]]
                    velocity = generic._velocity(frame, 0.55, 0.8, 8)
                    notes.append(
                        LineNote(spec.role, tick, 2 * unit, pitch, velocity, "legato", "arpeggio")
                    )
            else:
                for tick in range(slot.start_tick, slot.end_tick, 3 * unit):
                    velocity = generic._velocity(frame, 0.75, 1.0, 8)
                    for pitch in (root, root + 7, root + 12):
                        notes.append(
                            LineNote(
                                spec.role, tick, 3 * unit - 40, pitch, velocity, "normal", "power"
                            )
                        )
        frame.count("rock_compound_harmony")
        return notes

    # ------------------------------------------------------------------ drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        meter = frame.meter
        if _compound(meter):
            return self._drums_compound(frame, spec)
        if not (meter.numerator == 4 and meter.denominator == 4):
            frame.count("engine_generic_meter_fallback")
            return generic.compose_drums(frame, spec)
        rng = frame.rng
        energy = frame.dim("energy")
        density = frame.dim("rhythmic_density")
        complexity = frame.dim("harmonic_complexity")
        bar_ticks = meter.bar_ticks

        groove_weights = {
            "straight": 1.0,
            "driving": 0.3 + 1.2 * energy,
            "halftime": max(0.05, 0.9 - 1.2 * energy),
            "floor_tom": max(0.05, 0.6 - energy),
        }
        recent = self.memory.recent("grooves", 2)
        if len(recent) == 2 and recent[0] == recent[1]:
            groove_weights[recent[-1]] *= 0.25  # same groove 3x in a row is unlikely
        groove = rng.choices(list(groove_weights), weights=list(groove_weights.values()))[0]
        self.memory.remember("grooves", groove)

        if groove == "driving":
            main = rng.choice(KICK_CELLS[1:])
        elif groove == "halftime":
            main = rng.choice(((0,), (0, 5), (0, 3)))
        else:
            main = rng.choice(KICK_CELLS[: 4 + round(3 * density)])
        variant = _kick_cell_variant(main, rng) if groove != "halftime" else main
        ghost_rate = 0.05 + 0.45 * complexity * (0.5 + density)
        ride = groove == "driving" and energy > 0.7
        fill_type = self._choose_fill(rng, energy)

        notes: list[LineNote] = []
        kicks: list[int] = []

        def hit(tick: int, pitch: int, base: float, weight: float, tone: str = "drum") -> None:
            velocity = generic._velocity(frame, base, weight, 10)
            notes.append(LineNote(spec.role, tick, 100, pitch, velocity, "normal", tone))
            if pitch == KICK:
                kicks.append(tick)

        measures = frame.measures
        for bar in range(measures):
            start = bar * bar_ticks
            last = bar == measures - 1
            # bar form: A A A' B per four bars; B (fill) only at the phrase end
            position = bar % 4
            cell = variant if position == 2 else main
            fill_from = bar_ticks
            if last and energy > 0.25:
                fill_from = bar_ticks - (
                    2 * meter.unit_ticks if fill_type == "half_bar_toms" else meter.unit_ticks
                )
            elif measures >= 8 and bar == measures // 2 - 1 and rng.random() < 0.35 + 0.3 * energy:
                fill_from = bar_ticks - EIGHTH  # short pickup fill mid-phrase
            for p in cell:
                if p * EIGHTH < fill_from:
                    hit(start + p * EIGHTH, KICK, 0.85, 1.0 if p in (0, 4) else 0.6)
            backbeats = (
                (2 * meter.unit_ticks,)
                if groove == "halftime"
                else (meter.unit_ticks, 3 * meter.unit_ticks)
            )
            for tick in backbeats:
                if tick < fill_from:
                    hit(start + tick, SNARE, 0.85, 0.95, "backbeat")
            # ghost notes: soft snare on sixteenth offbeats near the backbeat
            for tick in range(SIXTEENTH, fill_from, 2 * SIXTEENTH):
                if tick % EIGHTH and rng.random() < ghost_rate * 0.5:
                    notes.append(
                        LineNote(
                            spec.role,
                            start + tick,
                            60,
                            SNARE,
                            18 + rng.randint(0, 10),
                            "normal",
                            "ghost",
                        )
                    )
                    frame.count("ghost_notes")
            timekeeper = RIDE if ride else (FLOOR_TOM if groove == "floor_tom" else CLOSED_HAT)
            grid = SIXTEENTH if (groove == "driving" and density > 0.8 and not ride) else EIGHTH
            for tick in range(0, fill_from, grid):
                weight = meter.accent_weight(tick)
                pitch = timekeeper
                if (
                    timekeeper == CLOSED_HAT
                    and tick == bar_ticks - EIGHTH
                    and position == 3
                    and rng.random() < 0.6
                ):
                    pitch = OPEN_HAT
                    frame.count("hat_openings")
                hit(start + tick, pitch, 0.55 if pitch != FLOOR_TOM else 0.5, weight)
            if groove != "halftime" and position in (1, 3) and timekeeper != CLOSED_HAT:
                hit(start + meter.unit_ticks, PEDAL_HAT, 0.35, 0.3)
            if bar == 0 and energy > 0.3:
                hit(start, CRASH, 0.75, 1.0, "crash")
            if fill_from < bar_ticks:
                self._fill(
                    frame,
                    spec,
                    notes,
                    start + fill_from,
                    start + bar_ticks,
                    fill_type if last else "snare_run",
                    hit,
                )
        frame.count(f"groove_{groove}")
        return notes, tuple(sorted(set(kicks)))

    def _choose_fill(self, rng, energy: float) -> str:
        options = list(FILL_TYPES)
        last = self.memory.recent("fills", 1)
        if last and last[0] in options and len(options) > 1:
            options.remove(last[0])
        if energy < 0.4 and "half_bar_toms" in options:
            options.remove("half_bar_toms")
        choice = rng.choice(options)
        self.memory.remember("fills", choice)
        return choice

    def _fill(self, frame, spec, notes, begin: int, end: int, kind: str, hit) -> None:
        energy = frame.dim("energy")
        step = SIXTEENTH if energy > 0.5 else EIGHTH
        ticks = list(range(begin, end, step))
        if kind == "snare_run":
            for index, tick in enumerate(ticks):
                hit(tick, SNARE, 0.6 + 0.3 * index / max(1, len(ticks)), 0.5, "fill")
        elif kind in {"tom_descent", "half_bar_toms"}:
            toms = (HIGH_TOM, MID_TOM, LOW_TOM, FLOOR_TOM)
            for index, tick in enumerate(ticks):
                hit(tick, toms[min(3, index * 4 // max(1, len(ticks)))], 0.75, 0.6, "fill")
        elif kind == "stab_crash":
            hit(begin, SNARE, 0.85, 0.8, "fill")
            hit(begin, KICK, 0.85, 0.8, "fill")
            if end - EIGHTH > begin:
                hit(end - EIGHTH, CRASH, 0.8, 0.8, "fill")
                hit(end - EIGHTH, KICK, 0.85, 0.8, "fill")
        else:  # unison kick+snare eighths
            for tick in range(begin, end, EIGHTH):
                hit(tick, SNARE, 0.8, 0.6, "fill")
                hit(tick, KICK, 0.8, 0.6, "fill")
        frame.count(f"fill_{kind}")

    # ------------------------------------------------------------------- bass
    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        meter = frame.meter
        if _compound(meter):
            return self._bass_compound(frame, spec, kicks, previous_pitch)
        if not (meter.numerator == 4 and meter.denominator == 4):
            return generic.compose_bass(frame, spec, kicks, previous_pitch)
        rng = frame.rng
        low, high = spec.register
        energy = frame.dim("energy")
        pattern = rng.choices(
            ("kick_lock", "pedal_eighths", "root_fifth_octave"),
            weights=(1.0, 0.2 + energy, 0.6),
        )[0]
        frame.count(f"bass_{pattern}")
        last = previous_pitch if previous_pitch is not None else (low + high) // 2 - 5
        kick_set = set(kicks)
        notes: list[LineNote] = []
        for slot in frame.slots:
            root = place(slot.chord.bass_pc, (low, min(high, low + 14)), last)
            fifth = root + 7 if root + 7 <= high else root - 5
            octave = root + 12 if root + 12 <= high else root
            if pattern == "pedal_eighths":
                onsets = list(range(slot.start_tick, slot.end_tick, EIGHTH))
            elif pattern == "kick_lock":
                onsets = sorted(t for t in kick_set if slot.start_tick <= t < slot.end_tick)
                if not onsets or onsets[0] != slot.start_tick:
                    onsets.insert(0, slot.start_tick)
            else:
                onsets = list(range(slot.start_tick, slot.end_tick, meter.unit_ticks))
            nxt = frame.next_slot(slot)
            for index, tick in enumerate(onsets):
                following = onsets[index + 1] if index + 1 < len(onsets) else slot.end_tick
                pitch = root
                tone = "root"
                if pattern == "root_fifth_octave":
                    pitch = (root, fifth, octave, fifth)[index % 4]
                    tone = ("root", "fifth", "octave", "fifth")[index % 4]
                is_last = index == len(onsets) - 1
                if (
                    is_last
                    and nxt is not None
                    and following - tick <= meter.unit_ticks
                    and index > 0
                ):
                    target = place(nxt.chord.bass_pc, (low, high), pitch)
                    step = 1 if target > pitch else -1
                    scale = frame.scale_pcs()
                    candidates = [
                        target - step * d for d in (1, 2) if (target - step * d) % 12 in scale
                    ]
                    approach = candidates[0] if candidates and rng.random() < 0.6 else target - step
                    if low <= approach <= high and approach != target:
                        pitch, tone = approach, "approach"
                        frame.count("bass_approach_notes")
                duration = max(120, min(following - tick, meter.unit_ticks * 2) - 40)
                articulation = (
                    "palm_mute" if pattern == "pedal_eighths" and energy < 0.6 else "normal"
                )
                velocity = generic._velocity(
                    frame, 0.8, meter.accent_weight(tick % meter.bar_ticks), 10
                )
                notes.append(
                    LineNote(spec.role, tick, duration, pitch, velocity, articulation, tone)
                )
            last = root
        return notes

    # --------------------------------------------------------- rhythm guitar
    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        meter = frame.meter
        if _compound(meter):
            return self._harmony_compound(frame, spec)
        if not (meter.numerator == 4 and meter.denominator == 4):
            return generic.compose_harmony(frame, spec, melody)
        rng = frame.rng
        low, high = spec.register
        energy = frame.dim("energy")
        weights = {"ring": max(0.1, 1.0 - energy), "chug": 0.4 + energy, "stabs": 0.6, "push": 0.5}
        last_riff = self.memory.recent("riffs", 1)
        if last_riff and last_riff[0] in weights:
            weights[last_riff[0]] *= 0.4
        cell = rng.choices(list(weights), weights=list(weights.values()))[0]
        self.memory.remember("riffs", cell)
        frame.count(f"strum_{cell}")
        stab_mask = tuple(sorted({0} | set(rng.sample(range(1, 8), 3))))
        notes: list[LineNote] = []
        anchor = (low + high) // 2 - 6
        for slot in frame.slots:
            root = place(slot.chord.root_pc, (low, min(high - 12, low + 12)), anchor)
            voicing = (root, root + 7, root + 12) if energy > 0.35 else (root, root + 7)
            span = slot.end_tick - slot.start_tick
            if cell == "ring":
                events = [(slot.start_tick, span - 60, "normal")]
            elif cell == "chug":
                events = [
                    (t, EIGHTH, "palm_mute") for t in range(slot.start_tick, slot.end_tick, EIGHTH)
                ]
                if span >= meter.bar_ticks:
                    events[0] = (slot.start_tick, EIGHTH, "accent")
            elif cell == "stabs":
                events = []
                for bar_start in range(slot.start_tick, slot.end_tick, meter.bar_ticks):
                    for p in stab_mask:
                        tick = bar_start + p * EIGHTH
                        if tick < slot.end_tick:
                            events.append((tick, EIGHTH - 60, "staccato" if p else "accent"))
            else:  # push: the next chord arrives an eighth early (anticipation)
                pushed = slot.start_tick + (EIGHTH if slot is not frame.slots[0] else 0)
                nxt_exists = frame.next_slot(slot) is not None
                # the anticipation cuts this chord: no overlap with the next one
                stop = slot.end_tick - (EIGHTH if nxt_exists else 0) - 30
                # a slot too short to hold before the anticipation only pushes
                events = [(pushed, stop - pushed, "normal")] if stop - pushed >= 120 else []
                nxt = frame.next_slot(slot)
                if nxt is not None:
                    nroot = place(nxt.chord.root_pc, (low, min(high - 12, low + 12)), root)
                    nvoicing = (
                        (nroot, nroot + 7, nroot + 12) if energy > 0.35 else (nroot, nroot + 7)
                    )
                    events.append((slot.end_tick - EIGHTH, EIGHTH - 30, "accent", nvoicing))
            for event in events:
                tick, duration, articulation = event[:3]
                chord_tones = event[3] if len(event) > 3 else voicing
                velocity = generic._velocity(
                    frame, 0.8, meter.accent_weight(tick % meter.bar_ticks), 12
                )
                for pitch in chord_tones:
                    if low <= pitch <= high:
                        notes.append(
                            LineNote(
                                spec.role,
                                tick,
                                max(60, duration),
                                pitch,
                                velocity,
                                articulation,
                                "power",
                            )
                        )
            anchor = root
        if cell == "push":
            frame.count("anticipations")
        return notes


# ------------------------------------------------------------- melody / form
MINOR_PENT = (0, 3, 5, 7, 10)
MAJOR_PENT = (0, 2, 4, 7, 9)
BLUE_NOTE = 6


def rock_scale(frame, chord) -> tuple[int, ...]:
    """Pentatonic of the key; the blue note (b5) joins in minor/mixolydian keys."""
    tonic = frame.key.tonic.pitch_class
    minorish = 3 in {(pc - tonic) % 12 for pc in frame.scale_pcs()}
    steps = MINOR_PENT if minorish or frame.section.startswith("solo") else MAJOR_PENT
    pcs = {(tonic + st) % 12 for st in steps}
    if minorish or frame.section.startswith("solo"):
        pcs.add((tonic + BLUE_NOTE) % 12)
    # chord tones are always available as targets/landings
    pcs |= {pc for pc in chord.structure.pitch_classes}
    return tuple(sorted(pcs))


def _rock_rhythm(frame, mode, rng, intensity):
    meter = frame.meter
    beat = meter.unit_ticks
    eighth = beat // 2
    cell = 2 * meter.bar_ticks
    out = []
    tick = 0 if rng.random() < 0.6 else eighth
    solo = mode == "solo"
    while tick < cell - beat:
        roll = rng.random()
        if solo and roll < 0.12 + 0.2 * intensity and tick + beat <= cell - beat:
            out.extend((tick + k * (eighth // 2), eighth // 2) for k in range(4))  # 16th burst
            tick += beat
        elif roll < (0.55 if solo else 0.35):
            out.append((tick, eighth))
            tick += eighth
        elif roll < 0.8:
            out.append((tick, beat))
            tick += beat
        elif roll < 0.9:
            out.append((tick, 2 * beat))  # held note: bend/vibrato territory
            tick += 2 * beat
        else:
            tick += eighth
    return out


def _rock_articulation(tone, duration, frame):
    if tone == "target" and duration >= frame.meter.unit_ticks:
        roll = frame.rng.random()
        if roll < 0.15 and duration >= 2 * frame.meter.unit_ticks:
            return "bend_full"  # whole-step bend into a long target (rock solo idiom)
        if roll < 0.3:
            return "bend"
        if roll < 0.45:
            return "glissando"  # slide into the note (realized as a short scale run)
        return "vibrato"
    if tone == "bend_from":
        return "bend"
    return "normal"


ROCK_VOCAB = Vocabulary(
    name="rock",
    cell_rhythm=_rock_rhythm,
    scale_for=rock_scale,
    target_degrees=(1, 5, 3),
    connectors={"scale": 1.0, "repeat": 0.45, "bend": 0.4, "neighbor": 0.35, "chromatic": 0.12},
    stable_degrees=(1, 5),
    open_degrees=(5, 3, 2),
    max_leap=7,
    articulation=_rock_articulation,
)

ROCK_FORMS = (
    FormTemplate(
        "verse_chorus",
        (
            Section("intro", "tacet", 0.0),
            Section("verse", "theme", -0.15, repeat=(1, 2)),
            Section("chorus", "theme", 0.15),
            Section("verse", "variation", -0.1),
            Section("chorus", "theme", 0.2),
            Section("solo", "solo", 0.25, repeat=(1, 2)),
            Section("chorus", "theme", 0.25),
            Section("outro", "variation", -0.1, optional=0.4),
        ),
    ),
    FormTemplate(
        "verse_chorus_bridge",
        (
            Section("verse", "theme", -0.1),
            Section("chorus", "theme", 0.15),
            Section("verse", "variation", -0.1),
            Section("chorus", "theme", 0.2),
            Section("bridge", "variation", -0.05),
            Section("solo", "solo", 0.25, optional=0.3),
            Section("chorus", "theme", 0.25, repeat=(1, 2)),
        ),
    ),
    FormTemplate(
        "riff_song",
        (
            Section("intro", "tacet", 0.1),
            Section("verse", "theme", 0.0),
            Section("chorus", "theme", 0.2),
            Section("solo", "solo", 0.3, repeat=(2, 2)),
            Section("chorus", "theme", 0.2),
        ),
    ),
)
SECTION_VOICING = {"verse": "triad", "bridge": "triad", "outro": "triad"}
ORGAN_SECTIONS = frozenset({"chorus", "bridge", "solo", "outro"})
#: verse/chorus dynamic contrast (verse held back, chorus full, bridge builds,
#: outro fades) — the sectional contrast of verse–chorus form (Covach 2005)
SECTION_DYNAMICS = {
    "intro": (0.92, 0.97),
    "verse": (0.86, 0.9),
    "chorus": (1.0, 1.04),
    "bridge": (0.84, 0.98),
    "solo": (0.98, 1.04),
    "outro": (1.0, 0.72),
}


def _compound(meter) -> bool:
    return meter.denominator == 8 and meter.grouping and all(g == 3 for g in meter.grouping)


def _intensity(frame, section) -> float:
    return max(0.0, min(1.0, frame.dim("energy") + section.intensity))


def _diatonic_third(frame, root_pc: int) -> int:
    for step in (3, 4):
        if (root_pc + step) % 12 in frame.scale_pcs():
            return (root_pc + step) % 12
    return (root_pc + 4) % 12


class ClassicRockEngine(_RockRhythmSection):
    """Reference engine: song form, hooks, pentatonic/blues lead, section voicings."""

    # long-form director section role → section of this idiom
    DIRECTOR_SECTIONS = {
        "introduction": "intro",
        "exposition": "verse",
        "variation": "verse",
        "development": "solo",
        "contrast": "bridge",
        "transition": "bridge",
        "recapitulation": "chorus",
        "climax": "chorus",
        "resolution": "outro",
        "coda": "outro",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(ROCK_FORMS)
        self.improviser = Improviser(ROCK_VOCAB, self.memory)
        self._section = Section("", "theme")
        self._hooks: dict[str, Motif] = {}
        self._hook_cells: dict[str, list[tuple]] = {}
        self._has_organ = False
        self.harmonist = RockHarmonist()
        self._key_offset: int | None = None
        self._phrase_rng = None

    OWNS_PROGRESSION = True

    def counter(self, frame, spec, melody):
        """Lead-guitar answers: short pentatonic fills in the gaps the melody leaves
        (call and response), landing on a chord tone; never over sung notes."""
        if not melody or self._section.melody in ("solo", "tacet"):
            return []
        rng = frame.rng
        low, high = spec.register
        ordered = sorted(melody, key=lambda n: n.tick)
        gaps = []
        for a, b in zip(ordered, ordered[1:]):
            end = a.tick + a.duration
            if b.tick - end >= QUARTER:
                gaps.append((end, b.tick))
        tail_end = ordered[-1].tick + ordered[-1].duration
        if frame.total_ticks - tail_end >= QUARTER:
            gaps.append((tail_end, frame.total_ticks))
        out: list[LineNote] = []
        center = (low + high) // 2
        for start, stop in gaps:
            if rng.random() > 0.65:
                continue  # not every gap is answered
            begin = start + SIXTEENTH
            length = min(stop - begin - SIXTEENTH, 2 * QUARTER)
            if length < EIGHTH * 2:
                continue
            step = SIXTEENTH if rng.random() < 0.4 else EIGHTH
            count = max(2, min(6, length // step))
            target_chord = frame.slot_at(begin + (count - 1) * step).chord
            pcs = rock_scale(frame, target_chord)
            pitch = _near(rng.choice(pcs), center + rng.randint(-3, 5), low, high)
            direction = -1 if rng.random() < 0.65 else 1  # rock fills mostly fall
            for k in range(count):
                tick = begin + k * step
                last = k == count - 1
                if last:
                    tones = [chord_tone(target_chord, d) for d in (1, 3, 5)]
                    tones = [t for t in tones if t is not None]
                    pitch = min(
                        (_near(t, pitch, low, high) for t in tones), key=lambda q: abs(q - pitch)
                    )
                dur = step * (2 if last else 1) - 20
                art = "vibrato" if last and dur >= QUARTER // 2 else "normal"
                velocity = max(1, min(127, ordered[0].velocity - 12 + rng.randint(-4, 4)))
                out.append(LineNote(spec.role, tick, dur, pitch, velocity, art, "fill"))
                pitch = _step(pitch, direction, pcs, low, high)
        frame.count("rock_answer_fills", sum(1 for n in out if n.tone == "fill"))
        return out

    def pad(self, frame, spec):
        """Rock organ: out of the verses (space for the voice), sustained close
        triads under choruses, bridges, solos and outros; it follows the loop's
        chords (including the half-bar push) and holds through each slot."""
        if self._section.name not in ORGAN_SECTIONS:
            frame.count("organ_tacet")
            return []
        low, high = spec.register
        anchor = (low + high) // 2
        out: list[LineNote] = []
        velocity = 46 + round(18 * frame.dim("energy"))
        previous = None
        for slot in frame.slots:
            chord = slot.chord
            third = chord_tone(chord, 3)
            if third is None:
                third = _diatonic_third(frame, chord.root_pc)
            pcs = [chord.root_pc, third, (chord.root_pc + 7) % 12]
            # voice-led close position: each pc nearest the previous voicing's centre
            centre = anchor if previous is None else sum(previous) / len(previous)
            voicing = sorted(_near(pc, centre, low, high) for pc in pcs)
            previous = voicing
            for pitch in voicing:
                out.append(
                    LineNote(
                        spec.role,
                        slot.start_tick,
                        slot.duration_ticks - 20,
                        pitch,
                        velocity,
                        "legato",
                        "chord",
                    )
                )
        frame.count("organ_chords", len(frame.slots))
        return out

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    def _next_section(self) -> str | None:
        form = self.form
        if form.template == "director" or form.position >= len(form.current):
            return None
        return form.current[form.position].name

    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        return self.harmonist.progression(
            key,
            meter,
            measures,
            section,
            rng,
            energy=max(0.0, min(1.0, dims.get("energy", 0.5) + self._section.intensity)),
            next_section=self._next_section(),
            cadence=cadence,
            entry_chord=entry_chord,
            power=section not in SECTION_VOICING or meter.denominator != 4,
        )

    def phrase_key(self, key, section, *, directed):
        """Late "truck-driver" step-up: the last chorus (and what follows) may rise
        a half or whole step, without return (Griffiths 2015). Off under a director,
        which owns the tonal plan."""
        if directed:
            return key
        if (
            self._key_offset is None
            and section == "chorus"
            and self._next_section()
            in (
                None,
                "outro",
            )
        ):
            later_chorus = any(s.name == "chorus" for s in self.form.current[self.form.position :])
            choruses = sum(1 for s in self.form.current if s.name == "chorus")
            if not later_chorus and choruses >= 2 and self._phrase_rng.random() < 0.3:
                self._key_offset = self._phrase_rng.choice((1, 2))
        if not self._key_offset:
            return key
        tonic = key.tonic.transpose_semitones(self._key_offset, prefer_flats=self._key_offset == 1)
        return KeyContext(tonic, key.mode_name)

    def begin_phrase(
        self, phrase_index, dims, rng, director_section=None, key=None, labels=()
    ) -> str:
        self._phrase_rng = rng
        compositions = self.form.compositions
        followed = (
            self.form.follow(phrase_index, director_section, self.DIRECTOR_SECTIONS)
            if director_section
            else None
        )
        self._section = followed or self.form.advance(phrase_index, rng)
        if self.form.compositions != compositions:
            self._hooks = {}  # new song: new verse and chorus melodies
            self._hook_cells = {}
            self._has_organ = rng.random() < 0.5  # line-up decided per song
            self.harmonist.reset()  # and new loops
            self._key_offset = None
        return self._section.name

    def required_roles(self, section: str) -> tuple[str, ...]:
        roles = ("melody",) if section in ("chorus", "solo") else ()
        if self._has_organ and section in ORGAN_SECTIONS:
            roles += ("pad",)  # this song's line-up includes an organ
        # the lead guitar answers the sung line in verses, choruses and bridges
        return roles + (("counter",) if section in ("verse", "chorus", "bridge") else ())

    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        section = self._section
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": section.name}
        hook = self._hooks.get(section.name)
        mode = section.melody
        developed = None
        if hook is None and section.name == "bridge" and "verse" in self._hooks:
            # the bridge develops the verse idea instead of inventing unrelated material
            developed = frame.rng.choice(("inversion", "fragment", "augmentation"))
            cell = self.improviser.vocab.cell_bars * frame.meter.bar_ticks
            hook = develop_motif(self._hooks["verse"], developed, cell)
            mode = "variation"
            frame.count(f"motif_developed_{developed}")
        elif (
            hook is not None
            and section.name == "verse"
            and self.harmonist.uses.get("verse", 0) >= 3
            and frame.rng.random() < 0.5
        ):
            # late verses: the hook is developed rather than restated verbatim
            developed = frame.rng.choice(("fragment", "diminution", "inversion"))
            cell = self.improviser.vocab.cell_bars * frame.meter.bar_ticks
            hook = develop_motif(hook, developed, cell)
            mode = "variation"
            frame.count(f"motif_developed_{developed}")
        result = self.improviser.line(
            frame,
            spec.role,
            spec.register,
            previous_pitch,
            hook if mode in ("theme", "variation") else None,
            mode,
            _intensity(frame, section),
        )
        notes = result.notes
        cell = self.improviser.vocab.cell_bars * frame.meter.bar_ticks
        tonic = frame.key.tonic.pitch_class
        if section.melody == "theme" and section.name not in self._hooks:
            self._hooks[section.name] = result.motif  # the chorus hook returns
            # the literal hook cell (pitches relative to the tonic) is kept too:
            # a returning chorus must be *recognizable*, not only rhythmically similar
            self._hook_cells[section.name] = [
                (n.tick, n.duration, n.pitch - tonic, n.velocity, n.articulation)
                for n in notes
                if n.tick < cell
            ]
        else:
            frame.count("hook_returns" if hook is not None else "new_material")
            stored = self._hook_cells.get(section.name)
            if stored and mode == "theme" and not developed:
                low, high = spec.register
                restated = [
                    LineNote(spec.role, t, d, rel + tonic, v, a, "hook")
                    for t, d, rel, v, a in stored
                ]
                shift = 0
                while restated and max(n.pitch for n in restated) + shift > high:
                    shift -= 12
                while restated and min(n.pitch for n in restated) + shift < low:
                    shift += 12
                restated = [
                    LineNote(
                        n.role,
                        n.tick,
                        n.duration,
                        n.pitch + shift,
                        n.velocity,
                        n.articulation,
                        n.tone,
                    )
                    for n in restated
                    if low <= n.pitch + shift <= high
                ]
                if restated:
                    notes = restated + [n for n in notes if n.tick >= cell]
                    frame.count("hook_literal_returns")
        info = {**result.info, "section": section.name, "candidates": 3}
        if developed:
            info["development"] = developed
        return notes, result.motif, info

    def harmony(self, frame, spec, melody):
        if SECTION_VOICING.get(self._section.name) != "triad" or frame.meter.denominator != 4:
            return super().harmony(frame, spec, melody)
        low, high = spec.register
        notes: list[LineNote] = []
        anchor = (low + high) // 2
        meter = frame.meter
        arpeggiate = frame.rng.random() < 0.45
        for slot in frame.slots:
            chord = slot.chord
            third = chord_tone(chord, 3)
            if third is None:
                third = _diatonic_third(frame, chord.root_pc)
            fifth = (chord.root_pc + 7) % 12
            root = place(chord.root_pc, (low, high - 10), anchor)
            voicing = sorted({root, root + ((third - chord.root_pc) % 12), root + 7, root + 12})
            voicing = [p for p in voicing if low <= p <= high]
            del fifth
            if arpeggiate:
                pattern = voicing + voicing[-2:0:-1]
                for index, tick in enumerate(range(slot.start_tick, slot.end_tick, EIGHTH)):
                    pitch = pattern[index % len(pattern)]
                    velocity = generic._velocity(
                        frame, 0.6, meter.accent_weight(tick % meter.bar_ticks), 8
                    )
                    notes.append(
                        LineNote(spec.role, tick, EIGHTH * 2, pitch, velocity, "legato", "arpeggio")
                    )
                frame.count("arpeggiated_triads")
            else:
                for tick in range(slot.start_tick, slot.end_tick, meter.unit_ticks * 2):
                    velocity = generic._velocity(
                        frame, 0.7, meter.accent_weight(tick % meter.bar_ticks), 8
                    )
                    for pitch in voicing:
                        notes.append(
                            LineNote(
                                spec.role,
                                tick,
                                meter.unit_ticks * 2 - 60,
                                pitch,
                                velocity,
                                "strum",
                                "triad",
                            )
                        )
                frame.count("strummed_triads")
            anchor = root
        return notes

    def bass(self, frame, spec, kicks, previous_pitch):
        if (
            self._section.name not in ("verse", "bridge")
            or frame.rng.random() < 0.5
            or frame.meter.denominator != 4
        ):
            return super().bass(frame, spec, kicks, previous_pitch)
        # melodic bass: root on 1, passing tones walking to the next chord (independent of the kick)
        low, high = spec.register
        beat = frame.meter.unit_ticks
        notes = []
        last = previous_pitch if previous_pitch is not None else low + 7
        pcs = frame.scale_pcs()
        for slot in frame.slots:
            root = place(slot.chord.bass_pc, (low, high), last)
            nxt = frame.next_slot(slot)
            target = place(nxt.chord.bass_pc, (low, high), root) if nxt else root
            beats = list(range(slot.start_tick, slot.end_tick, beat))
            line = [root]
            for _ in beats[1:]:
                direction = 1 if target > line[-1] else -1
                step = line[-1] + direction
                while step % 12 not in pcs and low <= step <= high:
                    step += direction
                line.append(max(low, min(high, step)) if target != line[-1] else line[-1])
            for tick, pitch in zip(beats, line):
                velocity = generic._velocity(
                    frame, 0.75, frame.meter.accent_weight(tick % frame.meter.bar_ticks), 8
                )
                notes.append(
                    LineNote(spec.role, tick, beat - 40, pitch, velocity, "normal", "melodic_bass")
                )
            last = line[-1]
        frame.count("bass_melodic")
        return notes
