"""Hard Rock engine (catalog order after Classic Rock).

Rules and their sources (``docs/music-research.md`` §Hard Rock):

- Riffs *outline the chord progression* (Wikipedia "Hard rock", citing
  AllMusic: hard rock riffs "tended to outline chord progressions in their
  hooks", while metal riffs "functioned as stand-alone melodies"). The riff is
  therefore written relative to each bar's chord root and moves with the
  changes — unlike the metal engine, whose riff sits on a pedal.
- Riffs are blues-scale and power-chord based ("string-bending blues-scale
  guitar solos", "heavy guitar riffs", "power chords"; Blues scale: minor
  pentatonic plus b5). A riff pairs a power-chord *call* with a single-note
  *response* ("A call and response often holds the song together", Riff).
- Power chords sit in the middle register within one octave (Power chord).
- Feel: "some swing in the back beat" (Hard rock) — a song is straight or
  shuffled (2:1 triplet offbeats, Swing time); drums: "driving rhythms, strong
  bass drum and a backbeat on snare, sometimes using cymbals for emphasis";
  double and delayed backbeats (Beat (music)).
- Bass: "works in conjunction with the drums, occasionally playing riffs, but
  usually providing a backing" (Hard rock); boogie sections alternate fifth and
  sixth over the root (Boogie rock).
- Harmony: Mixolydian I–bVII–IV–I and I–bVII–IV–V (Mixolydian mode), I–IV–V
  rock-and-roll changes and the 12-bar blues with the V–IV–I–I third line
  (Chord progression; Twelve-bar blues), a one-chord riff "remaining always
  upon the key-chord" (Chord progression, observed in hard rock), the
  double-plagal bVII–IV–I (named in Biamonte's abstract), and the ascending
  pentatonic i–bIII–IV–bVI (Chord progression).
- Form: verse/chorus; the solo "between the second chorus and third verse",
  rarely after the first chorus, or an extended outro solo (Guitar solo).
  Solos: blues scale over all the changes of a 12-bar chorus (Blues scale),
  bends and vibrato, harmonized dual leads (Guitar solo).
"""

from __future__ import annotations

import random
from dataclasses import replace

from hardware_pulse.music.engines.contracts import (
    EngineInfo,
    EngineStatus,
    GenreEngine,
    TechniqueSupport,
)
from hardware_pulse.music.engines.form import FormPlanner, FormTemplate, Section
from hardware_pulse.music.engines.melodic import Improviser, Vocabulary
from hardware_pulse.music.engines.riffs import RiffEvent, displace, extend, fragment, vary_melody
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
SHUFFLE_OFFBEAT = 640  # 2:1 swing: the offbeat eighth on the last triplet

HARD_ROCK_INFO = EngineInfo(
    style_id="hard_rock",
    label="Hard Rock",
    family="rock",
    version="0.1.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="hard_rock",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter"),
    techniques=(
        "riff_outlines_changes",
        "call_response_riff",
        "blues_scale_licks",
        "power_chords_mid_register",
        "palm_muted_drive",
        "chord_push_anticipation",
        "boogie_fifth_sixth",
        "shuffle_feel",
        "driving_backbeat",
        "double_backbeat",
        "delayed_backbeat",
        "crash_emphasis",
        "boogie_bass",
        "mixolydian_loops",
        "twelve_bar_solo",
        "double_plagal",
        "blues_bends",
        "harmonized_dual_lead",
        "verse_call_response_voice_riff",
    ),
    limitations=(
        "compasso especializado: 4/4 (reto ou shuffle); outros compassos usam o "
        "compositor genérico com aviso explícito (hard_rock_meter_unsupported)",
        "sem modulação iniciada pelo motor: nenhuma fonte lida descreve prática de "
        "modulação no hard rock; modulações do diretor entram na fronteira de seção",
        "sem voz cantada: a linha 'vocal' do verso/refrão é tocada pela guitarra solo",
        "palm mute aproximado; slide não escrito; legato sem hammer-on real",
        "estilo só manual (fora da seleção automática) até avaliação auditiva",
    ),
)

SUPPORTED_METERS = ("4/4",)


def meter_kind(meter) -> str | None:
    kind = f"{meter.numerator}/{meter.denominator}"
    return kind if kind in SUPPORTED_METERS else None


BLUES = (0, 3, 5, 6, 7, 10)  # minor pentatonic + b5 (Blues scale)
MINOR_PENT = (0, 3, 5, 7, 10)
MAJOR_PENT = (0, 2, 4, 7, 9)

