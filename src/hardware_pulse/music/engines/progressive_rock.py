"""Progressive Rock engine (catalog order after Hard Rock).

Rules and their sources (``docs/music-research.md`` §Progressive Rock):

- Suites made of several movements, with thematic unity: themes return and are
  developed across the piece (Wikipedia "Progressive rock": "multi-part
  suites", "thematic unity"; "Concept album"; "Rock opera"). A theme keeps its
  identity when modified ("Leitmotif": it may "retain its identity if
  modified") — here the overture theme returns inverted, fragmented, augmented
  or in retrograde in the development and literally in the finale.
- Odd and mixed meters are used "frequently" (Progressive rock; "Time
  signature"): each movement may sit in its own meter (4/4, 7/8 as 2+2+3 or
  3+2+2, 5/4 as 3+2). Polymetre: "bar sizes differ, beat remains constant"
  ("Metre (music)") — the ostinato cycle is shorter than the bar, so the two
  realign only every few bars, while the quarter pulse never changes.
- Ostinati / vamps establish the modal centre of a passage ("Ostinato").
- Keyboards: the Hammond organ for chords and lead lines ("Hammond organ"), the
  Mellotron as a sustained string/choir pad ("Mellotron"), synthesizer leads.
- "Jazz-style chords" — extended voicings (m9, maj7, add9, sus2, m11, maj7#11)
  — and "disjunctive key and modal shifts" (Progressive rock); modulation types
  from "Modulation (music)": common-chord (to the dominant / relative),
  common-tone chromatic mediant, and direct (phrase) modulation.
- Long instrumental solos (Progressive rock) and "irregular off-beat drumming"
  (Progressive rock) — accents placed on the meter's groups and off the beat.
"""

from __future__ import annotations

from hardware_pulse.music.engines.contracts import (
    EngineInfo,
    EngineStatus,
    GenreEngine,
    TechniqueSupport,
)
from hardware_pulse.music.engines.form import FormPlanner, FormTemplate, Section
from hardware_pulse.music.engines.melodic import Improviser, Vocabulary, _near, develop_motif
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
from hardware_pulse.music.theory import KeyContext

S16 = 240
E8 = 480
Q = 960

PROG_INFO = EngineInfo(
    style_id="progressive_rock",
    label="Progressive Rock",
    family="rock",
    version="0.1.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="progressive_rock",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter", "pad"),
    techniques=(
        "multi_movement_suite",
        "leitmotif_return",
        "theme_development",
        "movement_meter_change",
        "odd_meter_grouping",
        "polymetric_ostinato",
        "modal_vamp",
        "extended_chords",
        "hammond_comping",
        "mellotron_pad",
        "movement_modulation",
        "common_chord_modulation",
        "chromatic_mediant_modulation",
        "direct_modulation",
        "long_instrumental_solo",
        "group_accent_drums",
        "offbeat_accents",
        "contrapuntal_imitation",
    ),
    limitations=(
        "compassos: só os suportados pelo núcleo (4/4, 5/4 3+2, 7/8 2+2+3 / 3+2+2, "
        "6/8); 7/4, 11/8 e 13/8 não existem em timing.ALLOWED_GROUPINGS",
        "Mellotron e Hammond aproximados por programas GM (cordas/coro e órgão); sem "
        "fitas reais nem Leslie",
        "sem voz cantada: os temas são tocados pelo sintetizador solo",
        "andamento constante dentro da suíte (o núcleo fixa o BPM por ativação)",
        "estilo só manual (fora da seleção automática) até avaliação auditiva",
    ),
)

TECHNIQUES = (
    TechniqueSupport("hammond_chords", True, "legato", "programa GM 17/18", "órgão GM"),
    TechniqueSupport("mellotron_pad", True, "legato", "programa GM 49/53", "cordas/coro GM"),
    TechniqueSupport("synth_lead", True, "legato", "programa GM 81", "lead GM"),
    TechniqueSupport("odd_meter", True, None, "compasso por movimento", "n/a"),
    TechniqueSupport("polymetre", True, None, "ostinato de ciclo ≠ compasso", "n/a"),
    TechniqueSupport("leslie_speed", False, None, "não escrito", "não implementado"),
)

