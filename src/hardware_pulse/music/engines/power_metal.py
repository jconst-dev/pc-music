"""Power Metal engine (metal family after Heavy Metal).

Research-grounded rules (``docs/music-research.md`` §Power Metal); design
decisions are marked *design*:

- Harmony: "Power metal often makes use of Major chord progressions as well
  as circle progressions", "with a harmonic tempo of once per measure or
  slower" — unlike thrash, where "fast rapid chord changes" define the style
  (Wikipedia "Power metal"). Minor keys use the harmonic minor's raised
  seventh: "the 7th degree … functions as a leading tone", "the main use for
  harmonic minor … is over the V7 chord" (Wikipedia "Harmonic minor scale").
  "A common feature of neoclassical metal is the diminished seventh chord",
  "a useful tool for modulation" (Wikipedia "Neoclassical metal").
- Drums: double bass "a constant stream of sixteenth notes" with "snare drum
  accents on the beat"; "rapid bursts of double bass that involve three to six
  beats" (Power metal); backbeat on 2 and 4 (Wikipedia "Bass drum").
- Riffs: the gallop, "an eighth note followed by two sixteenth notes",
  "strumming palm muted power chords" (Wikipedia "Heavy metal gallop").
  Bass often "simply providing the chord root notes" (Power metal).
- Melody: clean vocals "in a high register", "the tenor range"; "multi-layered
  vocals, creating a choral effect"; "anthemic, singalong music"; "twin
  melodies" (Power metal). Keyboards "often incorporate[d]" (Power metal).
- Solos: "Fast and technically demanding guitar solos … are almost
  guaranteed" (Power metal); sweep picking plays "arpeggios at high speed"
  on "one- or two-octave stacked triad[s]" (Wikipedia "Sweep picking");
  harmonic minor over V7 (Harmonic minor scale).
- *Design*: song form (intro, verse, pre-chorus, chorus, solo, final chorus
  — no source read gives a power-metal form), the guitar→keyboard solo trade,
  the diminished-seventh pivot to a key a step up before the final chorus,
  the choir layer an octave/third above the lead.
"""

from __future__ import annotations

from dataclasses import replace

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

POWER_METAL_INFO = EngineInfo(
    style_id="power_metal",
    label="Power Metal",
    family="metal",
    version="0.1.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="power_metal",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter", "pad"),
    techniques=(
        "major_and_circle_progressions",
        "slow_harmonic_rhythm",
        "harmonic_minor_dominant",
        "diminished_seventh_pivot",
        "double_bass_sixteenths",
        "double_bass_bursts",
        "snare_on_the_beat",
        "palm_muted_gallop",
        "root_note_bass",
        "high_tenor_anthem",
        "choral_layering",
        "twin_lead_melodies",
        "sweep_arpeggios",
        "harmonic_minor_solo",
        "keyboard_layer",
        "guitar_keyboard_trade",
    ),
    limitations=(
        "compasso especializado: 4/4; outros usam o compositor genérico com aviso "
        "(power_metal_meter_unsupported)",
        "forma, troca guitarra/teclado e modulação por °7 antes do refrão final são "
        "decisões de projeto (nenhuma fonte lida descreve a forma do power metal)",
        "sem voz cantada: linha 'vocal' e coro tocados por lead e coro GM",
        "sweep aproximado por arpejo rápido em semicolcheias; sem técnica real",
        "estilo só manual por padrão (fora de AUTO_GENRES; habilitável no modo automático)",
    ),
)

TECHNIQUES = (
    TechniqueSupport("palm_mute", True, "palm_mute", "nota curta", "depende do programa GM"),
    TechniqueSupport("gallop", True, "palm_mute", "colcheia + 2 semicolcheias", "GM 30"),
    TechniqueSupport("double_bass", True, None, "bumbo em semicolcheias", "GM bateria"),
    TechniqueSupport("sweep_picking", True, "legato", "arpejo de tríade em 16as", "aproximado"),
    TechniqueSupport("choir", True, "legato", "coro GM 53", "coro GM"),
    TechniqueSupport("tapping", False, None, "não escrito", "não implementado"),
)

