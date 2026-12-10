"""Head (theme) composer for the jazz engine — composition, not improvisation.

A head is *composed once per tune* and then played literally (head in, A
sections reused, head out). It follows phrase-structure rules, not the solo
line generator (docs/music-research.md §Jazz — tema; MT21C "Sentence",
"Period", "Double Period", "AABA", "Motive", "Melodic Alteration"; Evan
Rogers "Form and Structure"; TJPS / Evan Rogers "Jazz Harmony" for the
melody–harmony relation):

* **motif / basic idea** (2 bars): a short rhythmic cell with at least one
  syncopation (off-beat attack or an anticipation tied over the bar line),
  a clear contour (arch, rise, fall, neighbor), mostly steps with at most one
  leap that is recovered by step;
* **A section = period** (8 bars): antecedent = basic idea + repetition or
  sequence ending on an *open* tone (weak cadence); consequent starts like the
  antecedent (parallel period) and its continuation fragments the idea
  (shorter values, acceleration) toward a *closed* tone (root/3rd of I);
* **A2/A3 reuse A1** where the changes are the same (literal statement); the
  last A closes on the tonic;
* **B (bridge) contrasts**: the idea is inverted and augmented (longer values),
  sits higher, and holds the tune's single **climax** (its highest note) late
  in the bridge; its last bars lead back to the A's first note;
* **blues (AAB)**: call (4 bars), the same call adapted over IV, answer that
  cadences on the tonic;
* **melody–harmony**: key notes (strong beats, long notes, anticipations) are
  chord tones or available tensions of the chord under them (an anticipation
  belongs to the *next* chord); other notes are steps/approach notes;
* **rests**: each 2-bar idea breathes; phrase ends have longer rests.

Pitches are composed relative to the tonic (C = 0) and transposed when
played, so the same head can be played in any key with one octave choice.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from hardware_pulse.music.theory.tensions import available, tone_class

from .jazz_harmony import Bar, JazzChart, chord_pcs

MAJOR_SCALE = (0, 2, 4, 5, 7, 9, 11)
MINOR_SCALE = (0, 2, 3, 5, 7, 9, 10)  # dorian colour (jazz minor tunes)


@dataclass(frozen=True, slots=True)
class HeadNote:
    tick: int  # inside its chart bar
    duration: int
    pitch: int  # relative to the tonic (C-based MIDI number)
    velocity: int
    articulation: str
    tone: str  # chord / tension / approach


@dataclass(slots=True)
class HeadPlan:
    bars: dict[int, list[HeadNote]]
    info: dict[str, object] = field(default_factory=dict)

    def key_notes(self, bar_ticks: int, beat: int) -> dict[int, list[tuple[float, int]]]:
        """(start fraction, pc) of each bar's key notes: on a strong beat or a beat long."""
        out: dict[int, list[tuple[float, int]]] = {}
        for bar, notes in self.bars.items():
            keys = [
                (n.tick / bar_ticks, n.pitch % 12)
                for n in notes
                if n.tick % (2 * beat if bar_ticks % (2 * beat) == 0 else bar_ticks) == 0
                or n.duration >= beat
            ]
            if keys:
                out[bar] = keys
        return out


# (onset within the 2-bar cell, duration, scale steps from the cell's first note)
Cell = list[tuple[int, int, int]]