# ------------------------------------------------------------------ meters
ODD_METERS = (("7/8", (2, 2, 3)), ("7/8", (3, 2, 2)), ("5/4", (3, 2)))
SUPPORTED = {"4/4", "5/4", "7/8", "6/8"}


def meter_kind(meter) -> str | None:
    label = f"{meter.numerator}/{meter.denominator}"
    return label if label in SUPPORTED else None


# ------------------------------------------------------------------ harmony
# (offset from tonic, chord spec) per bar. Minor-mode and major-mode families.
LOOPS = {
    "overture": (
        ((0, "m9"), (10, "add9"), (8, "maj7"), (10, "sus2")),
        ((0, "maj7"), (2, "9"), (0, "maj7#11"), (9, "m9")),
    ),
    "verse": (
        ((0, "m9"), (5, "9"), (0, "m9"), (3, "maj7")),
        ((0, "add9"), (9, "m9"), (5, "maj7"), (7, "sus4")),
    ),
    "development": (
        ((0, "m11"), (8, "maj7"), (3, "maj7"), (10, "sus2")),
        ((0, "maj9"), (4, "m7"), (9, "m9"), (2, "9")),
    ),
    # the finale recapitulates the overture's changes (so the overture theme
    # returns over its own chords) and closes on the tonic
    "finale": (
        ((0, "m9"), (10, "add9"), (8, "maj7"), (0, "m9")),
        ((0, "maj7"), (2, "9"), (0, "maj7#11"), (0, "maj9")),
    ),
}
VAMPS = (((0, "m11"),), ((0, "sus2"), (10, "add9")))  # ostinato vamps (modal centre)
MAJOR_VAMPS = (((0, "maj7#11"),), ((0, "sus2"), (2, "9")))
# Movement modulations (Modulation (music)): semitones above home and the type.
MODULATIONS = (
    (7, "common_chord"),  # to the dominant through a shared chord
    (3, "chromatic_mediant"),  # common-tone, a minor third away
    (-4, "chromatic_mediant"),
    (2, "direct"),  # phrase modulation, no pivot
)
MINOR_MODES = ("aeolian", "natural_minor", "dorian", "phrygian", "harmonic_minor")

# ------------------------------------------------------------------ form
OVERTURE = Section("overture", "theme", 0.05)
VERSE = Section("verse", "theme", 0.0)
INTERLUDE = Section("interlude", "solo", 0.25, repeat=(2, 3))  # long solo over a vamp
DEVELOPMENT = Section("development", "variation", 0.15)
FINALE = Section("finale", "theme", 0.3)
CODA = Section("coda", "tacet", -0.1)

PROG_FORMS = (
    FormTemplate("suite_a", (OVERTURE, VERSE, INTERLUDE, DEVELOPMENT, VERSE, FINALE, CODA)),
    FormTemplate("suite_b", (OVERTURE, VERSE, DEVELOPMENT, INTERLUDE, FINALE, CODA)),
    FormTemplate("suite_c", (OVERTURE, INTERLUDE, VERSE, DEVELOPMENT, FINALE, CODA)),
)
HOME_SECTIONS = ("overture", "verse", "finale", "coda")
MELLOTRON_SECTIONS = ("overture", "development", "finale", "coda")
SECTION_DYNAMICS = {
    "overture": (0.85, 1.0),
    "verse": (0.8, 0.9),
    "interlude": (0.9, 1.1),
    "development": (0.85, 1.05),
    "finale": (1.0, 1.15),
    "coda": (0.9, 0.6),
}


# ------------------------------------------------------------------ melody
def _minor(key) -> bool:
    return key.mode_name in MINOR_MODES


