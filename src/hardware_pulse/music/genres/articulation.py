"""Articulation realization, deterministic humanization and event-safety limits.

Each articulation maps to an explicit realization class: duration/velocity/onset,
note patterns (tremolo, trill, glissando, ornament, strum), CC11 expression
(channel-wide), GM preset choice (pizzicato strings) and
per-note MIDI controls carried by ``MusicalEvent.controls``: vibrato (CC1 ramp),
portamento (CC65 + CC5), sustain (CC64) and bend (pitch-bend scoop). Controls
are tick offsets here and become beat offsets in the engine; the scheduler
resets each controller when the last note using it ends. Whether a preset
responds to CC1/CC5/CC65 depends on the SoundFont and is not claimed audibly.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace

from hardware_pulse.music.controls import PITCH_BEND, SEMITONE_BEND
from hardware_pulse.music.genres.lines import LineNote, PhraseFrame

REALIZATION: dict[str, tuple[str, str]] = {
    "normal": ("duration_velocity", "executada"),
    "legato": ("duration_velocity", "duração até o próximo ataque, sem sobrepor mesma nota"),
    "staccato": ("duration_velocity", "duração reduzida a 50%"),
    "tenuto": ("duration_velocity", "duração integral"),
    "marcato": ("duration_velocity", "velocity +14 e duração 75%"),
    "accent": ("duration_velocity", "velocity +10"),
    "sustain": ("control_change", "CC64 127 no ataque, liberado ao fim da nota"),
    "palm_mute": ("duration_velocity", "nota curta e mais suave; timbre depende do preset"),
    "strum": ("note_pattern", "ataques escalonados por voz"),
    "tremolo": ("note_pattern", "repetição medida em fusas, limitada"),
    "trill": ("note_pattern", "alternância com vizinha superior da escala"),
    "glissando": ("note_pattern", "escala curta de aproximação"),
    "ornament": ("note_pattern", "apojatura breve (vizinha superior)"),
    "pizzicato": ("preset", "programa GM 45 quando o papel usa cordas; senão nota curta"),
    "expression": ("control_change", "CC11 por evento; afeta o canal inteiro"),
    "vibrato": ("control_change", "rampa CC1 na segunda metade da nota"),
    "portamento": ("control_change", "CC65 127 + CC5 tempo, com duração legato"),
    "bend": ("pitch_bend", "scoop de -1 semitom até o centro no primeiro quarto da nota"),
    "bend_full": (
        "pitch_bend",
        "bend de tom inteiro: parte de -2 semitons (limite da faixa GM ±2) e sobe ao alvo "
        "na primeira metade da nota",
    ),
}
VIBRATO_DEPTHS = (24, 44, 60, 72)
PORTAMENTO_TIME = 40
BEND_STEPS = 4
STRING_PROGRAMS = frozenset(range(40, 52))
PIZZICATO_PROGRAM = 45
MIN_DURATION = 30


@dataclass(frozen=True, slots=True)
class RenderedNote:
    role: str
    tick: int
    duration: int
    pitch: int
    velocity: int
    articulation: str
    tone: str
    expression: int = 100
    controls: tuple = ()


def control_points(art: str, duration: int) -> tuple:
    """(tick offset, kind, value, controller) gestures for control-based articulations."""
    if art == "vibrato" and duration >= 240:
        start = duration // 2
        span = duration - start
        return tuple(
            (start + index * span // (len(VIBRATO_DEPTHS) + 1), "cc", depth, 1)
            for index, depth in enumerate(VIBRATO_DEPTHS)
        )
    if art == "portamento":
        return ((0, "cc", PORTAMENTO_TIME, 5), (0, "cc", 127, 65))
    if art == "sustain":
        return ((0, "cc", 127, 64),)
    if art == "bend_full" and duration >= 240:
        span = max(BEND_STEPS, duration // 2)
        return tuple(
            (
                index * span // BEND_STEPS,
                PITCH_BEND,
                -2 * SEMITONE_BEND * (BEND_STEPS - index) // BEND_STEPS,
                None,
            )
            for index in range(BEND_STEPS + 1)
        )
    if art == "bend" and duration >= 120:
        span = max(BEND_STEPS, duration // 4)
        return tuple(
            (
                index * span // BEND_STEPS,
                PITCH_BEND,
                -SEMITONE_BEND * (BEND_STEPS - index) // BEND_STEPS,
                None,
            )
            for index in range(BEND_STEPS + 1)
        )
    return ()


def choose_expressive_articulations(
    frame: PhraseFrame, notes: list[LineNote], allowed: tuple[str, ...]
) -> list[LineNote]:
    """Request contextual articulations on melody notes (genre-gated)."""
    if not notes:
        return notes
    rng = frame.rng
    peak = max(note.pitch for note in notes)
    last_index = len(notes) - 1
    result: list[LineNote] = []
    for index, note in enumerate(notes):
        articulation = note.articulation
        long_note = note.duration >= frame.meter.unit_ticks
        expressive_genre = frame.genre.name in {"classical", "orchestral", "jazz"}
        if note.pitch == peak and long_note and expressive_genre and note.tone != "suspension":
            articulation = "vibrato"  # requested; realized as an explicit fallback
        elif "trill" in allowed and index == last_index - 1 and long_note and rng.random() < 0.5:
            articulation = "trill"
        elif "ornament" in allowed and note.tone == "chord" and long_note and rng.random() < 0.15:
            articulation = "ornament"
        elif "glissando" in allowed and note.pitch == peak and index > 0 and rng.random() < 0.5:
            articulation = "glissando"
        elif (
            "portamento" in allowed and index > 0 and abs(note.pitch - notes[index - 1].pitch) >= 5
        ):
            articulation = "portamento"
        elif (
            "tremolo" in allowed and long_note and frame.dim("energy") > 0.75 and rng.random() < 0.3
        ):
            articulation = "tremolo"
        elif "bend" in allowed and long_note and note.tone == "chord" and rng.random() < 0.25:
            articulation = "bend"
        elif (
            "accent" in allowed
            and frame.meter.accent_weight(note.tick % frame.meter.bar_ticks) >= 0.72
        ):
            articulation = "accent"
        elif articulation == "normal" and allowed:
            articulation = allowed[0] if allowed[0] in REALIZATION else "normal"
        result.append(replace(note, articulation=articulation))
    return result


def realize(
    frame: PhraseFrame, notes: list[LineNote], scale_pcs: tuple[int, ...]
) -> tuple[list[RenderedNote], dict[str, int]]:
    """Turn articulated line notes into concrete notes; count every realization."""
    realized: list[RenderedNote] = []
    counts: dict[str, int] = {}
    by_role: dict[str, list[LineNote]] = {}
    for note in notes:
        by_role.setdefault(note.role, []).append(note)
    for role_notes in by_role.values():
        role_notes.sort(key=lambda item: (item.tick, item.pitch))
        onsets = sorted({item.tick for item in role_notes})
        for note in role_notes:
            art = note.articulation if note.articulation in REALIZATION else "normal"
            kind = REALIZATION[art][0]
            key = f"{art}:{kind}"
            counts[key] = counts.get(key, 0) + 1
            duration = note.duration
            velocity = note.velocity
            if art == "staccato" or art == "palm_mute":
                duration = max(
                    MIN_DURATION, min(duration // 2, 220 if art == "palm_mute" else duration)
                )
                velocity -= 6 if art == "palm_mute" else 0
            elif art == "marcato":
                velocity += 14
                duration = max(MIN_DURATION, duration * 3 // 4)
            elif art == "accent":
                velocity += 10
            elif art in {"legato", "portamento"}:
                following = next((tick for tick in onsets if tick > note.tick), None)
                if following is not None:
                    # Connected, not overlapping: same-role voices stay countable.
                    duration = max(duration, following - note.tick - 5)
            base = RenderedNote(
                note.role,
                note.tick,
                duration,
                note.pitch,
                velocity,
                art,
                note.tone,
                controls=control_points(art, duration),
            )
            if art == "strum":
                # Voices of one chord share an onset; spread them upward by pitch rank.
                rank = sum(
                    1
                    for other in role_notes
                    if other.tick == note.tick and other.pitch < note.pitch
                )
                offset = rank * 18
                realized.append(
                    replace(
                        base, tick=note.tick + offset, duration=max(MIN_DURATION, duration - offset)
                    )
                )
            elif art == "tremolo":
                repeats = min(16, max(2, duration // 120))
                for index in range(repeats):
                    realized.append(
                        replace(
                            base,
                            tick=note.tick + index * 120,
                            duration=100,
                            velocity=velocity - (index % 2) * 6,
                        )
                    )
            elif art == "trill":
                upper = next(
                    (p for p in range(note.pitch + 1, note.pitch + 3) if p % 12 in scale_pcs),
                    note.pitch + 2,
                )
                repeats = min(12, max(2, duration // 120))
                for index in range(repeats):
                    pitch = note.pitch if index % 2 == 0 or index == repeats - 1 else upper
                    realized.append(
                        replace(base, tick=note.tick + index * 120, duration=110, pitch=pitch)
                    )
            elif art == "glissando":
                run = [p for p in range(note.pitch - 7, note.pitch) if p % 12 in scale_pcs][-4:]
                lead = 60 * len(run)
                start = max(0, note.tick - lead)
                for index, pitch in enumerate(run):
                    realized.append(
                        replace(
                            base,
                            tick=start + index * 60,
                            duration=55,
                            pitch=pitch,
                            velocity=max(1, velocity - 20),
                            tone="glissando",
                        )
                    )
                realized.append(base)
            elif art == "ornament":
                grace = next(
                    (p for p in range(note.pitch + 1, note.pitch + 3) if p % 12 in scale_pcs),
                    note.pitch + 1,
                )
                realized.append(
                    replace(
                        base, duration=60, pitch=grace, velocity=max(1, velocity - 12), tone="grace"
                    )
                )
                realized.append(
                    replace(base, tick=note.tick + 60, duration=max(MIN_DURATION, duration - 60))
                )
            else:
                realized.append(base)
    return realized, counts


def humanize(
    frame: PhraseFrame,
    notes: list[RenderedNote],
    *,
    seed: int,
    expressive_roles: frozenset[str] = frozenset({"melody", "counter", "pad", "harmony"}),
) -> list[RenderedNote]:
    """Deterministic, bounded timing/velocity/expression shaping.

    Offsets are applied to absolute integer ticks (no accumulation, no drift),
    clamped inside the phrase, and never moved before tick 0, so a phrase can
    end all notes before the next program change. Percussion downbeats stay
    anchored to keep the grid audible.
    """
    rng = random.Random(seed)
    genre = frame.genre
    total = frame.total_ticks
    climax_tick = max(notes, key=lambda n: (n.pitch, -n.tick)).tick if notes else total // 2
    result = []
    for note in notes:
        offset = 0
        if genre.humanize_ticks:
            anchored = note.role == "drums" and note.tick % frame.meter.unit_ticks == 0
            if not anchored:
                offset = rng.randint(-genre.humanize_ticks, genre.humanize_ticks)
            if note.role != "drums":
                offset += genre.laid_back_ticks
        tick = min(max(0, note.tick + offset), total - MIN_DURATION)
        # Phrase dynamics: crescendo toward the climax, decrescendo into the cadence.
        position = tick / max(1, total)
        climax = climax_tick / max(1, total)
        arc = (
            position / climax
            if position <= climax and climax > 0
            else (1 - position) / max(0.01, 1 - climax)
        )
        arc = max(0.0, min(1.0, arc))
        shaping = round((arc - 0.5) * 16 * (0.5 + frame.dim("dynamics")))
        velocity = (
            note.velocity + shaping + rng.randint(-genre.humanize_velocity, genre.humanize_velocity)
        )
        expression = 100
        if note.role in expressive_roles and genre.name in {
            "classical",
            "orchestral",
            "ambient",
            "jazz",
            "lofi",
        }:
            expression = round(78 + 40 * arc)
        result.append(
            replace(
                note,
                tick=tick,
                velocity=max(1, min(127, velocity)),
                expression=max(0, min(127, expression)),
            )
        )
    return agogic_shaping(frame, result)


AGOGIC_GENRES = frozenset({"classical", "orchestral", "jazz", "lofi", "ambient"})
AGOGIC_MAX_TICKS = 36  # 960 ticks per quarter: ≤ 3.75 % of a beat


def agogic_shaping(frame: PhraseFrame, notes: list[RenderedNote]) -> list[RenderedNote]:
    """Intra-bar expressive micro-timing for the melody.

    The climax note arrives slightly late (agogic accent) and the phrase-final
    melody note is held back (local ritardando). Offsets are bounded
    (``AGOGIC_MAX_TICKS``), applied to absolute ticks once (no accumulation, so
    no drift against the beat grid), never cross the next melody onset or the
    phrase end, and the preceding note is lengthened so no gap opens. Other
    roles keep their grid, so the bar's beat clock is unchanged.
    """
    if frame.genre.name not in AGOGIC_GENRES:
        return notes
    melody = sorted(
        (index for index, note in enumerate(notes) if note.role == "melody"),
        key=lambda index: notes[index].tick,
    )
    if len(melody) < 3:
        return notes
    total = frame.total_ticks
    depth = 0.5 + frame.dim("dynamics")
    climax = max(melody[:-1], key=lambda index: (notes[index].pitch, -notes[index].tick))
    targets = {climax: round(AGOGIC_MAX_TICKS * 0.6 * depth), melody[-1]: AGOGIC_MAX_TICKS}
    result = list(notes)
    for position, index in enumerate(melody):
        wanted = targets.get(index)
        if not wanted or position == 0:
            continue
        note = result[index]
        following = result[melody[position + 1]].tick if position + 1 < len(melody) else total
        room = following - note.tick - MIN_DURATION
        offset = max(0, min(wanted, room, note.duration - MIN_DURATION))
        if offset <= 0:
            continue
        result[index] = replace(note, tick=note.tick + offset, duration=note.duration - offset)
        previous = result[melody[position - 1]]
        if previous.tick + previous.duration >= note.tick - 5:
            result[melody[position - 1]] = replace(previous, duration=previous.duration + offset)
        frame.count("agogic_offsets")
    return result


ADJUSTMENTS = frozenset({"clipped_at_phrase_end", "overlap_trimmed"})


def enforce_limits(
    notes: list[RenderedNote],
    *,
    total_ticks: int,
    channels: dict[str, int],
    registers: dict[str, tuple[int, int]],
    percussion_roles: frozenset[str],
    maximum_polyphony: int,
    role_voice_limits: dict[str, int],
    role_priority: dict[str, int],
) -> tuple[list[RenderedNote], dict[str, int]]:
    """Clip to the phrase, fix ranges, remove channel/pitch collisions, cap polyphony."""
    discards: dict[str, int] = {}

    def discard(reason: str) -> None:
        discards[reason] = discards.get(reason, 0) + 1

    kept: list[RenderedNote] = []
    for note in notes:
        if note.tick >= total_ticks or note.tick < 0:
            discard("outside_phrase")
            continue
        duration = min(note.duration, total_ticks - note.tick)
        if duration < note.duration:
            discards["clipped_at_phrase_end"] = discards.get("clipped_at_phrase_end", 0) + 1
        if duration < MIN_DURATION:
            discard("too_short_after_clip")
            continue
        pitch = note.pitch
        if note.role in percussion_roles:
            if not 35 <= pitch <= 81:
                discard("percussion_out_of_gm_range")
                continue
        else:
            low, high = registers[note.role]
            while pitch < low - 12 and pitch + 12 <= 127:
                pitch += 12
            while pitch > high + 12 and pitch - 12 >= 0:
                pitch -= 12
            if not 0 <= pitch <= 127:
                discard("out_of_midi_range")
                continue
        kept.append(replace(note, duration=duration, pitch=pitch))

    # Same channel+pitch: the scheduler and synth identify a voice by that key.
    kept.sort(key=lambda n: (channels[n.role], n.pitch, n.tick, -n.velocity))
    deduplicated: list[RenderedNote] = []
    for note in kept:
        previous = deduplicated[-1] if deduplicated else None
        if (
            previous is not None
            and channels[previous.role] == channels[note.role]
            and previous.pitch == note.pitch
        ):
            if previous.tick == note.tick:
                discard("duplicate_channel_pitch")
                continue
            if previous.tick + previous.duration > note.tick - 10:
                trimmed = note.tick - 10 - previous.tick
                if trimmed < MIN_DURATION:
                    deduplicated.pop()
                    discard("overlap_same_channel_pitch")
                else:
                    deduplicated[-1] = replace(previous, duration=trimmed)
                    discards["overlap_trimmed"] = discards.get("overlap_trimmed", 0) + 1
        deduplicated.append(note)

    # Polyphony sweep: lower-priority roles yield first.
    deduplicated.sort(key=lambda n: (n.tick, role_priority.get(n.role, 9), -n.velocity))
    active: list[RenderedNote] = []
    final: list[RenderedNote] = []
    for note in deduplicated:
        active = [item for item in active if item.tick + item.duration > note.tick]
        same_role = [item for item in active if item.role == note.role]
        if len(same_role) >= role_voice_limits.get(note.role, 8):
            # Prefer shortening the oldest sounding voice of this role (a release)
            # over dropping the new attack; drop only if that would be too short.
            oldest = min(same_role, key=lambda item: item.tick)
            shortened = note.tick - oldest.tick - 5
            if shortened >= MIN_DURATION and oldest.tick < note.tick:
                trimmed = replace(oldest, duration=shortened)
                active[active.index(oldest)] = trimmed
                final[final.index(oldest)] = trimmed
                active = [item for item in active if item.tick + item.duration > note.tick]
                discards["overlap_trimmed"] = discards.get("overlap_trimmed", 0) + 1
            else:
                discard("polyphony_role")
                continue
        if len(active) >= maximum_polyphony:
            victim = max(active, key=lambda item: (role_priority.get(item.role, 9), -item.velocity))
            if role_priority.get(victim.role, 9) > role_priority.get(note.role, 9):
                active.remove(victim)
                final.remove(victim)
                discard("polyphony_global")
            else:
                discard("polyphony_global")
                continue
        active.append(note)
        final.append(note)
    final.sort(key=lambda n: (n.tick, channels[n.role], n.pitch))
    return final, discards


def split_adjustments(counts: dict[str, int]) -> tuple[dict[str, int], dict[str, int]]:
    """Separate real discards from duration adjustments (clip/trim keep the note)."""
    discards = {k: v for k, v in counts.items() if k not in ADJUSTMENTS}
    adjustments = {k: v for k, v in counts.items() if k in ADJUSTMENTS}
    return discards, adjustments