# --------------------------------------------------------------- harmony
MAJOR_LOOPS = {
    "anthem": ((0, "maj"), (7, "maj"), (9, "min"), (5, "maj")),
    "circle_major": ((9, "min"), (2, "min"), (7, "maj"), (0, "maj")),  # vi ii V I
    "epic": ((0, "maj"), (5, "maj"), (7, "maj"), (0, "maj")),
    "lift": ((5, "maj"), (7, "maj"), (4, "min"), (9, "min")),
}
MINOR_LOOPS = {  # harmonic minor: V is major (raised 7th)
    "circle_minor": (
        (0, "min"),
        (5, "min"),
        (10, "maj"),
        (3, "maj"),
        (8, "maj"),
        (2, "dim"),
        (7, "maj"),
        (0, "min"),
    ),
    "aeolian_rise": ((0, "min"), (8, "maj"), (10, "maj"), (0, "min")),
    "harmonic": ((0, "min"), (5, "min"), (7, "maj"), (0, "min")),
}
MINOR_MODES = ("aeolian", "natural_minor", "harmonic_minor", "dorian", "phrygian")
SECTION_LOOPS = {
    "verse": ("aeolian_rise", "harmonic", "epic", "lift"),
    "pre_chorus": ("lift", "harmonic"),
    "chorus": ("anthem", "epic", "circle_major", "circle_minor", "aeolian_rise"),
    "solo": ("circle_minor", "harmonic", "circle_major"),
    "intro": ("anthem", "aeolian_rise", "epic"),
}

# ------------------------------------------------------------------ form
INTRO = Section("intro", "theme", 0.0)  # keyboard/lead states the chorus theme
VERSE = Section("verse", "theme", -0.05)
PRE = Section("pre_chorus", "variation", 0.05)
CHORUS = Section("chorus", "theme", 0.25)
SOLO = Section("solo", "solo", 0.3, repeat=(2, 2))  # guitar, then keyboard
FINAL = Section("final_chorus", "theme", 0.35, repeat=(2, 2))
OUTRO = Section("outro", "tacet", 0.1)

POWER_FORMS = (
    FormTemplate("anthem", (INTRO, VERSE, PRE, CHORUS, VERSE, PRE, CHORUS, SOLO, FINAL, OUTRO)),
    FormTemplate("short", (INTRO, VERSE, CHORUS, VERSE, CHORUS, SOLO, FINAL, OUTRO)),
    FormTemplate("epic", (INTRO, VERSE, PRE, CHORUS, SOLO, VERSE, PRE, CHORUS, FINAL, OUTRO)),
)
CHORUSES = ("chorus", "final_chorus")
SECTION_DYNAMICS = {
    "intro": (0.9, 1.0),
    "verse": (0.85, 0.9),
    "pre_chorus": (0.9, 1.05),
    "chorus": (1.1, 1.1),
    "solo": (1.0, 1.1),
    "final_chorus": (1.15, 1.2),
    "outro": (1.1, 0.8),
}
LIFT_PROBABILITY = 0.5


def _minor(key) -> bool:
    return key.mode_name in MINOR_MODES


def power_metal_scale(frame, chord) -> tuple[int, ...]:
    """Key scale with the raised 7th in minor (harmonic minor), plus the chord;
    in solos the harmonic minor over the major V."""
    tonic = frame.key.tonic.pitch_class
    pcs = set(frame.scale_pcs())
    if _minor(frame.key):
        pcs.discard((tonic + 10) % 12)
        pcs.add((tonic + 11) % 12)  # leading tone
    return tuple(sorted(pcs | set(chord.structure.pitch_classes)))