def prog_scale(frame, chord) -> tuple[int, ...]:
    """The movement's mode, keeping the mode notes that are chord tones or
    available tensions of the current chord (Music Theory Core,
    ``theory.tensions``), plus the chord's tones."""
    from hardware_pulse.music.theory.tensions import available

    chord_pcs = set(chord.structure.pitch_classes)
    keep = {pc for pc in frame.scale_pcs() if available(pc, chord_pcs, chord.root_pc)}
    return tuple(sorted(keep | chord_pcs))


def _prog_rhythm(frame, mode, rng, intensity):
    cell = 2 * frame.meter.bar_ticks
    starts = frame.meter.group_starts
    unit = frame.meter.unit_ticks
    out, tick = [], 0
    if mode == "solo":
        while tick < cell - unit:
            roll = rng.random()
            if roll < 0.3 + 0.35 * intensity:  # synth/organ run in 16ths
                for k in range(4):
                    out.append((tick + k * S16, S16))
                tick += Q
            elif roll < 0.75:
                out.append((tick, E8))
                tick += E8
            else:
                out.append((tick, 3 * E8))
                tick += 3 * E8
        return [(t, d) for t, d in out if t < cell]
    # themes phrase by the meter's groups: a note on each group start, filled
    while tick < cell - unit:
        bar_tick = tick % frame.meter.bar_ticks
        if bar_tick in starts and rng.random() < 0.5:
            length = unit * 2 if unit == E8 else Q
        else:
            length = rng.choice((E8, E8, Q))
        out.append((tick, length))
        tick += length
    return out


def _prog_articulation(tone, duration, frame):
    if tone == "target" and duration >= Q:
        return "vibrato" if frame.section == "interlude" else "legato"
    if duration <= S16:
        return "legato"
    return "accent" if tone == "target" else "normal"


PROG_VOCAB = Vocabulary(
    name="progressive_rock",
    cell_rhythm=_prog_rhythm,
    scale_for=prog_scale,
    target_degrees=(1, 3, 5, 9),
    connectors={"scale": 1.0, "arpeggio": 0.6, "neighbor": 0.3, "repeat": 0.2, "chromatic": 0.15},
    stable_degrees=(1, 3, 5),
    open_degrees=(9, 5, 2),
    max_leap=9,
    articulation=_prog_articulation,
    breath_ticks=480,
)
DEVELOPMENTS = ("inversion", "fragment", "augmentation", "retrograde")


def _figure(chord, cycle: int) -> tuple[int, ...]:
    """Ostinato figure from the chord's own tones: root, fifth, third (or the
    2nd/4th of a sus chord), octave, seventh (or ninth) — the vamp states its
    chord quality, so the modal centre is heard (Ostinato)."""
    rel = {(pc - chord.root_pc) % 12 for pc in chord.structure.pitch_classes}
    third = next((i for i in (3, 4, 2, 5) if i in rel), 7)
    upper = next((i for i in (10, 11, 2, 9) if i in rel), 0)
    return (0, 7, 12 + third, 12, upper if upper != 2 else 14)[:cycle]


