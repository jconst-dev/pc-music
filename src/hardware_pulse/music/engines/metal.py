"""Heavy Metal engine (v0.3).

Form (Hudson, MTO 27.1): buildup intro → optional pre-verse → verse/chorus
rotation → bridge (riff B, solo, breakdown) → optional re-intro → altered A
reprise → outro. Each section owns one riff; a returning section restates it
literally (the reprise alters one stab). Harmony (Wikipedia "Heavy metal
music", citing Walser 1993 / Lilja 2009): Aeolian loops I–bVI–bVII,
I–bVII–bVI, I–bVI–IV–bVII; Phrygian I–bII–I, I–bII–III, I–bII–VII; tritone
and chromatic relations; pedal point. Drum feels (Garza, MTO 27.1) are chosen
per section and defined by kick/snare alternation (half, normal, double,
skank, blast).

Rules implemented (sources in ``docs/music-research.md``):

- A *riff* is designed once per phrase: each metric group of the bar is
  filled with rhythm figures — gallop (8th + two 16ths), reverse gallop
  (two 16ths + 8th), eighth chugs, tremolo 16ths, accented stabs — so the riff
  follows any supported meter (4/4, 7/8 2+2+3, 5/4 3+2, 12/8).
- Pitches: a low **pedal tone** (the key tonic, palm-muted) alternates with
  accented power-chord stabs on the chord root or on characteristic modal
  degrees (b2 phrygian, b3, b5 chromatic, 4, 5). The riff repeats with an
  A A A' B bar form; A' changes one stab, B ends the phrase.
- Rhythm section locks to the riff: kick in unison with riff attacks (or
  continuous double-kick 16ths at high energy), bass doubles the riff roots
  an octave below. Low energy stays metal: half-time, sparse heavy chugs,
  china/crash accents — never a soft pop groove.
"""

from __future__ import annotations

import random

from hardware_pulse.music.engines.contracts import (
    EngineInfo,
    EngineStatus,
    GenreEngine,
    TechniqueSupport,
)
from hardware_pulse.music.engines.form import FormPlanner, FormTemplate, Section
from hardware_pulse.music.engines.melodic import Improviser, Vocabulary
from hardware_pulse.music.genres import lines as generic
from hardware_pulse.music.genres.harmony import HarmonySlot, make_choice
from hardware_pulse.music.genres.lines import (
    CHINA,
    CLOSED_HAT,
    CRASH,
    HIGH_TOM,
    KICK,
    LOW_TOM,
    MID_TOM,
    RIDE,
    RIDE_BELL,
    SNARE,
    LineNote,
    Motif,
    PhraseFrame,
    place,
)
from hardware_pulse.music.genres.profiles import RoleSpec
from hardware_pulse.music.theory import KeyContext

S16 = 240

METAL_INFO = EngineInfo(
    style_id="heavy_metal",
    label="Heavy Metal",
    family="metal",
    version="0.4.0",
    status=EngineStatus.TECHNICALLY_COMPLETE,
    runtime_genre="metal",
    specialized_roles=("drums", "bass", "harmony", "melody", "counter", "pad"),
    techniques=(
        "procedural_riff",
        "gallop",
        "reverse_gallop",
        "tremolo_picking",
        "palm_mute",
        "pedal_tone",
        "power_chords",
        "modal_chromatic_stabs",
        "riff_fragmentation",
        "riff_displacement",
        "riff_augmentation",
        "riff_acceleration",
        "riff_extension",
        "riff_register_shift",
        "pedal_power_alternation",
        "guitar_call_response",
        "bridge_upward_modulation",
        "solo_bends_legato",
        "kick_riff_unison",
        "double_kick",
        "half_time_heavy",
        "odd_meter_grouping",
        "section_riffs_return",
        "contrasting_riffs",
        "breakdown",
        "technical_solo",
        "tremolo_melody",
        "harmonized_guitars_thirds",
        "hudson_compound_form",
        "modal_power_progressions",
        "garza_section_feels",
        "blast_beat",
        "buildup_intro_mark",
        "harmonic_minor_phrygian_dominant_solo",
    ),
    limitations=(
        "o compasso é decidido pelo diretor/compositor (em fronteira de seção); o motor "
        "o segue e guarda um riff por compasso, mas não o escolhe",
        "palm mute aproximado: duração curta + velocidade (sem amostra própria no GM)",
        "slide não implementado; legato sem hammer-on real (ver TECHNIQUES)",
        "intervalos da modulação da ponte (+1/+2 st) e preparação bII→i são decisão de "
        "projeto (Hudson descreve a subida, não o intervalo)",
        "skank e blast exigem pulso binário: em 7/8, 5/4 e 12/8 são trocados por "
        "riff_unison/double_kick com contador explícito (metal_feel_adapted_compound)",
        "b2 sobre i (frígio) sem resolução conta como não justificada na métrica",
    ),
)

# figure -> list of (offset in 16ths, length in 16ths, kind); kind: pedal|stab
FIGURES = {
    "gallop": ((0, 2, "pedal"), (2, 1, "pedal"), (3, 1, "pedal")),
    "reverse_gallop": ((0, 1, "pedal"), (1, 1, "pedal"), (2, 2, "pedal")),
    "chug": ((0, 2, "pedal"), (2, 2, "pedal")),
    "tremolo": ((0, 1, "pedal"), (1, 1, "pedal"), (2, 1, "pedal"), (3, 1, "pedal")),
    "stab": ((0, 3, "stab"),),
    "stab_pedal": ((0, 2, "stab"), (2, 2, "pedal")),
    "eighth": ((0, 2, "pedal"),),
}
FIGURE_LENGTH = {
    name: sum(x[1] for x in figs) if name != "stab" else 4 for name, figs in FIGURES.items()
}
FIGURE_LENGTH["eighth"] = 2
MODAL_OFFSETS = (1, 3, 6, 5, 7, 10)  # b2, b3, b5, 4, 5, b7 above the pedal


