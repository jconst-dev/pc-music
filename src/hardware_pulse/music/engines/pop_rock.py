"""Pop Rock engine (catalog order after Blues Rock).

Research-grounded rules (``docs/music-research.md`` §Pop Rock); design
decisions are marked *design*:

- Functional, diatonic major-key harmony: the tonal norms of 1950s–60s pop
  "are the same norms common to" common-practice tonality (Everett 2004, MTO
  10.4) — unlike the modal/pentatonic classes of rock. Progressions: I–V–vi–IV
  and its rotations V–vi–IV–I, vi–IV–I–V, IV–I–V–vi, I–V–bVII–IV (Wikipedia
  "I–V–vi–IV progression"); the '50s I–vi–IV–V, I–IV–vi–V, I–vi–ii–V, the
  borrowed iv in I–vi–iv–V, "two beats (half-measure) per chord", and a bass
  that "descends in major or minor thirds" through I, vi, IV (Wikipedia
  "50s progression"); mixture: bVI–bVII–I passing triads (Everett, "P.S. I
  Love You"), double-plagal bVII–IV–I.
- Form: "intro, verse, pre-chorus, chorus, verse, pre-chorus, chorus, bridge,
  chorus, with an optional outro" (Wikipedia "Song structure"). The verse
  prolongs the tonic "with chords closely related to the tonic, such as iii or
  vi"; the pre-chorus is "often built on IV or ii", "harmonically probing",
  e.g. ii then V7/V "heard as a secondary dominant" into the chorus; the chorus
  "nearly always prolongs the tonic", "is always of greater musical and
  emotional intensity", "with added instrumentation" and "a usual thickening
  of texture from the addition of backing vocals" (Song structure;
  "Verse–chorus form"). The bridge / middle eight: "a significantly different
  melody", "usually placed after the second chorus", eight bars ("Thirty-two
  bar form"), "usually end on the dominant". Outro: "no new melodies or
  riffs", "many songs end with a fade-out". Solo: "a melodic line which may
  be the melody used by the singer".
- Hook: "a musical or lyrical phrase that stands out and is easily
  remembered", "found in, or consist of, the chorus" (Wikipedia "Hook
  (music)"); the chorus keeps its words and melody, the verse "reuses the same
  melody" (Song structure).
- Gear change: phrase modulation "at or near the end", "without any
  transition material", a half or whole step up (Wikipedia "Modulation
  (music)"; Everett).
- Texture: "ringing guitars" and "vocal harmonies", "double backbeats"
  (Wikipedia "Power pop"); "big, lush productions" (Wikipedia "Soft rock").
- *Design*: strummed full-triad guitar (no source read gives guitar parts),
  root–fifth bass with the descending-thirds line on the '50s loop, drum fill
  into each chorus, chorus melody lifted a step of register, backing vocal a
  diatonic third above the lead in the chorus.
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
    CLOSED_HAT,
    CRASH,
    HIGH_TOM,
    KICK,
    LOW_TOM,
    MID_TOM,
    OPEN_HAT,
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

POP_ROCK_INFO = EngineInfo(
    style_id="pop_rock",
    label="Pop Rock",
    family="rock",
    version="0.1.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="pop_rock",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter", "pad"),
    techniques=(
        "functional_diatonic_harmony",
        "axis_progression_rotations",
        "fifties_progression",
        "half_bar_harmonic_rhythm",
        "descending_thirds_bass",
        "pre_chorus_secondary_dominant",
        "chorus_tonic_prolongation",
        "chorus_hook_return",
        "middle_eight_on_dominant",
        "mixture_bvi_bvii",
        "gear_change",
        "fade_out_outro",
        "backing_vocal_thirds",
        "strummed_triads",
        "double_backbeat",
        "chorus_fill",
        "solo_paraphrases_melody",
    ),
    limitations=(
        "compasso especializado: 4/4; outros compassos usam o compositor genérico "
        "com aviso (pop_rock_meter_unsupported)",
        "sem voz cantada: linha principal e vocais de apoio tocados por instrumentos",
        "guitarra dedilhada, baixo e bateria: decisões de projeto (fontes lidas não "
        "descrevem as partes instrumentais)",
        "andamento e duração (~3 min) não controlados pelo motor",
        "estilo só manual por padrão (fora de AUTO_GENRES; habilitável no modo automático)",
    ),
)

TECHNIQUES = (
    TechniqueSupport(
        "strummed_chords", True, "normal", "tríades em colcheias", "guitarra GM 25/27"
    ),
    TechniqueSupport("backing_vocals", True, "legato", "terça acima no refrão", "coro GM 53"),
    TechniqueSupport("fade_out", True, None, "curva de dinâmica decrescente", "velocidades"),
    TechniqueSupport("twelve_string_jangle", False, None, "não escrito", "sem timbre próprio"),
)

# ------------------------------------------------------------- harmony
# (semitones over the tonic, triad quality, bars) — each bar holds one chord
# or two (half-bar rhythm) per the '50s progression.
LOOPS = {
    "axis": ((0, "maj"), (7, "maj"), (9, "min"), (5, "maj")),  # I V vi IV
    "axis_minor_start": ((9, "min"), (5, "maj"), (0, "maj"), (7, "maj")),  # vi IV I V
    "axis_iv_start": ((5, "maj"), (0, "maj"), (7, "maj"), (9, "min")),  # IV I V vi
    "axis_bvii": ((0, "maj"), (7, "maj"), (10, "maj"), (5, "maj")),  # I V bVII IV
    "fifties": ((0, "maj"), (9, "min"), (5, "maj"), (7, "maj")),  # I vi IV V
    "fifties_ii": ((0, "maj"), (9, "min"), (2, "min"), (7, "maj")),  # I vi ii V
    "fifties_borrowed": ((0, "maj"), (9, "min"), (5, "min"), (7, "maj")),  # I vi iv V
    "boston": ((0, "maj"), (5, "maj"), (9, "min"), (7, "maj")),  # I IV vi V
}
VERSE_LOOPS = (  # tonic prolonged with iii / vi
    ((0, "maj"), (4, "min"), (9, "min"), (0, "maj")),
    ((0, "maj"), (9, "min"), (0, "maj"), (4, "min")),
)
PRE_LOOPS = (  # IV or ii, probing, V7/V then V into the chorus
    ((5, "maj"), (2, "min"), (2, "7"), (7, "7")),
    ((2, "min"), (5, "maj"), (2, "7"), (7, "7")),
)
BRIDGE_LOOPS = (  # contrast, ends on the dominant; mixture bVI–bVII
    ((9, "min"), (4, "min"), (8, "maj"), (10, "maj"), (5, "maj"), (2, "min"), (5, "maj"), (7, "7")),
    ((5, "maj"), (4, "min"), (9, "min"), (2, "min"), (8, "maj"), (10, "maj"), (5, "maj"), (7, "7")),
)
CHORUS_FAMILIES = (
    "axis",
    "axis_minor_start",
    "axis_iv_start",
    "axis_bvii",
    "fifties",
    "fifties_ii",
    "fifties_borrowed",
    "boston",
)

# ---------------------------------------------------------------- form
INTRO = Section("intro", "tacet", -0.1)
VERSE = Section("verse", "theme", -0.1)
PRE = Section("pre_chorus", "variation", 0.0)
CHORUS = Section("chorus", "theme", 0.25)
POST = Section("post_chorus", "theme", 0.2)
BRIDGE = Section("bridge", "variation", 0.05, repeat=(2, 2))  # middle eight
SOLO = Section("solo", "variation", 0.15)
OUTRO = Section("outro", "theme", 0.0, repeat=(2, 2))  # fade on the chorus

POP_ROCK_FORMS = (
    FormTemplate(
        "standard",
        (INTRO, VERSE, PRE, CHORUS, VERSE, PRE, CHORUS, BRIDGE, CHORUS, OUTRO),
    ),
    FormTemplate(
        "post_chorus",
        (INTRO, VERSE, PRE, CHORUS, POST, VERSE, PRE, CHORUS, POST, BRIDGE, CHORUS, OUTRO),
    ),
    FormTemplate(
        "solo_break",
        (INTRO, VERSE, CHORUS, VERSE, CHORUS, BRIDGE, SOLO, CHORUS, OUTRO),
    ),
)
SECTION_DYNAMICS = {
    "intro": (0.85, 0.9),
    "verse": (0.8, 0.85),
    "pre_chorus": (0.85, 1.0),
    "chorus": (1.05, 1.1),
    "post_chorus": (1.05, 1.0),
    "bridge": (0.85, 0.95),
    "solo": (0.95, 1.0),
    "outro": (1.0, 0.35),  # fade-out
}
GEAR_CHANGE_PROBABILITY = 0.4
LOUD = ("chorus", "post_chorus", "outro")


def pop_rock_scale(frame, chord) -> tuple[int, ...]:
    """The major key (diatonic, functional) with the chord's own tones (so a
    secondary dominant's leading tone or a borrowed chord is in the scale)."""
    return tuple(sorted(set(frame.scale_pcs()) | set(chord.structure.pitch_classes)))


