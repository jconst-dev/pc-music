"""Progressive Metal engine (metal family).

Research-grounded rules (``docs/music-research.md`` §Progressive Metal);
design decisions are marked *design*:

- Rhythm: "complex rhythms with frequent meter changes and intense
  syncopation" (Wikipedia "Progressive metal"). Polymetre: riff figures
  "cycling over a 4/4 base" — "Everything we do is based around a 4/4 core"
  (Meshuggah; "Metre (music)" — both read only as a tool summary, marked
  unverified in the research table): the guitar/bass riff is a cycle of an odd
  number of sixteenths repeated against the drums' 4/4 until they realign.
  Polyrhythm: "3 evenly spaced notes against 2 (3:2) … hemiola", "4:3"
  (Wikipedia "Polyrhythm"). Metric modulation: "a change in pulse rate
  (tempo) and/or pulse grouping" from a value heard before (Wikipedia
  "Metric modulation") — here the pulse *grouping* changes (the dotted eighth
  becomes the felt beat, 4:3); the core keeps one tempo per activation.
- Djent: "heavily distorted, palm-muted guitar chords, syncopated riffs",
  "polymetric groove", "extended range guitars" with a low B (Wikipedia
  "Djent"; "Seven-string guitar": "detuned riffing while preserving the full
  upper range of the guitar for solos").
- Harmony: "unorthodox harmonies", "dissonance and experimental tones" with
  power chords (Progressive metal); clean sections — "clean channel, and it's
  all beautiful and pretty" (Djent); ballad/acoustic passages (Progressive
  metal). Contrast of "loud aggression" with the "cerebral or quasi-classical"
  side (Progressive metal).
- Solos: "trading solos" (Progressive metal), "virtuosic solos" (Djent).
- Long multi-section forms ("suitelike purpose", Progressive metal / Tool).
- *Design*: the riff's pitch vocabulary (root pedal with b2, b5 and b6 —
  "dissonance"), the extended clean voicings, the half-time snare on 3 in the
  riff sections, the return of the main riff after the clean section.
"""

from __future__ import annotations

from hardware_pulse.music.engines.contracts import (
    EngineInfo,
    EngineStatus,
    GenreEngine,
    TechniqueSupport,
)
from hardware_pulse.music.engines.form import FormPlanner, FormTemplate, Section
from hardware_pulse.music.engines.melodic import Improviser, Vocabulary, _near
from hardware_pulse.music.genres import lines as generic
from hardware_pulse.music.genres.harmony import HarmonySlot, make_choice
from hardware_pulse.music.genres.lines import (
    CLOSED_HAT,
    CRASH,
    HIGH_TOM,
    KICK,
    LOW_TOM,
    MID_TOM,
    RIDE,
    SNARE,
    LineNote,
    Motif,
    PhraseFrame,
)
from hardware_pulse.music.genres.profiles import RoleSpec
from hardware_pulse.music.genres.timing import Meter

S16 = 240
E8 = 480
Q = 960

PROG_METAL_INFO = EngineInfo(
    style_id="progressive_metal",
    label="Progressive Metal",
    family="metal",
    version="0.1.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="progressive_metal",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter", "pad"),
    techniques=(
        "polymetric_riff_cycle",
        "four_four_core",
        "realignment_accent",
        "syncopated_palm_muted_chugs",
        "extended_range_low_b",
        "odd_meter_sections",
        "hemiola_three_against_two",
        "four_against_three",
        "metric_modulation_grouping",
        "dissonant_riff_vocabulary",
        "clean_extended_chords",
        "heavy_clean_contrast",
        "trading_solos",
        "main_riff_return",
    ),
    limitations=(
        "modulação métrica só por agrupamento do pulso: o andamento é fixo por "
        "ativação no núcleo (mudança real de BPM não suportada)",
        "compassos ímpares limitados aos do núcleo (7/8, 5/4); 13/8, 17/16 e 23/16 só "
        "como ciclos do riff sobre 4/4",
        "vocabulário dissonante do riff, voicings limpos e caixa no 3 são decisões de "
        "projeto (fontes descrevem 'dissonance' sem intervalos)",
        "sem voz cantada; guitarra de 7 cordas aproximada pelo registro (Si1)",
        "estilo só manual por padrão (fora de AUTO_GENRES; habilitável no modo automático)",
    ),
)

