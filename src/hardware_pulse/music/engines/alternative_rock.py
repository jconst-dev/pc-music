"""Alternative Rock engine (catalog order after Progressive Rock).

Research-grounded rules (``docs/music-research.md`` §Alternative Rock), each
with its source; design decisions are marked *design*:

- Dynamic form: "signature quiet verse / loud chorus" with "subdued verses
  that are founded on [the] bass patterns and [the] drums" and peaks "achieved
  through the addition of distorted guitars" (Wikipedia "Doolittle (album)");
  "alternating between soft and loud sections became a genre convention"
  (Wikipedia "Grunge"). Sometimes "the loud part occurs in the verses" with a
  "more gradual" build-up (Doolittle, "Gouge Away") — the ``loud_verse`` form.
  Stop-start hits ("beat-beat-beat-bang", Doolittle) and an "extended coda".
- Harmony: "non-functional roots of major triads on I, bIII, IV, and bVI"
  (Everett 2004, MTO 10.4, citing "Smells Like Teen Spirit"); the Aeolian
  "bVI - bVII - I cadence" and double-plagal bVII–IV–I (Everett); I–bVII–I
  neighbour "over a stationary tonic pedal" (Everett); pedal under moving
  triads ("C# pedal", Doolittle "Crackity Jones"); chromatic mediants — roots a
  third apart with one common tone (Wikipedia "Chromatic mediant", L/P/R in
  "Neo-Riemannian theory"); the "Hendrix chord" 7#9 as colour (Doolittle,
  "Tame"); "more dissonant harmonies" (Grunge).
- Texture: power chords and "chiming riffs", fuzz and feedback (Wikipedia
  "Alternative rock"); "clean, shimmering and arpeggiated" jangle guitar
  (Wikipedia "Jangle pop"); eighth-note downstrokes (Doolittle); drop-D drone
  on the low D string (Wikipedia "Drop D tuning").
- Bass: "melodic basslines" that take "a melodic role" (Wikipedia
  "Post-punk"), three-note bass patterns under the verse (Doolittle).
- Melody: pentatonic line "thoroughly melodic" over the chords; "tonic status
  is suggested by metric assertion" (Everett) — the line is not bound to the
  chord tones (melody-harmony independence; *design*: pentatonic + chord).
- Modulation: "verses or choruses may appear in successively higher keys,
  normally a half-step or whole-step apart" (Everett) — the last chorus may
  lift; the engine uses it as an option, not a rule.
- *Design*: sus2/add9 colour in the quiet verse arpeggios (no source read
  names these chords for the genre; they are open-string sonorities chosen to
  contrast with the chorus power chords) and the feedback drone counter-line.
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
    place,
)
from hardware_pulse.music.genres.profiles import RoleSpec
from hardware_pulse.music.theory import KeyContext

S16 = 240
E8 = 480
Q = 960
SIDE_STICK = 37

ALT_INFO = EngineInfo(
    style_id="alternative_rock",
    label="Alternative Rock",
    family="rock",
    version="0.1.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="alternative_rock",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter"),
    techniques=(
        "quiet_verse_loud_chorus",
        "loud_verse_gradual_build",
        "stop_start_hits",
        "extended_coda",
        "non_functional_major_roots",
        "aeolian_bvi_bvii_i",
        "double_plagal",
        "tonic_pedal_neighbour",
        "chromatic_mediant_loop",
        "hendrix_chord_colour",
        "jangle_arpeggios",
        "downstroke_power_chords",
        "drop_d_drone",
        "melodic_bass_pattern",
        "pentatonic_melody_over_chords",
        "truck_driver_lift",
        "feedback_drone",
    ),
    limitations=(
        "compasso especializado: 4/4; outros compassos usam o compositor genérico "
        "com aviso (alt_meter_unsupported)",
        "fuzz, feedback e drop D aproximados: GM 30 (distorção), nota longa aguda "
        "como 'feedback', drone na corda D; sem afinação real nem efeitos",
        "sem voz cantada: a linha vocal é tocada por guitarra/lead",
        "sus2/add9 no verso e drone de feedback são decisões de projeto, não fatos "
        "documentados do gênero",
        "Temperley, de Clercq & Temperley e Osborn (MTO) inacessíveis: sem dados de "
        "frequência de acordes nem forma 'terminally climactic'",
        "estilo só manual (fora da seleção automática) até avaliação auditiva",
    ),
)

TECHNIQUES = (
    TechniqueSupport("jangle_arpeggio", True, "normal", "notas arpejadas", "guitarra limpa GM 28"),
    TechniqueSupport("power_chord_downstrokes", True, "accent", "díades 1-5-8", "GM 30"),
    TechniqueSupport("feedback", True, "legato", "nota aguda sustentada", "aproximado"),
    TechniqueSupport("drop_d", True, None, "drone em D2 quando a tônica é D", "afinação não real"),
    TechniqueSupport("fuzz", False, None, "não escrito", "depende do programa GM"),
)

# -------------------------------------------------------------- harmony
# (semitones over tonic, quality) per bar. Sources in the module docstring.
LOOPS = {
    "non_functional": ((0, "maj"), (5, "maj"), (3, "maj"), (8, "maj")),  # I IV bIII bVI
    "aeolian_cadence": ((0, "min"), (8, "maj"), (10, "maj"), (0, "min")),  # i bVI bVII i
    "double_plagal": ((10, "maj"), (5, "maj"), (0, "maj"), (0, "maj")),  # bVII IV I
    "pedal_neighbour": ((0, "maj"), (10, "maj"), (0, "maj"), (10, "maj")),  # I bVII over pedal
    "mediant": ((0, "maj"), (4, "maj"), (0, "maj"), (8, "maj")),  # chromatic mediants (L)
    "minor_mediant": ((0, "min"), (3, "maj"), (8, "maj"), (5, "min")),
}
MAJOR_FAMILIES = ("non_functional", "double_plagal", "pedal_neighbour", "mediant")
MINOR_FAMILIES = ("aeolian_cadence", "minor_mediant", "non_functional")
MINOR_MODES = ("aeolian", "natural_minor", "dorian", "phrygian")
PEDAL_FAMILIES = ("pedal_neighbour",)
MAJOR_PENT = (0, 2, 4, 7, 9)
MINOR_PENT = (0, 3, 5, 7, 10)

# ---------------------------------------------------------------- form
INTRO = Section("intro", "tacet", -0.15)
VERSE = Section("verse", "theme", -0.25)  # quiet: bass + drums + clean guitar
PRE = Section("pre_chorus", "variation", -0.05)  # build-up
CHORUS = Section("chorus", "theme", 0.3)  # loud: distorted guitars enter
BRIDGE = Section("bridge", "variation", -0.1)
LOUD_VERSE = Section("loud_verse", "theme", 0.2)
CODA = Section("coda", "tacet", 0.2, repeat=(2, 2))  # extended coda

ALT_FORMS = (
    FormTemplate("quiet_loud", (INTRO, VERSE, CHORUS, VERSE, CHORUS, BRIDGE, CHORUS, CODA)),
    FormTemplate("build", (INTRO, VERSE, PRE, CHORUS, VERSE, PRE, CHORUS, BRIDGE, CHORUS, CODA)),
    FormTemplate("loud_verse", (INTRO, VERSE, LOUD_VERSE, BRIDGE, VERSE, LOUD_VERSE, CODA)),
)
LOUD = ("chorus", "loud_verse", "coda")
SECTION_DYNAMICS = {
    "intro": (0.8, 0.85),
    "verse": (0.65, 0.7),
    "pre_chorus": (0.7, 1.0),  # gradual build
    "chorus": (1.15, 1.15),
    "loud_verse": (0.8, 1.15),
    "bridge": (0.7, 0.8),
    "coda": (1.15, 0.9),
}
LIFT_PROBABILITY = 0.35


def _minor(key) -> bool:
    return key.mode_name in MINOR_MODES


def alt_scale(frame, chord) -> tuple[int, ...]:
    """The key's pentatonic plus the chord's tones: the melody keeps its own
    pentatonic identity over non-functional changes (Everett)."""
    tonic = frame.key.tonic.pitch_class
    degrees = MINOR_PENT if _minor(frame.key) else MAJOR_PENT
    from hardware_pulse.music.theory.tensions import available

    chord_pcs = set(chord.structure.pitch_classes)
    pent = {(tonic + d) % 12 for d in degrees}
    # Music Theory Core: a pentatonic note stays if it is a chord tone or an
    # available tension of the current chord (theory.tensions); avoid notes
    # (e.g. the 4th over a major chord, b9 over a dominant) are left out. This
    # keeps the pentatonic identity where the chord allows it.
    keep = {pc for pc in pent if available(pc, chord_pcs, chord.root_pc)}
    return tuple(sorted(keep | chord_pcs))


def _alt_rhythm(frame, mode, rng, intensity):
    cell = 2 * frame.meter.bar_ticks
    out, tick = [], 0
    loud = frame.section in LOUD
    while tick < cell - Q:
        if loud:
            length = rng.choice((E8, Q, Q, 3 * E8))  # shouted, sustained
        else:
            length = rng.choice((E8, E8, Q, 2 * Q))  # subdued, conversational
        out.append((tick, length))
        tick += length
        if not loud and rng.random() < 0.2:
            tick += E8  # breath
    return out


def _alt_articulation(tone, duration, frame):
    if frame.section in LOUD and tone == "target":
        return "accent"
    return "legato" if duration >= Q else "normal"


ALT_VOCAB = Vocabulary(
    name="alternative_rock",
    cell_rhythm=_alt_rhythm,
    scale_for=alt_scale,
    target_degrees=(1, 5, 3),
    connectors={"scale": 1.0, "repeat": 0.5, "neighbor": 0.3, "arpeggio": 0.3},
    stable_degrees=(1, 5),
    open_degrees=(5, 2),
    max_leap=7,
    articulation=_alt_articulation,
    breath_ticks=480,
)


class AlternativeRockEngine(GenreEngine):
    """Quiet verses on bass and drums, loud choruses with distorted guitars,
    non-functional / mediant / Aeolian loops, melodic bass, jangle arpeggios."""

    info = ALT_INFO
    OWNS_PROGRESSION = True
    DIRECTOR_SECTIONS = {
        "introduction": "intro",
        "exposition": "verse",
        "variation": "verse",
        "development": "bridge",
        "transition": "pre_chorus",
        "contrast": "bridge",
        "climax": "chorus",
        "recapitulation": "chorus",
        "resolution": "chorus",
        "coda": "coda",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(ALT_FORMS)
        self.improviser = Improviser(ALT_VOCAB, self.memory)
        self._section = Section("", "tacet")
        self._loops: dict[str, tuple] = {}
        self._hooks: dict[str, Motif] = {}
        self._bass_cells: dict[str, tuple[int, ...]] = {}
        self._pedals: dict[str, bool] = {}
        self._lift = 0
        self._lift_applied = False
        self._chorus_count = 0
        self._chorus_total = 0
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
        self._loops = {}
        self._hooks = {}
        self._bass_cells = {}
        self._pedals = {}
        self._lift = rng.choice((1, 2)) if rng.random() < LIFT_PROBABILITY else 0
        self._chorus_count = 0
        self._chorus_total = sum(1 for s in self.form.current if s.name == "chorus")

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
        new_song = self.form.compositions != compositions
        if new_song:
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
        if name == "chorus" and first:
            self._chorus_count += 1
        self._previous_name = name
        self._energy = max(0.0, min(1.0, dims.get("energy", 0.5) + self._section.intensity))
        return name

    def required_roles(self, section: str) -> tuple[str, ...]:
        return () if section in ("intro", "coda") else ("melody",)

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    def _last_chorus(self) -> bool:
        return (
            self._section.name == "chorus"
            and self._chorus_total > 1
            and self._chorus_count == self._chorus_total
        )

    def phrase_key(self, key, section, *, directed):
        """Truck-driver lift (Everett): with ``_lift`` the last chorus (and the
        coda after it) move a half or whole step up. Director keys change at
        section boundaries only."""
        if directed:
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
        if self._lift and (self._last_chorus() or (section == "coda" and self._lift_applied)):
            self._lift_applied = True
            tonic = key.tonic.transpose_semitones(self._lift, prefer_flats=True)
            return KeyContext(tonic, key.mode_name)
        if section not in ("chorus", "coda"):
            self._lift_applied = False
        return key

    # ------------------------------------------------------------- harmony
    def _family(self, key, section, rng, dims):
        if section in self._loops:
            return self._loops[section], True
        source = {"loud_verse": "verse", "coda": "chorus", "pre_chorus": "bridge"}.get(section)
        if source in self._loops and rng.random() < 0.6:
            self._loops[section] = self._loops[source]
            return self._loops[source], True
        families = MINOR_FAMILIES if _minor(key) else MAJOR_FAMILIES
        used = {f for f, _ in self._loops.values()}
        options = [f for f in families if f not in used] or list(families)
        family = rng.choice(options)
        self._loops[section] = (family, LOOPS[family])
        return self._loops[section], False

    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        (family, loop), returned = self._family(key, section, rng, dims)
        bars = [loop[i % len(loop)] for i in range(measures)]
        loud = section in LOUD
        color = None
        specs = []
        for i, (offset, quality) in enumerate(bars):
            if loud:
                spec = "power"
            elif quality == "maj":
                spec = "add9" if i % 2 == 0 else "sus2"  # design: open colour
            else:
                spec = "madd9" if i % 2 == 0 else "min"
            specs.append(spec)
        # the "Hendrix chord" as a colour on the I in a loud section, once
        if section == "chorus" and dims.get("tension", 0.5) > 0.75 and not _minor(key):
            for i, (offset, _) in enumerate(bars):
                if offset == 0:
                    specs[i] = "7#9"
                    color = "7#9"
                    break
        cadence_used = None
        if cadence is not None and measures >= 2:
            # Aeolian bVI–bVII–I or double-plagal bVII–IV–I cadence (Everett)
            if cadence == "authentic":
                bars[-2:] = [(10, "maj"), (0, "maj")]
                specs[-2:] = ["power" if loud else "add9"] * 2
            cadence_used = cadence
        tonic = key.tonic.pitch_class
        # the pedal is a property of the section's loop: fixed when it returns
        if section not in self._pedals:
            self._pedals[section] = family in PEDAL_FAMILIES or (not loud and rng.random() < 0.25)
        pedal = self._pedals[section]
        slots = []
        for i, ((offset, _), spec) in enumerate(zip(bars, specs)):
            choice = make_choice(
                key,
                (tonic + offset) % 12,
                spec,
                degree=None,
                function="T" if offset == 0 else "PD",
                device=family,
                bass_pc=tonic if pedal else None,
            )
            slots.append(
                HarmonySlot(
                    i * meter.bar_ticks, meter.bar_ticks, choice, reasons=(f"alt:{family}",)
                )
            )
        if entry_chord is not None and slots:
            root_pc, spec, device = entry_chord
            first = slots[0]
            slots[0] = HarmonySlot(
                first.start_tick,
                first.duration_ticks,
                make_choice(key, root_pc, spec, degree=None, function="D-prep", device=device),
                reasons=(f"preparação da modulação: {device}",),
            )
        self._pedal = pedal
        return tuple(slots), {
            "entry_chord": None,
            "cadence": cadence_used or family,
            "cadence_forced": cadence_used is not None,
            "chords_per_bar": 1,
            "skeleton": tuple(o for o, _ in bars),
            "candidates": 1,
            "selected_score": 1.0,
            "alt_family": family,
            "alt_loop_returned": returned,
            "alt_loud": loud,
            "alt_pedal": pedal,
            "alt_color": color,
            "alt_lift": self._lift if self._lift_applied else 0,
        }

    # ------------------------------------------------------------- guitars
    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        """Quiet sections: clean jangle arpeggios of the chord (open colours).
        Loud sections: eighth-note downstroke power chords. Stop-start hits at
        the end of a pre-chorus."""
        if frame.meter.label != "4/4":
            frame.count("alt_meter_unsupported")
            return generic.compose_harmony(frame, spec, melody)
        low, high = spec.register
        bar = frame.meter.bar_ticks
        name = self._section.name
        notes: list[LineNote] = []
        if name in LOUD:
            mid = (low + high) // 2 - 5
            for b in range(frame.measures):
                chord = frame.slot_at(b * bar).chord
                root = place(chord.root_pc, (low, high), mid)
                # power chord, or the "Hendrix chord" voicing (root, 3, b7, #9)
                shape = (0, 4, 10, 15) if chord.spec == "7#9" else (0, 7, 12)
                if chord.spec == "7#9":
                    frame.count("hendrix_chord_bars")
                for tick in range(0, bar, E8):
                    w = frame.meter.accent_weight(tick)
                    for p in (root + i for i in shape):
                        if p <= high:
                            notes.append(
                                LineNote(
                                    spec.role,
                                    b * bar + tick,
                                    E8 - 40,
                                    p,
                                    generic._velocity(frame, 0.9, max(w, 0.7), 8),
                                    "accent" if tick % Q == 0 else "normal",
                                    "downstroke",
                                )
                            )
            frame.count("downstroke_bars", frame.measures)
            return notes
        if name == "intro" and self._section_phrase == 0 and self._energy < 0.3:
            frame.count("intro_bass_alone")
            return []
        stop_start = name == "pre_chorus" and self._energy > 0.35
        for b in range(frame.measures):
            chord = frame.slot_at(b * bar).chord
            pcs = list(chord.structure.pitch_classes)
            tones = sorted(_near(pc, low + 12, low, high) for pc in pcs)
            pattern = tones + tones[-2:0:-1]  # up and back down: the arpeggio
            last_bar = b == frame.measures - 1
            if stop_start and last_bar:
                # "beat-beat-beat-bang": three hits, then the chorus
                for k in range(3):
                    for p in tones[:3]:
                        notes.append(
                            LineNote(spec.role, b * bar + k * Q, Q // 2, p, 96, "accent", "hit")
                        )
                frame.count("stop_start_hits", 3)
                continue
            for k, tick in enumerate(range(0, bar, E8)):
                notes.append(
                    LineNote(
                        spec.role,
                        b * bar + tick,
                        min(Q, bar - tick) - 20,  # rings over, stops at the chord change
                        pattern[k % len(pattern)],
                        generic._velocity(frame, 0.6, frame.meter.accent_weight(tick), 6),
                        "normal",
                        "jangle",
                    )
                )
            frame.count("jangle_bars")
        return notes

    # ---------------------------------------------------------------- bass
    def _bass_cell(self, frame) -> tuple[int, ...]:
        """A three-note melodic bass pattern (post-punk 'melodic role';
        Doolittle's three-note bass parts), kept per section."""
        name = self._section.name
        if name not in self._bass_cells:
            rng = frame.rng
            shapes = ((0, 7, 10), (0, 3, 5), (0, 12, 7), (0, 5, 7), (0, -2, 3))
            self._bass_cells[name] = rng.choice(shapes)
        return self._bass_cells[name]

    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        if frame.meter.label != "4/4":
            frame.count("alt_meter_unsupported")
            return generic.compose_bass(frame, spec, kicks, previous_pitch)
        low, high = spec.register
        bar = frame.meter.bar_ticks
        name = self._section.name
        notes = []
        tonic_pc = frame.key.tonic.pitch_class
        drop_d = tonic_pc == 2 and getattr(self, "_pedal", False)
        for b in range(frame.measures):
            chord = frame.slot_at(b * bar).chord
            root_pc = chord.bass_pc if getattr(self, "_pedal", False) else chord.root_pc
            root = place(root_pc, (low, low + 11), low)
            if name in LOUD:
                for tick in range(0, bar, E8):  # driving eighths under the guitars
                    notes.append(
                        LineNote(
                            spec.role,
                            b * bar + tick,
                            E8 - 30,
                            root,
                            generic._velocity(frame, 0.85, frame.meter.accent_weight(tick), 6),
                            "normal",
                            "drive",
                        )
                    )
                continue
            # quiet: the melodic cell carries the section (on beats 1, 2&, 4)
            cell = self._bass_cell(frame)
            for (tick, length), step in zip(((0, 3 * E8), (3 * E8, 3 * E8), (6 * E8, Q)), cell):
                pitch = root + step
                while pitch > high:
                    pitch -= 12
                while pitch < low:
                    pitch += 12
                notes.append(
                    LineNote(
                        spec.role,
                        b * bar + tick,
                        length - 40,
                        pitch,
                        generic._velocity(frame, 0.82, frame.meter.accent_weight(tick), 6),
                        "legato",
                        "melodic_bass",
                    )
                )
            frame.count("melodic_bass_bars")
        if drop_d:
            frame.count("drop_d_drone")
        return notes

    # --------------------------------------------------------------- drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        if frame.meter.label != "4/4":
            frame.count("alt_meter_unsupported")
            return generic.compose_drums(frame, spec)
        bar = frame.meter.bar_ticks
        name = self._section.name
        loud = name in LOUD
        notes, kicks = [], []

        def hit(tick, pitch, base, weight, tone="drum"):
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
            if pitch == KICK:
                kicks.append(tick)

        if name == "intro" and self._energy < 0.3:
            return [], ()
        for b in range(frame.measures):
            start = b * bar
            last = b == frame.measures - 1
            if name == "pre_chorus" and last and self._energy > 0.35:
                for k in range(3):  # stop-start hits with the guitars
                    hit(start + k * Q, KICK, 0.95, 1.0, "hit")
                    hit(start + k * Q, CRASH, 0.9, 1.0, "hit")
                continue
            fill_from = bar - Q if last and loud else bar
            cymbal = CRASH if loud and b == 0 else (RIDE if loud else CLOSED_HAT)
            for tick in range(0, fill_from, E8):
                pitch = cymbal if not (loud and tick == 0 and b == 0) else CRASH
                if not loud and tick % Q:
                    continue  # quiet: quarter hats only
                weight = frame.meter.accent_weight(tick)
                hit(start + tick, pitch, 0.6 if loud else 0.45, weight, "time")
            backbeat = SNARE if loud or name == "pre_chorus" else SIDE_STICK
            for t in (Q, 3 * Q):
                if t < fill_from:
                    hit(start + t, backbeat, 0.95 if loud else 0.6, 1.0, "backbeat")
            kick_ticks = (0, 2 * Q, 2 * Q + E8) if loud else (0, 2 * Q + E8)
            for t in kick_ticks:
                if t < fill_from:
                    hit(start + t, KICK, 0.9 if loud else 0.65, 1.0)
            if name == "pre_chorus":  # gradual build: snare eighths in the last half
                for t in range(2 * Q, bar, E8):
                    if b == frame.measures - 2:
                        hit(start + t, SNARE, 0.6 + 0.05 * (t // E8), 0.7, "build")
                frame.count("build_bars")
            if fill_from < bar:
                toms = (SNARE, HIGH_TOM, MID_TOM, LOW_TOM)
                for k, t in enumerate(range(fill_from, bar, S16)):
                    hit(start + t, toms[k * 4 // 4 % 4], 0.85, 0.7, "fill")
        return notes, tuple(sorted(set(kicks)))

    # -------------------------------------------------------------- melody
    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        section = self._section
        name = section.name
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": name}
        source = "verse" if name == "loud_verse" else name
        hook = self._hooks.get(source)
        result = self.improviser.line(
            frame,
            spec.role,
            spec.register,
            previous_pitch,
            hook,
            section.melody,
            self._energy,
        )
        if source not in self._hooks and section.melody == "theme":
            self._hooks[source] = result.motif
        elif hook is not None:
            frame.count(f"{source}_hook_returns")
        return list(result.notes), result.motif, {**result.info, "section": name, "candidates": 3}

    def counter(self, frame, spec, melody):
        """Feedback drone (design, after 'squeal in feedback'): in loud sections
        a sustained high tonic/fifth held across two bars."""
        if self._section.name not in LOUD:
            return []
        low, high = spec.register
        tonic = frame.key.tonic.pitch_class
        out = []
        bar = frame.meter.bar_ticks
        for b in range(0, frame.measures, 2):
            pc = tonic if (b // 2) % 2 == 0 else (tonic + 7) % 12
            pitch = _near(pc, high - 4, low, high)
            out.append(LineNote(spec.role, b * bar, 2 * bar - 60, pitch, 70, "legato", "feedback"))
        frame.count("feedback_drones", len(out))
        return out