def _pm_rhythm(frame, mode, rng, intensity):
    cell = 2 * frame.meter.bar_ticks
    out, tick = [], 0
    if mode == "solo":
        while tick < cell - Q:
            if rng.random() < 0.45 + 0.35 * intensity:
                for k in range(4):
                    out.append((tick + k * S16, S16))
                tick += Q
            else:
                out.append((tick, Q + E8))  # a held, vibrato note between runs
                tick += Q + E8
        return out
    chorus = frame.section in CHORUSES
    while tick < cell - Q:
        length = rng.choice((Q, Q, 2 * Q, E8)) if chorus else rng.choice((E8, E8, Q, 3 * E8))
        out.append((tick, length))
        tick += length
    return out


def _pm_articulation(tone, duration, frame):
    if tone == "target" and duration >= Q:
        return "vibrato"
    if duration <= S16:
        return "legato"
    return "accent" if tone == "target" else "normal"


PM_VOCAB = Vocabulary(
    name="power_metal",
    cell_rhythm=_pm_rhythm,
    scale_for=power_metal_scale,
    target_degrees=(1, 3, 5),
    connectors={"scale": 1.0, "arpeggio": 0.5, "neighbor": 0.3, "repeat": 0.3},
    stable_degrees=(1, 3, 5),
    open_degrees=(5, 2),
    max_leap=9,
    articulation=_pm_articulation,
    breath_ticks=480,
    solo_register_lift=7,
)