TECHNIQUES = (
    TechniqueSupport("palm_mute_chug", True, "palm_mute", "nota curta grave", "GM 30"),
    TechniqueSupport("seven_string_low_b", True, None, "registro até Si1 (35)", "GM 30"),
    TechniqueSupport("polymeter", True, None, "ciclo de 16as ≠ compasso", "n/a"),
    TechniqueSupport("hemiola", True, None, "3 contra 2 nos pratos", "n/a"),
    TechniqueSupport("metric_modulation_tempo", False, None, "não escrito", "BPM fixo"),
    TechniqueSupport("eight_string", False, None, "não escrito", "não implementado"),
)

# riff cycle lengths in sixteenths (odd: they cycle against the 16 of a 4/4 bar)
CYCLES = (5, 7, 9, 11, 13)
RIFF_DEGREES = (0, 0, 0, 1, 6, 8, 12)  # root pedal, b2, b5, b6, octave (design)
ODD_METERS = (("7/8", (2, 2, 3)), ("5/4", (3, 2)), ("7/8", (3, 2, 2)))
HEAVY = ("riff", "riff_return", "odd", "bridge")

CLEAN_LOOPS = (
    ((0, "m9"), (8, "maj7#11"), (3, "maj9"), (10, "add9")),
    ((0, "m11"), (5, "m9"), (8, "maj7"), (7, "sus4")),
)
HEAVY_ROOTS = ((0, 0, 1, 0), (0, 0, 8, 6), (0, 3, 1, 0), (0, 0, 0, 1))

INTRO = Section("intro", "tacet", -0.05)
RIFF = Section("riff", "theme", 0.1, repeat=(2, 2))
CLEAN = Section("clean", "theme", -0.25, repeat=(2, 2))
ODD = Section("odd", "variation", 0.15)
BRIDGE = Section("bridge", "variation", 0.1)  # polyrhythm + metric modulation
SOLO = Section("solo", "solo", 0.3, repeat=(2, 2))  # guitar, then keys
RIFF_RETURN = Section("riff_return", "theme", 0.25)
OUTRO = Section("outro", "tacet", -0.1)

PROG_METAL_FORMS = (
    FormTemplate("epic", (INTRO, RIFF, CLEAN, ODD, SOLO, BRIDGE, RIFF_RETURN, CLEAN, OUTRO)),
    FormTemplate("djent", (INTRO, RIFF, BRIDGE, CLEAN, RIFF_RETURN, SOLO, RIFF_RETURN, OUTRO)),
    FormTemplate("suite", (INTRO, CLEAN, RIFF, ODD, CLEAN, SOLO, BRIDGE, RIFF_RETURN, OUTRO)),
)
SECTION_DYNAMICS = {
    "intro": (0.7, 0.9),
    "riff": (1.05, 1.05),
    "clean": (0.65, 0.7),
    "odd": (1.0, 1.05),
    "bridge": (0.95, 1.1),
    "solo": (1.0, 1.1),
    "riff_return": (1.1, 1.15),
    "outro": (0.8, 0.5),
}


def prog_metal_scale(frame, chord) -> tuple[int, ...]:
    """The key's mode filtered by the current chord (Music Theory Core: chord
    tones and available tensions, ``theory.tensions.available``) plus the
    chord tones; heavy sections add the b2 *of the chord root* — the same
    degree the riff plays over that root (root + 1), so melody and riff agree."""
    from hardware_pulse.music.theory.tensions import available

    chord_pcs = set(chord.structure.pitch_classes)
    pcs = {pc for pc in frame.scale_pcs() if available(pc, chord_pcs, chord.root_pc)}
    pcs |= chord_pcs
    if frame.section in HEAVY:
        pcs.add((chord.root_pc + 1) % 12)
    return tuple(sorted(pcs))


