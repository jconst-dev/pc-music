"""Audit of melody notes the coherence analyser classifies as unjustified.

For each occurrence: note, role, section, current/previous/next chord, key,
metric position, duration, neighbour notes, resolution and the reason. Groups
the occurrences by cause. Usage:
  python tools/phase13_1_dissonance_audit.py --genre alternative_rock --seeds 10
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hardware_pulse.music.engines import analysis, identity  # noqa: E402
from hardware_pulse.music.engines.registry import engine_for  # noqa: E402
from hardware_pulse.music.engines.sampling import ARC, DIMS, KEYS  # noqa: E402
from hardware_pulse.music.genres.planner import plan_genre_phrase  # noqa: E402
from hardware_pulse.music.genres.profiles import GENRES  # noqa: E402
from hardware_pulse.music.theory import KeyContext, Note  # noqa: E402

NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


def compose(genre, seed, engine, phrases=8, measures=4):
    profile = GENRES[genre]
    rng = random.Random(seed)
    meter = profile.meters[0][0]
    key = KeyContext(Note.parse(KEYS[seed % len(KEYS)]), profile.modes[0][0])
    programs = {r.role: r.programs[0] for r in profile.roles}
    notes, spans, offset = [], [], 0
    for index in range(phrases):
        level = max(0.05, min(0.95, ARC[index % len(ARC)]))
        dims = {d: level for d in DIMS}
        dims["novelty"] = 0.5
        p = plan_genre_phrase(
            genre=profile,
            key=key,
            meter=meter,
            quarter_bpm=110,
            measures=measures,
            dims=dims,
            neutral=False,
            programs=programs,
            rng=random.Random(rng.random()),
            humanize_seed=seed * 100 + index,
            phrase_index=index,
            engine=engine,
        )
        section = getattr(engine, "_section", None)
        slots = [
            (offset + s.start_tick, s.duration_ticks, s.chord.symbol, s.chord.spec) for s in p.slots
        ]
        spans.append(
            (
                offset,
                offset + p.total_ticks,
                section.name if section else "?",
                str(p.key.tonic.name) + " " + p.key.mode_name,
                slots,
            )
        )
        notes.extend(replace(n, tick=n.tick + offset) for n in p.notes)
        offset += p.total_ticks
    return notes, spans, meter.bar_ticks


def chord_at(spans, tick):
    for start, end, section, key, slots in spans:
        if start <= tick < end:
            for i, (t, d, sym, spec) in enumerate(slots):
                if t <= tick < t + d:
                    prev = slots[i - 1][2] if i else "—"
                    nxt = slots[i + 1][2] if i + 1 < len(slots) else "—"
                    return section, key, sym, spec, prev, nxt
    return "?", "?", "?", "?", "?", "?"


def cause(entry, spec, section):
    n, nxt = entry["note"], entry["next"]
    pc = n.pitch % 12
    heard = entry["heard"]
    root = entry["root"]
    if any((pc - h) % 12 in (1, 11) for h in heard):
        semi = "semitom de nota do acorde"
    else:
        semi = "fora do acorde sem semitom"
    if spec in ("sus2", "sus4"):
        group = f"sus ({semi})"
    elif spec == "power" or entry["power"] is not None:
        group = f"power/pedal lido ({semi})"
    elif root is not None and root not in {(p) for p in heard}:
        group = "baixo pedal ≠ acorde"
    elif spec == "7#9":
        group = "7#9"
    else:
        group = f"{spec} ({semi})"
    if nxt is not None and abs(nxt.pitch - n.pitch) <= 2 and nxt.pitch != n.pitch:
        group += " · move por grau p/ nota não disponível"
    elif nxt is not None and nxt.pitch == n.pitch:
        group += " · nota repetida"
    else:
        group += " · salto/sem resolução"
    return group


def audit(genre, seeds, filtered=True, show=0):

    totals = Counter()
    groups = Counter()
    rows = []
    for seed in range(10_000, 10_000 + seeds):
        engine = engine_for(genre)
        if not filtered and genre == "alternative_rock":
            engine.improviser.vocab = replace(engine.improviser.vocab, scale_for=alt_unfiltered)
        notes, spans, bar = compose(genre, seed, engine)
        trace: list = []
        prof = identity.coherence_profile(analysis.view(notes), bar, trace)
        totals["classified"] += prof["classified_notes"]
        totals["unjustified"] += len(trace)
        for e in trace:
            n = e["note"]
            section, key, sym, spec, prev, nxt = chord_at(spans, n.tick)
            g = cause(e, spec, section)
            groups[g] += 1
            rows.append(
                (
                    seed,
                    NAMES[n.pitch % 12] + str(n.pitch // 12 - 1),
                    section,
                    key,
                    prev,
                    sym,
                    nxt,
                    (n.tick % bar) / 960 + 1,
                    n.duration,
                    e["prev"].pitch if e["prev"] else None,
                    e["next"].pitch if e["next"] else None,
                    sorted(NAMES[p] for p in e["heard"]),
                    g,
                )
            )
    return totals, groups, rows


def alt_unfiltered(frame, chord):
    from hardware_pulse.music.engines.alternative_rock import MAJOR_PENT, MINOR_PENT, _minor

    tonic = frame.key.tonic.pitch_class
    degrees = MINOR_PENT if _minor(frame.key) else MAJOR_PENT
    return tuple(sorted({(tonic + d) % 12 for d in degrees} | set(chord.structure.pitch_classes)))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--genre", default="alternative_rock")
    parser.add_argument("--seeds", type=int, default=10)
    parser.add_argument("--rows", type=int, default=25)
    parser.add_argument("--unfiltered", action="store_true")
    args = parser.parse_args()
    totals, groups, rows = audit(args.genre, args.seeds, filtered=not args.unfiltered)
    rate = totals["unjustified"] / max(1, totals["classified"])
    print(
        f"{args.genre} seeds={args.seeds} classified={totals['classified']:.0f} "
        f"unjustified={totals['unjustified']} ({rate:.3f})"
    )
    for g, c in groups.most_common():
        print(f"  {c:4d}  {g}")
    print("seed nota seção tom anterior atual seguinte tempo dur prev next ouvido causa")
    for r in rows[: args.rows]:
        print(" | ".join(str(x) for x in r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
