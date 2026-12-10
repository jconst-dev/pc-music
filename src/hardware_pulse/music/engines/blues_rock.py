"""Blues Rock engine (catalog order after Alternative Rock).

Research-grounded rules (``docs/music-research.md`` §Blues Rock); design
decisions are marked *design*:

- The whole song lives in blues forms: "Blues rock songs often follow typical
  blues structures, such as twelve-bar blues, sixteen-bar blues" (Wikipedia
  "Blues rock"). 12-bar I I I I IV IV I I V IV I V with the "V–IV–I–I shuffle
  blues pattern" in the last line, the quick change ("IV chord in the second
  bar"), and the minor blues i7 i7 i7 i7 iv7 iv7 i7 i7 bVI7 V7 i7 i7
  (Wikipedia "Twelve-bar blues"); 8-bar I V7 IV7 IV7 I V7–IV7 I V7, where "the
  move to the IV chord usually happens at bar 3" (Wikipedia "Eight-bar
  blues"); 16-bar by extending bars 1–4 of the 12-bar (Wikipedia
  "Sixteen-bar blues").
- "Dominant 7th chords are generally used throughout a blues progression"
  (Twelve-bar blues). A chorus that continues ends on V ("the twelfth bar may
  end on the dominant", Wikipedia "Turnaround (music)"); the last one on I.
- Melody: "Melodic lines typically draw on the minor pentatonic while
  highlighting blue notes" (Wikipedia "Blues") over an "essentially
  major-mode structure" (Everett 2004, MTO 10.4); "a single version of this
  blues scale is commonly used over all changes" (Wikipedia "Blues scale").
  Blue notes: "bending or glide between the two tones is an essential
  characteristic" (Wikipedia "Blue note") — the b3→3 scoop (``bend``).
- AAB: "a line sung over the first four bars, its repetition over the next
  four, and a longer concluding line" (Blues); "three four-bar phrases that
  align with an AAB call-and-response pattern" (Blues). *Design*: inside each
  4-bar line the voice takes bars 1–2 and the guitar answers in bars 3–4
  (no source places the fills; it follows the phrase structure).
- Rhythm: "a straight eighth-note or rock rhythm instead of triplets usually
  found in blues" (Blues rock) — straight by default, a shuffle sometimes
  (Swing time: the first note of a pair "twice … the duration"); "the
  backbeat, with accents on the second and fourth beats" (Blues).
- Bass: "blues shuffles or walking bass" (Blues); "bass and piano boogie in
  the major mode" (Everett). Guitar: "heavy guitar riffs, string-bending
  blues-scale guitar solos, strong beat"; "extended boogie jams typically
  focused on electric guitar solos" (Blues rock) — several solo choruses.
- *Design*: solo intensity grows chorus by chorus (no source read describes
  solo development across choruses).
"""

from __future__ import annotations

from dataclasses import replace as _replace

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

S16 = 240
E8 = 480
Q = 960
SHUFFLE_OFFBEAT = 640

BLUES_ROCK_INFO = EngineInfo(
    style_id="blues_rock",
    label="Blues Rock",
    family="rock",
    version="0.1.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="blues_rock",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter"),
    techniques=(
        "twelve_bar_form",
        "quick_change",
        "minor_blues",
        "eight_bar_form",
        "sixteen_bar_form",
        "dominant_sevenths",
        "turnaround_on_v",
        "aab_lines",
        "voice_guitar_call_response",
        "minor_pentatonic_over_major",
        "blue_note_glide",
        "straight_rock_eighths",
        "optional_shuffle",
        "backbeat",
        "boogie_comping",
        "walking_bass",
        "boogie_bass",
        "multi_chorus_solo",
    ),
    limitations=(
        "compasso especializado: 4/4 (reto ou shuffle); 12/8 e outros usam o compositor "
        "genérico com aviso (blues_rock_meter_unsupported)",
        "blue notes microtonais (316 c, 583 c, 969 c) aproximadas por bend de um "
        "semitom; sem afinação microtonal",
        "sem voz cantada: a linha AAB é tocada pelo lead",
        "lugar das respostas (compassos 3–4 de cada linha) e crescimento do solo por "
        "coro são decisões de projeto",
        "estilo só manual por padrão (fora de AUTO_GENRES; habilitável no modo automático)",
    ),
)