def _pmt_rhythm(frame, mode, rng, intensity):
    cell = 2 * frame.meter.bar_ticks
    out, tick = [], 0
    if mode == "solo":
        while tick < cell - Q:
            r = rng.random()
            if r < 0.3 + 0.3 * intensity:
                n = rng.choice((5, 6, 7))  # odd groupings inside the beat (quintuplets…)
                for k in range(n):
                    out.append((tick + k * Q // n, Q // n))
                tick += Q
            elif r < 0.7:
                for k in range(4):
                    out.append((tick + k * S16, S16))
                tick += Q
            else:
                out.append((tick, 3 * E8))
                tick += 3 * E8
        return out
    while tick < cell - Q:
        length = rng.choice((E8, Q, 3 * E8, 3 * S16))  # syncopated phrasing
        out.append((tick, length))
        tick += length
    return out


def _pmt_articulation(tone, duration, frame):
    if tone == "target" and duration >= Q:
        return "vibrato"
    if duration < S16 + 1:
        return "legato"
    return "accent" if tone == "target" else "normal"


PMT_VOCAB = Vocabulary(
    name="progressive_metal",
    cell_rhythm=_pmt_rhythm,
    scale_for=prog_metal_scale,
    target_degrees=(1, 5, 9, 3),
    connectors={"scale": 1.0, "chromatic": 0.35, "arpeggio": 0.4, "neighbor": 0.3},
    stable_degrees=(1, 5),
    open_degrees=(9, 5, 2),
    max_leap=10,
    articulation=_pmt_articulation,
    breath_ticks=480,
    solo_register_lift=7,
)


class ProgressiveMetalEngine(GenreEngine):
    """Polymetric djent riffs over a 4/4 core, odd-meter sections, hemiola and
    metric modulation by pulse grouping, clean extended-chord sections, traded
    solos and the return of the main riff."""

    info = PROG_METAL_INFO
    OWNS_PROGRESSION = True
    DIRECTOR_SECTIONS = {
        "introduction": "intro",
        "exposition": "riff",
        "variation": "riff",
        "development": "odd",
        "transition": "bridge",
        "contrast": "clean",
        "climax": "solo",
        "recapitulation": "riff_return",
        "resolution": "riff_return",
        "coda": "outro",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(PROG_METAL_FORMS)
        self.improviser = Improviser(PMT_VOCAB, self.memory)
        self._section = Section("", "tacet")
        self._cycle = 7
        self._riff: tuple[tuple[int, int, int], ...] = ()
        self._roots = HEAVY_ROOTS[0]
        self._clean = CLEAN_LOOPS[0]
        self._odd = ODD_METERS[0]
        self._hooks: dict[str, Motif] = {}
        self._riff_phase = 0  # sixteenths of the cycle carried across phrases
        self._next_phase = 0
        self._section_phrase = 0
        self._previous_name = ""
        self._last_role: str | None = None
        self._role_changed = True
        self._song_key = None
        self._pending_key = None
        self._energy = 0.5
        self.director_log: list[dict[str, object]] = []

    # ------------------------------------------------------------ planning
    def _new_song(self, rng) -> None:
        self._cycle = rng.choice(CYCLES)
        self._riff = self._compose_riff(rng, self._cycle)
        self._roots = rng.choice(HEAVY_ROOTS)
        self._clean = rng.choice(CLEAN_LOOPS)
        self._odd = rng.choice(ODD_METERS)
        self._hooks = {}
        self._riff_phase = 0
        self._next_phase = 0

    @staticmethod
    def _compose_riff(rng, cycle: int) -> tuple[tuple[int, int, int], ...]:
        """One cycle of ``cycle`` sixteenths: (offset, length, degree) chugs
        and rests; the cycle opens with an accented root (its downbeat)."""
        events = [(0, 1, 0)]
        t = 1
        while t < cycle:
            if rng.random() < 0.3:
                t += 1  # a rest: the syncopation
                continue
            length = 1 if rng.random() < 0.75 else 2
            length = min(length, cycle - t)
            events.append((t, length, rng.choice(RIFF_DEGREES)))
            t += length
        return tuple(events)

    def begin_phrase(
        self, phrase_index, dims, rng, director_section=None, key=None, labels=()
    ) -> str:
        compositions = self.form.compositions
        followed = (
            self.form.follow(phrase_index, director_section, self.DIRECTOR_SECTIONS)
            if director_section
            else None
        )
        self._section = followed or self.form.advance(phrase_index, rng)
        # every role of a phrase reads the same phase; it advances only here
        self._riff_phase = self._next_phase
        new_song = self.form.compositions != compositions
        if new_song or not self._riff:
            self._new_song(rng)
        name = self._section.name
        if director_section:
            self._role_changed = new_song or director_section != self._last_role
            self.director_log.append(
                {
                    "phrase": phrase_index,
                    "role": director_section,
                    "section": name,
                    "boundary": "composition"
                    if new_song
                    else "section"
                    if self._role_changed
                    else "phrase",
                }
            )
            self._last_role = director_section
        else:
            self._role_changed = True
        first = name != self._previous_name or new_song
        self._section_phrase = 0 if first else self._section_phrase + 1
        if first and name in ("riff", "riff_return"):
            self._riff_phase = self._next_phase = 0  # a section restarts the cycle
        self._previous_name = name
        self._energy = max(0.0, min(1.0, dims.get("energy", 0.5) + self._section.intensity))
        return name

    def required_roles(self, section: str) -> tuple[str, ...]:
        if section == "solo":
            return ("melody", "pad")
        if section == "clean":
            return ("melody", "pad")
        return () if section in ("intro", "outro") else ("melody",)

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    def phrase_meter(self, meter, section, *, directed):
        """The odd section changes the meter ("frequent meter changes"); the
        riff sections keep the 4/4 core under the polymetric riff."""
        if directed or section != "odd" or meter.label != "4/4":
            return meter
        text, grouping = self._odd
        return Meter.parse(text, grouping)

    def phrase_key(self, key, section, *, directed):
        if not directed:
            return key
        if self._song_key is None or self._role_changed or key == self._song_key:
            if self._pending_key is not None and key == self._pending_key:
                self.director_log.append({"key_change_applied": str(key.tonic.name)})
            self._song_key = key
            self._pending_key = None
            return key
        if key != self._pending_key:
            self.director_log.append({"key_change_deferred": str(key.tonic.name)})
        self._pending_key = key
        return self._song_key

    # ------------------------------------------------------------- harmony
    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        tonic = key.tonic.pitch_class
        bar = meter.bar_ticks
        if section in ("clean", "solo"):
            chords = [self._clean[i % len(self._clean)] for i in range(measures)]
        else:
            chords = [(self._roots[i % len(self._roots)], "power") for i in range(measures)]
        slots = []
        for i, (offset, spec) in enumerate(chords):
            choice = make_choice(
                key,
                (tonic + offset) % 12,
                spec,
                degree=None,
                function="T" if offset == 0 else "PD",
                device="clean" if section in ("clean", "solo") else "riff_pedal",
            )
            slots.append(HarmonySlot(i * bar, bar, choice, reasons=(f"prog_metal:{section}",)))
        if entry_chord is not None and slots:
            root_pc, spec, device = entry_chord
            first = slots[0]
            slots[0] = HarmonySlot(
                first.start_tick,
                first.duration_ticks,
                make_choice(key, root_pc, spec, degree=None, function="D-prep", device=device),
                reasons=(f"preparação da modulação: {device}",),
            )
        return tuple(slots), {
            "entry_chord": None,
            "cadence": "modal",
            "cadence_forced": False,
            "chords_per_bar": 1,
            "skeleton": tuple(o for o, _ in chords),
            "candidates": 1,
            "selected_score": 1.0,
            "prog_metal_cycle": self._cycle,
            "prog_metal_meter": f"{meter.label} {meter.grouping_label}",
            "prog_metal_section": section,
        }

    # -------------------------------------------------------------- riff
    def _riff_notes(self, frame, role, low, high, tone):
        """The polymetric riff: the cycle repeats across the phrase regardless
        of the barline, starting where the previous phrase left it."""
        total = frame.total_ticks
        notes = []
        cycle_ticks = self._cycle * S16
        phase = self._riff_phase * S16
        t0 = -phase
        while t0 < total:
            for offset, length, degree in self._riff:
                tick = t0 + offset * S16
                if tick < 0 or tick >= total:
                    continue
                root_pc = frame.slot_at(tick).chord.root_pc
                root = _near(root_pc, low + 4, low, min(high, low + 11))
                pitch = root + degree
                accent = offset == 0
                notes.append(
                    LineNote(
                        role,
                        tick,
                        length * S16 - 30,
                        pitch,
                        generic._velocity(
                            frame, 0.9 if accent else 0.74, 1.0 if accent else 0.6, 6
                        ),
                        "accent" if accent else "palm_mute",
                        tone,
                    )
                )
                if accent:
                    frame.count("riff_cycle_starts")
                    if tick % frame.meter.bar_ticks == 0 and tick:
                        frame.count("riff_realignments")
            t0 += cycle_ticks
        self._next_phase = ((total + phase) // S16) % self._cycle
        return notes

    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        low, high = spec.register
        name = self._section.name
        if name in ("riff", "riff_return", "bridge") and frame.meter.label == "4/4":
            notes = self._riff_notes(frame, spec.role, low, high, "chug")
            # power-chord fifth on the accented cycle starts (djent chord)
            notes += [
                LineNote(
                    n.role,
                    n.tick,
                    n.duration,
                    n.pitch + 7,
                    n.velocity,
                    n.articulation,
                    "chug_fifth",
                )
                for n in notes
                if n.articulation == "accent" and n.pitch + 7 <= high
            ]
            return notes
        if name == "odd":
            return self._group_chugs(frame, spec)
        # clean: arpeggiated extended chords (clean channel)
        notes = []
        centre = (low + high) / 2 + 6
        for slot in frame.slots:
            tones = sorted(
                {_near(pc, centre, low, high) for pc in slot.chord.structure.pitch_classes}
            )
            for k, t in enumerate(
                range(slot.start_tick, slot.start_tick + slot.duration_ticks, E8)
            ):
                notes.append(
                    LineNote(
                        spec.role,
                        t,
                        Q,
                        tones[k % len(tones)],
                        generic._velocity(frame, 0.55, 0.6, 6),
                        "normal",
                        "clean_arpeggio",
                    )
                )
        frame.count("clean_bars", frame.measures)
        return notes

    def _group_chugs(self, frame, spec):
        """Odd-meter section: chugs on every unit, accents on the group starts."""
        low, high = spec.register
        meter = frame.meter
        notes = []
        for b in range(frame.measures):
            start = b * meter.bar_ticks
            root = _near(frame.slot_at(start).chord.root_pc, low + 4, low, low + 11)
            for t in range(0, meter.bar_ticks, meter.unit_ticks if meter.denominator == 8 else E8):
                accent = t in meter.group_starts
                for p in (root, root + 7) if accent else (root,):
                    notes.append(
                        LineNote(
                            spec.role,
                            start + t,
                            (meter.unit_ticks if meter.denominator == 8 else E8) - 30,
                            p,
                            generic._velocity(frame, 0.9 if accent else 0.72, 1.0, 6),
                            "accent" if accent else "palm_mute",
                            "odd_chug",
                        )
                    )
        frame.count("odd_meter_bars", frame.measures)
        return notes

    # ---------------------------------------------------------------- bass
    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        low, high = spec.register
        name = self._section.name
        if name in ("riff", "riff_return", "bridge") and frame.meter.label == "4/4":
            notes = [
                LineNote(
                    spec.role, n.tick, n.duration, n.pitch, n.velocity, "normal", "riff_unison"
                )
                for n in self._riff_notes(frame, spec.role, low, high, "riff_unison")
            ]
            return notes
        notes = []
        for slot in frame.slots:
            root = _near(slot.chord.root_pc, low + 5, low, high)
            step = Q if name == "clean" else E8
            for t in range(slot.start_tick, slot.start_tick + slot.duration_ticks, step):
                notes.append(
                    LineNote(
                        spec.role,
                        t,
                        step - 40,
                        root,
                        generic._velocity(frame, 0.78, 0.7, 6),
                        "normal",
                        "root",
                    )
                )
        return notes

    # --------------------------------------------------------------- drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        """4/4 core: hats/ride on the quarter grid, half-time snare on 3
        (*design*), kick doubling the riff's cycle starts (the polymeter is
        heard between cymbals and kick). Bridge: 3:2 hemiola on the crash and
        a 4:3 pulse-grouping change (dotted eighths) in its second half."""
        bar = frame.meter.bar_ticks
        name = self._section.name
        notes, kicks = [], []

        def hit(tick, pitch, base, weight, tone="drum"):
            notes.append(
                LineNote(
                    spec.role,
                    tick,
                    90,
                    pitch,
                    generic._velocity(frame, base, weight, 8),
                    "normal",
                    tone,
                )
            )
            if pitch == KICK:
                kicks.append(tick)

        total = frame.total_ticks
        if name == "odd":
            meter = frame.meter
            for b in range(frame.measures):
                start = b * bar
                for g, t in enumerate(meter.group_starts):
                    hit(
                        start + t,
                        KICK if g == 0 else SNARE if g == len(meter.group_starts) - 1 else KICK,
                        0.9,
                        1.0,
                        "group",
                    )
                for t in range(0, bar, meter.unit_ticks if meter.denominator == 8 else E8):
                    hit(start + t, CLOSED_HAT, 0.5, 0.6, "time")
            frame.count("odd_meter_drum_bars", frame.measures)
            return notes, tuple(sorted(set(kicks)))
        if name in ("clean", "intro", "outro") and self._energy < 0.45:
            for b in range(frame.measures):
                hit(b * bar, KICK, 0.6, 1.0)
                for t in range(0, bar, Q):
                    hit(b * bar + t, RIDE, 0.4, 0.6, "time")
                hit(b * bar + 2 * Q, SNARE, 0.45, 0.6, "cross_stick")
            return notes, tuple(sorted(set(kicks)))
        for b in range(frame.measures):
            start = b * bar
            for t in range(0, bar, Q):
                hit(start + t, RIDE if name != "riff" else CLOSED_HAT, 0.6, 1.0, "time")
            hit(start + 2 * Q, SNARE, 0.95, 1.0, "half_time")
        if name in ("riff", "riff_return", "bridge"):
            cycle_ticks = self._cycle * S16
            for t in range(-(self._riff_phase * S16), total, cycle_ticks):
                if t >= 0:
                    hit(t, KICK, 0.9, 1.0, "riff_kick")
        else:
            for b in range(frame.measures):
                hit(b * bar, KICK, 0.9, 1.0)
                hit(b * bar + 2 * Q + E8, KICK, 0.8, 0.8)
        if name == "bridge":
            half = total // 2
            for b in range(frame.measures // 2):
                start = b * bar
                for k in range(3):  # 3 evenly spaced against the 2 half notes
                    hit(start + k * (bar // 3), CRASH, 0.75, 0.8, "hemiola")
            frame.count("hemiola_bars", frame.measures // 2)
            for t in range(half, total, 3 * S16):  # dotted eighths: 4 against 3 beats
                hit(t, CLOSED_HAT, 0.65, 0.8, "metric_modulation")
            frame.count("metric_modulation_pulses", len(range(half, total, 3 * S16)))
        last = (frame.measures - 1) * bar
        toms = (SNARE, HIGH_TOM, MID_TOM, LOW_TOM)
        for k, t in enumerate(range(last + 3 * Q, last + bar, S16)):
            hit(t, toms[k], 0.85, 0.7, "fill")
        return notes, tuple(sorted(set(kicks)))

    # -------------------------------------------------------------- melody
    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        section = self._section
        name = section.name
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": name}
        source = "riff" if name == "riff_return" else name
        hook = self._hooks.get(source) if name != "solo" else previous_motif
        result = self.improviser.line(
            frame,
            spec.role,
            spec.register,
            previous_pitch,
            hook,
            section.melody,
            self._energy,
            develop=name == "solo",
        )
        if section.melody == "theme" and source not in self._hooks:
            self._hooks[source] = result.motif
        elif hook is not None and name != "solo":
            frame.count(f"{source}_theme_returns")
        notes = list(result.notes)
        if name == "solo":
            # trading solos: guitar takes the first phrase, keys the second
            frame.count(
                "solo_guitar_phrases" if self._section_phrase % 2 == 0 else "solo_keys_phrases"
            )
            if self._section_phrase % 2 == 1:
                notes = []  # the keyboard (pad role) answers
        return notes, result.motif, {**result.info, "section": name, "candidates": 3}

    def pad(self, frame, spec):
        """Clean sections: sustained extended chords. Solo: in the keyboard's
        phrase it plays the solo line itself (trading solos)."""
        name = self._section.name
        low, high = spec.register
        if name == "solo" and self._section_phrase % 2 == 1:
            rng = frame.rng
            pcs = sorted(set(prog_metal_scale(frame, frame.slots[0].chord)))
            pitch = _near(frame.key.tonic.pitch_class, (low + high) / 2 + 6, low, high)
            notes = []
            t = 0
            while t < frame.total_ticks - S16:
                idx = min(range(len(pcs)), key=lambda i: abs(pcs[i] - pitch % 12))
                pitch = _near(pcs[(idx + rng.choice((-1, 1, 1, 2))) % len(pcs)], pitch, low, high)
                notes.append(
                    LineNote(
                        spec.role,
                        t,
                        S16 - 10,
                        pitch,
                        generic._velocity(frame, 0.78, 0.7, 6),
                        "legato",
                        "keys_solo",
                    )
                )
                t += S16 if rng.random() < 0.8 else E8
            frame.count("keys_solo_notes", len(notes))
            return notes
        if name not in ("clean", "solo"):
            return []
        centre = (low + high) / 2
        out = []
        for slot in frame.slots:
            voicing = sorted(
                {_near(pc, centre, low, high) for pc in slot.chord.structure.pitch_classes}
            )
            centre = sum(voicing) / len(voicing)
            for p in voicing:
                out.append(
                    LineNote(
                        spec.role, slot.start_tick, slot.duration_ticks - 20, p, 46, "legato", "pad"
                    )
                )
        return out