# chord roots (semitones above the tonic) per progression family
PROGRESSIONS = {
    "mixolydian": ((0, 10, 5, 0), (0, 10, 5, 7)),  # I–bVII–IV–I, I–bVII–IV–V
    "double_plagal": ((10, 5, 0, 0),),  # bVII–IV–I
    "rock_and_roll": ((0, 5, 7, 5), (0, 0, 5, 7)),  # I–IV–V
    "monochord": ((0, 0, 0, 0),),  # one chord: the riff carries the song
    "aeolian": ((0, 10, 8, 10), (0, 10, 8, 7)),  # i–bVII–bVI(–bVII / –V)
    "pentatonic_ascent": ((0, 3, 5, 8),),  # i–bIII–IV–bVI
}
BLUES_12 = (0, 0, 0, 0, 5, 5, 0, 0, 7, 5, 0, 7)  # third line V–IV–I, turnaround V

# section → candidate families (major/Mixolydian keys, minor keys)
SECTION_FAMILIES = {
    "intro": (("monochord", "mixolydian"), ("monochord", "aeolian")),
    "verse": (("monochord", "mixolydian", "rock_and_roll"), ("monochord", "aeolian")),
    "chorus": (("mixolydian", "double_plagal", "rock_and_roll"), ("aeolian", "pentatonic_ascent")),
    "bridge": (("pentatonic_ascent", "aeolian"), ("pentatonic_ascent", "mixolydian")),
    "outro": (("mixolydian", "monochord"), ("aeolian", "monochord")),
}
SOLO_SECTIONS = ("solo", "outro_solo")

# ------------------------------------------------------------------ riffs
# A hard rock riff is two bars: a power-chord *call* and a single-note blues
# *response*; or a boogie (root with alternating fifth/sixth); or an
# anthem (ringing chords with a push into the next chord).
CALL_CELLS = (
    # (offset in 8ths, length in 8ths, kind)
    (
        (0, 1, "stab"),
        (1, 1, "pedal"),
        (2, 1, "stab"),
        (3, 1, "pedal"),
        (4, 2, "stab"),
        (7, 1, "push"),
    ),
    ((0, 2, "stab"), (2, 1, "pedal"), (3, 1, "stab"), (5, 1, "stab"), (7, 1, "push")),
    (
        (0, 1, "pedal"),
        (1, 1, "pedal"),
        (2, 2, "stab"),
        (4, 1, "pedal"),
        (5, 1, "pedal"),
        (6, 2, "stab"),
    ),
    ((0, 3, "stab"), (3, 1, "stab"), (4, 3, "stab"), (7, 1, "push")),
)
ANTHEM_CELLS = (
    ((0, 4, "stab"), (4, 3, "stab"), (7, 1, "push")),
    ((0, 6, "stab"), (6, 1, "stab"), (7, 1, "push")),
)
DRIVE_CELL = tuple((i, 1, "pedal" if i % 2 else "stab") for i in range(7)) + ((7, 1, "push"),)

TREATMENTS = {
    "intro": ("fragment", "literal", "literal", "literal"),
    "verse": ("literal", "literal", "literal", "vary"),
    "chorus": ("literal", "literal", "literal", "literal"),
    "bridge": ("literal", "displace", "fragment", "extend"),
    "solo": ("literal", "literal", "literal", "literal"),
    "outro_solo": ("literal", "literal", "literal", "literal"),
    "outro": ("literal", "literal", "fragment", "extend"),
}

SECTION_FEELS = {  # (low energy, normal, high energy)
    "intro": ("half", "drive", "drive"),
    "verse": ("half", "drive", "delayed_backbeat"),
    "chorus": ("drive", "drive", "double_backbeat"),
    "bridge": ("half", "half", "drive"),
    "solo": ("drive", "drive", "double_backbeat"),
    "outro_solo": ("drive", "double_backbeat", "double_backbeat"),
    "outro": ("drive", "drive", "double_backbeat"),
}
SECTION_DYNAMICS = {
    "intro": (0.85, 0.95),
    "verse": (0.88, 0.92),
    "chorus": (1.0, 1.0),
    "bridge": (0.85, 0.95),
    "solo": (0.95, 1.0),
    "outro_solo": (0.95, 1.0),
    "outro": (1.0, 0.85),
}

