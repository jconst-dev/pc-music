"""Plan one complete multi-line genre phrase ahead of the scheduler."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field, replace

from hardware_pulse.music.engines.contracts import GenreEngine
from hardware_pulse.music.engines.registry import engine_for
from hardware_pulse.music.genres.articulation import (
    PIZZICATO_PROGRAM,
    STRING_PROGRAMS,
    RenderedNote,
    choose_expressive_articulations,
    enforce_limits,
    humanize,
    realize,
    split_adjustments,
)
from hardware_pulse.music.genres.directive import PhraseDirective
from hardware_pulse.music.genres.formation import FormationDecision, decide_formation
from hardware_pulse.music.genres.harmony import (
    HarmonySlot,
    apply_pedal,
    plan_skeleton,
    reharmonize,
)
from hardware_pulse.music.genres.lines import (
    CANON_MAX_STRONG_DISSONANCE,
    LineNote,
    Motif,
    PhraseFrame,
    compose_arpeggio,
    compose_canon,
    compose_counter,
    compose_imitation,
    compose_pad,
    compose_reinforcement,
    compose_timpani,
    place_theme,
)
from hardware_pulse.music.genres.profiles import GenreProfile
from hardware_pulse.music.genres.timing import Meter
from hardware_pulse.music.theory import KeyContext

ROLE_VOICE_LIMITS = {
    "melody": 2,
    "counter": 2,
    "harmony": 6,
    "pad": 4,
    "bass": 1,
    "arpeggio": 2,
    "reinforcement": 4,
    "timpani": 1,
    "drums": 6,
}


@dataclass(frozen=True, slots=True)
class GenrePhrase:
    genre: str
    key: KeyContext
    meter: Meter
    quarter_bpm: int
    measures: int
    slots: tuple[HarmonySlot, ...]
    notes: tuple[RenderedNote, ...]
    formation: FormationDecision
    programs: dict[str, int]
    motif: Motif | None
    last_melody_pitch: int | None
    last_bass_pitch: int | None
    harmony_info: dict[str, object]
    reharmonization: tuple[dict[str, object], ...]
    melody_info: dict[str, object]
    articulations: dict[str, int]
    discards: dict[str, int]
    adjustments: dict[str, int]
    line_stats: dict[str, int]
    polyrhythm: tuple[int, int] | None
    swing: str
    candidates: int
    operations: int
    timings: dict[str, float] = field(default_factory=dict)
    tempo_curve: tuple[int, ...] = ()
    directive_labels: tuple[str, ...] = ()
    # Engine provenance: which engine (and version/state) composed the phrase
    engine: dict[str, str] = field(default_factory=dict)

    @property
    def total_ticks(self) -> int:
        return self.measures * self.meter.bar_ticks


def plan_genre_phrase(
    *,
    genre: GenreProfile,
    key: KeyContext,
    meter: Meter,
    quarter_bpm: int,
    measures: int,
    dims: dict[str, float],
    neutral: bool,
    programs: dict[str, int],
    rng: random.Random,
    humanize_seed: int,
    phrase_index: int,
    previous_degrees: tuple[int, ...] = (),
    previous_motif: Motif | None = None,
    previous_melody_pitch: int | None = None,
    previous_bass_pitch: int | None = None,
    previous_role_count: int | None = None,
    maximum_polyphony: int = 32,
    directive: PhraseDirective | None = None,
    engine: GenreEngine | None = None,
    ensemble: dict[str, int | None] | None = None,
) -> GenrePhrase:
    timings: dict[str, float] = {}
    started = time.perf_counter()
    plan = directive or PhraseDirective()
    # The genre engine owns the lines it specializes; callers that
    # keep cross-phrase memory pass their own instance.
    engine = engine or engine_for(genre.name)
    formation = decide_formation(
        genre,
        dims,
        neutral=neutral,
        previous_count=previous_role_count,
        rng=rng,
        bounds=plan.formation_bounds,
        allow_solo=plan.allow_solo,
        preferred_roles=plan.preferred_roles,
    )
    active = set(formation.active_roles)
    complexity = dims.get("harmonic_complexity", 0.5)
    tension = dims.get("tension", 0.5)
    phrase_role = "antecedent" if phrase_index % 2 == 0 else "consequent"
    director_section = plan.labels[0] if directive is not None and plan.labels else None
    section: str | None = None
    owned = None
    if engine.OWNS_PROGRESSION:
        # The engine's form decides the section first, because the section
        # determines the progression (verse loop, chorus loop, bridge...).
        section = engine.begin_phrase(
            phrase_index, dims, rng, director_section, key=key, labels=plan.labels
        )
        key = engine.phrase_key(key, section, directed=director_section is not None)
        meter = engine.phrase_meter(meter, section, directed=director_section is not None)
        owned = engine.progression(
            key,
            meter,
            measures,
            section,
            rng,
            dims=dims,
            cadence=plan.cadence,
            entry_chord=plan.entry_chord,
        )
    if owned is not None:
        slots, harmony_info = owned
    else:
        slots, harmony_info = plan_skeleton(
            key,
            meter,
            measures,
            genre.harmony,
            complexity=complexity,
            tension=tension,
            previous_degrees=previous_degrees,
            phrase_role=phrase_role,
            rng=rng,
            cadence=plan.cadence,
            start_degree=plan.start_degree,
            entry_chord=plan.entry_chord,
        )
    bass_spec = genre.role("bass")
    pedal = plan.pedal_pc
    if pedal is not None:
        slots = apply_pedal(key, slots, pedal)
    elif (
        owned is None  # an engine that owns the progression decides pedals itself
        and bass_spec is not None
        and bass_spec.strategy != "walking"
        and rng.random() < genre.harmony.pedal_probability * (0.5 + dims.get("stability", 0.5))
    ):
        pedal = key.tonic.pitch_class if rng.random() < 0.7 else (key.tonic.pitch_class + 7) % 12
        slots = apply_pedal(key, slots, pedal)
    harmony_info = {**harmony_info, "pedal_pc": pedal, "phrase_role": phrase_role}
    timings["harmony_skeleton_seconds"] = time.perf_counter() - started

    polyrhythm = None
    syncopation = dims.get("syncopation", 0.5)
    if genre.rhythm.polyrhythms and rng.random() < 0.3 + 0.5 * max(syncopation, complexity):
        polyrhythm = rng.choice(genre.rhythm.polyrhythms)
    # After the harmonic skeleton, so engines never perturb it): the
    # engine places the phrase in its own form; a section may
    # require a role (e.g. a solo needs the soloist) on top of the formation.
    if section is None:
        section = engine.begin_phrase(phrase_index, dims, rng, director_section)
    for role in engine.required_roles(section):
        if genre.role(role) is not None:
            active.add(role)
    if ensemble is not None:
        # custom instrumentation: only the roles the user chose ever sound
        chosen = {role for role in ensemble if genre.role(role) is not None}
        active = (active & chosen) or chosen
        if len(chosen) <= 2:
            active = chosen
        formation = replace(
            formation,
            active_roles=tuple(spec.role for spec in genre.roles if spec.role in active),
        )
        programs = {
            **programs,
            **{role: program for role, program in ensemble.items() if program is not None},
        }
    frame = PhraseFrame(
        genre,
        key,
        meter,
        measures,
        slots,
        dict(dims),
        rng,
        plan.swing,
        polyrhythm,
        phrase_index=phrase_index,
        section=section,
        programs={**programs, **plan.program_overrides},
    )

    mark = time.perf_counter()
    notes: list[LineNote] = []
    kicks: tuple[int, ...] = ()
    drums = genre.role("drums")
    if drums is not None and "drums" in active:
        drum_notes, kicks = engine.drums(frame, drums)
        notes.extend(drum_notes)
    timings["rhythm_seconds"] = time.perf_counter() - mark

    mark = time.perf_counter()
    melody_spec = genre.role("melody")
    melody: list[LineNote] = []
    motif = previous_motif
    melody_info: dict[str, object] = {}
    if melody_spec is not None and "melody" in active:
        melody_themes = tuple(p for p in plan.themes if p.bar < measures)
        melody, motif, melody_info = engine.melody(
            frame, melody_spec, previous_melody_pitch, previous_motif, themes=melody_themes
        )
        if not engine.specializes("melody"):
            melody = choose_expressive_articulations(frame, melody, melody_spec.articulations)
    timings["melody_seconds"] = time.perf_counter() - mark

    mark = time.perf_counter()
    weighted = tuple(
        (note.tick, note.pitch, meter.accent_weight(note.tick % meter.bar_ticks)) for note in melody
    )
    final_slots, reharm, reharm_candidates = reharmonize(
        slots, weighted, genre.harmony, complexity=complexity, rng=rng
    )
    frame.slots = final_slots
    timings["reharmonization_seconds"] = time.perf_counter() - mark

    mark = time.perf_counter()
    notes.extend(melody)
    last_bass = previous_bass_pitch
    for spec in genre.roles:
        if spec.role not in active or spec.role in {"drums", "melody"}:
            continue
        if spec.role == "harmony":
            notes.extend(engine.harmony(frame, spec, melody))
        elif spec.role == "pad" and engine.specializes("pad"):
            notes.extend(engine.pad(frame, spec))
        elif spec.role == "pad":
            notes.extend(compose_pad(frame, spec))
        elif spec.role == "bass":
            bass_notes = engine.bass(frame, spec, kicks, previous_bass_pitch)
            if bass_notes:
                last_bass = bass_notes[-1].pitch
            notes.extend(bass_notes)
        elif spec.role == "counter" and engine.specializes("counter"):
            notes.extend(engine.counter(frame, spec, melody))
        elif spec.role == "counter":
            canon_notes: list[LineNote] = []
            if plan.counter_mode == "canon" and melody:
                canon_notes, canon_stats = compose_canon(
                    frame,
                    spec,
                    melody,
                    delay_bars=plan.imitation_delay_bars,
                    degrees=plan.canon_degrees,
                )
                if canon_notes and canon_stats["ratio"] <= CANON_MAX_STRONG_DISSONANCE:
                    frame.count("canon_phrases")
                    frame.count("canon_notes", len(canon_notes))
                else:
                    frame.count("canon_fallback_dissonance")
                    canon_notes = []
            if canon_notes:
                notes.extend(canon_notes)
            elif plan.counter_mode in {"imitation", "canon"} and melody:
                notes.extend(
                    compose_imitation(
                        frame,
                        spec,
                        melody,
                        delay_bars=plan.imitation_delay_bars,
                        interval=plan.imitation_interval,
                    )
                )
            elif plan.counter_mode == "thematic" and len(plan.themes) > 1:
                counter = compose_counter(frame, spec, melody)
                secondary = plan.themes[1]
                counter, _ = place_theme(
                    frame, counter, secondary, spec.register, None, role="counter"
                )
                notes.extend(counter)
            else:
                notes.extend(compose_counter(frame, spec, melody))
        elif spec.role == "arpeggio":
            notes.extend(compose_arpeggio(frame, spec))
        elif spec.role == "reinforcement":
            notes.extend(compose_reinforcement(frame, spec, melody))
        elif spec.role == "timpani":
            notes.extend(compose_timpani(frame, spec))
    timings["orchestration_seconds"] = time.perf_counter() - mark

    mark = time.perf_counter()
    phrase_programs = {**programs, **plan.program_overrides}
    if ensemble is not None:
        phrase_programs.update({r: p for r, p in ensemble.items() if p is not None})
        notes = _solo_takes_the_riff(notes, ensemble, frame, genre, engine, kicks, last_bass)
        notes = _adapt_to_instruments(notes, ensemble, frame)
    harmony_spec = genre.role("harmony")
    if (
        harmony_spec is not None
        and phrase_programs.get("harmony") in STRING_PROGRAMS
        and any(note.role == "harmony" and note.articulation == "pizzicato" for note in notes)
    ):
        phrase_programs["harmony"] = PIZZICATO_PROGRAM
    realized, articulations = realize(frame, notes, key.scale.pitch_classes)
    if phrase_programs.get("harmony") != PIZZICATO_PROGRAM:
        pizz = articulations.pop("pizzicato:preset", 0)
        if pizz:
            articulations["pizzicato:fallback_duration"] = pizz
    shaped = humanize(frame, realized, seed=humanize_seed)
    roles = {spec.role: spec for spec in genre.roles}
    final, limit_counts = enforce_limits(
        shaped,
        total_ticks=frame.total_ticks,
        channels={name: spec.channel for name, spec in roles.items()},
        registers={name: spec.register for name, spec in roles.items()},
        percussion_roles=frozenset(name for name, spec in roles.items() if spec.percussion),
        maximum_polyphony=maximum_polyphony,
        role_voice_limits=ROLE_VOICE_LIMITS,
        role_priority={name: spec.priority for name, spec in roles.items()},
    )
    shaping = plan
    if directive is None:
        curve = engine.dynamics_curve(section)
        if curve is not None:
            shaping = replace(plan, velocity_curve=curve)
    final = _shape_dynamics(final, frame.total_ticks, shaping)
    discards, adjustments = split_adjustments(limit_counts)
    timings["articulation_seconds"] = time.perf_counter() - mark
    timings["total_seconds"] = time.perf_counter() - started
    melody_final = [note for note in final if note.role == "melody"]
    candidates = (
        int(harmony_info.get("candidates", 0))
        + int(melody_info.get("candidates", 0))
        + reharm_candidates
    )
    return GenrePhrase(
        genre=genre.name,
        key=key,
        meter=meter,
        quarter_bpm=quarter_bpm,
        measures=measures,
        slots=final_slots,
        notes=tuple(final),
        formation=formation,
        programs={role: phrase_programs[role] for role in active if role in phrase_programs},
        tempo_curve=plan.tempo_curve,
        directive_labels=plan.labels,
        engine={
            "style": engine.info.style_id,
            "version": engine.info.version,
            "status": engine.info.status.value,
            "section": section,
        },
        motif=motif,
        last_melody_pitch=melody_final[-1].pitch if melody_final else previous_melody_pitch,
        last_bass_pitch=last_bass,
        harmony_info=harmony_info,
        reharmonization=tuple(reharm),
        melody_info=melody_info,
        articulations=articulations,
        discards=discards,
        adjustments=adjustments,
        line_stats=dict(frame.stats),
        polyrhythm=polyrhythm,
        swing=str(genre.rhythm.swing) if meter.subdivision == "binary" and plan.swing else "1/2",
        candidates=candidates,
        operations=candidates + len(notes),
        timings=timings,
    )


def _shape_dynamics(
    notes: list[RenderedNote], total_ticks: int, plan: PhraseDirective
) -> list[RenderedNote]:
    """Apply a structural velocity/expression curve (crescendo, decrescendo).

    Velocity (attack strength) and CC11 expression (sustained level) are shaped
    separately; channel volume (CC7) stays the fixed role mix. Values are
    clamped to MIDI limits so a curve can never exceed the audio safety range.
    """
    start, end = plan.velocity_curve
    expression = plan.expression_curve
    if start == end == 1.0 and expression is None:
        return notes
    shaped = []
    for note in notes:
        position = min(1.0, max(0.0, note.tick / max(1, total_ticks)))
        scale = start + (end - start) * position
        velocity = max(1, min(127, round(note.velocity * scale)))
        level = note.expression
        if expression is not None:
            level = round(expression[0] + (expression[1] - expression[0]) * position)
            level = max(20, min(127, level))
        shaped.append(replace(note, velocity=velocity, expression=level))
    return shaped


def _adapt_to_instruments(notes, ensemble, frame):
    """Keep each user-chosen instrument's line within its range and techniques."""
    from hardware_pulse.music.instruments import adapt_line

    by_role: dict[str, list] = {}
    for note in notes:
        by_role.setdefault(note.role, []).append(note)
    out = []
    for role, line in by_role.items():
        program = ensemble.get(role)
        if program is None:
            out.extend(line)
            continue
        adapted, report = adapt_line(line, program)
        frame.count("instrument_octave_moves", report["octave_moves"])
        frame.count("instrument_technique_substitutions", report["technique_substitutions"])
        out.extend(adapted)
    return out


def _solo_takes_the_riff(notes, ensemble, frame, genre, engine, kicks, previous_bass):
    """A single chosen instrument whose role rests in this section (e.g. a
    metal riff passage without a vocal line) plays the genre's bass/riff line
    instead, so a solo composition never falls silent for whole phrases."""
    if len(ensemble) != 1 or notes:
        return notes
    (role,) = ensemble
    bass_spec = genre.role("bass")
    if role == "bass" or bass_spec is None:
        return notes
    line = engine.bass(frame, bass_spec, kicks, previous_bass)
    frame.count("solo_riff_takeover_notes", len(line))
    return [replace(note, role=role) for note in line]
