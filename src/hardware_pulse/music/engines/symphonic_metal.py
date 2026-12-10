"""Symphonic Metal engine (metal family).

Research-grounded rules (``docs/music-research.md`` §Symphonic Metal);
design decisions are marked *design*:

- Orchestra over metal: "makes use of symphonic or orchestra elements",
  "symphonic instruments, choirs and sometimes a full orchestra"; "Music
  workstation keyboards and orchestras are often a key feature" (Wikipedia
  "Symphonic metal").
- The band is secondary: "guitars, bass and drums, may in some cases play
  relatively simple parts"; "simpler, catchier melodies" (Symphonic metal).
  Death-metal-influenced branch: "intense double bass sections on drums".
- Lead voice: "a female lead vocalist, usually a soprano", "operatic lead
  vocals" (Symphonic metal); lyric soprano range C4–D6 (Wikipedia "Soprano").
  "Backing vocals, often consisting of a choral ensemble or full choir".
- Harmony/mood: "songs with morbid themes routinely feature prominent
  major-key fanfares"; "more upbeat than those of many non-symphonic metal
  bands" (Symphonic metal); gothic precursors' "minor-key sounds" (Gothic metal).
- Orchestration (Wikipedia "Orchestration"): strings are polyphonic; "a
  melody … to the first violins"; "all of the strings … play the melody in
  unison"; "the cellos are often given an accompaniment role". Chorus strings:
  "Rapid orchestral strings move to the forefront on the chorus" (Within
  Temptation, caption).
- Long songs "influenced by orchestral structures"; film-score influence.
- *Design* (no source found): the chord loops (minor verse, chorus on the
  major chords of the key = the "major-key fanfare"), the orchestral overture
  and interlude, the chorus hook restated by the strings in the interlude, the
  form templates. Growled "beauty and the beast" vocals are not rendered
  (no vocal timbre in GM).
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
    KICK,
    LOW_TOM,
    RIDE,
    SNARE,
    LineNote,
    Motif,
    PhraseFrame,
)
from hardware_pulse.music.genres.profiles import RoleSpec

S16 = 240
E8 = 480
Q = 960

SYMPHONIC_METAL_INFO = EngineInfo(
    style_id="symphonic_metal",
    label="Symphonic Metal",
    family="metal",
    version="0.1.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="symphonic_metal",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter", "pad"),
    techniques=(
        "operatic_soprano_lead",
        "choir_backing",
        "orchestral_strings_layer",
        "rapid_chorus_strings",
        "cello_accompaniment",
        "strings_unison_melody",
        "major_key_fanfare_chorus",
        "simple_band_parts",
        "double_bass_chorus",
        "orchestral_overture_and_interlude",
        "chorus_hook_returns",
    ),
    limitations=(
        "vocal 'beauty and the beast' (growl) não renderizado: sem timbre GM",
        "sem naipe de metais próprio (fanfarra = acordes maiores no coro/cordas)",
        "laços de acordes, abertura e interlúdio orquestrais são decisões de projeto",
        "soprano representada por timbre de voz GM (sem letra)",
        "estilo só manual por padrão (fora de AUTO_GENRES; habilitável no modo automático)",
    ),
)

TECHNIQUES = (
    TechniqueSupport("operatic_soprano", True, "vibrato", "linha aguda C4–D6", "GM 53"),
    TechniqueSupport("choir", True, "legato", "acordes sustentados", "GM 52"),
    TechniqueSupport("strings_rapid", True, None, "semicolcheias de arpejo", "GM 48"),
    TechniqueSupport("growl_vocals", False, None, "não escrito", "sem timbre GM"),
    TechniqueSupport("brass_section", False, None, "não escrito", "papel inexistente"),
)

VERSE_LOOPS = (
    ((0, "min"), (8, "maj"), (3, "maj"), (10, "maj")),
    ((0, "min"), (5, "min"), (8, "maj"), (7, "maj")),  # harmonic minor V
    ((0, "min"), (10, "maj"), (8, "maj"), (7, "maj")),
)
CHORUS_LOOPS = (  # the major chords of the key: the "major-key fanfare"
    ((8, "maj"), (10, "maj"), (3, "maj"), (0, "min")),
    ((3, "maj"), (10, "maj"), (8, "maj"), (7, "maj")),
    ((8, "maj"), (3, "maj"), (10, "maj"), (10, "maj")),
)
ORCH_LOOPS = (
    ((0, "min"), (3, "maj"), (8, "maj"), (7, "maj")),
    ((0, "min"), (8, "maj"), (5, "min"), (7, "maj")),
)

OVERTURE = Section("overture", "tacet", -0.1)
VERSE = Section("verse", "theme", -0.1, repeat=(1, 2))
CHORUS = Section("chorus", "theme", 0.25)
INTERLUDE = Section("interlude", "tacet", 0.0)  # strings state the chorus hook
BRIDGE = Section("bridge", "variation", 0.1)
FINAL = Section("final_chorus", "theme", 0.35, repeat=(2, 2))
OUTRO = Section("outro", "tacet", -0.15)

SYMPHONIC_FORMS = (
    FormTemplate(
        "anthem", (OVERTURE, VERSE, CHORUS, VERSE, CHORUS, INTERLUDE, BRIDGE, FINAL, OUTRO)
    ),
    FormTemplate("epic", (OVERTURE, VERSE, CHORUS, INTERLUDE, VERSE, CHORUS, BRIDGE, FINAL, OUTRO)),
)
CHORUSES = ("chorus", "final_chorus")
ORCHESTRAL = ("overture", "interlude", "outro")
SECTION_DYNAMICS = {
    "overture": (0.6, 0.95),
    "verse": (0.8, 0.85),
    "chorus": (1.05, 1.1),
    "interlude": (0.75, 0.9),
    "bridge": (0.9, 1.0),
    "final_chorus": (1.1, 1.15),
    "outro": (0.85, 0.45),
}


def symphonic_scale(frame, chord) -> tuple[int, ...]:
    """The key's mode filtered by the chord (``theory.tensions.available``)
    plus the chord tones — a major V brings its leading tone."""
    from hardware_pulse.music.theory.tensions import available

    chord_pcs = set(chord.structure.pitch_classes)
    pcs = {pc for pc in frame.scale_pcs() if available(pc, chord_pcs, chord.root_pc)}
    return tuple(sorted(pcs | chord_pcs))


def _sm_rhythm(frame, mode, rng, intensity):
    """Singable ("simpler, catchier") soprano phrases: long notes, breaths."""
    cell = 2 * frame.meter.bar_ticks
    chorus = frame.section in CHORUSES
    out, tick = [], 0
    while tick < cell - Q:
        length = rng.choice((Q, 2 * Q, Q, 3 * E8)) if chorus else rng.choice((E8, Q, Q, 3 * E8))
        out.append((tick, length))
        tick += length
    return out


def _sm_articulation(tone, duration, frame):
    if duration >= Q:
        return "vibrato"  # operatic sustain
    return "legato"


SM_VOCAB = Vocabulary(
    name="symphonic_metal",
    cell_rhythm=_sm_rhythm,
    scale_for=symphonic_scale,
    target_degrees=(1, 3, 5),
    connectors={"scale": 1.0, "arpeggio": 0.4, "neighbor": 0.3},
    stable_degrees=(1, 3, 5),
    open_degrees=(5, 2),
    max_leap=9,
    articulation=_sm_articulation,
    breath_ticks=480,
    solo_register_lift=5,
)


class SymphonicMetalEngine(GenreEngine):
    """Soprano lead over orchestra, choir and a deliberately simple band;
    minor verses, major-chord fanfare choruses, rapid strings in the chorus,
    orchestral overture and an interlude where the strings restate the hook."""

    info = SYMPHONIC_METAL_INFO
    OWNS_PROGRESSION = True
    DIRECTOR_SECTIONS = {
        "introduction": "overture",
        "exposition": "verse",
        "variation": "verse",
        "development": "bridge",
        "transition": "interlude",
        "contrast": "interlude",
        "climax": "final_chorus",
        "recapitulation": "chorus",
        "resolution": "final_chorus",
        "coda": "outro",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(SYMPHONIC_FORMS)
        self.improviser = Improviser(SM_VOCAB, self.memory)
        self._section = Section("", "tacet")
        self._loops = {"verse": VERSE_LOOPS[0], "chorus": CHORUS_LOOPS[0], "orch": ORCH_LOOPS[0]}
        self._hooks: dict[str, Motif] = {}
        self._chorus_line: tuple[tuple[int, int, int], ...] = ()
        self._section_phrase = 0
        self._previous_name = ""
        self._last_role: str | None = None
        self._role_changed = True
        self._song_key = None
        self._energy = 0.5
        self.director_log: list[dict[str, object]] = []

    def _new_song(self, rng) -> None:
        self._loops = {
            "verse": rng.choice(VERSE_LOOPS),
            "chorus": rng.choice(CHORUS_LOOPS),
            "orch": rng.choice(ORCH_LOOPS),
        }
        self._hooks = {}
        self._chorus_line = ()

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
        if new_song or not self._previous_name:
            self._new_song(rng)
        name = self._section.name
        if director_section:
            self._role_changed = new_song or director_section != self._last_role
            self.director_log.append(
                {"phrase": phrase_index, "role": director_section, "section": name}
            )
            self._last_role = director_section
        else:
            self._role_changed = True
        first = name != self._previous_name or new_song
        self._section_phrase = 0 if first else self._section_phrase + 1
        self._previous_name = name
        self._energy = max(0.0, min(1.0, dims.get("energy", 0.5) + self._section.intensity))
        return name

    def required_roles(self, section: str) -> tuple[str, ...]:
        if section in ("interlude", "overture"):
            return ("counter", "pad")
        return () if section == "outro" else ("melody",)

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    def phrase_key(self, key, section, *, directed):
        if not directed:
            return key
        if self._song_key is None or self._role_changed:
            self._song_key = key
        return self._song_key

    # ------------------------------------------------------------- harmony
    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        tonic = key.tonic.pitch_class
        bar = meter.bar_ticks
        family = (
            "chorus"
            if section in CHORUSES
            else "verse"
            if section in ("verse", "bridge")
            else "orch"
        )
        loop = self._loops[family]
        chords = [loop[i % len(loop)] for i in range(measures)]
        if section == "outro":
            chords[-1] = (0, "min")
        slots = []
        for i, (offset, spec) in enumerate(chords):
            choice = make_choice(
                key,
                (tonic + offset) % 12,
                spec,
                degree=None,
                function="T" if offset == 0 else "D" if offset == 7 else "PD",
                device="fanfare" if family == "chorus" else None,
            )
            slots.append(HarmonySlot(i * bar, bar, choice, reasons=(f"symphonic:{section}",)))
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
            "cadence": "authentic" if chords[-1][0] == 7 else "modal",
            "cadence_forced": False,
            "chords_per_bar": 1,
            "skeleton": tuple(o for o, _ in chords),
            "candidates": 1,
            "selected_score": 1.0,
            "symphonic_loop": family,
        }

    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        """Guitars: "relatively simple parts" — palm-muted eighth roots with
        the fifth in verses, sustained power chords in choruses/bridge."""
        name = self._section.name
        if name in ORCHESTRAL:
            return []
        low, high = spec.register
        notes = []
        for slot in frame.slots:
            root = _near(slot.chord.root_pc, low + 5, low, low + 12)
            if name in CHORUSES or name == "bridge":
                for t in range(slot.start_tick, slot.start_tick + slot.duration_ticks, 2 * Q):
                    for p in (root, root + 7, root + 12):
                        notes.append(
                            LineNote(
                                spec.role,
                                t,
                                2 * Q - 40,
                                p,
                                generic._velocity(frame, 0.85, 1.0, 6),
                                "accent",
                                "power_chord",
                            )
                        )
            else:
                for t in range(slot.start_tick, slot.start_tick + slot.duration_ticks, E8):
                    notes.append(
                        LineNote(
                            spec.role,
                            t,
                            E8 - 60,
                            root,
                            generic._velocity(frame, 0.72, 0.7, 6),
                            "palm_mute",
                            "simple_chug",
                        )
                    )
        return notes

    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        low, high = spec.register
        name = self._section.name
        notes = []
        step = 2 * Q if name in ORCHESTRAL else E8
        for slot in frame.slots:
            root = _near(slot.chord.root_pc, low + 7, low, high)
            for t in range(slot.start_tick, slot.start_tick + slot.duration_ticks, step):
                notes.append(
                    LineNote(
                        spec.role,
                        t,
                        step - 40,
                        root,
                        generic._velocity(frame, 0.75, 0.7, 6),
                        "normal",
                        "root",
                    )
                )
        return notes

    def drums(self, frame: PhraseFrame, spec: RoleSpec):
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

        if name in ORCHESTRAL:
            # orchestral percussion: low-tom swells (timpani-like) on the barlines
            for b in range(frame.measures):
                hit(b * bar, LOW_TOM, 0.6, 0.8, "orchestral_hit")
            hit(0, CRASH, 0.55, 0.6, "orchestral_hit")
            return notes, tuple(kicks)
        for b in range(frame.measures):
            start = b * bar
            if b == 0:
                hit(start, CRASH, 0.8, 1.0, "crash")
            for t in range(0, bar, E8 if name == "verse" else Q):
                hit(start + t, CLOSED_HAT if name == "verse" else RIDE, 0.55, 0.7, "time")
            for t in (Q, 3 * Q):
                hit(start + t, SNARE, 0.9, 1.0, "backbeat")
            if name in CHORUSES:
                for t in range(0, bar, S16):  # "intense double bass sections"
                    hit(start + t, KICK, 0.75, 0.6, "double_bass")
            else:
                hit(start, KICK, 0.85, 1.0)
                hit(start + 2 * Q, KICK, 0.8, 0.8)
        return notes, tuple(sorted(set(kicks)))

    # -------------------------------------------------------------- melody
    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        section = self._section
        name = section.name
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": name}
        source = "chorus" if name in CHORUSES else name
        hook = self._hooks.get(source)
        low, high = spec.register
        if source == "chorus":
            low += 5  # the soprano climbs for the chorus
        result = self.improviser.line(
            frame,
            spec.role,
            (low, high),
            previous_pitch,
            hook,
            section.melody,
            self._energy,
            develop=name == "bridge",
        )
        if source not in self._hooks and section.melody == "theme":
            self._hooks[source] = result.motif
        elif hook is not None:
            frame.count(f"{source}_hook_returns")
        # operatic sustain: every held soprano note gets vibrato, including the
        # hook restatements, whose durations change after articulation
        notes = [
            n
            if n.duration < Q - 120 or n.articulation == "vibrato"
            else replace(n, articulation="vibrato")
            for n in result.notes
        ]
        if source == "chorus" and not self._chorus_line and notes:
            tonic = frame.key.tonic.pitch_class
            self._chorus_line = tuple((n.tick, n.duration, (n.pitch - tonic) % 12) for n in notes)
        return notes, result.motif, {**result.info, "section": name, "candidates": 3}

    def counter(self, frame, spec, melody):
        """Strings. Chorus: rapid arpeggios; verse/bridge: cellos' accompaniment
        line (guide tones); interlude: the chorus hook in strings unison;
        overture/outro: slow broken chords."""
        name = self._section.name
        low, high = spec.register
        notes = []
        if name == "interlude" and self._chorus_line:
            tonic = frame.key.tonic.pitch_class
            centre = (low + high) / 2 + 6
            for tick, dur, rel in self._chorus_line:
                if tick >= frame.total_ticks:
                    continue
                slot = frame.slot_at(tick)
                pc = (tonic + rel) % 12
                if pc not in symphonic_scale(frame, slot.chord):
                    pc = min(
                        slot.chord.structure.pitch_classes,
                        key=lambda c: min((c - pc) % 12, (pc - c) % 12),
                    )
                p = _near(pc, centre, low + 12, high)
                centre = p
                for q in (p, p - 12):  # violins and violas/cellos in octaves
                    notes.append(
                        LineNote(
                            spec.role,
                            tick,
                            dur,
                            q,
                            generic._velocity(frame, 0.75, 0.7, 6),
                            "legato",
                            "strings_unison_hook",
                        )
                    )
            frame.count("strings_hook_returns")
            return notes
        for slot in frame.slots:
            pcs = sorted(slot.chord.structure.pitch_classes)
            if name in CHORUSES:
                tones = sorted({_near(pc, (low + high) / 2 + 4, low, high) for pc in pcs})
                seq = tones + tones[-2:0:-1]
                for k, t in enumerate(
                    range(slot.start_tick, slot.start_tick + slot.duration_ticks, S16)
                ):
                    notes.append(
                        LineNote(
                            spec.role,
                            t,
                            S16 - 20,
                            seq[k % len(seq)],
                            generic._velocity(frame, 0.62, 0.7, 6),
                            "normal",
                            "rapid_strings",
                        )
                    )
            elif name in ("verse", "bridge"):
                third = (slot.chord.root_pc + (3 if slot.chord.spec == "min" else 4)) % 12
                for t, pc in (
                    (slot.start_tick, slot.chord.root_pc),
                    (slot.start_tick + 2 * Q, third),
                ):
                    notes.append(
                        LineNote(
                            spec.role,
                            t,
                            2 * Q - 40,
                            _near(pc, low + 7, low, low + 19),
                            generic._velocity(frame, 0.55, 0.6, 6),
                            "legato",
                            "cello_accompaniment",
                        )
                    )
            else:
                tones = sorted({_near(pc, (low + high) / 2, low, high) for pc in pcs})
                for k, t in enumerate(
                    range(slot.start_tick, slot.start_tick + slot.duration_ticks, Q)
                ):
                    notes.append(
                        LineNote(
                            spec.role,
                            t,
                            Q,
                            tones[k % len(tones)],
                            generic._velocity(frame, 0.55, 0.6, 6),
                            "legato",
                            "broken_chord",
                        )
                    )
        return notes

    def pad(self, frame, spec):
        """Choir: sustained chords in chorus, overture, interlude and bridge."""
        name = self._section.name
        if name == "verse":
            return []
        low, high = spec.register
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
                        spec.role,
                        slot.start_tick,
                        slot.duration_ticks - 20,
                        p,
                        50 + round(22 * self._energy),
                        "legato",
                        "choir",
                    )
                )
        frame.count("choir_chords", len(frame.slots))
        return out