def _pr_rhythm(frame, mode, rng, intensity):
    cell = 2 * frame.meter.bar_ticks
    out, tick = [], 0
    chorus = frame.section in LOUD
    while tick < cell - Q:
        if chorus:
            length = rng.choice((E8, Q, Q, 3 * E8, 2 * Q))  # held hook notes
        else:
            length = rng.choice((E8, E8, Q, 3 * E8))  # syllabic verse
        out.append((tick, length))
        tick += length
    return out


def _pr_articulation(tone, duration, frame):
    if tone == "target" and duration >= 2 * Q:
        return "vibrato"
    return "legato" if duration >= Q else "normal"


PR_VOCAB = Vocabulary(
    name="pop_rock",
    cell_rhythm=_pr_rhythm,
    scale_for=pop_rock_scale,
    target_degrees=(1, 3, 5),
    connectors={"scale": 1.0, "repeat": 0.4, "neighbor": 0.4, "arpeggio": 0.3},
    stable_degrees=(1, 3),
    open_degrees=(5, 2),
    max_leap=8,
    articulation=_pr_articulation,
    breath_ticks=480,
)


class PopRockEngine(GenreEngine):
    """Verse / pre-chorus / chorus / middle-eight songs in functional major-key
    harmony, a chorus hook that returns with backing vocals, gear change, fade."""

    info = POP_ROCK_INFO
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
        "coda": "outro",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(POP_ROCK_FORMS)
        self.improviser = Improviser(PR_VOCAB, self.memory)
        self._section = Section("", "tacet")
        self._loops: dict[str, tuple] = {}
        self._hooks: dict[str, Motif] = {}
        self._gear = 0
        self._gear_on = False
        self._chorus_count = 0
        self._chorus_total = 0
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
        self._gear = rng.choice((1, 2)) if rng.random() < GEAR_CHANGE_PROBABILITY else 0
        self._gear_on = False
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
        if name == "chorus" and first:
            self._chorus_count += 1
        self._previous_name = name
        self._energy = max(0.0, min(1.0, dims.get("energy", 0.5) + self._section.intensity))
        return name

    def required_roles(self, section: str) -> tuple[str, ...]:
        if section in ("chorus", "post_chorus"):
            return ("melody", "counter", "pad")  # added instrumentation, backing vocals
        return () if section == "intro" else ("melody",)

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    def phrase_key(self, key, section, *, directed):
        """Gear change: the last chorus (and the outro after it) a half or
        whole step up, with no transition material. Director keys change at
        section boundaries."""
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
        last_chorus = (
            section == "chorus"
            and self._chorus_total > 1
            and self._chorus_count == self._chorus_total
        )
        if self._gear and (last_chorus or (section == "outro" and self._gear_on)):
            self._gear_on = True
            tonic = key.tonic.transpose_semitones(self._gear, prefer_flats=True)
            return KeyContext(tonic, key.mode_name)
        self._gear_on = False
        return key

    # ------------------------------------------------------------- harmony
    def _loop(self, section, rng):
        source = {"post_chorus": "chorus", "outro": "chorus", "solo": "verse"}.get(section, section)
        if source in self._loops:
            return self._loops[source], True
        if source == "verse":
            loop, family = rng.choice(VERSE_LOOPS), "verse_tonic"
        elif source == "pre_chorus":
            loop, family = rng.choice(PRE_LOOPS), "pre_chorus_probe"
        elif source == "bridge":
            loop, family = rng.choice(BRIDGE_LOOPS), "middle_eight"
        else:
            family = rng.choice(CHORUS_FAMILIES)
            loop = LOOPS[family]
            if source == "intro" and "chorus" in self._loops:
                return self._loops["chorus"], True
        self._loops[source] = (loop, family)
        if source == "intro":
            self._loops.setdefault("chorus", (loop, family))  # the intro states the hook's changes
        return (loop, family), False

    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        (loop, family), returned = self._loop(section, rng)
        bar = meter.bar_ticks
        if section == "bridge":
            start = (self._section_phrase * measures) % len(loop)
            chords = [loop[(start + i) % len(loop)] for i in range(measures)]
            spans = [(i * bar, bar) for i in range(measures)]
        elif family.startswith("fifties") and self._energy > 0.4:
            # "two beats (half-measure) per chord": the loop twice per 4 bars
            chords = [loop[i % len(loop)] for i in range(2 * measures)]
            spans = [(i * bar // 2, bar // 2) for i in range(2 * measures)]
        else:
            chords = [loop[i % len(loop)] for i in range(measures)]
            spans = [(i * bar, bar) for i in range(measures)]
        cadence_used = None
        if cadence is not None and section not in ("pre_chorus", "bridge") and len(chords) >= 2:
            if cadence == "authentic":
                chords[-2:] = [(7, "7"), (0, "maj")]
            elif cadence == "half":
                chords[-1] = (7, "maj")
            cadence_used = cadence
        tonic = key.tonic.pitch_class
        slots = []
        for (start_tick, length), (offset, spec) in zip(spans, chords):
            root = (tonic + offset) % 12
            choice = make_choice(
                key,
                root,
                spec,
                degree=None,
                function="T" if offset in (0, 4, 9) else "D" if offset in (7, 11) else "PD",
                device="secondary_dominant" if (offset, spec) == (2, "7") else family,
            )
            slots.append(HarmonySlot(start_tick, length, choice, reasons=(f"pop_rock:{family}",)))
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
            "cadence": cadence_used or family,
            "cadence_forced": cadence_used is not None,
            "chords_per_bar": 2 if len(chords) > measures else 1,
            "skeleton": tuple(o for o, _ in chords),
            "candidates": 1,
            "selected_score": 1.0,
            "pop_family": family,
            "pop_loop_returned": returned,
            "pop_gear_change": self._gear if self._gear_on else 0,
        }

    # -------------------------------------------------------------- guitar
    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        """Strummed full triads (design): quarter strums in the verse, eighth
        down–up strums in the chorus, voice-led close position."""
        if frame.meter.label != "4/4":
            frame.count("pop_rock_meter_unsupported")
            return generic.compose_harmony(frame, spec, melody)
        low, high = spec.register
        name = self._section.name
        step = E8 if name in LOUD or name == "pre_chorus" else Q
        centre = (low + high) / 2
        notes = []
        for slot in frame.slots:
            pcs = list(slot.chord.structure.pitch_classes)
            voicing = sorted({_near(pc, centre, low, high) for pc in pcs})
            centre = sum(voicing) / len(voicing)
            end = slot.start_tick + slot.duration_ticks
            for k, tick in enumerate(range(slot.start_tick, end, step)):
                down = (tick // step) % 2 == 0
                for i, pitch in enumerate(voicing if down else voicing[::-1]):
                    notes.append(
                        LineNote(
                            spec.role,
                            tick + i * 12,  # the strum: strings a few ticks apart
                            min(step, end - tick) - 30,
                            pitch,
                            generic._velocity(
                                frame,
                                0.72 if down else 0.6,
                                frame.meter.accent_weight(tick % frame.meter.bar_ticks),
                                6,
                            ),
                            "normal",
                            "strum",
                        )
                    )
        frame.count("strummed_slots", len(frame.slots))
        return notes

    # ---------------------------------------------------------------- bass
    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        """Root and fifth (design); on a '50s loop the root moves down by
        thirds I→vi→IV ('50s progression)."""
        if frame.meter.label != "4/4":
            frame.count("pop_rock_meter_unsupported")
            return generic.compose_bass(frame, spec, kicks, previous_pitch)
        low, high = spec.register
        notes = []
        previous = None
        chorus = self._section.name in LOUD
        for slot in frame.slots:
            root_pc = slot.chord.root_pc
            if previous is None:
                root = place(root_pc, (low, low + 11), low + 4)
            else:
                # nearest placement below/at the previous root: descending motion
                options = [p for p in range(low, high + 1) if p % 12 == root_pc]
                below = [p for p in options if p <= previous]
                root = (
                    max(below)
                    if below and previous - max(below) <= 9
                    else min(options, key=lambda p: abs(p - previous))
                )
            if previous is not None and (previous - root) in (3, 4):
                frame.count("bass_descending_thirds")
            previous = root
            step = E8 if chorus else Q
            for k, tick in enumerate(
                range(slot.start_tick, slot.start_tick + slot.duration_ticks, step)
            ):
                pitch = root if k % 4 != 2 or not chorus else root + 7
                if not chorus and k % 2 == 1:
                    pitch = root + 7 if root + 7 <= high else root
                notes.append(
                    LineNote(
                        spec.role,
                        tick,
                        step - 40,
                        pitch,
                        generic._velocity(
                            frame, 0.8, frame.meter.accent_weight(tick % frame.meter.bar_ticks), 6
                        ),
                        "normal",
                        "root_fifth",
                    )
                )
        return notes

    # --------------------------------------------------------------- drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        if frame.meter.label != "4/4":
            frame.count("pop_rock_meter_unsupported")
            return generic.compose_drums(frame, spec)
        bar = frame.meter.bar_ticks
        name = self._section.name
        chorus = name in LOUD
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

        if name == "intro" and self._section_phrase == 0 and self._energy < 0.3:
            return [], ()
        into_chorus = (
            self._next_name == "chorus" and self._section_phrase == self._section.repeat[0] - 1
        )
        double = chorus and self._energy > 0.7
        for b in range(frame.measures):
            start = b * bar
            last = b == frame.measures - 1
            fill_from = bar - Q if last and (into_chorus or name == "pre_chorus") else bar
            for t in range(0, fill_from, E8):
                cym = (
                    OPEN_HAT
                    if chorus and t % Q == E8 and b % 2 == 1 and t == 3 * Q + E8
                    else CLOSED_HAT
                )
                hit(start + t, cym, 0.55 if chorus else 0.45, frame.meter.accent_weight(t), "time")
            backbeats = [Q, 3 * Q] + ([3 * Q + E8] if double else [])  # double backbeat
            for t in backbeats:
                if t < fill_from:
                    hit(start + t, SNARE, 0.92 if chorus else 0.75, 1.0, "backbeat")
            if double:
                frame.count("double_backbeats")
            for t in (0, 2 * Q) + ((2 * Q + E8,) if chorus else ()):
                if t < fill_from:
                    hit(start + t, KICK, 0.88, 1.0)
            if b == 0 and chorus:
                hit(start, CRASH, 0.9, 1.0, "crash")
            if fill_from < bar:
                toms = (SNARE, HIGH_TOM, MID_TOM, LOW_TOM)
                for k, t in enumerate(range(fill_from, bar, S16)):
                    hit(start + t, toms[min(3, k)], 0.8, 0.7, "fill")
                frame.count("fills_into_chorus" if into_chorus else "fills")
        return notes, tuple(sorted(set(kicks)))

    # -------------------------------------------------------------- melody
    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        """The verse reuses its melody; the chorus hook returns literally every
        chorus (and in the outro); the solo paraphrases the verse melody; the
        middle eight is new material."""
        section = self._section
        name = section.name
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": name}
        source = {"post_chorus": "chorus", "outro": "chorus", "solo": "verse"}.get(name, name)
        hook = self._hooks.get(source) if name != "bridge" else None
        low, high = spec.register
        if source == "chorus":
            low, high = low + 3, high  # the chorus line sits higher (design)
        result = self.improviser.line(
            frame, spec.role, (low, high), previous_pitch, hook, section.melody, self._energy
        )
        if source not in self._hooks and section.melody == "theme":
            self._hooks[source] = result.motif
        elif hook is not None:
            frame.count("chorus_hook_returns" if source == "chorus" else f"{source}_returns")
        if name == "solo":
            frame.count("solo_paraphrase")
        return list(result.notes), result.motif, {**result.info, "section": name, "candidates": 3}

    def counter(self, frame, spec, melody):
        """Backing vocals in the chorus: the lead doubled a diatonic third
        above (falling to a sixth below when out of range)."""
        if self._section.name not in ("chorus", "post_chorus", "outro") or not melody:
            return []
        pcs = sorted(set(frame.scale_pcs()))
        low, high = spec.register
        out = []
        for note in melody:
            up, steps = note.pitch, 0
            while steps < 2:
                up += 1
                if up % 12 in pcs:
                    steps += 1
            pitch = up if up <= high else up - 12
            if low <= pitch <= high:
                out.append(
                    replace(
                        note,
                        role=spec.role,
                        pitch=pitch,
                        velocity=max(1, note.velocity - 14),
                        tone="backing_vocal",
                    )
                )
        frame.count("backing_vocal_notes", len(out))
        return out

    def pad(self, frame, spec):
        """Lush chorus pad ("big, lush productions"): sustained chord tones."""
        if self._section.name not in ("chorus", "post_chorus", "outro", "bridge"):
            return []
        low, high = spec.register
        centre = (low + high) / 2
        out = []
        for slot in frame.slots:
            voicing = sorted(
                {_near(pc, centre, low, high) for pc in slot.chord.structure.pitch_classes}
            )
            centre = sum(voicing) / len(voicing)
            for pitch in voicing:
                out.append(
                    LineNote(
                        spec.role,
                        slot.start_tick,
                        slot.duration_ticks - 20,
                        pitch,
                        40 + round(20 * self._energy),
                        "legato",
                        "pad",
                    )
                )
        frame.count("pad_chords", len(frame.slots))
        return out