TECHNIQUES = (
    TechniqueSupport("blue_note_bend", True, "bend", "pitch bend −1 st → 0", "GM pitch bend"),
    TechniqueSupport("full_bend", True, "bend_full", "pitch bend", "GM pitch bend"),
    TechniqueSupport("vibrato", True, "vibrato", "modulação", "depende do programa"),
    TechniqueSupport("microtonal_blue_note", False, None, "não escrito", "sem microtons"),
    TechniqueSupport("slide_guitar", False, None, "não escrito", "não implementado"),
)

# --------------------------------------------------------------- forms
# semitone offsets over the tonic, one per bar
TWELVE = (0, 0, 0, 0, 5, 5, 0, 0, 7, 5, 0, 7)
QUICK = (0, 5, 0, 0, 5, 5, 0, 0, 7, 5, 0, 7)
MINOR_TWELVE = (0, 0, 0, 0, 5, 5, 0, 0, 8, 7, 0, 7)
EIGHT = (0, 7, 5, 5, 0, 7, 0, 7)
SIXTEEN = (0, 0, 0, 0, 0, 0, 0, 0, 5, 5, 0, 0, 7, 5, 0, 7)
BLUES_FORMS = {"twelve": TWELVE, "quick": QUICK, "eight": EIGHT, "sixteen": SIXTEEN}
MINOR_MODES = ("aeolian", "natural_minor", "dorian", "phrygian", "harmonic_minor")
MINOR_PENT = (0, 3, 5, 7, 10)
BLUES = (0, 3, 5, 6, 7, 10)


def _sections(form: str):
    lines = len(BLUES_FORMS[form]) // 4  # phrases per chorus (4 bars each)
    intro = Section("intro", "tacet", -0.05)  # the band plays the last line
    head = Section("verse", "theme", 0.0, repeat=(lines, lines))
    solo = Section("solo", "solo", 0.25, repeat=(2 * lines, 3 * lines))
    outro = Section("outro", "theme", 0.05, repeat=(lines, lines))
    return (intro, head, head, solo, outro)


BLUES_ROCK_FORMS = tuple(FormTemplate(name, _sections(name)) for name in BLUES_FORMS)
SECTION_DYNAMICS = {
    "intro": (0.85, 0.95),
    "verse": (0.9, 0.95),
    "solo": (0.95, 1.15),
    "outro": (1.0, 0.8),
}
SHUFFLE_PROBABILITY = 0.3


def _minor(key) -> bool:
    return key.mode_name in MINOR_MODES


def blues_rock_scale(frame, chord) -> tuple[int, ...]:
    """Minor pentatonic (the blues scale in solos) on the key tonic over every
    chord, plus the chord tones (Blues scale; Everett)."""
    tonic = frame.key.tonic.pitch_class
    degrees = BLUES if frame.section == "solo" else MINOR_PENT
    return tuple(sorted({(tonic + d) % 12 for d in degrees} | set(chord.structure.pitch_classes)))