TECHNIQUES = (
    TechniqueSupport(
        "power_chords",
        True,
        None,
        "raiz + 5ª (+ oitava) no registro médio",
        "distorção/overdrive depende do preset GM 29/30",
    ),
    TechniqueSupport(
        "palm_mute",
        True,
        "palm_mute",
        "nota curta e −6 de velocity",
        "aproximado: GM não tem amostra abafada",
    ),
    TechniqueSupport(
        "shuffle",
        True,
        None,
        "colcheia do contratempo no 3º tercinado",
        "reproduzido como tempo das notas",
    ),
    TechniqueSupport("boogie", True, None, "raiz + 5ª/6ª alternadas", "reproduzido como notas"),
    TechniqueSupport(
        "bend", True, "bend_full", "pitch bend −2 st → alvo", "pitch bend; > 2 st fora da faixa GM"
    ),
    TechniqueSupport(
        "vibrato", True, "vibrato", "rampa CC1", "depende do modulador CC1 da SoundFont"
    ),
    TechniqueSupport(
        "legato", True, "legato", "duração até o próximo ataque", "sem hammer-on real"
    ),
    TechniqueSupport(
        "harmonized_dual_lead", True, None, "segunda guitarra em terças", "reproduzido como notas"
    ),
    TechniqueSupport("slide", False, None, "não escrito", "não implementado"),
)


def _cell_events(cell) -> list[RiffEvent]:
    return [RiffEvent(o * E8, n * E8, kind, 0) for o, n, kind in cell]


def _lick(rng, minor: bool, shuffle: bool) -> list[RiffEvent]:
    """Single-note blues response in the second half of the bar, low register,
    ending on the root (degrees of the blues scale above the bar root)."""
    unit = E8 if shuffle else rng.choice((E8, S16))
    start = 4 * E8 if unit == E8 else 4 * E8 + 2 * S16 * rng.randint(0, 1)
    count = (8 * E8 - start) // unit
    path = [rng.choice((3, 5, 7, 10)) if not minor else rng.choice((3, 5, 7))]
    while len(path) < count - 1:
        index = BLUES.index(path[-1]) if path[-1] in BLUES else 2
        index = max(0, min(len(BLUES) - 1, index + rng.choice((-1, -1, 1))))
        path.append(BLUES[index])
    path.append(0)  # the response lands on the root: the riff outlines the chord
    return [RiffEvent(start + k * unit, unit, "note", d) for k, d in enumerate(path[:count])]


# ------------------------------------------------------------------ melody
def hard_rock_scale(frame, chord) -> tuple[int, ...]:
    """Vocal line: the key's pentatonic (major pentatonic in major/Mixolydian
    keys, minor pentatonic in minor keys) plus chord tones. Solo: the blues
    scale on the key tonic over every chord (Blues scale)."""
    tonic = frame.key.tonic.pitch_class
    minor = frame.key.mode_name in ("aeolian", "natural_minor", "dorian", "phrygian")
    if frame.section in SOLO_SECTIONS:
        degrees = BLUES
    else:
        degrees = MINOR_PENT if minor else MAJOR_PENT
    pcs = {(tonic + d) % 12 for d in degrees}
    return tuple(sorted(pcs | set(chord.structure.pitch_classes)))


def _hr_rhythm(frame, mode, rng, intensity):
    cell = 2 * frame.meter.bar_ticks
    out = []
    tick = 0
    if mode == "solo":
        while tick < cell - Q:
            roll = rng.random()
            if roll < 0.35 + 0.3 * intensity:
                for k in range(4):  # a blues run in 16ths
                    out.append((tick + k * S16, S16))
                tick += Q
            elif roll < 0.75:
                out.append((tick, E8))
                tick += E8
            else:
                out.append((tick, 2 * Q))  # held, bent and shaken
                tick += 2 * Q
        return out
    # vocal-like line: syllabic eighths and quarters, phrase then breath
    while tick < cell - Q:
        length = rng.choice((E8, E8, Q, Q, 3 * E8))
        out.append((tick, length))
        tick += length
    return out


def _hr_articulation(tone, duration, frame):
    solo = frame.section in SOLO_SECTIONS
    if solo and tone == "target" and duration >= 2 * Q:
        return "bend_full"
    if tone == "target" and duration >= Q:
        return "vibrato"
    if solo and tone == "scale" and duration <= S16:
        return "legato"
    return "accent" if tone == "target" else "normal"


HR_VOCAB = Vocabulary(
    name="hard_rock",
    cell_rhythm=_hr_rhythm,
    scale_for=hard_rock_scale,
    target_degrees=(1, 5, 3),
    connectors={"scale": 1.0, "repeat": 0.4, "arpeggio": 0.4, "chromatic": 0.25, "neighbor": 0.3},
    stable_degrees=(1, 5),
    open_degrees=(5, 3),
    max_leap=7,
    articulation=_hr_articulation,
    breath_ticks=480,
)