class HeadComposer:
    def __init__(
        self,
        rng: random.Random,
        chart: JazzChart,
        *,
        bar_ticks: int,
        beat: int,
        middle: int,
        register: tuple[int, int],
        minor: bool,
    ) -> None:
        self.rng = rng
        self.chart = chart
        self.bar = bar_ticks
        self.beat = beat
        self.middle = middle  # tick where a bar's second chord starts
        self.low, self.high = register
        self.scale = MINOR_SCALE if minor else MAJOR_SCALE
        self.minor = minor
        self.beats = bar_ticks // beat
        self.stats: dict[str, int] = {}
        self.idea: Cell | None = None

    # ------------------------------------------------------------------ harmony
    def chord_at(self, bar: int, tick: int) -> tuple[int, frozenset[int]]:
        chords: Bar = self.chart.bars[bar % self.chart.length]
        chord = chords[1] if len(chords) == 2 and tick >= self.middle else chords[0]
        return chord[0] % 12, chord_pcs(chord)

    def _strong(self, tick: int) -> bool:
        if self.beats % 2 == 0:
            return tick % (2 * self.beat) == 0
        return tick % self.bar == 0  # 3/4: only the downbeat

    # ---------------------------------------------------------------- material
    def _rhythm(self, *, long_values: bool = False) -> list[tuple[int, int]]:
        """2-bar basic idea rhythm: 3–6 attacks in the first bar, 1–2 in the second
        (the idea breathes), at least one syncopation."""
        rng = self.rng
        eighth = self.beat // 2
        slots_per_bar = self.bar // eighth
        onsets: list[int] = []
        first = 0 if rng.random() < 0.6 else eighth  # on the beat or pushed
        count = rng.randint(2, 3) if long_values else rng.randint(3, min(5, slots_per_bar - 1))
        grid = [first]
        candidates = list(range(first + eighth, self.bar, eighth))
        rng.shuffle(candidates)
        offbeats = [c for c in candidates if c % self.beat]
        if offbeats:
            grid.append(offbeats[0])  # the syncopation
        for c in candidates:
            if len(grid) >= count:
                break
            if c not in grid and (not long_values or c % self.beat == 0):
                grid.append(c)
        onsets = sorted(set(grid))
        # second bar: an anticipation of its downbeat (tied over) or an on-beat
        # arrival, optionally one more note, then the breath
        if rng.random() < 0.45:
            onsets.append(self.bar - eighth)  # anticipation of bar 2
            self.stats["anticipations"] = self.stats.get("anticipations", 0) + 1
        else:
            onsets.append(self.bar)
        if rng.random() < 0.5 and not long_values:
            onsets.append(self.bar + self.beat + (eighth if rng.random() < 0.5 else 0))
        onsets = sorted(set(onsets))
        out = []
        for i, onset in enumerate(onsets):
            nxt = onsets[i + 1] if i + 1 < len(onsets) else None
            if nxt is None:  # the idea's last note: long, then a rest (breath)
                duration = max(self.beat, min(3 * self.beat, 2 * self.bar - onset - self.beat))
            else:
                duration = nxt - onset - 30
            out.append((onset, max(eighth - 30, duration)))
        if any(o % self.beat for o, _ in out):
            self.stats["syncopations"] = self.stats.get("syncopations", 0) + 1
        return out

    def _contour(self, n: int) -> list[int]:
        """Scale-step offsets from the first note: steps, one recovered leap."""
        rng = self.rng
        shape = rng.choice(("arch", "rise", "fall", "neighbor"))
        steps = [0]
        leap_at = rng.randint(1, max(1, n - 2)) if n > 2 and rng.random() < 0.6 else None
        for i in range(1, n):
            if shape == "arch":
                move = 1 if i <= n // 2 else -1
            elif shape == "rise":
                move = 1
            elif shape == "fall":
                move = -1
            else:
                move = 1 if i % 2 else -1
            if i == leap_at:
                move *= rng.choice((2, 3))  # a 3rd or 4th…
            elif leap_at is not None and i == leap_at + 1:
                move = -1 if steps[-1] > steps[-2] else 1  # …recovered by step
            steps.append(steps[-1] + move)
        self.stats[f"contour_{shape}"] = self.stats.get(f"contour_{shape}", 0) + 1
        return steps

    def basic_idea(self, *, long_values: bool = False) -> Cell:
        rhythm = self._rhythm(long_values=long_values)
        steps = self._contour(len(rhythm))
        cell = [(o, d, s) for (o, d), s in zip(rhythm, steps)]
        if self.idea is None and not long_values:
            self.idea = cell
        return cell

    def tag(self, idea: Cell, measures: int) -> dict[int, list[HeadNote]]:
        """Coda: the head's idea fragmented, then a long closing tonic — the tune
        is recognizable in its ending (thematic return)."""
        center = (self.low + self.high) // 2
        out: dict[int, list[HeadNote]] = {}
        first = self._fit(center, 0, 0, self.beat, prefer=(4, 7, 3, 2))
        self._merge(out, self.realize(self.fragment(idea), 0, first, ending="open"))
        last = max(0, measures - 2)
        if last >= 2:
            self._merge(out, self.realize(idea, 2, first))
        final = [(0, self.bar - self.beat // 2, 0)]
        self._merge(out, self.realize(final, measures - 1, first - 2, ending="closed"))
        return {b: out.get(b, []) for b in range(measures)}

    @staticmethod
    def invert(cell: Cell) -> Cell:
        return [(o, d, -s) for o, d, s in cell]

    def augment(self, cell: Cell) -> Cell:
        """Rhythmic augmentation of the first bar's material into two bars."""
        out = [(o * 2, d * 2, s) for o, d, s in cell if o * 2 < 2 * self.bar - self.beat]
        return out or cell

    def fragment(self, cell: Cell) -> Cell:
        """Continuation: the idea's head twice, faster (fragmentation + acceleration)."""
        head = [c for c in cell if c[0] < self.bar][: max(2, len(cell) // 2)]
        span = max(self.beat, (head[-1][0] + self.beat // 2) if head else self.beat)
        span = min(span, self.bar)
        out = list(head)
        for o, d, s in head:
            if o + span < self.bar:
                out.append((o + span, min(d, self.beat), s + 1))  # sequenced up a step
        return out

    # ---------------------------------------------------------------- pitches
    def _scale_step(self, pitch: int, steps: int) -> int:
        """Move ``steps`` scale degrees from ``pitch`` (off-scale pitches snap first)."""
        if steps == 0:
            return pitch
        direction = 1 if steps > 0 else -1
        current = pitch
        for _ in range(abs(steps)):
            current += direction
            while current % 12 not in self.scale:
                current += direction
        return current

    def _fit(
        self, pitch: int, bar: int, tick: int, duration: int, *, prefer=None, open_ending=False
    ) -> int:
        """A key note must be available over its chord (anticipations: next chord)."""
        lookup_bar, lookup_tick = bar, tick
        if tick % self.beat and tick + duration > self.bar:  # tied over the bar line
            lookup_bar, lookup_tick = bar + 1, 0
        root, pcs = self.chord_at(lookup_bar, lookup_tick)
        options = [
            p
            for p in range(pitch - 6, pitch + 7)
            if self.low <= p <= self.high and available(p % 12, pcs, root)
        ]
        if prefer is not None:
            preferred = [
                p
                for p in options
                if (p - root) % 12 in prefer
                and p % 12 in pcs
                and not (open_ending and p % 12 == 0)  # open: never the key's tonic
            ]
            if preferred:
                options = preferred
        if not options:
            return max(self.low, min(self.high, pitch))
        return min(options, key=lambda p: (abs(p - pitch), p))

    def realize(
        self,
        cell: Cell,
        bar: int,
        start_pitch: int,
        *,
        ending: str | None = None,
    ) -> dict[int, list[HeadNote]]:
        """Place a 2-bar cell from chart bar ``bar``. ``ending``: 'open' (weak
        cadence: not the root of I) or 'closed' (root/3rd of the tonic)."""
        out: dict[int, list[HeadNote]] = {bar: [], bar + 1: []}
        previous = None
        for index, (onset, duration, steps) in enumerate(cell):
            target_bar = bar + onset // self.bar
            tick = onset % self.bar
            pitch = self._scale_step(start_pitch, steps)
            last = index == len(cell) - 1
            key = self._strong(tick) or duration >= self.beat or last or tick % self.beat
            prefer = None
            if last and ending == "closed":
                prefer = (0, 3, 4)  # root or 3rd
            elif last and ending == "open":
                prefer = (7, 2, 10, 11, 4, 3)  # 5th / 9th / 7th / 3rd — never the tonic
            if key:
                pitch = self._fit(
                    pitch,
                    target_bar,
                    tick,
                    duration,
                    prefer=prefer,
                    open_ending=ending == "open" and last,
                )
                root, pcs = self.chord_at(target_bar, tick)
                tone = tone_class(pitch % 12, pcs, root)
            else:
                root, pcs = self.chord_at(target_bar, tick)
                tone = tone_class(pitch % 12, pcs, root)
                if tone == "avoid":
                    tone = "approach"  # weak, short: resolves to the next key note
            pitch = max(self.low, min(self.high, pitch))
            if previous is not None and abs(pitch - previous) > 9:
                # too wide a leap: the same pitch class an octave nearer (harmony
                # and cadence kept); only if that leaves the range, a new tone
                octave = pitch - 12 if pitch > previous else pitch + 12
                if self.low <= octave <= self.high and abs(octave - previous) <= 9:
                    pitch = octave
                else:
                    pitch = self._fit(
                        previous + (5 if pitch > previous else -5),
                        target_bar,
                        tick,
                        duration,
                        prefer=prefer,
                        open_ending=ending == "open" and last,
                    )
                    root, pcs = self.chord_at(target_bar, tick)
                    tone = tone_class(pitch % 12, pcs, root)
                    tone = "approach" if tone == "avoid" else tone
            previous = pitch
            velocity = 74 + (8 if tick % self.beat else 0) + (6 if duration >= self.beat else 0)
            articulation = "vibrato" if duration >= 2 * self.beat else "legato"
            if tick % self.beat and duration < self.beat:
                articulation = "accent"  # syncopations are accented in swing phrasing
            out.setdefault(target_bar, []).append(
                HeadNote(tick, duration, pitch, min(110, velocity), articulation, tone)
            )
        return out

    # ------------------------------------------------------------------ forms
    def compose(self) -> HeadPlan:
        chart = self.chart
        if chart.form == "blues_12":
            bars = self._blues()
        else:
            bars = self._aaba()
        # phrase dynamics: each 4-bar phrase swells to its middle and relaxes
        shaped: dict[int, list[HeadNote]] = {}
        for bar, notes in bars.items():
            position = (bar % 4) / 3
            swell = round(8 * (1 - abs(position - 0.55) * 2))
            shaped[bar] = [
                HeadNote(
                    n.tick,
                    n.duration,
                    n.pitch,
                    max(40, min(115, n.velocity + swell)),
                    n.articulation,
                    n.tone,
                )
                for n in notes
            ]
        all_notes = [n for ns in shaped.values() for n in ns]
        peak = max((n.pitch for n in all_notes), default=0)
        climax_bars = sorted(b for b, ns in shaped.items() if any(n.pitch == peak for n in ns))
        info = {
            "form": chart.form,
            "notes": len(all_notes),
            "climax_bars": climax_bars,
            **self.stats,
        }
        return HeadPlan(shaped, info)

    def _below(self, note: HeadNote, peak: int, bar: int) -> HeadNote:
        """Keep a note under the climax: an octave down when it fits (same pitch
        class: harmony and cadence unchanged), otherwise the nearest available
        tone below."""
        if note.pitch < peak:
            return note
        pitch = (
            note.pitch - 12
            if note.pitch - 12 >= self.low
            else self._fit(peak - 3, bar, note.tick, note.duration)
        )
        return HeadNote(
            note.tick, note.duration, pitch, note.velocity, note.articulation, note.tone
        )

    def _merge(self, target: dict[int, list[HeadNote]], part: dict[int, list[HeadNote]]) -> None:
        for bar, notes in part.items():
            target.setdefault(bar, []).extend(notes)

    def _last_pitch(self, part: dict[int, list[HeadNote]], fallback: int) -> int:
        notes = [n for b in sorted(part) for n in part[b]]
        return notes[-1].pitch if notes else fallback

    def _period(self, start: int, idea: Cell, first_pitch: int, *, closed: bool):
        """8-bar A: antecedent (idea + sequence → open) + consequent (idea → fragment → close)."""
        out: dict[int, list[HeadNote]] = {}
        a = self.realize(idea, start, first_pitch)
        self._merge(out, a)
        # repetition or sequence: same rhythm/steps, from the chord tone nearest
        # the idea's first note over the new harmony
        seq_start = self._fit(first_pitch + self.rng.choice((0, 2, -2)), start + 2, 0, self.beat)
        self._merge(out, self.realize(idea, start + 2, seq_start, ending="open"))
        self.stats["sequences"] = self.stats.get("sequences", 0) + 1
        # consequent: parallel beginning
        self._merge(out, self.realize(idea, start + 4, first_pitch))
        continuation = self.fragment(idea)
        cont_start = self._fit(self._last_pitch(out, first_pitch), start + 6, 0, self.beat)
        cadence = self.realize(
            continuation + [(self.bar, self.bar - self.beat, 0)],
            start + 6,
            cont_start,
            ending="closed" if closed else "open",
        )
        self._merge(out, cadence)
        self.stats["fragmentations"] = self.stats.get("fragmentations", 0) + 1
        return out

    def _aaba(self) -> dict[int, list[HeadNote]]:
        center = (self.low + self.high) // 2
        idea = self.basic_idea()
        first = self._fit(center - 3, 0, 0, self.beat, prefer=(4, 7, 3, 2, 14))
        out: dict[int, list[HeadNote]] = {}
        a1 = self._period(0, idea, first, closed=False)
        self._merge(out, a1)
        # A2 = A1 wherever the changes are the same; the cadence closes on I
        a2 = self._period(8, idea, first, closed=True)
        for bar in range(8, 16):
            same = self.chart.bars[bar] == self.chart.bars[bar - 8] and bar < 14
            out[bar] = list(a1.get(bar - 8, [])) if same else a2.get(bar, [])
            if same:
                self.stats["a_literal_bars"] = self.stats.get("a_literal_bars", 0) + 1
        # B: inverted, augmented idea, higher, with the climax late in the bridge
        b_idea = self.augment(self.invert(idea))
        self.stats["b_inversion"] = 1
        a_peak = max(n.pitch for b in range(16) for n in out.get(b, []))
        b_first = self._fit(min(self.high - 4, center + 3), 16, 0, self.beat, prefer=(4, 3, 7, 2))
        bridge: dict[int, list[HeadNote]] = {}
        self._merge(bridge, self.realize(b_idea, 16, b_first))
        self._merge(bridge, self.realize(b_idea, 18, self._fit(b_first + 2, 18, 0, self.beat)))
        climax_target = min(self.high, a_peak + self.rng.choice((2, 3, 4)))
        climax = [(0, self.bar + self.beat, 0), (self.bar + 2 * self.beat, self.beat, -1)]
        self._merge(
            bridge, self.realize(climax, 20, self._fit(climax_target, 20, 0, 2 * self.beat))
        )
        # lead back: descending line toward the A's first note, open ending (V)
        steps_down = max(2, (self._last_pitch(bridge, b_first) - first) // 2)
        lead = [
            (0, self.beat - 30, 0),
            (self.beat, self.beat - 30, -1),
            (2 * self.beat, self.beat - 30, -2),
            (self.bar, self.bar - self.beat, -min(steps_down, 4)),
        ]
        self._merge(
            bridge, self.realize(lead, 22, self._last_pitch(bridge, b_first) - 1, ending="open")
        )
        # no note of the bridge before the climax goes above it: one peak only
        peak = max(
            n.pitch for n in bridge.get(20, []) or [HeadNote(0, 0, climax_target, 0, "", "")]
        )
        for bar in (16, 17, 18, 19, 22, 23):
            bridge[bar] = [self._below(n, peak, bar) for n in bridge.get(bar, [])]
        for bar in range(16, 24):
            out[bar] = bridge.get(bar, [])
        for bar in range(16):
            out[bar] = [self._below(n, peak, bar) for n in out.get(bar, [])]
        # A3: the return — literally the (final) A2
        for bar in range(24, 32):
            out[bar] = list(out.get(bar - 16, []))
        self.stats["a3_literal_return"] = 1
        return out

    def _blues(self) -> dict[int, list[HeadNote]]:
        center = (self.low + self.high) // 2
        idea = self.basic_idea()
        first = self._fit(center - 2, 0, 0, self.beat, prefer=(4, 7, 3, 10))
        out: dict[int, list[HeadNote]] = {}
        call = self.realize(idea, 0, first)
        self._merge(out, call)
        # the call again (riff-like repetition) in bars 3–4
        self._merge(out, self.realize(idea, 2, first, ending="open"))
        # the same call over IV (bars 5–8): pitches adapted to the new chord
        self._merge(out, self.realize(idea, 4, first))
        self._merge(out, self.realize(self.fragment(idea), 6, first, ending="open"))
        self.stats["blues_call_repeats"] = 2
        # answer (bars 9–12): new, falling material that cadences on the tonic
        answer = self._contour(4)
        answer = [-abs(s) for s in answer]
        rhythm = [
            (0, self.beat - 30),
            (self.beat + self.beat // 2, self.beat // 2),
            (self.bar, self.beat),
            (2 * self.bar, self.bar),
        ]
        cell = [(o, d, s) for (o, d), s in zip(rhythm, answer)]
        peak = max(n.pitch for ns in out.values() for n in ns)
        self._merge(
            out,
            self.realize(
                cell, 8, self._fit(min(peak + 2, self.high), 8, 0, self.beat), ending="closed"
            ),
        )
        self.stats["blues_answer"] = 1
        out.setdefault(10, [])
        out.setdefault(11, [])  # turnaround: the rhythm section's
        return out