class PowerMetalEngine(GenreEngine):
    """Anthemic major / harmonic-minor songs: slow harmonic rhythm, palm-muted
    gallops, double-bass sixteenths, high choral choruses, sweep-arpeggio
    solos traded between guitar and keyboard, a °7 pivot into the last chorus."""

    info = POWER_METAL_INFO
    OWNS_PROGRESSION = True
    DIRECTOR_SECTIONS = {
        "introduction": "intro",
        "exposition": "verse",
        "variation": "verse",
        "development": "solo",
        "transition": "pre_chorus",
        "contrast": "solo",
        "climax": "final_chorus",
        "recapitulation": "chorus",
        "resolution": "final_chorus",
        "coda": "outro",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(POWER_FORMS)
        self.improviser = Improviser(PM_VOCAB, self.memory)
        self._section = Section("", "tacet")
        self._loops: dict[str, tuple] = {}
        self._hooks: dict[str, Motif] = {}
        self._lift = 0
        self._section_phrase = 0
        self._previous_name = ""
        self._last_role: str | None = None
        self._role_changed = True
        self._song_key = None
        self._pending_key = None
        self._energy = 0.5
        self._next_name: str | None = None
        self.director_log: list[dict[str, object]] = []

    # ------------------------------------------------------------ planning
    def _new_song(self, rng) -> None:
        self._loops = {}
        self._hooks = {}
        self._lift = 2 if rng.random() < LIFT_PROBABILITY else 0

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
            self._next_name = None
        else:
            self._role_changed = True
            form = self.form
            self._next_name = (
                form.current[form.position].name
                if form.template != "director" and form.position < len(form.current)
                else None
            )
        first = name != self._previous_name or new_song
        self._section_phrase = 0 if first else self._section_phrase + 1
        self._previous_name = name
        self._energy = max(0.0, min(1.0, dims.get("energy", 0.5) + self._section.intensity))
        return name

    def required_roles(self, section: str) -> tuple[str, ...]:
        if section in CHORUSES:
            return ("melody", "counter", "pad")  # choral layering + keyboards
        if section == "solo":
            return ("melody", "counter", "pad")  # twin lead / keyboard
        return () if section == "outro" else ("melody",)

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    def _pivot_phrase(self) -> bool:
        """The last phrase before the final chorus, when the song lifts."""
        return (
            bool(self._lift)
            and self._next_name == "final_chorus"
            and self._section_phrase == self._section.repeat[0] - 1
        )

    def phrase_key(self, key, section, *, directed):
        """Without a director, an optional lift of a whole step for the final
        chorus and outro, prepared by a diminished seventh (see progression).
        Director keys change at section boundaries."""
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
        if self._lift and section in ("final_chorus", "outro"):
            tonic = key.tonic.transpose_semitones(self._lift, prefer_flats=True)
            return KeyContext(tonic, key.mode_name)
        return key

    # ------------------------------------------------------------- harmony
    def _loop(self, key, section, rng):
        source = {"final_chorus": "chorus", "outro": "chorus"}.get(section, section)
        if source in self._loops:
            return self._loops[source], True
        table = MINOR_LOOPS if _minor(key) else MAJOR_LOOPS
        options = [f for f in SECTION_LOOPS.get(source, ("anthem",)) if f in table] or list(table)
        family = rng.choice(options)
        self._loops[source] = (table[family], family)
        return self._loops[source], False

    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        (loop, family), returned = self._loop(key, section, rng)
        start = (self._section_phrase * measures) % len(loop)
        chords = [loop[(start + i) % len(loop)] for i in range(measures)]
        pivot = None
        if self._pivot_phrase() and measures >= 2:
            # diminished seventh on the leading tone of the new key, then its V
            # ("a useful tool for modulation"): vii°7 → V of the key a step up
            chords[-1] = ((self._lift + 11) % 12, "dim7")
            pivot = "diminished_seventh"
        elif cadence is not None and measures >= 2 and section not in ("pre_chorus",):
            chords[-2:] = [(7, "7" if _minor(key) else "maj"), (0, "min" if _minor(key) else "maj")]
        if section == "pre_chorus" and pivot is None:
            chords[-1] = (7, "7")  # V7 (harmonic minor's major dominant) into the chorus
        tonic = key.tonic.pitch_class
        bar = meter.bar_ticks
        slots = []
        for i, (offset, spec) in enumerate(chords):
            if section not in CHORUSES and spec in ("maj", "min") and section != "intro":
                spec = "power"  # palm-muted power chords outside the choruses
            choice = make_choice(
                key,
                (tonic + offset) % 12,
                spec,
                degree=None,
                function="D"
                if offset in (7, 11) or spec == "dim7"
                else "T"
                if offset == 0
                else "PD",
                device=pivot if spec == "dim7" else family,
            )
            slots.append(HarmonySlot(i * bar, bar, choice, reasons=(f"power_metal:{family}",)))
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
            "cadence": pivot or cadence or family,
            "cadence_forced": cadence is not None,
            "chords_per_bar": 1,
            "skeleton": tuple(o for o, _ in chords),
            "candidates": 1,
            "selected_score": 1.0,
            "power_family": family,
            "power_loop_returned": returned,
            "power_pivot": pivot,
            "power_lift": self._lift if section in ("final_chorus", "outro") else 0,
        }

    # -------------------------------------------------------------- guitars
    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        """Verse/pre/solo: palm-muted gallops on the bar's power chord (eighth
        + two sixteenths). Choruses: open sustained full chords on beats 1 and
        3 with gallops between (*design*). °7 bars: the full diminished chord."""
        if frame.meter.label != "4/4":
            frame.count("power_metal_meter_unsupported")
            return generic.compose_harmony(frame, spec, melody)
        low, high = spec.register
        bar = frame.meter.bar_ticks
        chorus = self._section.name in CHORUSES
        notes = []
        for slot in frame.slots:
            chord = slot.chord
            start = slot.start_tick
            if chord.spec == "dim7" or (chorus and self._section.name != "intro"):
                centre = (low + high) / 2 + 4
                voicing = sorted(
                    {_near(pc, centre, low, high) for pc in chord.structure.pitch_classes}
                )
                for t in (0, 2 * Q):
                    for p in voicing:
                        notes.append(
                            LineNote(
                                spec.role,
                                start + t,
                                2 * Q - 40,
                                p,
                                generic._velocity(frame, 0.85, 1.0, 6),
                                "accent",
                                "sustain",
                            )
                        )
                frame.count("chorus_chord_bars" if chord.spec != "dim7" else "dim7_bars")
                continue
            root = place(chord.root_pc, (low, low + 11), low + 2)
            for beat in range(0, bar, Q):
                for offset, length in ((0, E8), (E8, S16), (E8 + S16, S16)):  # gallop
                    for p in (root, root + 7):
                        notes.append(
                            LineNote(
                                spec.role,
                                start + beat + offset,
                                length - 20,
                                p,
                                generic._velocity(
                                    frame,
                                    0.82 if offset == 0 else 0.68,
                                    frame.meter.accent_weight(beat + offset),
                                    6,
                                ),
                                "palm_mute",
                                "gallop",
                            )
                        )
            frame.count("gallop_bars")
        return notes

    # ----------------------------------------------------------------- bass
    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        """Chord roots in driving eighths, doubling the gallop in the verse."""
        if frame.meter.label != "4/4":
            frame.count("power_metal_meter_unsupported")
            return generic.compose_bass(frame, spec, kicks, previous_pitch)
        low, high = spec.register
        gallop = self._section.name in ("verse", "pre_chorus", "solo")
        notes = []
        for slot in frame.slots:
            root = place(slot.chord.root_pc, (low, low + 11), low)
            if slot.chord.spec == "dim7":
                root = place(slot.chord.root_pc, (low, low + 11), low)
            pattern = ((0, E8), (E8, S16), (E8 + S16, S16)) if gallop else ((0, E8), (E8, E8))
            for beat in range(slot.start_tick, slot.start_tick + slot.duration_ticks, Q):
                for offset, length in pattern:
                    notes.append(
                        LineNote(
                            spec.role,
                            beat + offset,
                            length - 20,
                            root,
                            generic._velocity(frame, 0.82, 0.8, 6),
                            "normal",
                            "root",
                        )
                    )
        return notes

    # ---------------------------------------------------------------- drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        """Double bass in constant sixteenths in choruses and solos (bursts of
        3–6 strokes elsewhere), snare on 2 and 4, ride/crash on the beat."""
        if frame.meter.label != "4/4":
            frame.count("power_metal_meter_unsupported")
            return generic.compose_drums(frame, spec)
        bar = frame.meter.bar_ticks
        name = self._section.name
        rng = frame.rng
        constant = name in CHORUSES or name == "solo" or self._energy > 0.75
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

        for b in range(frame.measures):
            start = b * bar
            last = b == frame.measures - 1
            fill_from = bar - Q if last else bar
            for t in range(0, fill_from, Q):
                hit(start + t, CRASH if (t == 0 and b == 0) else RIDE, 0.7, 1.0, "beat_cymbal")
            for t in (Q, 3 * Q):
                if t < fill_from:
                    hit(start + t, SNARE, 0.95, 1.0, "backbeat")
            if constant:
                for t in range(0, fill_from, S16):
                    hit(start + t, KICK, 0.78, 0.8 if t % Q else 1.0, "double_bass")
                frame.count("double_bass_bars")
            else:
                hit(start, KICK, 0.9, 1.0)
                hit(start + 2 * Q, KICK, 0.9, 1.0)
                burst_at = rng.choice((Q + E8, 3 * Q - E8))
                n = rng.randint(3, 6)  # bursts of three to six strokes
                for k in range(n):
                    if burst_at + k * S16 < fill_from:
                        hit(start + burst_at + k * S16, KICK, 0.75, 0.7, "double_bass_burst")
                frame.count("double_bass_bursts")
            if fill_from < bar:
                toms = (SNARE, HIGH_TOM, MID_TOM, LOW_TOM)
                for k, t in enumerate(range(fill_from, bar, S16)):
                    hit(start + t, toms[k], 0.85, 0.7, "fill")
                    hit(start + t, KICK, 0.7, 0.6, "fill")
        return notes, tuple(sorted(set(kicks)))

    # --------------------------------------------------------------- melody
    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        """High tenor line; the chorus hook returns (and opens the song in the
        intro); the solo: guitar in the first phrase, keyboard-style sweep
        arpeggios in the second (*design*)."""
        section = self._section
        name = section.name
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": name}
        if name == "solo" and self._section_phrase % 2 == 1:
            notes = self._sweeps(frame, spec)
            return notes, previous_motif or Motif((), ()), {"mode": "sweep", "section": name}
        source = {"final_chorus": "chorus", "intro": "chorus"}.get(name, name)
        hook = self._hooks.get(source)
        low, high = spec.register
        if source == "chorus":
            low = low + 5  # the anthem sits high (tenor range)
        result = self.improviser.line(
            frame,
            spec.role,
            (low, high),
            previous_pitch,
            hook,
            section.melody,
            self._energy,
            develop=section.melody == "solo",
        )
        if source not in self._hooks and section.melody == "theme":
            self._hooks[source] = result.motif
        elif hook is not None:
            frame.count("chorus_hook_returns" if source == "chorus" else f"{source}_returns")
        return list(result.notes), result.motif, {**result.info, "section": name, "candidates": 3}

    def _sweeps(self, frame, spec):
        """Sweep arpeggios: the bar's triad stacked over two octaves, up and
        down in sixteenths ("one- or two-octave stacked triad")."""
        low, high = spec.register
        notes = []
        for slot in frame.slots:
            pcs = [slot.chord.root_pc] + [
                p for p in slot.chord.structure.pitch_classes if p != slot.chord.root_pc
            ][:2]
            base = _near(pcs[0], low + 7, low, high)
            stack = sorted({_near(pc, base + 2, base, base + 11) for pc in pcs})
            stack = stack + [p + 12 for p in stack] + [stack[0] + 24]
            stack = [p for p in stack if p <= high]
            run = stack + stack[-2:0:-1]
            for k, t in enumerate(
                range(slot.start_tick, slot.start_tick + slot.duration_ticks, S16)
            ):
                notes.append(
                    LineNote(
                        spec.role,
                        t,
                        S16 - 10,
                        run[k % len(run)],
                        generic._velocity(frame, 0.8, 0.7, 6),
                        "legato",
                        "sweep",
                    )
                )
            frame.count("sweep_bars")
        return notes

    def counter(self, frame, spec, melody):
        """Choruses: the choir layer, the lead an octave below or a third
        above (multi-layered vocals). Solo: twin lead a diatonic third above."""
        name = self._section.name
        if name not in CHORUSES and name != "solo" or not melody:
            return []
        pcs = sorted(set(power_metal_scale(frame, frame.slots[0].chord)))
        low, high = spec.register
        out = []
        for note in melody:
            up, steps = note.pitch, 0
            while steps < 2:
                up += 1
                if up % 12 in pcs:
                    steps += 1
            pitch = up if up <= high else note.pitch - 12
            if low <= pitch <= high:
                out.append(
                    replace(
                        note,
                        role=spec.role,
                        pitch=pitch,
                        velocity=max(1, note.velocity - 10),
                        tone="twin_lead" if name == "solo" else "choir",
                    )
                )
        frame.count("twin_lead_notes" if name == "solo" else "choir_notes", len(out))
        return out

    def pad(self, frame, spec):
        """Keyboard strings: the chords sustained in choruses, solo and intro."""
        if self._section.name not in (*CHORUSES, "solo", "intro"):
            return []
        low, high = spec.register
        centre = (low + high) / 2
        out = []
        for slot in frame.slots:
            pcs = slot.chord.structure.pitch_classes
            voicing = sorted({_near(pc, centre, low, high) for pc in pcs})
            centre = sum(voicing) / len(voicing)
            for p in voicing:
                out.append(
                    LineNote(
                        spec.role,
                        slot.start_tick,
                        slot.duration_ticks - 20,
                        p,
                        48 + round(20 * self._energy),
                        "legato",
                        "keys",
                    )
                )
        frame.count("keyboard_chords", len(frame.slots))
        return out