# ------------------------------------------------------------------- form
INTRO = Section("intro", "tacet", -0.05)
VERSE = Section("verse", "theme", 0.0)
CHORUS = Section("chorus", "theme", 0.15)
BRIDGE = Section("bridge", "variation", 0.1)
SOLO = Section("solo", "solo", 0.3, repeat=(3, 3))  # one 12-bar blues chorus
OUTRO = Section("outro", "tacet", 0.05)
OUTRO_SOLO = Section("outro_solo", "solo", 0.3, repeat=(3, 3))

HARD_ROCK_FORMS = (
    # Guitar solo: "between the second chorus and third verse"
    FormTemplate("classic", (INTRO, VERSE, CHORUS, VERSE, CHORUS, SOLO, VERSE, CHORUS, OUTRO)),
    # "Extended guitar solos are sometimes used as a song's outro"
    FormTemplate("outro_solo", (INTRO, VERSE, CHORUS, VERSE, CHORUS, BRIDGE, CHORUS, OUTRO_SOLO)),
    # "In rarer cases, the guitar solo may come after the first chorus"
    FormTemplate("early_solo", (INTRO, VERSE, CHORUS, SOLO, VERSE, CHORUS, BRIDGE, CHORUS, OUTRO)),
    FormTemplate(
        "classic_bridge",
        (INTRO, VERSE, CHORUS, VERSE, CHORUS, SOLO, BRIDGE, CHORUS, OUTRO),
    ),
)
SHUFFLE_PROBABILITY = 0.35


def _intensity(frame, section) -> float:
    return max(0.0, min(1.0, frame.dim("energy") + section.intensity))