class ProgressiveRockEngine(GenreEngine):
    """Multi-movement suite: themes that return transformed, a meter and key per
    movement, Hammond chords, Mellotron pad, polymetric ostinato and long solos."""

    info = PROG_INFO
    OWNS_PROGRESSION = True
    DIRECTOR_SECTIONS = {
        "introduction": "overture",
        "exposition": "verse",
        "variation": "verse",
        "development": "development",
        "transition": "interlude",
        "contrast": "interlude",
        "climax": "interlude",
        "recapitulation": "finale",
        "resolution": "finale",
        "coda": "coda",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(PROG_FORMS)
        self.improviser = Improviser(PROG_VOCAB, self.memory)
        self._section = Section("", "tacet")
        self._themes: dict[str, Motif] = {}
        self._loops: dict[str, tuple] = {}
        self._odd_meter: tuple[str, tuple[int, ...]] = ODD_METERS[0]
        self._dev_meter = False
        self._modulation: tuple[int, str] = MODULATIONS[0]
        self._development_op = "inversion"
        self._ostinato_cycle = 3
        self._section_phrase = 0
        self._previous_name = ""
        self._last_role: str | None = None
        self._role_changed = True
        self._song_key = None
        self._pending_key = None
        self._home_key = None
        self._energy = 0.5
        self.director_log: list[dict[str, object]] = []

    # ------------------------------------------------------------- planning
    def _new_song(self, rng) -> None:
        self._themes = {}
        self._loops = {}
        self._home_key = None
        self._odd_meter = rng.choice(ODD_METERS)
        self._dev_meter = rng.random() < 0.5
        self._modulation = rng.choice(MODULATIONS)
        self._development_op = rng.choice(DEVELOPMENTS)
        self._ostinato_cycle = rng.choice((3, 5))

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
        self._section_phrase = (
            self._section_phrase + 1 if name == self._previous_name and not new_song else 0
        )
        self._previous_name = name
        self._energy = max(0.0, min(1.0, dims.get("energy", 0.5) + self._section.intensity))
        return name

    def required_roles(self, section: str) -> tuple[str, ...]:
        roles = () if section == "coda" else ("melody",)
        return roles + (("pad",) if section in MELLOTRON_SECTIONS else ())

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    def phrase_meter(self, meter, section, *, directed):
        """A movement may change meter (Progressive rock: odd and mixed meters).
        The interlude vamps in the song's odd meter and the development may
        too; the other movements keep the home meter. Under a director the
        meter is the director's."""
        if directed or meter_kind(meter) is None:
            return meter
        if section == "interlude" or (section == "development" and self._dev_meter):
            text, grouping = self._odd_meter
            if (text, tuple(grouping)) != (meter.label, tuple(meter.grouping)):
                return Meter.parse(text, grouping)
        return meter

    def phrase_key(self, key, section, *, directed):
        """Without a director: the development is in a related key (common-chord
        to the dominant, chromatic mediant or direct modulation) and the finale
        returns home. Under a director: its key changes at section boundaries."""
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
        if self._home_key is None:
            self._home_key = key
        home = self._home_key
        if section == "development":
            tonic = home.tonic.transpose_semitones(self._modulation[0] % 12, prefer_flats=True)
            return KeyContext(tonic, home.mode_name)
        return home

    # ------------------------------------------------------------- harmony
    def _loop(self, key, section, rng):
        if section in self._loops:
            return self._loops[section], True
        if section == "interlude":
            loop = rng.choice(VAMPS if _minor(key) else MAJOR_VAMPS)
        else:
            options = LOOPS.get("finale" if section == "coda" else section, LOOPS["verse"])
            loop = options[0] if _minor(key) else options[1]
        self._loops[section] = loop
        return loop, False

    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        loop, returned = self._loop(key, section, rng)
        bars = [loop[i % len(loop)] for i in range(measures)]
        modulation = None
        cadence_used = None
        if cadence is not None and measures >= 2 and section != "interlude":
            if cadence == "authentic":
                bars[-2:] = [(7, "sus4"), (0, "m9" if _minor(key) else "maj9")]
            elif cadence == "half":
                bars[-1] = (7, "sus4")
            cadence_used = cadence
        if section == "development" and self._home_key is not None and self._section_phrase == 0:
            offset, kind = self._modulation
            modulation = kind
            if kind == "common_chord":
                # pivot: the home tonic is IV of the dominant key
                bars[0] = (5, "m9" if _minor(key) else "maj7")
            elif kind == "chromatic_mediant":
                # common tone with the home tonic triad: a minor third up keeps
                # the home third (D minor -> F minor share F); a major third
                # down needs the major tonic (D minor -> Bb major shares D, F)
                bars[0] = (0, "add9" if offset < 0 or not _minor(key) else "m9")
        tonic = key.tonic.pitch_class
        bar_ticks = meter.bar_ticks
        slots = []
        for i, (offset, spec) in enumerate(bars):
            choice = make_choice(
                key,
                (tonic + offset) % 12,
                spec,
                degree=None,
                function="T" if offset == 0 else "D" if offset in (7, 10) else "PD",
                device="progressive_rock",
            )
            slots.append(
                HarmonySlot(i * bar_ticks, bar_ticks, choice, reasons=(f"prog:{section}",))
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
        return tuple(slots), {
            "entry_chord": None,
            "cadence": cadence_used or "modal",
            "cadence_forced": cadence_used is not None,
            "chords_per_bar": 1,
            "skeleton": tuple(o for o, _ in bars),
            "candidates": 1,
            "selected_score": 1.0,
            "prog_loop": tuple(spec for _, spec in bars),
            "prog_loop_returned": returned,
            "prog_meter": f"{meter.label} {meter.grouping_label}",
            "prog_modulation": modulation,
            "prog_development_op": self._development_op,
            "prog_ostinato_cycle": self._ostinato_cycle,
        }

    # ------------------------------------------------------------- organ
    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        """Hammond: in the interlude it plays the ostinato (a cycle of N units
        against the bar — polymetre); elsewhere extended chords on each group
        of the meter, voice-led, held to the next group."""
        if meter_kind(frame.meter) is None:
            frame.count("prog_meter_unsupported")
            return generic.compose_harmony(frame, spec, melody)
        if self._section.name == "interlude":
            return self._ostinato(frame, spec, octave_low=False)
        low, high = spec.register
        bar_ticks = frame.meter.bar_ticks
        starts = list(frame.meter.group_starts) + [bar_ticks]
        notes: list[LineNote] = []
        centre = (low + high) / 2
        for bar in range(frame.measures):
            slot = frame.slot_at(bar * bar_ticks)
            pcs = list(slot.chord.structure.pitch_classes)[:5]
            voicing = sorted({_near(pc, centre, low, high) for pc in pcs})
            centre = sum(voicing) / len(voicing)
            for g, (a, b) in enumerate(zip(starts, starts[1:])):
                if self._energy < 0.35 and g > 0:
                    continue  # low energy: one held chord per bar
                length = (bar_ticks if self._energy < 0.35 else b - a) - 30
                weight = frame.meter.accent_weight(a)
                for pitch in voicing:
                    notes.append(
                        LineNote(
                            spec.role,
                            bar * bar_ticks + a,
                            length,
                            pitch,
                            generic._velocity(frame, 0.72, weight, 8),
                            "legato",
                            "organ_chord",
                        )
                    )
            frame.count("organ_group_chords", len(starts) - 1)
        return notes

    def _ostinato(self, frame, spec, *, octave_low: bool):
        """A modal ostinato of ``cycle`` units (eighths) on root, fifth, ninth,
        octave… repeated regardless of the barline: with a 7/8 or 5/4 bar the
        figure and the bar realign only after several bars (polymetre)."""
        low, high = spec.register
        unit = E8
        cycle = self._ostinato_cycle
        total = frame.measures * frame.meter.bar_ticks
        anchor = low + 5 if octave_low else (low + high) / 2 - 6
        notes = []
        for index, tick in enumerate(range(0, total, unit)):
            # the figure keeps its own cycle (polymetre) but is transposed to
            # the chord sounding at this tick, so it follows the vamp's changes
            chord = frame.slot_at(tick).chord
            root = _near(chord.root_pc, anchor, low, high)
            step = _figure(chord, cycle)[index % cycle]
            pitch = root + step
            while pitch > high:
                pitch -= 12
            if index % cycle == 0:
                frame.count("polymeter_cycles")
            weight = frame.meter.accent_weight(tick % frame.meter.bar_ticks)
            notes.append(
                LineNote(
                    spec.role,
                    tick,
                    unit - 40,
                    pitch,
                    generic._velocity(frame, 0.78 if index % cycle == 0 else 0.66, weight, 6),
                    "accent" if index % cycle == 0 else "normal",
                    "ostinato",
                )
            )
        return notes

    # ------------------------------------------------------------------ bass
    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        if meter_kind(frame.meter) is None:
            frame.count("prog_meter_unsupported")
            return generic.compose_bass(frame, spec, kicks, previous_pitch)
        if self._section.name == "interlude":
            frame.count("bass_ostinato_unison")
            return self._ostinato(frame, spec, octave_low=True)
        low, high = spec.register
        bar_ticks = frame.meter.bar_ticks
        starts = list(frame.meter.group_starts) + [bar_ticks]
        notes = []
        for bar in range(frame.measures):
            start = bar * bar_ticks
            chord = frame.slot_at(start).chord
            root = _near(chord.root_pc, low + 7, low, high)
            nxt = frame.slot_at(min(start + bar_ticks, frame.total_ticks - 1)).chord.root_pc
            for g, (a, b) in enumerate(zip(starts, starts[1:])):
                # root on the first group, fifth or octave on the others, a
                # stepwise approach to the next chord on the last group
                if g == 0:
                    pitch = root
                elif g == len(starts) - 2 and self._energy > 0.5:
                    target = _near(nxt, root, low, high)
                    pitch = target + (2 if target < root else -2)
                    frame.count("bass_approach_notes")
                else:
                    pitch = root + 7 if root + 7 <= high else root - 5
                notes.append(
                    LineNote(
                        spec.role,
                        start + a,
                        b - a - 40,
                        pitch,
                        generic._velocity(frame, 0.8, frame.meter.accent_weight(a), 8),
                        "normal",
                        "group_root" if g == 0 else "group",
                    )
                )
        return notes

    # ------------------------------------------------------------------ drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        if meter_kind(frame.meter) is None:
            frame.count("prog_meter_unsupported")
            return generic.compose_drums(frame, spec)
        meter = frame.meter
        bar_ticks = meter.bar_ticks
        starts = meter.group_starts
        name = self._section.name
        rng = frame.rng
        energy = self._energy
        notes: list[LineNote] = []
        kicks: list[int] = []

        def hit(tick, pitch, base, weight, tone="drum"):
            notes.append(
                LineNote(
                    spec.role,
                    tick,
                    100,
                    pitch,
                    generic._velocity(frame, base, weight, 10),
                    "normal",
                    tone,
                )
            )
            if pitch == KICK:
                kicks.append(tick)

        if name == "coda" and energy < 0.5:
            frame.count("drums_tacet_coda")
            return [], ()
        cymbal = RIDE if name in ("interlude", "finale") else CLOSED_HAT
        four = meter.label == "4/4"
        for bar in range(frame.measures):
            start = bar * bar_ticks
            last = bar == frame.measures - 1
            fill_from = bar_ticks - Q if last else bar_ticks
            for tick in range(0, fill_from, E8):
                hit(start + tick, cymbal, 0.55, meter.accent_weight(tick), "time")
            if four:
                snares, kick_ticks = [Q, 3 * Q], {0, 2 * Q + E8}
            else:
                # odd meter: kick on the first group, snare on the last group's
                # start, kicks on the groups between (accents follow the groups)
                snares = [starts[-1]]
                kick_ticks = {0, *starts[1:-1]}
            for t in snares:
                if t < fill_from:
                    hit(start + t, SNARE, 0.95, 1.0, "backbeat")
            for t in sorted(kick_ticks):
                if t < fill_from:
                    hit(start + t, KICK, 0.9, 1.0 if t == 0 else 0.8)
            frame.count("group_accents", len(starts))
            if energy > 0.55:
                # irregular off-beat accent: a snare on an offbeat eighth
                offbeats = [t for t in range(E8, fill_from, E8) if t not in starts and t % Q]
                if offbeats:
                    hit(start + rng.choice(offbeats), SNARE, 0.75, 0.6, "offbeat_accent")
                    frame.count("offbeat_accents")
            if bar == 0:
                hit(start, CRASH, 0.9, 1.0, "crash")
            if fill_from < bar_ticks:
                toms = (SNARE, HIGH_TOM, MID_TOM, LOW_TOM)
                unit = S16 if energy > 0.5 else E8
                count = (bar_ticks - fill_from) // unit
                for index, tick in enumerate(range(fill_from, bar_ticks, unit)):
                    hit(start + tick, toms[min(3, index * 4 // max(1, count))], 0.85, 0.7, "fill")
        return notes, tuple(sorted(set(kicks)))

    # ------------------------------------------------------------------ melody
    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        section = self._section
        name = section.name
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": name}
        cell = PROG_VOCAB.cell_bars * frame.meter.bar_ticks
        hook = None
        theme_a = self._themes.get("A")
        if name == "overture":
            hook = theme_a
        elif name == "verse":
            hook = self._themes.get("B")
        elif name == "development" and theme_a is not None:
            hook = develop_motif(theme_a, self._development_op, cell)
            frame.count(f"leitmotif_{self._development_op}")
        elif name == "finale" and theme_a is not None:
            hook = theme_a  # the overture theme returns literally
            frame.count("leitmotif_return")
        elif name == "interlude":
            hook = previous_motif
        result = self.improviser.line(
            frame,
            spec.role,
            spec.register,
            previous_pitch,
            hook,
            section.melody,
            max(0.0, min(1.0, self._energy)),
            develop=section.melody == "solo",
        )
        if name == "overture" and "A" not in self._themes:
            self._themes["A"] = result.motif
        if name == "verse" and "B" not in self._themes:
            self._themes["B"] = result.motif
        if name == "interlude":
            frame.count("solo_phrases")
        return list(result.notes), result.motif, {**result.info, "section": name, "candidates": 3}

    def counter(self, frame, spec, melody):
        """Contrapuntal imitation in the development and finale: the guitar
        restates the lead one meter-group later, a diatonic sixth below."""
        if self._section.name not in ("development", "finale") or not melody:
            return []
        pcs = sorted(set(frame.scale_pcs()))
        low, high = spec.register
        delay = frame.meter.group_starts[1] if len(frame.meter.group_starts) > 1 else Q
        total = frame.total_ticks
        out = []
        for note in melody:
            tick = note.tick + delay
            if tick >= total:
                continue
            down, steps = note.pitch, 0
            while steps < 5:  # a sixth below = five scale steps down
                down -= 1
                if down % 12 in pcs:
                    steps += 1
            while down < low:
                down += 12
            if down <= high:
                out.append(
                    LineNote(
                        spec.role,
                        tick,
                        min(note.duration, total - tick),
                        down,
                        max(1, note.velocity - 10),
                        note.articulation,
                        "imitation",
                    )
                )
        frame.count("counter_imitation_notes", len(out))
        return out

    def pad(self, frame, spec):
        """Mellotron strings/choir: the movement's chords held across each bar,
        voice-led, in the overture, development, finale and coda."""
        if self._section.name not in MELLOTRON_SECTIONS:
            frame.count("mellotron_tacet")
            return []
        low, high = spec.register
        centre = (low + high) / 2
        out = []
        velocity = 44 + round(20 * self._energy)
        for slot in frame.slots:
            pcs = list(slot.chord.structure.pitch_classes)[:4]
            voicing = sorted({_near(pc, centre, low, high) for pc in pcs})
            centre = sum(voicing) / len(voicing)
            for pitch in voicing:
                out.append(
                    LineNote(
                        spec.role,
                        slot.start_tick,
                        slot.duration_ticks - 20,
                        pitch,
                        velocity,
                        "legato",
                        "mellotron",
                    )
                )
        frame.count("mellotron_chords", len(frame.slots))
        return out