from hardware_pulse.music.engines.riffs import (  # noqa: E402 (shared riff operations)
    RiffEvent,
    accelerate,
    augment,
    displace,
    extend,
    fragment,
    power_swap,
    register_up,
    vary_melody,
)


class _MetalRhythmSection(GenreEngine):
    """Riff, riff-locked bass and drums (first pass)."""

    info = METAL_INFO

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)

    # ------------------------------------------------------------------- riff
    def _riff(self, frame: PhraseFrame) -> tuple[tuple[RiffEvent, ...], tuple[RiffEvent, ...]]:
        if "metal_riff" in frame.cache:
            return frame.cache["metal_riff"]
        rng = frame.rng
        meter = frame.meter
        energy = frame.dim("energy")
        weights = {
            "gallop": 1.0 + energy,
            "reverse_gallop": 0.6,
            "chug": 1.2 - 0.5 * energy,
            "tremolo": max(0.05, 1.6 * energy - 0.4),
            "stab": 0.6 + (0.6 if energy < 0.35 else 0.0),
            "stab_pedal": 0.8,
        }
        for name in getattr(self, "_avoid_figures", ()):  # secondary riff contrasts the main
            if name in weights:
                weights[name] *= 0.2
        used_figures: list[str] = []
        recent = self.memory.recent("riffs", 2)
        events: list[RiffEvent] = []
        cursor = 0
        for group_start, size in zip(meter.group_starts, meter.grouping):
            length16 = size * meter.unit_ticks // S16
            used = 0
            while used < length16:
                room = length16 - used
                options = {k: w for k, w in weights.items() if FIGURE_LENGTH[k] <= room}
                if not options:
                    options = {"eighth": 1.0} if room >= 2 else {}
                if not options:
                    break
                name = rng.choices(list(options), weights=list(options.values()))[0]
                used_figures.append(name)
                interval = 0
                if "stab" in name:
                    interval = rng.choice(MODAL_OFFSETS) if rng.random() < 0.65 else 0
                for offset, length, kind in FIGURES[name]:
                    events.append(
                        RiffEvent(
                            group_start + (used + offset) * S16,
                            length * S16,
                            kind,
                            interval if kind == "stab" else 0,
                        )
                    )
                used += FIGURE_LENGTH[name]
            cursor = group_start + length16 * S16
        del cursor
        signature = tuple((e.offset, e.kind, e.interval) for e in events)
        if signature in recent:  # never restate one of the last two riffs verbatim
            stabs = [i for i, e in enumerate(events) if e.kind == "pedal"]
            if stabs:
                i = rng.choice(stabs)
                events[i] = RiffEvent(
                    events[i].offset, events[i].length, "stab", rng.choice(MODAL_OFFSETS)
                )
                signature = tuple((e.offset, e.kind, e.interval) for e in events)
        self.memory.remember("riffs", signature)
        variant = list(events)
        candidates = [i for i, e in enumerate(variant) if e.offset > 0]
        if candidates:
            i = rng.choice(candidates)
            e = variant[i]
            if e.kind == "stab":
                new_interval = rng.choice([x for x in MODAL_OFFSETS if x != e.interval])
                variant[i] = RiffEvent(e.offset, e.length, "stab", new_interval)
            else:
                variant[i] = RiffEvent(e.offset, e.length, "stab", rng.choice(MODAL_OFFSETS))
        result = (tuple(events), tuple(variant))
        frame.cache["metal_riff"] = result
        frame.cache["metal_figures"] = tuple(used_figures)
        frame.count("riff_events_per_bar", len(events))
        return result

    def _bar_riff(self, frame: PhraseFrame, bar: int) -> tuple[RiffEvent, ...]:
        main, variant = self._riff(frame)
        return variant if bar % 4 == 2 else main

    def _pedal_pc(self, frame: PhraseFrame, bar_start: int) -> int:
        # pedal = key tonic, unless the chord root moved away for the whole bar (follow it)
        slot = frame.slot_at(bar_start)
        tonic = frame.key.tonic.pitch_class
        return tonic if slot.chord.root_pc in (tonic, (tonic + 7) % 12) else slot.chord.root_pc

    # ---------------------------------------------------------- guitar riff
    def harmony(self, frame: PhraseFrame, spec: RoleSpec, melody):
        rng = frame.rng
        meter = frame.meter
        low, high = spec.register
        energy = frame.dim("energy")
        notes: list[LineNote] = []
        sparse = energy < 0.3
        for bar in range(frame.measures):
            start = bar * meter.bar_ticks
            pedal = place(self._pedal_pc(frame, start), (low, low + 11), low)
            for event in self._bar_riff(frame, bar):
                tick = start + event.offset
                shift = 12 * event.octave if pedal + 12 * event.octave + 12 <= high else 0
                if (
                    sparse
                    and event.kind == "pedal"
                    and event.offset % meter.unit_ticks
                    and rng.random() < 0.6
                ):
                    continue  # low energy: heavy and spaced, still riff-based
                weight = meter.accent_weight(event.offset)
                if event.kind == "pedal":
                    velocity = generic._velocity(frame, 0.72, weight, 8)
                    notes.append(
                        LineNote(
                            spec.role,
                            tick,
                            event.length,
                            pedal + shift,
                            velocity,
                            "palm_mute",
                            "pedal",
                        )
                    )
                    frame.count("palm_muted_pedal")
                else:
                    root = pedal + event.interval + shift
                    while root + 12 > high and root - 12 >= low:
                        root -= 12
                    velocity = generic._velocity(frame, 0.9, max(weight, 0.7), 10)
                    for pitch in (root, root + 7, root + 12):
                        if low <= pitch <= high:
                            notes.append(
                                LineNote(
                                    spec.role,
                                    tick,
                                    event.length - 30,
                                    pitch,
                                    velocity,
                                    "accent",
                                    "power",
                                )
                            )
                    frame.count("power_stabs")
        return notes

    # ------------------------------------------------------------------- bass
    def bass(self, frame: PhraseFrame, spec: RoleSpec, kicks, previous_pitch):
        meter = frame.meter
        low, high = spec.register
        notes: list[LineNote] = []
        for bar in range(frame.measures):
            start = bar * meter.bar_ticks
            pedal = place(self._pedal_pc(frame, start), (low, low + 11), low)
            for event in self._bar_riff(frame, bar):
                pitch = pedal + (event.interval if event.kind == "stab" else 0)
                while pitch > high:
                    pitch -= 12
                velocity = generic._velocity(frame, 0.8, meter.accent_weight(event.offset), 8)
                articulation = "palm_mute" if event.kind == "pedal" else "accent"
                notes.append(
                    LineNote(
                        spec.role,
                        start + event.offset,
                        event.length,
                        pitch,
                        velocity,
                        articulation,
                        "riff_double",
                    )
                )
        frame.count("bass_riff_unison_bars", frame.measures)
        return notes

    # ------------------------------------------------------------------ drums
    def drums(self, frame: PhraseFrame, spec: RoleSpec):
        rng = frame.rng
        meter = frame.meter
        energy = frame.dim("energy")
        bar_ticks = meter.bar_ticks
        hint = getattr(self, "_feel_hint", None)
        if hint:
            feel = hint
        elif energy < 0.35:
            feel = "half_time_heavy"
        elif energy > 0.78:
            feel = rng.choices(("double_kick", "thrash"), weights=(0.6, 0.4))[0]
        else:
            feel = rng.choices(("riff_unison", "double_kick", "thrash"), weights=(1.0, 0.4, 0.3))[0]
        if meter.kind.name != "SIMPLE" and feel in ("thrash", "blast"):
            frame.count("metal_feel_adapted_compound")  # explicit: binary feels need a binary pulse
            feel = "double_kick" if feel == "blast" else "riff_unison"
        frame.count(f"metal_feel_{feel}")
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

        groups = meter.group_starts
        for bar in range(frame.measures):
            start = bar * bar_ticks
            last = bar == frame.measures - 1
            fill_from = bar_ticks - meter.unit_ticks if last else bar_ticks
            riff = self._bar_riff(frame, bar)
            if feel == "half_time_heavy":
                for event in riff:
                    if event.offset < fill_from and (
                        event.kind == "stab" or event.offset in groups
                    ):
                        hit(start + event.offset, KICK, 0.85, 0.8)
                mid = groups[len(groups) // 2] if len(groups) > 1 else bar_ticks // 2
                if mid < fill_from:
                    hit(start + mid, SNARE, 0.9, 1.0, "backbeat")
                for tick in range(0, fill_from, meter.unit_ticks):
                    hit(
                        start + tick,
                        CHINA if tick == 0 and bar % 2 == 0 else RIDE,
                        0.6,
                        meter.accent_weight(tick),
                    )
            elif feel == "riff_unison":
                for event in riff:
                    if event.offset < fill_from:
                        hit(start + event.offset, KICK, 0.85, 0.7, "unison")
                for index, group in enumerate(groups):
                    if index % 2 == 1 and group < fill_from:
                        hit(start + group, SNARE, 0.9, 1.0, "backbeat")
                for tick in range(
                    0,
                    fill_from,
                    meter.unit_ticks if meter.denominator == 4 else meter.unit_ticks * 2,
                ):
                    hit(
                        start + tick,
                        CLOSED_HAT if energy < 0.6 else RIDE,
                        0.6,
                        meter.accent_weight(tick),
                    )
                frame.count("kick_riff_unison_bars")
            elif feel == "double_kick":
                for tick in range(0, fill_from, S16):
                    hit(start + tick, KICK, 0.72, 0.4, "double_kick")
                for index, group in enumerate(groups):
                    if index % 2 == 1 and group < fill_from:
                        hit(start + group, SNARE, 0.95, 1.0, "backbeat")
                for tick in range(0, fill_from, meter.unit_ticks):
                    hit(
                        start + tick,
                        RIDE_BELL if energy > 0.85 else RIDE,
                        0.65,
                        meter.accent_weight(tick),
                    )
                frame.count("double_kick_bars")
            elif feel == "blast":  # traditional blast: kick/snare alternating 16ths
                for tick in range(0, fill_from, S16):
                    if (tick // S16) % 2 == 0:
                        hit(start + tick, KICK, 0.78, 0.5, "blast")
                        hit(start + tick, RIDE, 0.6, 0.4, "blast")
                    else:
                        hit(start + tick, SNARE, 0.82, 0.6, "blast")
                frame.count("blast_bars")
            else:  # thrash / skank: kick on eighths, snare on the off-eighths
                eighth = 2 * S16
                for tick in range(0, fill_from, eighth):
                    if (tick // eighth) % 2 == 0:
                        hit(start + tick, KICK, 0.8, 0.6, "skank")
                        hit(start + tick, CRASH if tick == 0 else RIDE, 0.6, 0.5, "skank")
                    else:
                        hit(start + tick, SNARE, 0.9, 0.8, "skank")
                frame.count("skank_bars")
            if bar == 0:
                hit(start, CRASH, 0.85, 1.0, "crash")
            if last and getattr(self, "_buildup_end", False):
                # Hudson: the end of the buildup intro is marked by a full backbeat
                for index, group in enumerate(groups):
                    hit(start + group, SNARE if index % 2 else KICK, 0.95, 1.0, "buildup_mark")
                frame.count("buildup_end_marked")
            elif fill_from < bar_ticks:
                toms = (SNARE, HIGH_TOM, MID_TOM, LOW_TOM)
                for index, tick in enumerate(range(fill_from, bar_ticks, S16)):
                    hit(start + tick, toms[min(3, index // 2)], 0.8, 0.6, "fill")
                    if index % 2 == 0:
                        hit(start + tick, KICK, 0.75, 0.5, "fill")
        return notes, tuple(sorted(set(kicks)))


# ------------------------------------------------------------- melody / form
def metal_scale(frame, chord) -> tuple[int, ...]:
    """Solos colour the mode: harmonic minor (raised 7th) over Aeolian keys and
    Phrygian dominant (major 3rd) over Phrygian keys; power chords carry no
    third, so the colour note never contradicts the riff harmony."""
    pcs = set(frame.scale_pcs())
    if frame.section == "solo":
        tonic = frame.key.tonic.pitch_class
        if frame.key.mode_name == "phrygian":
            pcs.discard((tonic + 3) % 12)
            pcs.add((tonic + 4) % 12)
        else:
            pcs.discard((tonic + 10) % 12)
            pcs.add((tonic + 11) % 12)
    return tuple(sorted(pcs | set(chord.structure.pitch_classes)))


def _metal_rhythm(frame, mode, rng, intensity):
    meter = frame.meter
    cell = 2 * meter.bar_ticks
    beat = meter.unit_ticks
    out = []
    tick = 0
    if mode == "solo":
        while tick < cell - beat:
            roll = rng.random()
            if roll < 0.45 + 0.3 * intensity:
                out.extend((tick + k * S16, S16) for k in range(4) if tick + k * S16 < cell - beat)
                tick += 4 * S16
            elif roll < 0.85:
                out.append((tick, 2 * S16))
                tick += 2 * S16
            else:
                out.append((tick, 2 * beat))  # held, vibrato
                tick += 2 * beat
    else:  # anthem-like lead: long notes, some eighths
        while tick < cell - beat:
            length = rng.choice((beat, beat, 2 * beat, 2 * S16))
            out.append((tick, length))
            tick += length
    return out


def _metal_articulation(tone, duration, frame):
    beat = frame.meter.unit_ticks
    if frame.section == "solo" and tone == "target" and duration >= 2 * beat:
        return "bend_full"  # a held solo target is reached by a whole-step bend
    if tone == "target" and duration >= beat:
        return "vibrato"
    if frame.section == "solo" and tone == "scale" and duration <= S16:
        return "legato"  # fast scale runs: hammer-ons / pull-offs (legato duration)
    if tone == "repeat" and duration <= S16:
        return "normal"  # tremolo picking is written as real repeated 16ths
    return "accent" if tone == "target" else "normal"


METAL_VOCAB = Vocabulary(
    name="metal",
    cell_rhythm=_metal_rhythm,
    scale_for=metal_scale,
    target_degrees=(1, 5, 3),
    connectors={"scale": 1.0, "repeat": 0.5, "arpeggio": 0.45, "chromatic": 0.3, "neighbor": 0.3},
    stable_degrees=(1, 5),
    open_degrees=(5, 3),
    max_leap=8,
    articulation=_metal_articulation,
    breath_ticks=480,
)

# What each technique is, as far as this engine can take it (see
# ``contracts.TechniqueSupport``). "não reproduzido" = the GM/SoundFont path
# has no such sound; a guitar engine would supply it.
TECHNIQUES = (
    TechniqueSupport(
        "palm_mute",
        True,
        "palm_mute",
        "nota curta (≤ 220 ticks) e −6 de velocity",
        "aproximado: GM não tem amostra abafada; o timbre é o do preset",
    ),
    TechniqueSupport(
        "tremolo_picking", True, None, "semicolcheias reais repetidas", "reproduzido como notas"
    ),
    TechniqueSupport(
        "gallop", True, None, "colcheia + duas semicolcheias reais", "reproduzido como notas"
    ),
    TechniqueSupport(
        "power_chords",
        True,
        None,
        "raiz + 5ª (+ oitava) simultâneas",
        "reproduzido; distorção depende do preset (GM 30/31)",
    ),
    TechniqueSupport(
        "pedal_tones", True, "palm_mute", "nota grave repetida", "reproduzido como notas"
    ),
    TechniqueSupport(
        "harmonized_guitars",
        True,
        None,
        "segunda voz em terças (papel counter)",
        "reproduzido como notas",
    ),
    TechniqueSupport(
        "vibrato",
        True,
        "vibrato",
        "rampa CC1 na 2ª metade da nota",
        "depende do modulador CC1→LFO da SoundFont (padrão SF2: vibrato de pitch)",
    ),
    TechniqueSupport(
        "bend",
        True,
        "bend_full",
        "pitch bend de −2 st ao alvo (faixa GM ±2)",
        "reproduzido pelo pitch bend; bends > 2 st não cabem na faixa GM",
    ),
    TechniqueSupport(
        "legato",
        True,
        "legato",
        "duração até o próximo ataque",
        "aproximado: sem hammer-on/pull-off real (novo ataque a cada nota)",
    ),
    TechniqueSupport(
        "slide",
        False,
        None,
        "não escrito",
        "não implementado: exigiria portamento/bend contínuo por nota",
    ),
)

# ---------------------------------------------------------------- song form
# Hudson (MTO 27.1): buildup intro, pre-verse 46.7%, verse/chorus rotation,
# bridge with solo (and most often the breakdown), re-intro 56.7%, A reprise.
INTRO = Section("intro", "tacet", -0.1)
PRE_VERSE = Section("pre_verse", "tacet", -0.05, optional=0.53)
VERSE = Section("verse", "tacet", 0.0)
CHORUS = Section("chorus", "theme", 0.15)
BRIDGE = Section("bridge", "tacet", 0.2)
SOLO = Section("solo", "solo", 0.3, repeat=(1, 2))
BREAKDOWN = Section("breakdown", "tacet", -0.25)
RE_INTRO = Section("re_intro", "tacet", 0.05, optional=0.43)
REPRISE = Section("reprise", "tacet", 0.1)
OUTRO = Section("outro", "variation", 0.0)

METAL_FORMS = (
    FormTemplate(  # compound AABA' (Hudson: 59.5%)
        "compound_aaba",
        (
            INTRO,
            PRE_VERSE,
            VERSE,
            CHORUS,
            VERSE,
            CHORUS,
            BRIDGE,
            SOLO,
            Section("breakdown", "tacet", -0.25, optional=0.35),
            RE_INTRO,
            REPRISE,
            CHORUS,
            OUTRO,
        ),
    ),
    FormTemplate(  # second bridge (Hudson: ~13%)
        "double_bridge",
        (
            INTRO,
            VERSE,
            CHORUS,
            VERSE,
            CHORUS,
            BRIDGE,
            SOLO,
            RE_INTRO,
            REPRISE,
            CHORUS,
            BREAKDOWN,
            Section("solo", "solo", 0.35),
            CHORUS,
            OUTRO,
        ),
    ),
    FormTemplate(  # AAB ending: the song ends in the bridge (Hudson: 9.7%)
        "aab",
        (INTRO, PRE_VERSE, VERSE, CHORUS, VERSE, CHORUS, BRIDGE, SOLO, BREAKDOWN),
    ),
)
SECTION_FAMILY = {  # which progression family each section draws from
    "intro": "pedal",
    "pre_verse": "pedal",
    "verse": "modal",
    "reprise": "modal",
    "chorus": "anthem",
    "bridge": "chromatic",
    "solo": "anthem",
    "breakdown": "pedal",
    "re_intro": "pedal",
    "outro": "anthem",
}
# chord roots as semitones above the tonic (Wikipedia, "Typical harmonic structures")
PROGRESSIONS = {
    "aeolian": ((0, 8, 10), (0, 10, 8), (0, 8, 5, 10), (0, 10)),
    "phrygian": ((0, 1, 0), (0, 1, 3), (0, 1, 10)),
    "chromatic": ((0, 6), (0, 1, 6, 5), (0, 6, 5, 1)),
    "pedal": ((0,), (0, 0, 0, 1)),
}
SECTION_FEELS = {  # (low-energy feel, normal, high-energy) per section
    "intro": ("half_time_heavy", "riff_unison", "riff_unison"),
    "pre_verse": ("half_time_heavy", "riff_unison", "double_kick"),
    "verse": ("half_time_heavy", "riff_unison", "thrash"),
    "reprise": ("riff_unison", "thrash", "double_kick"),
    "chorus": ("riff_unison", "double_kick", "blast"),
    "bridge": ("riff_unison", "thrash", "blast"),
    "solo": ("riff_unison", "double_kick", "double_kick"),
    "breakdown": ("half_time_heavy", "half_time_heavy", "half_time_heavy"),
    "re_intro": ("riff_unison", "riff_unison", "double_kick"),
    "outro": ("half_time_heavy", "riff_unison", "double_kick"),
}
SECTION_DYNAMICS = {
    "intro": (0.75, 0.95),
    "pre_verse": (0.85, 0.9),
    "verse": (0.88, 0.92),
    "chorus": (1.0, 1.0),
    "bridge": (0.9, 1.0),
    "solo": (0.95, 1.0),
    "breakdown": (1.0, 0.9),
    "re_intro": (0.85, 0.95),
    "reprise": (0.92, 0.95),
    "outro": (1.0, 0.8),
}
HARMONIZED = {"chorus", "outro"}
PAD_SECTIONS = {"intro", "bridge", "re_intro", "outro"}
SUPPORTED_METERS = ("4/4", "7/8", "5/4", "12/8")


def meter_kind(meter) -> str | None:
    kind = f"{meter.numerator}/{meter.denominator}"
    return kind if kind in SUPPORTED_METERS else None


def _intensity(frame, section) -> float:
    return max(0.0, min(1.0, frame.dim("energy") + section.intensity))


# Each section's riff comes from a source section when that source was heard
# (transformation between sections), otherwise it is its own riff.
RIFF_SOURCE = {
    "re_intro": "intro",  # Hudson: re-intro restates the intro
    "reprise": "verse",  # A' reprise of the verse riff
    "breakdown": "verse",  # the verse riff recontextualized in half time
    "pre_verse": "intro",  # the intro riff fragmented, preparing the verse
    "solo": "bridge",  # the solo rides on the bridge riff (continuity)
}
# Per-bar development plan for a 4-bar phrase (the last entry is the phrase's
# closing bar). "literal" keeps the riff; the others are the operations above.
TREATMENTS = {
    "intro": ("augment", "augment", "literal", "literal"),  # buildup: half time → full
    "pre_verse": ("fragment", "fragment", "fragment", "accelerate"),
    "verse": ("literal", "literal", "vary", "literal"),
    "chorus": ("power_swap", "literal", "power_swap", "literal"),
    "bridge": ("literal", "displace", "fragment", "accelerate"),  # rising tension
    "solo": ("literal", "power_swap", "literal", "power_swap"),
    "breakdown": ("augment", "augment", "augment", "extend"),
    "re_intro": ("literal", "literal", "literal", "literal"),  # literal return
    "reprise": ("vary", "literal", "displace", "literal"),  # altered reexposition
    "outro": ("literal", "fragment", "literal", "extend"),
}
ANSWER_SECTIONS = {"verse", "bridge", "reprise", "pre_verse"}  # guitar question/answer
MODULATED = {"bridge", "solo", "breakdown"}  # the bridge region (Hudson)
RETURN_SECTIONS = {"re_intro", "reprise", "verse", "chorus", "outro", "intro"}
MODULATION_STEPS = (1, 2)  # upward lifts: semitone, whole step (design choice)
MODULATION_PROBABILITY = 0.4


class HeavyMetalEngine(_MetalRhythmSection):
    """Section riffs in a Hudson compound form, modal power-chord harmony,
    riff development per section, an optional upward bridge modulation, Garza
    feels per section, breakdowns, solos and twin-guitar harmony."""

    OWNS_PROGRESSION = True
    # long-form director section role → section of this idiom
    DIRECTOR_SECTIONS = {
        "introduction": "intro",
        "exposition": "verse",
        "variation": "verse",
        "development": "bridge",
        "transition": "pre_verse",
        "contrast": "breakdown",
        "climax": "solo",
        "recapitulation": "reprise",
        "resolution": "chorus",
        "coda": "outro",
    }

    def __init__(self, info: EngineInfo | None = None) -> None:
        super().__init__(info)
        self.form = FormPlanner(METAL_FORMS)
        self.improviser = Improviser(METAL_VOCAB, self.memory)
        self._section = Section("", "tacet")
        self._section_riffs: dict[tuple, tuple] = {}
        self._figures: dict[str, tuple[str, ...]] = {}
        self._section_loops: dict[str, tuple[int, ...]] = {}
        self._hooks: dict[str, Motif] = {}
        self._feel_hint: str | None = None
        self._buildup_end = False
        self._riff_returned = False
        self._last_loop: tuple[int, ...] | None = None
        self._plan: tuple[str, ...] = ()
        self._energy = 0.5
        # modulation
        self._modulation = 0  # planned upward lift for this song (0 = none)
        self._modulated = False  # currently in the lifted bridge region
        self._modulation_done = False
        self._home_key = None
        # director
        self._last_role: str | None = None
        self._role_changed = True
        self._song_key = None
        self._pending_key = None
        self.director_log: list[dict[str, object]] = []

    def _new_song(self, rng) -> None:
        self._section_riffs = {}
        self._figures = {}
        self._section_loops = {}
        self._hooks = {}
        self._modulated = False
        self._modulation_done = False
        sections = {s.name for s in self.form.current}
        can_lift = self.form.template != "director" and "bridge" in sections
        self._modulation = (
            rng.choice(MODULATION_STEPS)
            if can_lift and rng.random() < MODULATION_PROBABILITY
            else 0
        )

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
            # boundaries: every phrase starts on a bar line and holds whole riff
            # modules; a *section* boundary is a change of the director's role; a
            # *composition* boundary is the director's restart
            self._role_changed = new_song or director_section != self._last_role
            boundary = "composition" if new_song else "section" if self._role_changed else "phrase"
            self.director_log.append(
                {
                    "phrase": phrase_index,
                    "role": director_section,
                    "section": name,
                    "boundary": boundary,
                }
            )
            self._last_role = director_section
        else:
            self._role_changed = True
        energy = dims.get("energy", 0.5) + self._section.intensity
        self._energy = max(0.0, min(1.0, energy))
        low, mid, high = SECTION_FEELS.get(name, ("half_time_heavy", "riff_unison", "double_kick"))
        self._feel_hint = low if energy < 0.35 else high if energy > 0.8 else mid
        if self._feel_hint == "blast" and energy < 0.92:
            self._feel_hint = mid  # blast belongs to the extreme edge, not every chorus
        self._riff_returned = self._source(name) in self._figures
        upcoming = self._upcoming()
        self._buildup_end = name == "intro" and upcoming not in ("intro", None)
        plan = list(TREATMENTS.get(name, ("literal",) * 4))
        if name == "chorus" and self._energy > 0.75:
            plan[2] = "register_up"  # the riff climbs an octave at the chorus peak
        self._plan = tuple(plan)
        return name

    def _upcoming(self) -> str | None:
        form = self.form
        if form.template == "director" or form.position >= len(form.current):
            return None
        return form.current[form.position].name

    def _source(self, name: str) -> str:
        source = RIFF_SOURCE.get(name)
        return source if source is not None and source in self._figures else name

    def required_roles(self, section: str) -> tuple[str, ...]:
        roles = ("melody",) if section in ("chorus", "solo", "outro") else ()
        twin = section in HARMONIZED or section in ANSWER_SECTIONS
        return roles + (("counter",) if twin else ())

    def dynamics_curve(self, section):
        return SECTION_DYNAMICS.get(section)

    # ------------------------------------------------------------- tonality
    def phrase_key(self, key, section, *, directed):
        """Under the director: a key change is accepted at a section boundary
        (a change of the director's role) and deferred inside a section.
        Without a director: the song may lift the bridge region a semitone or
        a whole step (Hudson: the bridge may modulate upward) and returns home
        at the re-intro / reprise."""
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
        self._home_key = key
        if self._modulation and not self._modulation_done and section == "bridge":
            self._modulated = True
            self._modulation_done = True
        elif self._modulated and section in RETURN_SECTIONS:
            self._modulated = False
        if self._modulated:
            tonic = key.tonic.transpose_semitones(self._modulation, prefer_flats=True)
            return KeyContext(tonic, key.mode_name)
        return key

    # ------------------------------------------------------------------ riff
    def _riff(self, frame):
        name = self._section.name or "_"
        source = self._source(name)
        meter = frame.meter
        cache_key = (source, meter.label, meter.grouping)
        cached = self._section_riffs.get(cache_key)
        if cached is None:
            main_figures = self._figures.get("verse") or self._figures.get("intro") or ()
            secondary = source not in ("verse", "intro")
            # a secondary riff contrasts the main riff: its dominant figure is rare
            self._avoid_figures = (
                (max(set(main_figures), key=main_figures.count),)
                if secondary and main_figures
                else ()
            )
            frame.cache.pop("metal_riff", None)
            cached = super()._riff(frame)
            self._avoid_figures = ()
            self._section_riffs[cache_key] = cached
            self._figures.setdefault(source, frame.cache.get("metal_figures", ()))
            if secondary and main_figures:
                frame.count("secondary_riff_contrasted")
        else:
            frame.count("riff_literal_source")
        if source != name:
            frame.count(f"riff_from_{source}")
        return cached

    def _treatment(self, bar: int, measures: int) -> str:
        plan = self._plan or ("literal",) * 4
        if bar == measures - 1:
            return plan[-1]
        return plan[bar % (len(plan) - 1)]

    def _bar_riff(self, frame, bar):
        key = ("metal_bar_riff", bar)
        if key in frame.cache:
            return frame.cache[key]
        main, variant = self._riff(frame)
        meter = frame.meter
        bar_ticks = meter.bar_ticks
        groups = tuple(meter.group_starts)
        split = min(groups[1:] or (bar_ticks // 2,), key=lambda t: abs(t - bar_ticks / 2))
        name = self._treatment(bar, frame.measures)
        rng = random.Random(f"{self._section.name}:{bar}:{len(main)}")  # deterministic
        if name == "literal":
            events = main
        elif name == "vary":
            events = variant
        elif name == "fragment":
            events = fragment(main, bar_ticks, split)
        elif name == "displace":
            events = displace(main, bar_ticks)
        elif name == "augment":
            events = augment(main, bar_ticks)
        elif name == "accelerate":
            events = accelerate(main, bar_ticks)
        elif name == "power_swap":
            events = power_swap(main, groups)
        elif name == "extend":
            events = extend(main, bar_ticks, groups[-1])
        elif name == "register_up":
            events = register_up(main)
        else:
            events = vary_melody(main, rng)
        if not events:
            events = main
        frame.cache[key] = events
        frame.count(f"riff_dev_{name}")
        return events

    # ------------------------------------------------------- question/answer
    def _answer(self, frame, spec) -> list[LineNote]:
        """Second guitar answers the riff: in bars 2 and 4 it fills the last
        metric group with a 16th-note figure built from the riff's own stab
        degrees, an octave or two above (call = riff, response = lead guitar)."""
        if self._energy < 0.45:
            frame.count("answer_tacet_low_energy")
            return []
        meter = frame.meter
        low, high = spec.register
        main, _variant = self._riff(frame)
        degrees = sorted({e.interval for e in main if e.kind == "stab"} | {0, 7})
        out: list[LineNote] = []
        for bar in range(1, frame.measures, 2):
            start = bar * meter.bar_ticks
            tonic = self._pedal_pc(frame, start)
            base = place(tonic, (low, high), low + 12)
            group = meter.group_starts[-1]
            length = meter.bar_ticks - group
            steps = range(0, length, S16)
            order = degrees if bar % 4 == 1 else list(reversed(degrees))
            for k, tick in enumerate(steps):
                pitch = base + order[k % len(order)]
                while pitch > high:
                    pitch -= 12
                if pitch < low:
                    continue
                out.append(
                    LineNote(
                        spec.role,
                        start + group + tick,
                        S16,
                        pitch,
                        generic._velocity(frame, 0.78, 0.6, 8),
                        "accent" if k == 0 else "normal",
                        "answer",
                    )
                )
        frame.count("guitar_answers", len(out))
        return out

    # ------------------------------------------------------------- harmony
    def _families(self, key) -> tuple[str, ...]:
        return ("phrygian",) if key.mode_name == "phrygian" else ("aeolian",)

    def _choose_loop(self, key, section: str, rng, complexity: float) -> tuple[int, ...]:
        family = SECTION_FAMILY.get(section, "modal")
        modal = self._families(key)[0]
        if family == "pedal":
            options = PROGRESSIONS["pedal"]
        elif family == "chromatic":
            options = PROGRESSIONS["chromatic"] + (PROGRESSIONS[modal] if complexity < 0.4 else ())
        elif family == "anthem":
            options = PROGRESSIONS["aeolian"] if modal == "aeolian" else PROGRESSIONS["phrygian"]
        else:
            options = PROGRESSIONS[modal] + PROGRESSIONS["pedal"][:1]
        # contrast: a new section does not reuse the previous section's loop
        fresh = [o for o in options if o != self._last_loop] or list(options)
        return rng.choice(fresh)

    @staticmethod
    def _loop_key(name: str) -> str:
        # harmonic returns: the re-intro and the reprise keep their source's loop;
        # breakdown and solo reuse a riff over their own loop (recontextualization)
        return {"re_intro": "intro", "reprise": "verse"}.get(name, name)

    def progression(self, key, meter, measures, section, rng, *, dims, cadence, entry_chord):
        riff_key = self._loop_key(section)
        returned = riff_key in self._section_loops
        if not returned:
            self._section_loops[riff_key] = self._choose_loop(
                key, section, rng, dims.get("harmonic_complexity", 0.5)
            )
        loop = self._section_loops[riff_key]
        self._last_loop = loop
        roots = [loop[i % len(loop)] for i in range(measures)]
        cadence_used = None
        if cadence is not None and measures >= 2:
            # modal cadences: bVII–i (Aeolian) or bII–i (Phrygian); half = end off-tonic
            approach = 1 if key.mode_name == "phrygian" else 10
            if cadence == "authentic":
                roots[-2:] = [approach, 0]
            elif cadence == "half":
                roots[-1] = approach
            cadence_used = cadence
        # modulation preparation on the phrase's last bar: a power chord a
        # semitone above the target tonic (the Phrygian bII→i relation)
        prepared = None
        upcoming = self._upcoming()
        if measures >= 2 and self._modulation:
            if not self._modulation_done and upcoming == "bridge":
                roots[-1] = (self._modulation + 1) % 12
                prepared = "lift"
            elif self._modulated and upcoming in RETURN_SECTIONS:
                roots[-1] = (1 - self._modulation) % 12
                prepared = "return"
        tonic = key.tonic.pitch_class
        bar = meter.bar_ticks
        slots = []
        for i, offset in enumerate(roots):
            device = (
                "modulation_preparation"
                if prepared and i == len(roots) - 1
                else "pedal_point"
                if offset == 0
                else ("tritone" if offset == 6 else "phrygian_bII" if offset == 1 else "modal_loop")
            )
            choice = make_choice(
                key,
                (tonic + offset) % 12,
                "power",
                degree=None,
                function="T" if offset == 0 else "D" if offset in (1, 10) else "PD",
                device=device,
            )
            slots.append(
                HarmonySlot(i * bar, bar, choice, reasons=(f"metal:{SECTION_FAMILY.get(section)}",))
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
            "cadence": cadence_used or "modal_loop",
            "cadence_forced": cadence_used is not None,
            "chords_per_bar": 1,
            "skeleton": tuple(roots),
            "candidates": 1,
            "selected_score": 1.0,
            "metal_loop": loop,
            "metal_family": SECTION_FAMILY.get(section, "modal"),
            "metal_loop_returned": returned,
            "metal_meter": meter_kind(meter) or "unsupported",
            "metal_riff_plan": tuple(self._treatment(b, measures) for b in range(measures)),
            "metal_riff_source": self._source(section),
            "metal_modulation": self._modulation if self._modulated else 0,
            "metal_modulation_prepared": prepared,
        }

    # ------------------------------------------------------------- melody
    def melody(self, frame, spec, previous_pitch, previous_motif, *, themes=()):
        section = self._section
        if meter_kind(frame.meter) is None:
            frame.count("metal_meter_unsupported")
        if self._riff_returned:
            frame.count("riff_returns")  # this section's riff was heard earlier in the song
        if section.melody == "tacet":
            frame.count("melody_tacet_sections")
            return [], previous_motif or Motif((), ()), {"mode": "tacet", "section": section.name}
        hook = self._hooks.get("chorus")
        result = self.improviser.line(
            frame,
            spec.role,
            spec.register,
            previous_pitch,
            hook if section.melody in ("theme", "variation") else None,
            section.melody,
            _intensity(frame, section),
        )
        if section.melody == "theme" and "chorus" not in self._hooks:
            self._hooks["chorus"] = result.motif
        elif hook is not None and section.melody == "theme":
            frame.count("chorus_hook_returns")
        return result.notes, result.motif, {**result.info, "section": section.name, "candidates": 3}

    def counter(self, frame, spec, melody):
        """Twin-guitar harmony: the lead a diatonic third above (sixth below if out
        of range). Also in the second half of a high-intensity solo."""
        name = self._section.name
        if name in ANSWER_SECTIONS and not melody:
            return self._answer(frame, spec)
        solo_twin = name == "solo" and _intensity(frame, self._section) > 0.75
        if (name not in HARMONIZED and not solo_twin) or not melody:
            return []
        pcs = sorted(set(metal_scale(frame, frame.slot_at(0).chord)))
        low, high = spec.register
        half = frame.measures * frame.meter.bar_ticks // 2 if solo_twin else 0
        out = []
        for note in melody:
            if note.tick < half:
                continue
            up = note.pitch
            steps = 0
            while steps < 2:
                up += 1
                if up % 12 in pcs:
                    steps += 1
            harmony = up if low <= up <= high else up - 12
            if not low <= harmony <= high:
                continue
            out.append(
                LineNote(
                    spec.role,
                    note.tick,
                    note.duration,
                    harmony,
                    max(1, note.velocity - 6),
                    note.articulation,
                    "harmony_third",
                )
            )
        frame.count("harmonized_notes", len(out))
        return out

    def pad(self, frame, spec):
        """Dark sustained fifths (root + fifth, no third, like the power chords)
        only where the song opens up: intro, bridge, re-intro and outro. Tacet
        under verses, choruses and solos so the guitars stay in front."""
        if self._section.name not in PAD_SECTIONS:
            frame.count("pad_tacet")
            return []
        low, high = spec.register
        anchor = (low + high) // 2
        velocity = 40 + round(16 * frame.dim("energy"))
        out: list[LineNote] = []
        for slot in frame.slots:
            root = place(slot.chord.root_pc, (low, high), anchor)
            for pitch in (root, root + 7):
                if low <= pitch <= high:
                    out.append(
                        LineNote(
                            spec.role,
                            slot.start_tick,
                            slot.duration_ticks,
                            pitch,
                            velocity,
                            "legato",
                            "pad_fifth",
                        )
                    )
        frame.count("pad_fifths", len(out))
        return out