def _br_rhythm(frame, mode, rng, intensity):
    cell = 2 * frame.meter.bar_ticks
    out, tick = [], 0
    if mode == "solo":
        while tick < cell - Q:
            roll = rng.random()
            if roll < 0.25 + 0.35 * intensity:
                for k in range(3 if rng.random() < 0.4 else 4):
                    out.append((tick + k * (Q // 3 if k < 3 else S16), S16))
                tick += Q
            elif roll < 0.7:
                out.append((tick, E8))
                tick += E8
            else:
                out.append((tick, 2 * Q))  # held, bent and shaken
                tick += 2 * Q
        return out
    # the sung line: talk-like eighths and quarters in the first bar and a half
    while tick < frame.meter.bar_ticks + Q:
        length = rng.choice((E8, E8, Q, 3 * E8))
        out.append((tick, length))
        tick += length
    return out


def _br_articulation(tone, duration, frame):
    solo = frame.section == "solo"
    if solo and tone == "target" and duration >= 2 * Q:
        return "bend_full"
    if tone == "target" and duration >= Q:
        return "vibrato"
    return "accent" if tone == "target" else "normal"


BR_VOCAB = Vocabulary(
    name="blues_rock",
    cell_rhythm=_br_rhythm,
    scale_for=blues_rock_scale,
    target_degrees=(1, 3, 5, 7),
    connectors={"scale": 1.0, "repeat": 0.5, "neighbor": 0.3, "chromatic": 0.2},
    stable_degrees=(1, 5),
    open_degrees=(5, 7),
    max_leap=7,
    articulation=_br_articulation,
    breath_ticks=480,
)


class BluesRockEngine(GenreEngine):
    """Blues forms end to end (12/quick/8/16-bar, minor blues), dominant
    sevenths, AAB lines answered by the guitar, straight rock eighths or a
    shuffle, boogie comping, walking/boogie bass, multi-chorus solos."""

    info = BLUES_ROCK_INFO
    OWNS_PROGRESSION = True
    DIRECTOR_SECTIONS = {
        "introduction": "intro",
        "exposition": "verse",
        "variation": "verse",
        "development": "solo",
        "transition": "solo",
        "contrast": "solo",
        "climax": "solo",
        "recapitulation": "verse",
        "resolution": "outro",
        "coda": "outro",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(BLUES_ROCK_FORMS)
        self.improviser = Improviser(BR_VOCAB, self.memory)
        self._section = Section("", "tacet")
        self._form_name = "twelve"
        self._lines: dict[int, Motif] = {}
        self._shuffle = False
        self._chorus_phrase = 0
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
        self._lines = {}
        self._shuffle = rng.random() < SHUFFLE_PROBABILITY
        self._form_name = self.form.template or "twelve"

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
        lines = len(self._form()) // 4
        # the intro plays the last line of the form; sections start a chorus
        self._chorus_phrase = lines - 1 if name == "intro" else self._section_phrase % lines
        self._previous_name = name
        boost = 0.1 * (self._section_phrase // lines) if name == "solo" else 0.0
        self._energy = max(0.0, min(1.0, dims.get("energy", 0.5) + self._section.intensity + boost))
        return name

    def _form(self) -> tuple[int, ...]:
        return BLUES_FORMS.get(self._form_name, TWELVE)

    def required_roles(self, section: str) -> tuple[str, ...]:
        if section in ("verse", "outro"):
            return ("melody", "counter")  # the line and the guitar's answer
        return ("melody",) if section == "solo" else ()

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    def phrase_key(self, key, section, *, directed):
        """No engine modulation: no source read describes one in blues rock (the
        form repeats in one key). Director keys change at section boundaries."""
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
        minor = _minor(key)
        form = MINOR_TWELVE if minor and self._form_name in ("twelve", "quick") else self._form()
        start = self._chorus_phrase * 4
        offsets = [form[(start + i) % len(form)] for i in range(measures)]
        lines = len(form) // 4
        last_line = self._chorus_phrase == lines - 1
        final = (
            last_line and section == "outro" and self._section_phrase >= self._section.repeat[0] - 1
        )
        if final:
            offsets[-1] = 0  # the song ends on I, not on the turnaround V
        tonic = key.tonic.pitch_class
        slots = []
        for i, offset in enumerate(offsets):
            if minor and offset in (0, 5):
                spec = "m7"  # i7, iv7 of the minor blues
            else:
                spec = "7"  # dominant sevenths throughout
            choice = make_choice(
                key,
                (tonic + offset) % 12,
                spec,
                degree=None,
                function="T" if offset == 0 else "D" if offset in (7, 8) else "PD",
                device=f"blues_{self._form_name}",
            )
            slots.append(
                HarmonySlot(
                    i * meter.bar_ticks,
                    meter.bar_ticks,
                    choice,
                    reasons=(f"blues_rock:{self._form_name}:{start + i + 1}",),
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
        return tuple(slots), {
            "entry_chord": None,
            "cadence": "final" if final else "turnaround" if last_line else "blues",
            "cadence_forced": False,
            "chords_per_bar": 1,
            "skeleton": tuple(offsets),
            "candidates": 1,
            "selected_score": 1.0,
            "blues_form": "minor_twelve" if form is MINOR_TWELVE else self._form_name,
            "blues_bars": tuple(range(start + 1, start + measures + 1)),
            "blues_line": self._chorus_phrase,
            "blues_shuffle": self._shuffle,
        }

    # ------------------------------------------------------------- helpers
    def _tick(self, offset: int) -> int:
        if self._shuffle and offset % Q == E8:
            return offset - E8 + SHUFFLE_OFFBEAT
        return offset

    def _supported(self, frame) -> bool:
        return frame.meter.label == "4/4"

    # ---------------------------------------------------------- rhythm gtr
    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        """Boogie comping: root with the fifth and sixth (and the b7 at high
        energy) in eighths on the low strings — the major-mode boogie under
        the minor-pentatonic melody (Everett). Minor blues: fifth and b7."""
        if not self._supported(frame):
            frame.count("blues_rock_meter_unsupported")
            return generic.compose_harmony(frame, spec, melody)
        low, high = spec.register
        bar = frame.meter.bar_ticks
        minor = _minor(frame.key)
        if minor:
            pattern = (7, 7, 10, 7)
        else:
            # 1–5, 1–6, 1–b7, 1–6 in every half bar: the dominant seventh's b7
            # is always played
            pattern = (7, 9, 10, 9)
        notes = []
        for b in range(frame.measures):
            chord = frame.slot_at(b * bar).chord
            root = place(chord.root_pc, (low, low + 11), low + 2)
            for k, offset in enumerate(range(0, bar, E8)):
                upper = pattern[k % len(pattern)]
                velocity = generic._velocity(frame, 0.78, frame.meter.accent_weight(offset), 8)
                for pitch in (root, root + upper):
                    if pitch <= high:
                        notes.append(
                            LineNote(
                                spec.role,
                                b * bar + self._tick(offset),
                                E8 - 50,
                                pitch,
                                velocity,
                                "palm_mute" if k % 2 else "normal",
                                "boogie",
                            )
                        )
            frame.count("boogie_bars")
        return notes

    # ---------------------------------------------------------------- bass
    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        """Head: boogie line in quarters (root, 3, 5, 6 / b7, 6, 5, 3).
        Solo: walking quarters through chord tones with a chromatic approach
        to the next bar's root (Blues: "walking bass")."""
        if not self._supported(frame):
            frame.count("blues_rock_meter_unsupported")
            return generic.compose_bass(frame, spec, kicks, previous_pitch)
        low, high = spec.register
        bar = frame.meter.bar_ticks
        minor = _minor(frame.key)
        third = 3 if minor else 4
        notes = []
        walking = self._section.name == "solo"
        for b in range(frame.measures):
            chord = frame.slot_at(b * bar).chord
            root = place(chord.root_pc, (low, low + 11), low)
            nxt_pc = frame.slot_at(min((b + 1) * bar, frame.total_ticks - 1)).chord.root_pc
            if walking:
                target = _near(nxt_pc, root + 7, low, high)
                approach = target - 1 if target > root + 5 else target + 1
                steps = (root, root + third, root + 7, approach)
                tone = "walking"
            else:
                steps = (
                    (root, root + third, root + 7, root + 9)
                    if b % 2 == 0
                    else (root + 10, root + 9, root + 7, root + third)
                )
                if minor:
                    steps = tuple(p if (p - root) != 9 else root + 10 for p in steps)
                tone = "boogie"
            for k, pitch in enumerate(steps):
                while pitch > high:
                    pitch -= 12
                notes.append(
                    LineNote(
                        spec.role,
                        b * bar + k * Q,
                        Q - 60,
                        pitch,
                        generic._velocity(frame, 0.82, frame.meter.accent_weight(k * Q), 6),
                        "normal",
                        tone,
                    )
                )
        frame.count("walking_bars" if walking else "boogie_bass_bars", frame.measures)
        return notes

    # --------------------------------------------------------------- drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        if not self._supported(frame):
            frame.count("blues_rock_meter_unsupported")
            return generic.compose_drums(frame, spec)
        bar = frame.meter.bar_ticks
        name = self._section.name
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

        cymbal = RIDE if name == "solo" and self._energy > 0.55 else CLOSED_HAT
        lines = len(self._form()) // 4
        turnaround = self._chorus_phrase == lines - 1
        for b in range(frame.measures):
            start = b * bar
            last = b == frame.measures - 1
            fill_from = bar - Q if last and turnaround else bar
            for offset in range(0, fill_from, E8):
                hit(
                    start + self._tick(offset),
                    cymbal,
                    0.55,
                    frame.meter.accent_weight(offset),
                    "time",
                )
            for t in (Q, 3 * Q):  # backbeat on 2 and 4
                if t < fill_from:
                    hit(start + t, SNARE, 0.95, 1.0, "backbeat")
            for t in (0, 2 * Q) if not self._shuffle else (0, 2 * Q, 2 * Q + E8):
                if t < fill_from:
                    hit(start + self._tick(t), KICK, 0.88, 1.0)
            if b == 0 and self._chorus_phrase == 0:
                hit(start, CRASH, 0.9, 1.0, "crash")  # top of the chorus
            if fill_from < bar:
                # turnaround fill into the next chorus
                unit = Q // 3 if self._shuffle else S16
                toms = (SNARE, HIGH_TOM, MID_TOM, LOW_TOM)
                count = (bar - fill_from) // unit
                for k, t in enumerate(range(fill_from, bar, unit)):
                    hit(start + t, toms[min(3, k * 4 // max(1, count))], 0.85, 0.7, "fill")
                frame.count("turnaround_fills")
        return notes, tuple(sorted(set(kicks)))

    # -------------------------------------------------------------- melody
    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        """AAB: the first line's motif is restated over the IV in the second
        line; the third line is new. Each line is sung in bars 1–2 of the
        phrase; bars 3–4 are left to the guitar's answer (counter)."""
        section = self._section
        name = section.name
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": name}
        line = self._chorus_phrase
        lines = len(self._form()) // 4
        hook = None
        if section.melody == "theme":
            if line == 1 and 0 in self._lines:
                hook = self._lines[0]  # A' — the repetition of the first line
                frame.count("aab_repetition")
            elif line == 0 and 0 in self._lines and name == "outro":
                hook = self._lines[0]  # the head returns
        elif section.melody == "solo":
            hook = previous_motif  # develop the solo idea chorus to chorus
        result = self.improviser.line(
            frame,
            spec.role,
            spec.register,
            previous_pitch,
            hook,
            section.melody,
            self._energy,
            develop=section.melody == "solo",
        )
        notes = list(result.notes)
        if section.melody == "theme":
            if line not in self._lines and name == "verse":
                self._lines[line] = result.motif
            half = 2 * frame.meter.bar_ticks
            notes = [n for n in notes if n.tick < half]
            notes = [_replace(n, duration=min(n.duration, half - n.tick)) for n in notes]
            frame.count("sung_lines")
            if line == lines - 1:
                frame.count("aab_answer_line")
        # blue-note glide: the major third of the key reached from b3 (scoop)
        tonic = frame.key.tonic.pitch_class
        if not _minor(frame.key):
            out = []
            for n in notes:
                if (n.pitch - tonic) % 12 == 4 and n.duration >= E8:
                    out.append(_replace(n, articulation="bend"))
                    frame.count("blue_note_glides")
                else:
                    out.append(n)
            notes = out
        return notes, result.motif, {**result.info, "section": name, "candidates": 3}

    def counter(self, frame, spec, melody):
        """The guitar's answer in bars 3–4 of each sung line: a minor-pentatonic
        lick on the key tonic that ends on a chord tone of the bar."""
        if self._section.melody != "theme":
            return []
        low, high = spec.register
        bar = frame.meter.bar_ticks
        rng = frame.rng
        tonic = frame.key.tonic.pitch_class
        pcs = sorted({(tonic + d) % 12 for d in MINOR_PENT})
        out = []
        start = 2 * bar
        pitch = _near(tonic, (low + high) / 2, low, high)
        tick = start + rng.choice((0, E8))
        end = start + bar + Q
        while tick < end:
            length = rng.choice((E8, E8, S16 * 3, Q)) if tick < end - Q else Q
            step = rng.choice((-2, -1, -1, 1, 2))
            idx = min(range(len(pcs)), key=lambda i: abs(pcs[i] - pitch % 12))
            pc = pcs[(idx + step) % len(pcs)]
            pitch = _near(pc, pitch, low, high)
            out.append(
                LineNote(
                    spec.role,
                    tick,
                    length - 30,
                    pitch,
                    generic._velocity(frame, 0.75, 0.6, 8),
                    "normal",
                    "fill",
                )
            )
            tick += length
        if out:  # resolve to the root of the chord under the last note
            last = out[-1]
            root = frame.slot_at(min(last.tick, frame.total_ticks - 1)).chord.root_pc
            out[-1] = LineNote(
                spec.role,
                last.tick,
                last.duration + Q // 2,
                _near(root, last.pitch, low, high),
                last.velocity,
                "vibrato",
                "fill_end",
            )
        frame.count("guitar_answers")
        return out