class HardRockEngine(GenreEngine):
    """Riffs that outline the changes, shuffle or straight backbeat, boogie,
    Mixolydian / blues harmony, verse-chorus form with a 12-bar solo."""

    info = HARD_ROCK_INFO
    OWNS_PROGRESSION = True
    DIRECTOR_SECTIONS = {
        "introduction": "intro",
        "exposition": "verse",
        "variation": "verse",
        "development": "bridge",
        "transition": "bridge",
        "contrast": "bridge",
        "climax": "solo",
        "recapitulation": "chorus",
        "resolution": "chorus",
        "coda": "outro",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(HARD_ROCK_FORMS)
        self.improviser = Improviser(HR_VOCAB, self.memory)
        self._section = Section("", "tacet")
        self._riffs: dict[str, tuple] = {}
        self._loops: dict[str, tuple[int, ...]] = {}
        self._hooks: dict[str, Motif] = {}
        self._last_loop: tuple[int, ...] | None = None
        self._shuffle = False
        self._feel = "drive"
        self._energy = 0.5
        self._section_phrase = 0  # phrase index inside the current section
        self._previous_name = ""
        self._last_role: str | None = None
        self._role_changed = True
        self._song_key = None
        self._pending_key = None
        self.director_log: list[dict[str, object]] = []

    # ------------------------------------------------------------- planning
    def _new_song(self, rng) -> None:
        self._riffs = {}
        self._loops = {}
        self._hooks = {}
        self._shuffle = rng.random() < SHUFFLE_PROBABILITY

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
        if name == self._previous_name and not new_song:
            self._section_phrase += 1
        else:
            self._section_phrase = 0
        self._previous_name = name
        self._energy = max(0.0, min(1.0, dims.get("energy", 0.5) + self._section.intensity))
        low, mid, high = SECTION_FEELS.get(name, ("half", "drive", "drive"))
        self._feel = low if self._energy < 0.35 else high if self._energy > 0.8 else mid
        return name

    def required_roles(self, section: str) -> tuple[str, ...]:
        roles = ("melody",) if section in ("verse", "chorus", "bridge", *SOLO_SECTIONS) else ()
        return roles + (("counter",) if section in SOLO_SECTIONS else ())

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    def phrase_key(self, key, section, *, directed):
        """No engine-initiated modulation (no source describes one for hard
        rock). A director's key change is applied at its section boundary and
        deferred inside a section."""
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
    @staticmethod
    def _minor(key) -> bool:
        return key.mode_name in ("aeolian", "natural_minor", "dorian", "phrygian")

    def _choose_loop(self, key, section: str, rng, dims) -> tuple[int, ...]:
        major_fams, minor_fams = SECTION_FAMILIES.get(section, SECTION_FAMILIES["verse"])
        families = minor_fams if self._minor(key) else major_fams
        complexity = dims.get("harmonic_complexity", 0.5)
        # telemetry: low complexity favours the one-chord riff / three chords
        weights = []
        for family in families:
            simple = family in ("monochord", "rock_and_roll")
            weights.append(1.0 + (0.8 if simple == (complexity < 0.4) else 0.0))
        family = rng.choices(families, weights=weights)[0]
        options = [o for o in PROGRESSIONS[family] if o != self._last_loop] or list(
            PROGRESSIONS[family]
        )
        return rng.choice(options), family

    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        returned = False
        if section in SOLO_SECTIONS:
            # the solo is a 12-bar blues chorus across its three phrases
            start = (self._section_phrase * measures) % 12
            roots = [BLUES_12[(start + i) % 12] for i in range(measures)]
            loop, family = BLUES_12, "blues_12"
        else:
            if section in self._loops:
                (loop, family), returned = self._loops[section], True
            else:
                loop, family = self._choose_loop(key, section, rng, dims)
                self._loops[section] = (loop, family)
            roots = [loop[i % len(loop)] for i in range(measures)]
        self._last_loop = loop
        cadence_used = None
        if cadence is not None and measures >= 2 and section not in SOLO_SECTIONS:
            # plagal (IV–I) or Mixolydian (bVII–I); half = end on V (or bVII in minor)
            if cadence == "authentic":
                roots[-2:] = [5 if not self._minor(key) else 10, 0]
            elif cadence == "half":
                roots[-1] = 7 if not self._minor(key) else 10
            cadence_used = cadence
        tonic = key.tonic.pitch_class
        bar = meter.bar_ticks
        slots = []
        for i, offset in enumerate(roots):
            choice = make_choice(
                key,
                (tonic + offset) % 12,
                "power",
                degree=None,
                function="T" if offset == 0 else "D" if offset in (7, 10) else "PD",
                device=family,
            )
            slots.append(HarmonySlot(i * bar, bar, choice, reasons=(f"hard_rock:{family}",)))
        if entry_chord is not None and slots:
            root_pc, spec, device = entry_chord
            first = slots[0]
            slots[0] = HarmonySlot(
                first.start_tick,
                first.duration_ticks,
                make_choice(key, root_pc, spec, degree=None, function="D-prep", device=device),
                reasons=(f"preparação da modulação: {device}",),
            )
        self._roots = tuple(roots)
        return tuple(slots), {
            "entry_chord": None,
            "cadence": cadence_used or family,
            "cadence_forced": cadence_used is not None,
            "chords_per_bar": 1,
            "skeleton": tuple(roots),
            "candidates": 1,
            "selected_score": 1.0,
            "hard_rock_family": family,
            "hard_rock_loop": tuple(loop),
            "hard_rock_loop_returned": returned,
            "hard_rock_shuffle": self._shuffle,
            "hard_rock_feel": self._feel,
            "hard_rock_meter": meter_kind(meter) or "unsupported",
            "hard_rock_riff_plan": tuple(self._treatment(b, measures) for b in range(measures)),
        }

    # ------------------------------------------------------------------ riff
    def _riff_kind(self, section: str) -> str:
        if section == "chorus":
            return "anthem"
        if section in SOLO_SECTIONS:
            return "drive"
        family = self._loops.get(section, ((), ""))[1]
        if family == "monochord" and self._shuffle:
            return "boogie"
        return "call_response"

    def _riff(self, frame) -> tuple[tuple[RiffEvent, ...], tuple[RiffEvent, ...]]:
        """Two-bar riff (call, response) of the section, composed once per song
        and restated literally when the section returns."""
        name = self._section.name or "_"
        source = "verse" if name == "outro" and "verse" in self._riffs else name
        if source in self._riffs:
            frame.count("riff_returns")
            return self._riffs[source]
        rng = frame.rng
        kind = self._riff_kind(name)
        minor = self._minor(frame.key)
        if kind == "anthem":
            call = _cell_events(rng.choice(ANTHEM_CELLS))
            response = _cell_events(rng.choice(ANTHEM_CELLS))
        elif kind == "drive":
            call = response = _cell_events(DRIVE_CELL)
        elif kind == "boogie":
            call = [RiffEvent(o * E8, E8, "boogie", 7 if o % 2 == 0 else 9) for o in range(8)]
            response = list(call[:6]) + [
                RiffEvent(6 * E8, E8, "boogie", 10),
                RiffEvent(7 * E8, E8, "boogie", 9),
            ]
        else:
            call = _cell_events(rng.choice(CALL_CELLS))
            head = [e for e in call if e.offset < 4 * E8]
            response = head + _lick(rng, minor, self._shuffle)
        signature = tuple((e.offset, e.kind, e.interval) for e in call + list(response))
        if signature in self.memory.recent("riffs", 3) and kind == "call_response":
            response = head + _lick(rng, minor, self._shuffle)
            signature = tuple((e.offset, e.kind, e.interval) for e in call + list(response))
        self.memory.remember("riffs", signature)
        riff = (tuple(call), tuple(response))
        self._riffs[source] = riff
        frame.count(f"riff_kind_{kind}")
        return riff

    def _treatment(self, bar: int, measures: int) -> str:
        plan = TREATMENTS.get(self._section.name, ("literal",) * 4)
        if bar == measures - 1:
            return plan[-1]
        return plan[bar % (len(plan) - 1)]

    def _bar_riff(self, frame, bar: int) -> tuple[RiffEvent, ...]:
        key = ("hr_bar", bar)
        if key in frame.cache:
            return frame.cache[key]
        call, response = self._riff(frame)
        events = call if bar % 2 == 0 else response
        name = self._treatment(bar, frame.measures)
        bar_ticks = frame.meter.bar_ticks
        if name == "fragment":
            events = fragment(events, bar_ticks, bar_ticks // 2)
        elif name == "displace":
            events = displace(events, bar_ticks)
        elif name == "extend":
            events = extend(
                [e if e.kind != "note" else replace(e, kind="stab", interval=0) for e in events],
                bar_ticks,
                bar_ticks // 2,
            )
        elif name == "vary":
            events = vary_melody(
                events, random.Random(f"hr:{self._section.name}:{bar}"), degrees=(3, 5, 7, 10)
            )
        frame.cache[key] = tuple(events)
        frame.count(f"riff_dev_{name}")
        return frame.cache[key]

    def _tick(self, offset: int) -> int:
        """Shuffle: an offbeat eighth moves to the last triplet of its beat."""
        if self._shuffle and offset % Q == E8:
            return offset - E8 + SHUFFLE_OFFBEAT
        return offset

    def _root_at(self, frame, tick: int) -> int:
        return frame.slot_at(min(tick, frame.measures * frame.meter.bar_ticks - 1)).chord.root_pc

    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        if meter_kind(frame.meter) is None:
            frame.count("hard_rock_meter_unsupported")
            return generic.compose_harmony(frame, spec, melody)
        low, high = spec.register
        bar_ticks = frame.meter.bar_ticks
        mid = (low + high) // 2 - 4  # power chords in the middle register
        notes: list[LineNote] = []
        energy = frame.dim("energy")
        for bar in range(frame.measures):
            start = bar * bar_ticks
            for event in self._bar_riff(frame, bar):
                tick = start + self._tick(event.offset)
                length = event.length - (
                    SHUFFLE_OFFBEAT - E8 if tick != start + event.offset else 0
                )
                weight = frame.meter.accent_weight(event.offset)
                root_pc = self._root_at(frame, start)
                if event.kind == "push":  # anticipation of the next bar's chord
                    root_pc = self._root_at(frame, start + bar_ticks)
                    frame.count("chord_pushes")
                if event.kind in ("stab", "push"):
                    root = place(root_pc, (low, high), mid)
                    if root + 12 > high:
                        root -= 12
                    velocity = generic._velocity(frame, 0.88, max(weight, 0.7), 10)
                    for pitch in (root, root + 7, root + 12):
                        if low <= pitch <= high:
                            notes.append(
                                LineNote(
                                    spec.role,
                                    tick,
                                    max(60, length - 30),
                                    pitch,
                                    velocity,
                                    "accent",
                                    "power",
                                )
                            )
                elif event.kind == "pedal":
                    root = place(root_pc, (low, low + 11), low)
                    velocity = generic._velocity(frame, 0.7, weight, 8)
                    notes.append(
                        LineNote(spec.role, tick, length, root, velocity, "palm_mute", "drive")
                    )
                elif event.kind == "boogie":
                    root = place(root_pc, (low, low + 11), low)
                    velocity = generic._velocity(frame, 0.78, weight, 8)
                    for pitch in (root, root + event.interval):
                        notes.append(
                            LineNote(spec.role, tick, length, pitch, velocity, "normal", "boogie")
                        )
                    frame.count("boogie_dyads")
                else:  # single-note blues response, low register
                    root = place(root_pc, (low, low + 11), low)
                    pitch = root + event.interval
                    velocity = generic._velocity(frame, 0.82, weight, 8)
                    notes.append(
                        LineNote(
                            spec.role,
                            tick,
                            length,
                            pitch,
                            velocity,
                            "accent" if event.interval == 0 else "normal",
                            "lick",
                        )
                    )
                    frame.count("riff_lick_notes")
        if energy < 0.3:  # low energy: thin the drive eighths, keep the hits
            notes = [n for n in notes if n.tone != "drive" or (n.tick % Q) == 0]
        return notes

    # ------------------------------------------------------------------- bass
    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        if meter_kind(frame.meter) is None:
            frame.count("hard_rock_meter_unsupported")
            return generic.compose_bass(frame, spec, kicks, previous_pitch)
        low, high = spec.register
        bar_ticks = frame.meter.bar_ticks
        energy = frame.dim("energy")
        notes: list[LineNote] = []
        for bar in range(frame.measures):
            start = bar * bar_ticks
            riff = self._bar_riff(frame, bar)
            root = place(self._root_at(frame, start), (low, low + 11), low)
            licks = [e for e in riff if e.kind == "note"]
            boogie = [e for e in riff if e.kind == "boogie"]
            if licks and energy > 0.5:
                # "occasionally playing riffs": double the response in unison
                for e in licks:
                    pitch = root + e.interval
                    while pitch > high:
                        pitch -= 12
                    notes.append(
                        LineNote(
                            spec.role,
                            start + self._tick(e.offset),
                            e.length,
                            pitch,
                            generic._velocity(frame, 0.8, 0.6, 8),
                            "normal",
                            "riff_double",
                        )
                    )
                frame.count("bass_riff_unison_bars")
                head_end = min(e.offset for e in licks)
            else:
                head_end = bar_ticks
            if boogie:
                for e in boogie:
                    pitch = root + (0 if e.offset % Q == 0 else e.interval - 2)
                    notes.append(
                        LineNote(
                            spec.role,
                            start + self._tick(e.offset),
                            e.length,
                            pitch,
                            generic._velocity(frame, 0.8, 0.6, 8),
                            "normal",
                            "boogie",
                        )
                    )
                frame.count("bass_boogie_bars")
                continue
            # backing: eighth-note root pump with the riff's push
            step = Q if energy < 0.3 else E8
            for tick in range(0, head_end, step):
                pitch = root
                if energy > 0.7 and tick == bar_ticks - E8 and head_end == bar_ticks:
                    pitch = root + 12 if root + 12 <= high else root
                if tick == bar_ticks - E8 and any(e.kind == "push" for e in riff):
                    pitch = place(self._root_at(frame, start + bar_ticks), (low, low + 11), low)
                notes.append(
                    LineNote(
                        spec.role,
                        start + self._tick(tick),
                        step - 40,
                        pitch,
                        generic._velocity(frame, 0.78, frame.meter.accent_weight(tick), 8),
                        "staccato" if step == E8 else "normal",
                        "pump",
                    )
                )
        return notes

    # ------------------------------------------------------------------ drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        if meter_kind(frame.meter) is None:
            frame.count("hard_rock_meter_unsupported")
            return generic.compose_drums(frame, spec)
        bar_ticks = frame.meter.bar_ticks
        feel = self._feel
        energy = frame.dim("energy")
        name = self._section.name
        frame.count(f"hard_rock_feel_{feel}")
        if self._shuffle:
            frame.count("hard_rock_shuffle_bars", frame.measures)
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

        guitar_alone = name == "intro" and self._section_phrase == 0
        for bar in range(frame.measures):
            start = bar * bar_ticks
            if guitar_alone and bar < 2:
                continue  # the riff alone, then the band enters
            last = bar == frame.measures - 1
            fill_from = bar_ticks - 2 * Q if last else bar_ticks
            riff = self._bar_riff(frame, bar)
            cymbal = RIDE if name in ("chorus", *SOLO_SECTIONS) and energy > 0.55 else CLOSED_HAT
            # time-keeping eighths (shuffled when the song swings)
            for tick in range(0, fill_from, E8):
                hit(start + self._tick(tick), cymbal, 0.55, frame.meter.accent_weight(tick), "time")
            if feel == "half":
                hit(start, KICK, 0.9, 1.0)
                if 2 * Q < fill_from:
                    hit(start + 2 * Q, SNARE, 0.95, 1.0, "backbeat")
            else:
                backbeats = [Q, 3 * Q]
                if feel == "delayed_backbeat" and bar % 2 == 1:
                    backbeats = [Q, 3 * Q + E8]  # one backbeat an eighth late
                    frame.count("delayed_backbeats")
                if feel == "double_backbeat":
                    backbeats = [Q, 3 * Q, 3 * Q + E8]  # beat 4 as two eighths
                    frame.count("double_backbeats")
                for t in backbeats:
                    if t < fill_from:
                        hit(start + self._tick(t), SNARE, 0.95, 1.0, "backbeat")
                # strong bass drum: 1 and 3, plus the riff's chord hits and push
                kick_ticks = {0, 2 * Q}
                kick_ticks |= {
                    e.offset for e in riff if e.kind in ("stab", "push") and e.offset % Q
                }
                for t in sorted(kick_ticks):
                    if t < fill_from:
                        hit(start + self._tick(t), KICK, 0.9, 0.8 if t % Q else 1.0)
            # cymbals for emphasis: section downbeat and chord pushes
            if bar == 0:
                hit(start, CRASH, 0.9, 1.0, "crash")
            elif energy > 0.6 and any(e.kind == "push" for e in self._bar_riff(frame, bar - 1)):
                hit(start, CRASH, 0.8, 0.9, "crash")
                frame.count("push_crashes")
            if feel == "drive" and energy > 0.7 and bar % 2 == 1 and fill_from == bar_ticks:
                hit(start + 3 * Q + E8, OPEN_HAT, 0.7, 0.6, "lift")
            if fill_from < bar_ticks:
                toms = (SNARE, HIGH_TOM, MID_TOM, LOW_TOM)
                unit = E8 if energy < 0.5 or self._shuffle else S16
                for index, tick in enumerate(range(fill_from, bar_ticks, unit)):
                    tone = toms[min(3, index * 4 // max(1, (bar_ticks - fill_from) // unit))]
                    hit(start + self._tick(tick), tone, 0.85, 0.7, "fill")
                hit(start + fill_from, KICK, 0.8, 0.7, "fill")
        return notes, tuple(sorted(set(kicks)))

    # ------------------------------------------------------------------ melody
    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        section = self._section
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": section.name}
        hook = self._hooks.get(section.name)
        result = self.improviser.line(
            frame,
            spec.role,
            spec.register,
            previous_pitch,
            hook if section.melody in ("theme", "variation") else None,
            section.melody,
            _intensity(frame, section),
            develop=section.melody == "solo",
        )
        notes = list(result.notes)
        if section.melody == "theme" and section.name not in self._hooks:
            self._hooks[section.name] = result.motif
        elif hook is not None:
            frame.count(f"{section.name}_hook_returns")
        if section.name == "verse":
            # call and response: the voice sings in odd bars, the riff's
            # single-note response answers in even bars
            bar = frame.meter.bar_ticks
            notes = [n for n in notes if (n.tick // bar) % 2 == 0]
            for n in notes:
                end = (n.tick // bar + 1) * bar
                if n.tick + n.duration > end:
                    notes[notes.index(n)] = replace(n, duration=max(120, end - n.tick))
            frame.count("voice_riff_call_response")
        return notes, result.motif, {**result.info, "section": section.name, "candidates": 3}

    def counter(self, frame, spec, melody):
        """Harmonized dual lead: in a solo at high intensity, the second guitar
        doubles the lead a diatonic third above from mid-phrase (Guitar solo:
        "harmonized dual lead guitar solos")."""
        if self._section.name not in SOLO_SECTIONS or not melody:
            return []
        if _intensity(frame, self._section) < 0.6:
            frame.count("dual_lead_tacet")
            return []
        pcs = sorted(set(frame.scale_pcs()))
        low, high = spec.register
        half = frame.measures * frame.meter.bar_ticks // 2
        out = []
        for note in melody:
            if note.tick < half:
                continue
            up, steps = note.pitch, 0
            while steps < 2:
                up += 1
                if up % 12 in pcs:
                    steps += 1
            pitch = up if low <= up <= high else up - 12
            if low <= pitch <= high:
                out.append(
                    LineNote(
                        spec.role,
                        note.tick,
                        note.duration,
                        pitch,
                        max(1, note.velocity - 6),
                        note.articulation,
                        "harmony_third",
                    )
                )
        frame.count("dual_lead_notes", len(out))
        return out
