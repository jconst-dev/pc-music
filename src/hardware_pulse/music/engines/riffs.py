"""Riff events and riff-development operations shared by riff-based engines.

A riff bar is a tuple of ``RiffEvent`` (offset/length in ticks inside the bar,
kind "pedal" = single low note, "stab" = power chord, ``interval`` above the
bar's root, ``octave`` register shift). The operations are pure and keep the
riff's identity (figures and degrees) while changing one dimension, so a
listener hears the same riff developed, not a new riff. They are style-neutral;
each engine decides *where* to use them.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

S16 = 240
# degrees a "vary" may move a stab to (semitones above the root)
DEFAULT_DEGREES = (1, 3, 6, 5, 7, 10)


@dataclass(frozen=True, slots=True)
class RiffEvent:
    offset: int  # ticks from bar start
    length: int
    kind: str  # "pedal" | "stab"
    interval: int  # semitones above the pedal/root for stabs
    octave: int = 0  # register shift of the guitar (register alteration)


# ----------------------------------------------------------- riff development
# Pure operations on one bar of riff events. Each keeps the riff's identity
# (its figures and stab intervals) and changes one dimension, so a listener
# hears the same riff developed — not a new riff.


def _clip(events, bar_ticks):
    out = []
    for e in sorted(events, key=lambda e: e.offset):
        if 0 <= e.offset < bar_ticks:
            out.append(
                RiffEvent(
                    e.offset,
                    max(S16, min(e.length, bar_ticks - e.offset)),
                    e.kind,
                    e.interval,
                    e.octave,
                )
            )
    return tuple(out)


def fragment(events, bar_ticks, split):
    """Keep the riff's head (up to the metric group nearest mid-bar) and
    restate it: the riff is heard in shorter units (Hudson: fragmentation)."""
    head = [e for e in events if e.offset < split]
    if not head:
        return tuple(events)
    out = list(head)
    for e in head:
        if e.offset + split < bar_ticks:
            out.append(RiffEvent(e.offset + split, e.length, e.kind, e.interval, e.octave))
    return _clip(out, bar_ticks)


def displace(events, bar_ticks, shift=2 * S16):
    """Accent displacement: the riff starts an eighth later and wraps around."""
    moved = [
        RiffEvent((e.offset + shift) % bar_ticks, e.length, e.kind, e.interval, e.octave)
        for e in events
    ]
    return _clip(moved, bar_ticks)


def augment(events, bar_ticks):
    """Half-time augmentation: the first half of the riff at double length."""
    return _clip(
        [
            RiffEvent(e.offset * 2, e.length * 2, e.kind, e.interval, e.octave)
            for e in events
            if e.offset * 2 < bar_ticks
        ],
        bar_ticks,
    )


def accelerate(events, bar_ticks):
    """Rhythmic intensification: every pedal note becomes tremolo 16ths."""
    out = []
    for e in events:
        if e.kind == "pedal" and e.length > S16:
            out.extend(
                RiffEvent(e.offset + k, S16, "pedal", 0, e.octave) for k in range(0, e.length, S16)
            )
        else:
            out.append(e)
    return _clip(out, bar_ticks)


def power_swap(events, group_starts):
    """Pedal/power alternation: pedal notes on group starts become power chords
    on the root (the riff's pedal answered by full chords)."""
    return tuple(
        RiffEvent(e.offset, e.length, "stab", 0, e.octave)
        if e.kind == "pedal" and e.offset in group_starts
        else e
        for e in events
    )


def extend(events, bar_ticks, last_group):
    """Extension: the riff's tail is replaced by its last stab held to the bar
    end (a closing gesture rather than a loop)."""
    stabs = [e for e in events if e.kind == "stab" and e.offset < last_group]
    interval = stabs[-1].interval if stabs else 7  # the last stab still heard
    kept = [e for e in events if e.offset < last_group]
    kept.append(RiffEvent(last_group, bar_ticks - last_group, "stab", interval, 0))
    return _clip(kept, bar_ticks)


def register_up(events):
    """Register alteration: the riff an octave higher (stabs and pedal)."""
    return tuple(RiffEvent(e.offset, e.length, e.kind, e.interval, 1) for e in events)


def vary_melody(events, rng: random.Random, degrees=DEFAULT_DEGREES):
    """Melodic variation: one stab moves to another modal degree."""
    stabs = [i for i, e in enumerate(events) if e.kind == "stab" and e.offset > 0]
    if not stabs:
        return tuple(events)
    out = list(events)
    i = rng.choice(stabs)
    e = out[i]
    out[i] = RiffEvent(
        e.offset,
        e.length,
        "stab",
        rng.choice([x for x in degrees if x != e.interval]),
        e.octave,
    )
    return tuple(out)
